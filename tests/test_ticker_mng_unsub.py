import time

from proxy_server.bybit_ws import  BybitWS
from proxy_server.ticker_mng import TickerManager

SYMBOL = "BTCUSDT"

callback_count = 0


def on_ticker(symbol: str, bid: float, ask: float, last: float):
    global callback_count

    callback_count += 1

    print(
        f"callback #{callback_count:04d} | "
        f"{symbol} | "
        f"bid={bid:.2f} "
        f"ask={ask:.2f} "
        f"last={last:.2f}"
    )


def main():
    print("Creating objects...")

    driver = BybitWS(testnet=False)
    manager = TickerManager()

    manager.set_driver(driver)
    driver.set_callback(manager.on_ticker)

    # Оборачиваем callback менеджера, чтобы видеть приходящие тикеры.
    original_callback = manager.on_ticker

    def callback(symbol, bid, ask, last):
        on_ticker(symbol, bid, ask, last)
        original_callback(symbol, bid, ask, last)

    driver.set_callback(callback)

    print(f"Subscribing to {SYMBOL}...")
    ticker = manager.get(SYMBOL)

    print()
    print("Ticker initialized:")
    print(f"  bid={ticker.bid}")
    print(f"  ask={ticker.ask}")
    print(f"  last={ticker.last}")
    print()

    print("Receiving callbacks for 1 seconds...")
    time.sleep(1)

    print()
    print("========== UNSUBSCRIBE ==========")
    entry = manager._find_entry(SYMBOL)
    assert entry is not None

    manager._unsubscribe(SYMBOL)
    print("Unsubscribe completed.")
    print("=================================")
    print()

    print("Waiting 5 seconds...")
    time.sleep(5)

    print()
    print(f"Total callbacks received: {callback_count}")
    print("Done.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")