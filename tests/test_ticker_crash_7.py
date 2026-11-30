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

SYMBOL = "BTCUSDT"

NUM_SUBSCRIBERS = 3
NUM_UNSUBSCRIBERS = 3

driver = BybitWS(testnet=False)

manager = TickerManager()
manager.set_driver(driver)
driver.set_callback(manager.on_ticker)

start_barrier = threading.Barrier(
    NUM_SUBSCRIBERS + NUM_UNSUBSCRIBERS
)


def subscribe_worker(client_id: int):
    start_barrier.wait()

    t0 = time.perf_counter()

    try:
        ticker = manager.get(SYMBOL)

        dt = (time.perf_counter() - t0) * 1000

        logging.info(
            f"SUB-{client_id}: "
            f"SUCCESS "
            f"{dt:.2f} ms "
            f"bid={ticker.bid}"
        )

    except Exception as e:
        dt = (time.perf_counter() - t0) * 1000

        logging.info(
            f"SUB-{client_id}: "
            f"{type(e).__name__} "
            f"{dt:.2f} ms\n"
            f"{e}"
        )


def unsubscribe_worker(client_id: int):
    start_barrier.wait()

    t0 = time.perf_counter()

    try:
        result = manager._unsubscribe(SYMBOL)

        dt = (time.perf_counter() - t0) * 1000

        logging.info(
            f"UNSUB-{client_id}: "
            f"{dt:.2f} ms\n"
            f"{result.message}"
        )

    except Exception as e:
        dt = (time.perf_counter() - t0) * 1000

        logging.info(
            f"UNSUB-{client_id}: "
            f"{type(e).__name__} "
            f"{dt:.2f} ms\n"
            f"{e}"
        )


def main():
    logging.info("")
    logging.info("========== MIXED SUBSCRIBE / UNSUBSCRIBE TEST ==========")

    threads = []

    for i in range(NUM_SUBSCRIBERS):
        threads.append(
            threading.Thread(
                target=subscribe_worker,
                args=(i,),
                name=f"SUB-{i}",
            )
        )

    for i in range(NUM_UNSUBSCRIBERS):
        threads.append(
            threading.Thread(
                target=unsubscribe_worker,
                args=(i,),
                name=f"UNSUB-{i}",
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