import zmq
import threading
import time

def bot_worker(bot_id):
    """Функция, имитирующая работу одного бота"""
    context = zmq.Context()
    socket = context.socket(zmq.REQ)
    socket.connect("ipc:///tmp/bybit_data.pipe")
    
    for i in range(10):
        payload = {
            "cmd": "proxy",
            "data": {"method": "get_balance", "kwargs": {}}
        }
        socket.send_json(payload)
        res = socket.recv_json()
        # Печатаем только первый и последний ответ для краткости
        if i == 0 or i == 9:
            print(f"Поток-{bot_id}: Запрос {i+1} выполнен")

def run_stress_test():
    threads = []
    print(f"[{time.strftime('%H:%M:%S')}] 🔥 Запуск 10 ботов одновременно...")
    start_time = time.time()

    # Запускаем 10 потоков
    for i in range(10):
        t = threading.Thread(target=bot_worker, args=(i,))
        threads.append(t)
        t.start()

    # Ждем завершения всех потоков
    for t in threads:
        t.join()

    duration = time.time() - start_time
    print("-" * 40)
    print(f"🏁 Стресс-тест завершен за {duration:.2f} сек.")
    print(f"Скорость: {100 / duration:.2f} запр/сек.")

if __name__ == "__main__":
    run_stress_test()