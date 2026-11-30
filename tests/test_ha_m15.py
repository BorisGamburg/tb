import time
import logging
from proxy_server.proxy_driver import ProxyDriver  # поправь путь если нужно

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def main():
    driver = ProxyDriver(logger)

    symbol = "ATHUSDT"  # вставь свой
    tf = "15"

    print("=== START TEST M15 HA ===")

    i = 0
    while True:
        data = driver.get_data(symbol, tf)

        ha = data["curr_ha"]

        ha_open = ha["HA_open"]
        ha_close = ha["HA_close"]

        color = "GREEN" if ha_close > ha_open else "RED" if ha_close < ha_open else "DOJI"

        print(f"{i}: HA_open={ha_open:.6f}, HA_close={ha_close:.6f} → {color}")

        i += 1
        time.sleep(5)

if __name__ == "__main__":
    main()