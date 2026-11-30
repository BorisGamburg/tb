import logging
import time

from proxy_server.ticker_mng import TickerManager


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s.%(msecs)03d [%(threadName)s] %(message)s",
    datefmt="%H:%M:%S",
)

SYMBOLS = [
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
]


manager = TickerManager(
    gc_interval=1.0,
    idle_timeout=5.0,
)


def main():
    logging.info("")
    logging.info("========== GC LIVE TEST ==========")

    #
    # Подписываемся на все инструменты.
    #
    for symbol in SYMBOLS:
        manager.get(symbol)

    logging.info("All symbols subscribed.")

    start = time.time()

    btc_resubscribed = False

    while True:
        elapsed = time.time() - start

        #
        # BTC специально не читаем,
        # чтобы его отписал сборщик мусора.
        #

        #
        # ETH читаем только первые 3 секунды.
        #
        if elapsed < 3:
            manager.get("ETHUSDT")

        #
        # SOL читаем постоянно.
        #
        manager.get("SOLUSDT")

        #
        # После того как BTC уже должен быть отписан,
        # снова обращаемся к нему.
        #
        if elapsed >= 8 and not btc_resubscribed:
            logging.info("")
            logging.info("========== RESUBSCRIBE BTC ==========")

            manager.get("BTCUSDT")

            btc_resubscribed = True

        if elapsed > 15:
            break

        time.sleep(1)

    logging.info("")
    logging.info("========== FINISHED ==========")

    manager.stop()


if __name__ == "__main__":
    main()