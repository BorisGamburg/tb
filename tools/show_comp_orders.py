"""
Ордера Компенсатора на бирже: история ордеров Bybit с orderLinkId,
начинающимся с comp-.

Использование (из каталога prog):
    python tools/show_comp_orders.py [SYMBOL] [--days N]

    SYMBOL  - например BEAMUSDT; без него - все USDT-символы
    --days  - за сколько дней смотреть (по умолчанию 7). Bybit отдает
              историю окнами по 7 дней, скрипт идет по окнам сам.

Ключи - тот же аккаунт, что у load_executions_to_pg (accounts/bybit_live).
Скрипт только читает.
"""
import argparse
import time
from datetime import datetime, timezone

from pybit.unified_trading import HTTP

from common.account_loader import load_account

ACCOUNT_NAME = "bybit_live"
COMP_LINK_PREFIX = "comp-"   # как в api_server/compensator.py
MS_IN_DAY = 24 * 60 * 60 * 1000
WINDOW_MS = 7 * MS_IN_DAY


def fetch_orders(session, symbol, days):
    """Все ордера за days дней (окнами по 7 дней, с курсором)."""
    now = int(time.time() * 1000)
    start = now - int(days * MS_IN_DAY)
    orders = []

    while start < now:
        end = min(start + WINDOW_MS, now)
        cursor = None
        while True:
            params = {"category": "linear", "startTime": start, "endTime": end,
                      "limit": 50}
            if symbol:
                params["symbol"] = symbol
            else:
                params["settleCoin"] = "USDT"
            if cursor:
                params["cursor"] = cursor

            response = session.get_order_history(**params)
            if response["retCode"] != 0:
                raise RuntimeError(f"Bybit: {response['retMsg']}")

            orders.extend(response["result"]["list"])
            cursor = response["result"].get("nextPageCursor")
            if not cursor:
                break
            time.sleep(0.2)
        start = end

    return orders


def fmt_time(ms) -> str:
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def main():
    parser = argparse.ArgumentParser(description="Ордера Компенсатора (orderLinkId comp-) с Bybit")
    parser.add_argument("symbol", nargs="?")
    parser.add_argument("--days", type=float, default=7)
    args = parser.parse_args()

    account = load_account(ACCOUNT_NAME)
    session = HTTP(testnet=account.demo, api_key=account.api_key,
                   api_secret=account.api_secret)

    symbol = args.symbol.upper() if args.symbol else None
    orders = [o for o in fetch_orders(session, symbol, args.days)
              if (o.get("orderLinkId") or "").startswith(COMP_LINK_PREFIX)]
    orders.sort(key=lambda o: int(o["createdTime"]))

    where = symbol or "все символы"
    print(f"Ордера Компенсатора: {where}, за {args.days:g} дн. (время UTC)\n")
    if not orders:
        print("Нет ордеров с меткой comp-.")
        return

    print(f"{'время':<19}  {'символ':<12} {'сторона':<10} {'заказано':>10} "
          f"{'исполнено':>10} {'ср. цена':>12}  {'статус':<16} orderLinkId")
    for o in orders:
        position = "Short" if o["side"] == "Buy" else "Long"
        print(f"{fmt_time(o['createdTime']):<19}  {o['symbol']:<12} "
              f"{o['side'] + '/' + position:<10} {o['qty']:>10} {o['cumExecQty']:>10} "
              f"{o.get('avgPrice') or '-':>12}  {o['orderStatus']:<16} {o['orderLinkId']}")
    print(f"\nВсего: {len(orders)}   (Buy/Short - закрытие шорта, Sell/Long - закрытие лонга)")


if __name__ == "__main__":
    main()
