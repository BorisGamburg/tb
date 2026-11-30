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
NUM_UNSUBSCRIBERS = 5

driver = BybitWS(testnet=False)

manager = TickerManager()
manager.set_driver(driver)
driver.set_callback(manager.on_ticker)

subscribe_ok = 0
subscribe_errors = 0

unsubscribe_subscribing = 0
unsubscribe_errors = 0

counter_lock = threading.Lock()


def subscribe_worker():
    global subscribe_ok, subscribe_errors

    try:
        t0 = time.perf_counter()

        ticker = manager.get(SYMBOL)

        dt = (time.perf_counter() - t0) * 1000

        logging.info(
            f"SUBSCRIBE: {dt:.2f} ms "
            f"bid={ticker.bid}"
        )

        with counter_lock:
            subscribe_ok += 1

    except Exception:
        with counter_lock:
            subscribe_errors += 1
        logging.exception("Subscribe")


def unsubscribe_worker(client_id: int):
    global unsubscribe_subscribing, unsubscribe_errors

    try:
        t0 = time.perf_counter()

        result = manager._unsubscribe(SYMBOL)

        dt = (time.perf_counter() - t0) * 1000

        logging.info(
            f"Client-{client_id}: "
            f"{dt:.2f} ms | {result.message}"
        )

        with counter_lock:
            if "процессе подписки" in result.message:
                unsubscribe_subscribing += 1
            else:
                raise RuntimeError(
                    f"Unexpected message: {result.message}"
                )

    except Exception:
        with counter_lock:
            unsubscribe_errors += 1
        logging.exception(f"Client-{client_id}")


def main():
    logging.info("========== SUBSCRIBE / UNSUBSCRIBE TEST ==========")

    subscribe_thread = threading.Thread(
        target=subscribe_worker,
        name="Subscribe",
    )

    subscribe_thread.start()

    #
    # Даем подписке время перевести состояние
    # в SUBSCRIBING.
    #
    time.sleep(0.02)

    threads = []

    for i in range(NUM_UNSUBSCRIBERS):
        t = threading.Thread(
            target=unsubscribe_worker,
            args=(i,),
            name=f"Client-{i}",
        )
        threads.append(t)

    for t in threads:
        t.start()

    for t in threads:
        t.join()

    subscribe_thread.join()

    logging.info("")
    logging.info("========== RESULT ==========")
    logging.info(f"Subscribe OK      : {subscribe_ok}")
    logging.info(f"Subscribe Errors  : {subscribe_errors}")
    logging.info(f"Unsubscribe Skip  : {unsubscribe_subscribing}")
    logging.info(f"Unsubscribe Errors: {unsubscribe_errors}")

    assert subscribe_ok == 1
    assert subscribe_errors == 0

    assert unsubscribe_subscribing == NUM_UNSUBSCRIBERS
    assert unsubscribe_errors == 0

    logging.info("TEST PASSED")


if __name__ == "__main__":
    main()