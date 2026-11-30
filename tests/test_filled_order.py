import logging
import sys
from pprint import pprint

# Импортируем твой драйвер (убедись, что путь корректен)
# Если драйвер в этом же файле, просто оставь как есть
from proxy_server.proxy_driver import ProxyDriver

def setup_simple_logger():
    """Настройка логгера для вывода в консоль."""
    l = logging.getLogger("TestProxy")
    l.setLevel(logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter('%(asctime)s | %(levelname)s | %(message)s'))
    l.addHandler(handler)
    return l

def run_test():
    # 1. Готовим логгер
    logger = setup_simple_logger()
    
    # 2. Инициализируем твой ProxyDriver
    # По умолчанию подключается к ipc:///tmp/bybit_data.pipe
    driver = ProxyDriver(logger=logger)

    print("\n" + "="*60)
    print("🚀 ТЕСТ: Получение исполненных ордеров через ProxyDriver")
    print("="*60)

    try:
        # 3. Вызываем команду через универсальный метод _call
        # (На сервере мы прописали cmd == "get_filled_orders")
        print("📡 Отправка запроса на сервер...")
        response = driver.get_filled_orders(symbol="DUSKUSDT")

        if not response:
            print("❌ Ошибка: Сервер вернул пустой ответ.")
            return

        if "error" in response:
            print(f"❌ Ошибка от сервера: {response['error']}")
        else:
            # Получаем наш словарь {id: {data}, ...}
            full_dict = response.get("ids", {})
            
            if isinstance(full_dict, dict):
                print(f"✅ Успех! Всего в базе: {len(full_dict)}")
                
                if full_dict:
                    print("\nПоследние 5 исполненных ордеров (подробно):")
                    
                    # 1. Берем список ключей
                    all_keys = list(full_dict.keys())
                    # 2. Берем только последние 5 ключей
                    last_5_keys = all_keys[-5:]
                    # 3. Создаем новый словарь только с этими ключами
                    last_5_dict = {k: full_dict[k] for k in last_5_keys}
                    
                    # Выводим красиво через pprint
                    pprint(last_5_dict)
            else:
                print("⚠️ Сервер вернул список, а не словарь. Вот последние 5:")
                pprint(full_dict[-5:])

        print("\n" + "="*60)
        
        # 4. Дополнительный тест: проверка баланса через тот же драйвер
        print("📊 Тест связи: запрос баланса...")
        balance = driver.get_balance()
        print(f"💰 Текущий баланс: {balance} USDT")

    except Exception as e:
        print(f"💥 Критическая ошибка при тестировании: {e}")
    finally:
        # В твоем драйвере нет метода close(), но контекст ZMQ 
        # закроется при завершении скрипта.
        print("🏁 Тест завершен.")

if __name__ == "__main__":
    run_test()