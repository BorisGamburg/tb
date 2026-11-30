"""Проверка ExecutionRecorder на живом proxy: всё ли пишется в базу.

Берёт исполнения по символу с Bybit (REST) за последние N минут и сравнивает
с таблицей bybit_executions по exec_id.

Запуск из корня проекта (proxy при этом должен работать с PG_DSN):
    python tests/check_exec_recorder.py ARIAUSDT --account bybit_live --minutes 60

Сравниваются только исполнения моложе запуска proxy: что было до запуска,
proxy не видел (это задача будущей сверки).
"""
import argparse
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]       # prog
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))             # V22: каталог accounts

from pybit.unified_trading import HTTP              # noqa: E402

from managers.account_loader import load_account   # noqa: E402


def fetch_bybit(session, symbol, start_ms, end_ms):
    """Все исполнения linear по символу в окне [start_ms, end_ms] (окно <= 7 дней)."""
    result, cursor = [], None
    while True:
        resp = session.get_executions(
            category="linear", symbol=symbol,
            startTime=start_ms, endTime=end_ms, limit=100, cursor=cursor,
        )
        if resp["retCode"] != 0:
            sys.exit(f"Ошибка Bybit API: {resp['retMsg']}")
        result += resp["result"]["list"]
        cursor = resp["result"].get("nextPageCursor")
        if not cursor:
            return result


def fetch_db(dsn, table, symbol, start_ms):
    import psycopg2
    since = datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc)
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            f"SELECT exec_id FROM {table} WHERE symbol = %s AND exec_time >= %s",
            (symbol, since),
        )
        return {r[0] for r in cur.fetchall()}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("symbol")
    p.add_argument("--account", required=True, help="например bybit_live")
    p.add_argument("--minutes", type=float, default=60,
                   help="за сколько последних минут сравнивать (по умолчанию 60)")
    p.add_argument("--dsn", default=os.environ.get("PG_DSN"))
    p.add_argument("--table", default="bybit_executions")
    args = p.parse_args()
    if not args.dsn:
        sys.exit("Не задан DSN: --dsn или переменная окружения PG_DSN")

    account = load_account(args.account)
    session = HTTP(testnet=account.demo, api_key=account.api_key,
                   api_secret=account.api_secret)

    end_ms = int(time.time() * 1000)
    start_ms = end_ms - int(args.minutes * 60 * 1000)

    bybit = fetch_bybit(session, args.symbol, start_ms, end_ms)
    bybit_ids = {r["execId"] for r in bybit}
    db_ids = fetch_db(args.dsn, args.table, args.symbol, start_ms)

    missing = [r for r in bybit if r["execId"] not in db_ids]

    print(f"Символ: {args.symbol}, последние {args.minutes:g} мин")
    print(f"  исполнений на Bybit:  {len(bybit_ids)}")
    print(f"  из них в базе:        {len(bybit_ids & db_ids)}")
    print(f"  нет в базе:           {len(missing)}")
    for r in sorted(missing, key=lambda r: int(r["execTime"])):
        t = datetime.fromtimestamp(int(r["execTime"]) / 1000, tz=timezone.utc)
        print(f"    {t:%Y-%m-%d %H:%M:%S} UTC  {r['execType']:<8} {r['side']:<4} "
              f"qty={r['execQty']} price={r['execPrice']}  id={r['execId']}")
    if not missing:
        print("OK: все исполнения с Bybit есть в базе")


if __name__ == "__main__":
    main()
