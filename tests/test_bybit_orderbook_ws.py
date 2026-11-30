from pybit.unified_trading import WebSocket

SYMBOL = "CHILLGUYUSDT"


def on_orderbook(message):
    data = message["data"]

    print("\nORDER BOOK WS:")
    print("BID:")
    for price, qty in data.get("b", []):
        print(f"  {price} x {qty}")

    print("ASK:")
    for price, qty in data.get("a", []):
        print(f"  {price} x {qty}")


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

    while True:
        pass


if __name__ == "__main__":
    main()