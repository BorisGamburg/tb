import logging
import sys
from unittest.mock import MagicMock
from proxy_server.proxy_driver import ProxyDriver

# Настройка логирования
logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("EXEC_TEST")

def run_test_pyramid_close():
    # 1. Инициализируем реальный драйвер
    proxy_driver = ProxyDriver(
        logger=logger
    )

    # 2. Создаем заглушку для state_store (так как Execution требует его в __init__)
    mock_state_store = MagicMock()
    mock_state_store.data.symbol = "AKTUSDT" # Укажите ваш символ
    mock_state_store.data.side = "Buy"       # Ваша текущая позиция

    # 3. Инициализируем класс исполнения
    from action_processor.execution import Execution # Укажите правильный путь к классу
    executor = Execution(mock_state_store, proxy_driver, logger)

    test_payload = {"qty": 0.1} # Укажите минимально допустимое кол-во для символа

    logger.info(f"--- ЗАПУСК ТЕСТА exec_close_pyramid ДЛЯ {mock_state_store.data.symbol} ---")

    try:
        # Вызываем целевой метод
        avg_price = executor._exec_close(test_payload)

        logger.info("--- РЕЗУЛЬТАТ ТЕСТА ---")
        if avg_price > 0:
            logger.info(f"✅ Успех! Получена цена исполнения из истории: {avg_price}")
        else:
            logger.warning(f"⚠️ Метод завершился, но цена равна 0.0. Проверьте логи.")

    except Exception as e:
        logger.error(f"--- ТЕСТ ПРЕРВАН ОШИБКОЙ ---")
        logger.exception(e)

if __name__ == "__main__":
    run_test_pyramid_close()