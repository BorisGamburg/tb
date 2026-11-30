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
NUM_CLIENTS = 5

driver = BybitWS(testnet=False)

manager = TickerManager()
manager.set_driver(driver)
driver.set_callback(manager.on_ticker)

success = 0
failed = 0

success_lock = threading.Lock()
start_barrier = threading.Barrier(NUM_CLIENTS)


def client_worker(client_id: int):
    global success, failed

    try:
        # Ждем, пока все потоки будут готовы.
        start_barrier.wait()

        t0 = time.perf_counter()

        ticker = manager.get(SYMBOL)

        dt = (time.perf_counter() - t0) * 1000

        with success_lock:
            success += 1

        logging.info(
            f"SUCCESS "
            f"Client-{client_id}: "
            f"{dt:.2f} ms "
            f"bid={ticker.bid}"
        )

    except Exception as e:
        with success_lock:
            failed += 1

        logging.info(
            f"FAILED  "
            f"Client-{client_id}: "
            f"{type(e).__name__}: {e}"
        )


def main():
    logging.info("========== SUBSCRIBE RACE TEST ==========")

    threads = []

    for i in range(NUM_CLIENTS):
        t = threading.Thread(
            target=client_worker,
            args=(i,),
            name=f"Client-{i}",
        )
        threads.append(t)

    t0 = time.perf_counter()

    for t in threads:
        t.start()

    for t in threads:
        t.join()

    dt = (time.perf_counter() - t0) * 1000

    logging.info("")
    logging.info("========== RESULT ==========")
    logging.info(f"Success: {success}")
    logging.info(f"Failed : {failed}")
    logging.info(f"Elapsed: {dt:.2f} ms")

    assert success == 1, f"Expected 1 success, got {success}"
    assert failed == NUM_CLIENTS - 1, (
        f"Expected {NUM_CLIENTS - 1} failures, got {failed}"
    )

    logging.info("TEST PASSED")


if __name__ == "__main__":
    main()