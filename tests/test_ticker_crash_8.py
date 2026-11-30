import logging
import threading
import time

from proxy_server.bybit_ws import BybitWS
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

SUBSCRIBERS_PER_SYMBOL = 3
UNSUBSCRIBERS_PER_SYMBOL = 3

driver = BybitWS(testnet=False)

manager = TickerManager()
manager.set_driver(driver)
driver.set_callback(manager.on_ticker)

TOTAL_THREADS = len(SYMBOLS) * (
    SUBSCRIBERS_PER_SYMBOL + UNSUBSCRIBERS_PER_SYMBOL
)

start_barrier = threading.Barrier(TOTAL_THREADS)


def subscribe_worker(symbol: str, worker_id: int):
    start_barrier.wait()

    t0 = time.perf_counter()

    try:
        ticker = manager.get(symbol)

        dt = (time.perf_counter() - t0) * 1000

        logging.info(
            f"{symbol:10s} SUB-{worker_id}: "
            f"SUCCESS {dt:7.2f} ms "
            f"bid={ticker.bid}"
        )

    except Exception as e:
        dt = (time.perf_counter() - t0) * 1000

        logging.info(
            f"{symbol:10s} SUB-{worker_id}: "
            f"{type(e).__name__} "
            f"{dt:7.2f} ms\n{e}"
        )


def unsubscribe_worker(symbol: str, worker_id: int):
    start_barrier.wait()

    t0 = time.perf_counter()

    try:
        result = manager._unsubscribe(symbol)

        dt = (time.perf_counter() - t0) * 1000

        logging.info(
            f"{symbol:10s} UNSUB-{worker_id}: "
            f"{dt:7.2f} ms\n"
            f"{result.message}"
        )

    except Exception as e:
        dt = (time.perf_counter() - t0) * 1000

        logging.info(
            f"{symbol:10s} UNSUB-{worker_id}: "
            f"{type(e).__name__} "
            f"{dt:7.2f} ms\n{e}"
        )


def main():
    logging.info("")
    logging.info("========== MULTI SYMBOL STRESS TEST ==========")

    threads = []

    for symbol in SYMBOLS:

        for i in range(SUBSCRIBERS_PER_SYMBOL):
            threads.append(
                threading.Thread(
                    target=subscribe_worker,
                    args=(symbol, i),
                    name=f"{symbol}-SUB-{i}",
                )
            )

        for i in range(UNSUBSCRIBERS_PER_SYMBOL):
            threads.append(
                threading.Thread(
                    target=unsubscribe_worker,
                    args=(symbol, i),
                    name=f"{symbol}-UNSUB-{i}",
                )
            )

    t0 = time.perf_counter()

    for t in threads:
        t.start()

    for t in threads:
        t.join()

    dt = (time.perf_counter() - t0) * 1000

    logging.info("")
    logging.info(
        f"========== FINISHED ({dt:.2f} ms) =========="
    )


if __name__ == "__main__":
    main()