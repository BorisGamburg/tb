import logging
from proxy_server.proxy_driver import ProxyDriver

def main():
    # Логгер (минимальный)
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger("rsi_test")

    # Инициализация драйвера
    driver = ProxyDriver(logger)

    symbol = "CHZUSDT"
    tf = "5"

    try:
        rsi_data = driver.get_rsi(symbol, tf)

        print("\n=== RSI DATA ===")
        print(f"Symbol: {symbol} | TF: {tf}")
        print(f"RSI (curr):        {rsi_data['rsi_curr']}")
        print(f"RSI (last closed): {rsi_data['rsi_last_closed']}")
        print(f"RSI (prev closed): {rsi_data['rsi_prev_closed']}")

        # Если добавил slope
        if "rsi_slope" in rsi_data:
            print(f"RSI slope:         {rsi_data['rsi_slope']}")

    except Exception as e:
        logger.error(f"Ошибка при получении RSI: {e}")


if __name__ == "__main__":
    main()