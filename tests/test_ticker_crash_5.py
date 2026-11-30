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

# Первые четыре потока участвуют в гонке.
RACE_CLIENTS = 4

driver = BybitWS(testnet=False)

manager = TickerManager()
manager.set_driver(driver)
driver.set_callback(manager.on_ticker)

success = 0
unsubscribing = 0
unsubscribed = 0
errors = 0

counter_lock = threading.Lock()
start_barrier = threading.Barrier(RACE_CLIENTS)


def race_worker(client_id: int):
    global success, unsubscribing, errors

    try:
        start_barrier.wait()

        t0 = time.perf_counter()

        result = manager._unsubscribe(SYMBOL)

        dt = (time.perf_counter() - t0) * 1000

        logging.info(
            f"Client-{client_id}: "
            f"{dt:.2f} ms | {result.message}"
        )

        with counter_lock:
            if "успешно отписан" in result.message:
                success += 1
            elif "процессе отписки" in result.message:
                unsubscribing += 1
            else:
                raise RuntimeError(
                    f"Unexpected message: {result.message}"
                )

    except Exception:
        with counter_lock:
            errors += 1
        logging.exception(f"Client-{client_id}")


def delayed_worker():
    global unsubscribed, errors

    try:
        # Ждем, пока первая отписка гарантированно завершится.
        time.sleep(1.0)

        t0 = time.perf_counter()

        result = manager._unsubscribe(SYMBOL)

        dt = (time.perf_counter() - t0) * 1000

        logging.info(
            f"Delayed: "
            f"{dt:.2f} ms | {result.message}"
        )

        with counter_lock:
            if "уже отписан" in result.message:
                unsubscribed += 1
            else:
                raise RuntimeError(
                    f"Unexpected message: {result.message}"
                )

    except Exception:
        with counter_lock:
            errors += 1
        logging.exception("Delayed")


def main():
    logging.info("========== INITIAL SUBSCRIBE ==========")

    ticker = manager.get(SYMBOL)

    logging.info(
        f"Subscribed: "
        f"bid={ticker.bid} "
        f"ask={ticker.ask} "
        f"last={ticker.last}"
    )

    logging.info("")
    logging.info("========== UNSUBSCRIBE STATE TEST ==========")

    threads = []

    for i in range(RACE_CLIENTS):
        t = threading.Thread(
            target=race_worker,
            args=(i,),
            name=f"Client-{i}",
        )
        threads.append(t)

    delayed = threading.Thread(
        target=delayed_worker,
        name="Delayed",
    )

    t0 = time.perf_counter()

    for t in threads:
        t.start()

    delayed.start()

    for t in threads:
        t.join()

    delayed.join()

    dt = (time.perf_counter() - t0) * 1000

    logging.info("")
    logging.info("========== RESULT ==========")
    logging.info(f"Success         : {success}")
    logging.info(f"Unsubscribing   : {unsubscribing}")
    logging.info(f"Already unsubbed: {unsubscribed}")
    logging.info(f"Errors          : {errors}")
    logging.info(f"Elapsed         : {dt:.2f} ms")

    assert success == 1
    assert unsubscribing == 3
    assert unsubscribed == 1
    assert errors == 0

    logging.info("TEST PASSED")


if __name__ == "__main__":
    main()