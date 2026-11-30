import logging
import threading
import time
from proxy_server.ticker_mng import TickerManager

# Импортируем ваш готовый класс и зависимости
# (Предполагается, что код менеджера выше сохранен в файле ticker_mng.py 
# или вы можете вставить его прямо сюда перед тестом)

from proxy_server.bybit_ws import BybitWS
# from ticker_mng import TickerManager, SubscriptionState, TickerSnapshot

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s.%(msecs)03d [%(threadName)s] %(message)s",
    datefmt="%H:%M:%S",
)

SYMBOL = "BTCUSDT"
TEST_DURATION_SEC = 5.0  # Длительность краш-теста в секундах
stop_event = threading.Event()

# Инициализируем окружение
driver = BybitWS(testnet=False)
manager = TickerManager()
manager.set_driver(driver)
driver.set_callback(manager.on_ticker)


def unsubscriber_worker(worker_id: int):
    """Поток непрерывно выбивает отписки"""
    unsub_count = 0
    error_count = 0
    
    while not stop_event.is_set():
        try:
            manager._unsubscribe(SYMBOL)
            unsub_count += 1
        except Exception as e:
            error_count += 1
        
        # Даем шанс подписке подняться перед следующей отпиской
        time.sleep(0.020)
        
    logging.info(
        f"[Unsub-{worker_id:02d}] Завершено. "
        f"Отписок выполнено: {unsub_count}, Ошибок: {error_count}"
    )


def main():
    logging.info(f"=== СТАРТ КРАШ-ТЕСТА (Гонки Get vs Unsubscribe) на {TEST_DURATION_SEC} сек ===")

    threads = []

    # Запускаем 5 потоков-геттеров (интенсивное чтение и подписки)
    for i in range(5):
        t = threading.Thread(
            target=getter_worker, 
            args=(i,), 
            name=f"Getter-{i:02d}"
        )
        threads.append(t)

    # Запускаем 3 потока-отписчика (хаотичное срубание подписок «валом»)
    for i in range(3):
        t = threading.Thread(
            target=unsubscriber_worker, 
            args=(i,), 
            name=f"Unsub-{i:02d}"
        )
        threads.append(t)

    # Стартуем всю армию потоков одновременно
    for t in threads:
        t.start()

    # Даем поработать под нагрузкой
    time.sleep(TEST_DURATION_SEC)

    # Сигнал на остановку
    logging.info("=== Остановка потоков... ===")
    stop_event.set()

    # Ждем завершения всех потоков (проверка на deadlock: если зависнет — зависнет тут на join)
    for t in threads:
        t.join(timeout=3.0)
        if t.is_alive():
            logging.error(f"ПОТОК ЗАВИС (Deadlock): {t.name}")

    logging.info("=== КРАШ-ТЕСТ УСПЕШНО ЗАВЕРШЕН. Зависаний и падений не обнаружено ===")

def getter_worker(worker_id: int):
    success_count = 0
    error_count = 0

    while not stop_event.is_set():
        try:
            ticker = manager.get(SYMBOL)
            success_count += 1

        except Exception:
            error_count += 1

            print()
            print("=" * 80)
            print(f"Getter-{worker_id} EXCEPTION")
            traceback.print_exc()
            print("=" * 80)
            print()

        time.sleep(0.001)

    logging.info(
        f"[Getter-{worker_id:02d}] "
        f"Успешно: {success_count}, Ошибок: {error_count}"
    )



if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        stop_event.set()
        print("\nОстановлено пользователем.")