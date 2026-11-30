import time
from bybit_driver import BybitDriver

# Имитируем логгер, чтобы видеть время каждого вызова
class MockLogger:
    def info(self, msg): print(f"[{time.strftime('%H:%M:%S')}] ℹ️ {msg}")
    def error(self, msg): print(f"[{time.strftime('%H:%M:%S')}] ❌ {msg}")
    def debug(self, msg): print(f"[{time.strftime('%H:%M:%S')}] 🔍 {msg}")

# Настройки (вставь свои тестовые ключи или просто пустые строки, 
# так как мы будем тестировать сам механизм вызова)
api_key = "YOUR_API_KEY"
api_secret = "YOUR_API_SECRET"

def test_mass_requests():
    logger = MockLogger()
    # Инициализируем драйвер
    driver = BybitDriver(api_key, api_secret, logger, telegram=None)
    
    print("\n🚀 Начинаем массированную атаку: 50 запросов баланса подряд...")
    start_time = time.time()

    for i in range(1, 51):
        try:
            # Вызываем get_balance. Каждый вызов идет через retry_api_call 
            # и попадает в наш глобальный лимитер.
            balance = driver.get_balance()
            print(f"Запрос №{i}: Успешно получен баланс")
        except Exception as e:
            print(f"Запрос №{i}: Ошибка (возможно, из-за пустых ключей): {e}")

    end_time = time.time()
    total_duration = end_time - start_time
    
    print("-" * 50)
    print(f"🏁 Тест завершен!")
    print(f"⏱ Общее время выполнения: {total_duration:.2f} сек.")
    print(f"📈 Средняя скорость: {50 / total_duration:.2f} запросов/сек.")
    print("-" * 50)

if __name__ == "__main__":
    test_mass_requests()