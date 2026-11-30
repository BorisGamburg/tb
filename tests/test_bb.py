import logging
from pprint import pprint
from proxy_server.proxy_driver import ProxyDriver

# Настройка простого логгера
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("TestBB")

def test_get_bb_ohlc():
    # Инициализация драйвера
    driver = ProxyDriver(logger)
    
    symbol = "DYDXUSDT"
    tf = "15"
    
    print(f"--- Тест: Запрос данных BB для {symbol} TF={tf} ---")
    
    try:
        # Вызов функции
        data = driver.get_bb_ohlc(symbol, tf)
        
        # Проверка ответа
        if "error" in data:
            print(f"❌ Ошибка от сервера: {data['error']}")
        else:
            print("✅ Данные успешно получены!")
            # Выводим структуру, чтобы убедиться, что всё на месте
            print("Структура ответа (первые ключи):", list(data.keys()))
            
            # Если нужно увидеть сами значения (например, последнее закрытое)
            pprint(data) 
            
    except Exception as e:
        print(f"💥 Исключение при выполнении теста: {e}")

if __name__ == "__main__":
    test_get_bb_ohlc()