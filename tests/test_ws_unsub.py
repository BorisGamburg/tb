#!/usr/bin/env python3

import time

from pybit.unified_trading import WebSocket

SYMBOL = "BTCUSDT"


def callback(message):
    # Для этого теста данные тикера нам не интересны.
    pass


def main():
    print("Connecting...")

    ws = WebSocket(
        testnet=False,
        channel_type="linear",
    )

    print(f"Subscribing to ticker: {SYMBOL}")
    ws.ticker_stream(
        symbol=SYMBOL,
        callback=callback,
    )

    print("Waiting 3 seconds...")
    time.sleep(3)

    print("\nCurrent subscriptions:")
    print(ws.get_subscription_topics())

    print("\nUnsubscribing...")
    ws.unsubscribe(f"tickers.{SYMBOL}")

    print("Waiting for unsubscription...")

    timeout = time.time() + 5

    while time.time() < timeout:
        topics = ws.get_subscription_topics()

        if f"tickers.{SYMBOL}" not in topics:
            print(">>> UNSUBSCRIBE CONFIRMED <<<")
            break

        time.sleep(0.05)
    else:
        print(">>> TIMEOUT <<<")
        print("Current subscriptions:")
        print(ws.get_subscription_topics())

    print("\nDone.")


if __name__ == "__main__":
    main()