import time

import requests

from proxy_server.bybit_ws import BybitWS


SYMBOL = "CHILLGUYUSDT"


def on_ticker(symbol, bid, ask, last):
    print(
        f"WS   {symbol}: "
        f"bid={bid} "
        f"ask={ask} "
        f"last={last}"
    )


def get_orderbook():
    response = requests.get(
        "https://api.bybit.com/v5/market/orderbook",
        params={
            "category": "linear",
            "symbol": SYMBOL,
            "limit": 10,
        },
        timeout=5,
    )

    response.raise_for_status()

    result = response.json()["result"]

    return result["b"], result["a"]


def print_orderbook(bids, asks):
    print("ORDER BOOK:")

    print("BID:")
    for price, qty in bids[:3]:
        print(f"  {price} x {qty}")

    print("ASK:")
    for price, qty in asks[:3]:
        print(f"  {price} x {qty}")


def main():
    ws = BybitWS()

    ws.set_callback(on_ticker)

    ws.subscribe_ticker(SYMBOL)

    print("Subscribed.")

    while True:
        try:
            bids, asks = get_orderbook()

            print_orderbook(bids, asks)

        except Exception as e:
            print(f"REST orderbook error: {e}")

        time.sleep(1)


if __name__ == "__main__":
    main()