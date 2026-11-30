import threading
import requests
import time

# Адрес твоего сервера
URL = "http://127.0.0.1:8000/data"
# Список монет для теста (смешаем популярные и редкие)
SYMBOLS = ["BTCUSDT", "ETHUSDT", "DUSKUSDT", "SOLUSDT", "ARBUSDT"]
# Количество одновременных "ботов"
THREADS_COUNT = 50

def simulate_bot(bot_id, symbol):
    """Функция имитирует работу одного бота"""
    start_time = time.time()
    try:
        # Каждый бот делает запрос на сервер
        response = requests.get(f"{URL}?symbol={symbol}&tf=1", timeout=10)
        duration = time.time() - start_time
        
        if response.status_code == 200:
            data = response.json()
            status = "OK" if "close" in data else "WAIT/ERROR"
            print(f"🤖 Бот #{bot_id:02} | {symbol} | Статус: {status} | Время: {duration:.2f}с")
        else:
            print(f"❌ Бот #{bot_id:02} | Ошибка HTTP: {response.status_code}")
            
    except Exception as e:
        print(f"🚨 Бот #{bot_id:02} | Ошибка связи: {e}")

def run_crash_test():
    threads = []
    print(f"🚀 Запуск крэш-теста: {THREADS_COUNT} запросов одновременно...")
    total_start = time.time()

    for i in range(THREADS_COUNT):
        # Распределяем ботов по разным монетам из списка
        target_symbol = SYMBOLS[i % len(SYMBOLS)]
        t = threading.Thread(target=simulate_bot, args=(i, target_symbol))
        threads.append(t)
        t.start()

    # Ждем завершения всех потоков
    for t in threads:
        t.join()

    total_duration = time.time() - total_start
    print(f"\n✅ Тест завершен за {total_duration:.2f} секунд.")
    print(f"Среднее время на запрос: {total_duration/THREADS_COUNT:.2f} секунд.")

if __name__ == "__main__":
    run_crash_test()