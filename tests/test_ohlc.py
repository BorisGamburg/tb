import logging
from proxy_server.proxy_driver import ProxyDriver


def main():

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s"
    )

    logger = logging.getLogger("ohlc_test")

    proxy = ProxyDriver(logger)

    symbol = "FIDAUSDT"
    tf = "5"
    n = 10

    print(f"\nRequesting {n} candles for {symbol} TF={tf}...\n")

    candles = proxy.get_ohlc(symbol, tf, n=n)

    print(f"Received candles: {len(candles)}\n")

    for i, c in enumerate(candles, 1):
        print(
            f"{i:02d} | "
            f"O:{c['open']} "
            f"H:{c['high']} "
            f"L:{c['low']} "
            f"C:{c['close']} "
            f"T:{c['start']}"
        )


if __name__ == "__main__":
    main()
