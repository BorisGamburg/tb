"""Вызов get_side_cashflow через proxy, как это будет делать бот.

Запуск из корня проекта (proxy должен работать):
    python tests/check_side_cashflow.py ARIAUSDT Sell 2026-10-01

Печатает всё, что вернул proxy, и реальный результат позиции по текущей цене.
"""
import argparse
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]      # prog
sys.path.insert(0, str(ROOT.parent))            # V22: импорты вида prog.xxx

from prog.proxy_server.proxy_driver import ProxyDriver   # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("symbol")
    p.add_argument("side", choices=("Sell", "Buy"))
    p.add_argument("since", help="дата начала счёта YYYY-MM-DD (UTC)")
    args = p.parse_args()

    logging.basicConfig(level=logging.WARNING)
    proxy = ProxyDriver(logger=logging.getLogger("check_side_cashflow"))

    print("Запрос к proxy (при первом запросе proxy загружает историю)...", flush=True)
    start = time.time()
    r = proxy.get_side_cashflow(args.symbol, args.side, args.since)
    print(f"Ответ пришёл через {time.time() - start:.1f} с")

    print(f"\n{args.symbol} {args.side} с {args.since}")
    print(f"  status:        {r['status']}  {r.get('message', '')}")
    if r["status"] == "error":
        return
    print(f"  trades_cash:   {r['trades_cash']:+.6f}")
    print(f"  fees:          {r['fees']:+.6f}")
    print(f"  funding:       {r['funding']:+.6f}")
    print(f"  cash:          {r['cash']:+.6f}")
    print(f"  qty:           {r['qty']}")
    print(f"  exchange_qty:  {r['exchange_qty']}")
    print(f"  qty_diff:      {r['qty_diff']}")
    print(f"  updated_at:    {datetime.fromtimestamp(r['updated_at']):%Y-%m-%d %H:%M:%S}")

    ticker = proxy.get_ticker(args.symbol)
    bid, ask = float(ticker["bid"]), float(ticker["ask"])
    qty = r["qty"]
    if args.side == "Sell":
        result = r["cash"] - qty * ask
        price_info = f"ask {ask}"
    else:
        result = r["cash"] + qty * bid
        price_info = f"bid {bid}"
    print(f"\nРезультат позиции при закрытии сейчас ({price_info}): {result:+.6f}")
    if qty:
        print(f"Реальная цена безубытка (|cash| / qty): {abs(r['cash']) / qty:.6f}")

    pos = proxy.get_position(args.symbol, args.side)
    print(f"Для сравнения, Bybit: объём {pos.get('size')}, "
          f"средняя цена входа {pos.get('entry_price')}")


if __name__ == "__main__":
    main()
