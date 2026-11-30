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

    # Ключ - id сделки + id ордера: у сторон самосделки id сделки общий
    trades = {(e["execId"], e.get("orderId")): e
              for e in execs if e.get("execType") != "Funding"}
    log_trades = [r for r in log if r.get("type") == "TRADE"]
    log_ids = {(r.get("tradeId"), r.get("orderId")) for r in log_trades}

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
    missing_in_execs = [r for r in log_trades
                        if (r.get("tradeId"), r.get("orderId")) not in trades]
    missing_in_log = [e for i, e in trades.items() if i not in log_ids]
    print(f"\nСделки журнала, которых НЕТ в исполнениях: {len(missing_in_execs)}")
    for r in sorted(missing_in_execs, key=lambda r: int(r["transactionTime"]))[:args.show]:
        print(f"  {ts(r['transactionTime'])}  side={r.get('side')} qty={r.get('qty')} "
              f"price={r.get('tradePrice')} size={r.get('size')} tradeId={r.get('tradeId')}")
    print(f"Исполнения, которых НЕТ в журнале: {len(missing_in_log)}")
    for e in sorted(missing_in_log, key=lambda e: int(e["execTime"]))[:args.show]:
        print(f"  {ts(e['execTime'])}  {e.get('execType')} side={e.get('side')} "
              f"qty={e.get('execQty')} closed={e.get('closedSize')} id={e['execId']}")

    # 2б. Записи журнала с одинаковым tradeId (одна сделка - несколько записей)
    by_id = {}
    for r in log_trades:
        by_id.setdefault(r.get("tradeId"), []).append(r)
    dups = {k: v for k, v in by_id.items() if len(v) > 1}
    print(f"\nСделки, у которых в журнале несколько записей: {len(dups)}")
    for trade_id, recs in dups.items():
        e = next((x for (i, _), x in trades.items() if i == trade_id), {})
        print(f"  tradeId={trade_id}")
        print(f"    исполнение: {ts(e.get('execTime', 0))} {e.get('execType')} "
              f"side={e.get('side')} qty={e.get('execQty')} closedSize={e.get('closedSize')} "
              f"price={e.get('execPrice')} fee={e.get('execFee')}")
        for r in recs:
            print(f"    журнал:     {ts(r['transactionTime'])} side={r.get('side')} "
                  f"qty={r.get('qty')} size={r.get('size')} price={r.get('tradePrice')} "
                  f"cashFlow={r.get('cashFlow')} fee={r.get('fee')} change={r.get('change')}")

    # 3. Бег объёма по исполнениям против size из журнала.
    #    Сравниваем после ВСЕХ сделок одного момента (внутри одной миллисекунды
    #    порядок в журнале и в исполнениях может различаться).
    log_by_trade = {(r.get("tradeId"), r.get("orderId")): r for r in log_trades}
    q = {"Long": Decimal(0), "Short": Decimal(0)}
    last_size = {"Long": None, "Short": None}      # size из журнала после последней сделки
    last_time = {"Long": None, "Short": None}
    shown = 0
    first_bad = {}                                 # позиция -> время первого расхождения
    print("\nМоменты, где наш объём не совпадает с size из журнала:")

    groups = {}
    for e in trades.values():
        groups.setdefault(int(e["execTime"]), []).append(e)

    for t in sorted(groups):
        touched = {}
        for e in groups[t]:
            qty, closed, side = D(e["execQty"]), D(e.get("closedSize")), e.get("side")
            if side == "Buy" and closed == 0:
                pos, sign = "Long", 1
            elif side == "Sell" and closed > 0:
                pos, sign = "Long", -1
            elif side == "Sell" and closed == 0:
                pos, sign = "Short", 1
            else:
                pos, sign = "Short", -1
            q[pos] += qty * sign
            rec = log_by_trade.get((e["execId"], e.get("orderId")))
            if rec is not None:
                touched.setdefault(pos, []).append(abs(D(rec.get("size"))))
        for pos, sizes in touched.items():
            # после группы позиция должна совпасть с одним из size группы
            last_size[pos] = sizes
            last_time[pos] = t
            if q[pos] not in sizes:
                first_bad.setdefault(pos, t)
                if shown < args.show:
                    print(f"  {ts(t)}  {pos}: наш {q[pos]}, журнал {sorted(set(sizes))}")
                shown += 1
    if shown == 0:
        print("  нет")
    elif shown > args.show:
        print(f"  ... всего моментов с расхождением: {shown}")

    # Исполнения за 2 минуты до первого расхождения по каждой позиции
    for pos, t_bad in first_bad.items():
        print(f"\nИсполнения за 2 минуты до первого расхождения {pos} ({ts(t_bad)}):")
        print("  время                type      side qty  closedSize | журнал: side qty size")
        for t in sorted(groups):
            if t_bad - 120_000 <= t <= t_bad:
                for e in groups[t]:
                    r = log_by_trade.get((e["execId"], e.get("orderId")), {})
                    print(f"  {ts(t)}  {e.get('execType'):<9} {e.get('side'):<4} "
                          f"{e.get('execQty'):<4} {e.get('closedSize'):<10} | "
                          f"{r.get('side')} {r.get('qty')} {r.get('size')}  "
                          f"order={e.get('orderId', '')[:8]} link={e.get('orderLinkId') or '-'}")

    print(f"\nИтог по исполнениям:  лонг {q['Long']}, шорт {q['Short']}")
    for pos in ("Long", "Short"):
        if last_time[pos] is not None:
            print(f"Журнал, последняя сделка {pos} ({ts(last_time[pos])}): "
                  f"size после неё {sorted(set(last_size[pos]))}")


if __name__ == "__main__":
    main()
