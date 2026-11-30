import time
import requests

from pybit.unified_trading import WebSocket


SYMBOL = "CHILLGUYUSDT"


def get_rest_ticker():
    response = requests.get(
        "https://api.bybit.com/v5/market/tickers",
        params={
            "category": "linear",
            "symbol": SYMBOL,
        },
        timeout=5,
    )
    response.raise_for_status()

    data = response.json()["result"]["list"][0]

    return (
        float(data["bid1Price"]),
        float(data["ask1Price"]),
    )


def on_orderbook(message):
    data = message["data"]

    bids = data.get("b", [])
    asks = data.get("a", [])

    if not bids or not asks:
        return

    ws_bid = float(bids[0][0])
    ws_ask = float(asks[0][0])

    rest_bid, rest_ask = get_rest_ticker()

    print(
        f"WS ORDERBOOK:  "
        f"BID={ws_bid:.8f} "
        f"ASK={ws_ask:.8f}"
    )

    print(
        f"REST TICKER:    "
        f"BID={rest_bid:.8f} "
        f"ASK={rest_ask:.8f}"
    )

    print(
        f"COMPARE:        "
        f"BID={'MATCH' if ws_bid == rest_bid else 'DIFFER'} "
        f"ASK={'MATCH' if ws_ask == rest_ask else 'DIFFER'}"
    )

    print()


def main():
    ws = WebSocket(
        channel_type="linear",
        testnet=False,
    )

    ws.orderbook_stream(
        depth=1,
        symbol=SYMBOL,
        callback=on_orderbook,
    )

    print(f"Subscribed to orderbook.1.{SYMBOL}")
    print()

    while True:
        time.sleep(1)


if __name__ == "__main__":
    main()