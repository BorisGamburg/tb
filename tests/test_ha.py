import time
import logging
from proxy_server.proxy_driver import ProxyDriver


def print_ha_candle(name, c):
    print(
        f"{name:5} | "
        f"O={c['HA_open']:.8f} "
        f"H={c['HA_high']:.8f} "
        f"L={c['HA_low']:.8f} "
        f"C={c['HA_close']:.8f} "
        f"| {c['color']}"
    )


def main():

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s"
    )

    logger = logging.getLogger("HA_TEST")

    proxy = ProxyDriver(logger)

    symbol = "ATHUSDT"
    tf = "5"

    logger.info(f"Запуск теста HA для {symbol} TF={tf}")

    while True:

        try:
            ha = proxy.get_ha(symbol=symbol, tf=tf)

            print("\n========== HA CANDLES ==========")

            print_ha_candle("prev2", ha["prev2"])
            print_ha_candle("prev1", ha["prev1"])
            print_ha_candle("curr ", ha["curr"])

            prev2 = ha["prev2"]["color"]
            prev1 = ha["prev1"]["color"]
            curr = ha["curr"]["color"]

            print(f"\nHA COLORS: {prev2} -> {prev1} -> {curr}")

        except Exception as e:
            logger.error(f"Ошибка: {e}")

        time.sleep(2)


if __name__ == "__main__":
    main()