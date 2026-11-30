"""Диагностика: где объём позиции по исполнениям расходится с реальным.

Сравнивает два источника Bybit за период с даты:
  1. историю исполнений (get_executions) - по ней считает proxy;
  2. журнал операций аккаунта (get_transaction_log) - в нём у каждой
     сделки есть size: размер позиции ПОСЛЕ сделки.

Показывает:
  * сделки из журнала, которых нет в истории исполнений, и наоборот;
  * операции журнала не типа TRADE (кроме funding), которые могли
    изменить позицию;
  * первые точки, где наш подсчёт объёма не совпадает с size из журнала.

Запуск из корня проекта:
    python tests/find_qty_divergence.py ARIAUSDT 2026-10-01 --account bybit_live
"""
import argparse
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]       # prog
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))             # V22: каталог accounts

from pybit.unified_trading import HTTP              # noqa: E402

from managers.account_loader import load_account   # noqa: E402

WINDOW_MS = 7 * 24 * 60 * 60 * 1000 - 1


def D(x):
    return Decimal(str(x)) if x not in (None, "") else Decimal(0)


def ts(ms):
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def fetch_windows(fn, start_ms, end_ms, **params):
    out = []
    ws = start_ms
    while ws < end_ms:
        we = min(ws + WINDOW_MS, end_ms)
        cursor = None
        while True:
            resp = fn(startTime=ws, endTime=we, cursor=cursor, **params)
            if resp["retCode"] != 0:
                sys.exit(f"Ошибка Bybit API: {resp['retMsg']}")
            out += resp["result"]["list"]
            print(f"  {ts(ws)[:10]} .. {ts(we)[:10]}: получено {len(out)}",
                  end="\r", flush=True)
            cursor = resp["result"].get("nextPageCursor")
            if not cursor:
                break
            time.sleep(0.12)
        ws = we + 1
    print()
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("symbol")
    p.add_argument("since", help="YYYY-MM-DD (UTC)")
    p.add_argument("--account", required=True)
    p.add_argument("--show", type=int, default=15, help="сколько строк показывать")
    args = p.parse_args()

    symbol = args.symbol.upper()
    base = symbol[:-4] if symbol.endswith("USDT") else symbol
    start_ms = int(datetime.strptime(args.since, "%Y-%m-%d")
                   .replace(tzinfo=timezone.utc).timestamp() * 1000)
    end_ms = int(time.time() * 1000)

    acc = load_account(args.account)
    s = HTTP(testnet=acc.demo, api_key=acc.api_key, api_secret=acc.api_secret)

    print("Загружаю историю исполнений...", flush=True)
    execs = fetch_windows(s.get_executions, start_ms, end_ms,
                          category="linear", symbol=symbol, limit=100)
    print("Загружаю журнал операций...", flush=True)
    log = fetch_windows(s.get_transaction_log, start_ms, end_ms,
                        accountType="UNIFIED", category="linear",
                        baseCoin=base, limit=50)
    log = [r for r in log if r.get("symbol") == symbol]

    trades = {e["execId"]: e for e in execs if e.get("execType") != "Funding"}
    log_trades = [r for r in log if r.get("type") == "TRADE"]
    log_ids = {r.get("tradeId") for r in log_trades}

    print(f"\nИсполнений (без funding): {len(trades)}, сделок в журнале: {len(log_trades)}")

    # 1. Типы операций журнала
    types = {}
    for r in log:
        types[r.get("type")] = types.get(r.get("type"), 0) + 1
    print("Типы операций в журнале:", types)
    other = [r for r in log if r.get("type") not in ("TRADE", "SETTLEMENT")]
    if other:
        print(f"\nОперации не TRADE/SETTLEMENT ({len(other)}), могли изменить позицию:")
        for r in other[:args.show]:
            print(f"  {ts(r['transactionTime'])}  {r.get('type')}  side={r.get('side')} "
                  f"qty={r.get('qty')} size={r.get('size')} change={r.get('change')}")

    # 2. Расхождения между источниками
    missing_in_execs = [r for r in log_trades if r.get("tradeId") not in trades]
    missing_in_log = [e for i, e in trades.items() if i not in log_ids]
    print(f"\nСделки журнала, которых НЕТ в исполнениях: {len(missing_in_execs)}")
    for r in sorted(missing_in_execs, key=lambda r: int(r["transactionTime"]))[:args.show]:
        print(f"  {ts(r['transactionTime'])}  side={r.get('side')} qty={r.get('qty')} "
              f"price={r.get('tradePrice')} size={r.get('size')} tradeId={r.get('tradeId')}")
    print(f"Исполнения, которых НЕТ в журнале: {len(missing_in_log)}")
    for e in sorted(missing_in_log, key=lambda e: int(e["execTime"]))[:args.show]:
        print(f"  {ts(e['execTime'])}  {e.get('execType')} side={e.get('side')} "
              f"qty={e.get('execQty')} closed={e.get('closedSize')} id={e['execId']}")

    # 3. Бег объёма по исполнениям против size из журнала
    size_by_trade = {r.get("tradeId"): r.get("size") for r in log_trades}
    long_q = short_q = Decimal(0)
    shown = 0
    print("\nПервые сделки, где size из журнала не совпадает ни с нашим лонгом, ни с шортом:")
    for e in sorted(trades.values(), key=lambda e: (int(e["execTime"]), e["execId"])):
        qty, closed, side = D(e["execQty"]), D(e.get("closedSize")), e.get("side")
        if side == "Buy" and closed == 0:
            long_q += qty
        elif side == "Sell" and closed > 0:
            long_q -= qty
        elif side == "Sell" and closed == 0:
            short_q += qty
        elif side == "Buy" and closed > 0:
            short_q -= qty
        size = size_by_trade.get(e["execId"])
        if size is None:
            continue
        size = abs(D(size))
        if size not in (long_q, short_q):
            print(f"  {ts(e['execTime'])}  {side} qty={qty} closed={closed}  "
                  f"журнал size={size}  наш лонг={long_q} шорт={short_q}  id={e['execId']}")
            shown += 1
            if shown >= args.show:
                break
    if shown == 0:
        print("  нет")
    print(f"\nИтог по исполнениям: лонг {long_q}, шорт {short_q}")


if __name__ == "__main__":
    main()
