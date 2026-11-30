#!/usr/bin/env python3

import time

from proxy_server.bybit_ws import BybitWS

SYMBOL = "BTCUSDT"


counter = 0


def on_ticker(symbol, bid, ask, last):
    global counter
    counter += 1

    print(
        f"callback #{counter:04d} | "
        f"{symbol} | bid={bid:.2f} ask={ask:.2f} last={last:.2f}"
    )


def main():
    print("Creating BybitWS...")
    ws = BybitWS(testnet=False)

    ws.set_callback(on_ticker)

    print(f"Subscribing to {SYMBOL}...")
    ws.subscribe_ticker(SYMBOL)

    print("Receiving callbacks for 3 seconds...")
    time.sleep(3)

    print("\n========== UNSUBSCRIBE ==========")

    ok = ws.unsubscribe_ticker(SYMBOL)

    print(f"\nunsubscribe_ticker() returned: {ok}")

    print("\nWaiting another 5 seconds...")
    print("No callbacks should appear after successful unsubscribe.\n")

    time.sleep(5)

    print("Done.")


if __name__ == "__main__":
    main()