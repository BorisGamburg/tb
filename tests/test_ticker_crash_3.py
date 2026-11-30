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
NUM_CLIENTS = 10
NUM_REQUESTS = 100

driver = BybitWS(testnet=False)

manager = TickerManager()
manager.set_driver(driver)
driver.set_callback(manager.on_ticker)


def client_worker(client_id: int):
    ok = 0

    t0 = time.perf_counter()

    for _ in range(NUM_REQUESTS):
        ticker = manager.get(SYMBOL)

        if ticker.bid is not None:
            ok += 1

    dt = (time.perf_counter() - t0) * 1000

    logging.info(
        f"Client-{client_id:02d}: "
        f"{ok}/{NUM_REQUESTS} запросов, "
        f"{dt:.2f} ms"
    )


def main():
    logging.info("========== INITIAL SUBSCRIBE ==========")

    t0 = time.perf_counter()

    ticker = manager.get(SYMBOL)

    dt = (time.perf_counter() - t0) * 1000

    logging.info(
        f"Первичная подписка выполнена за {dt:.2f} ms"
    )

    logging.info(
        f"Ticker: bid={ticker.bid} ask={ticker.ask} last={ticker.last}"
    )

    logging.info("")
    logging.info("========== PARALLEL GET TEST ==========")

    threads = []

    for i in range(NUM_CLIENTS):
        t = threading.Thread(
            target=client_worker,
            args=(i,),
            name=f"Client-{i:02d}",
        )
        threads.append(t)

    t0 = time.perf_counter()

    for t in threads:
        t.start()

    for t in threads:
        t.join()

    dt = (time.perf_counter() - t0) * 1000

    logging.info("")
    logging.info(
        f"Все {NUM_CLIENTS} клиентов завершили работу за {dt:.2f} ms"
    )


if __name__ == "__main__":
    main()