import time
import logging
from pprint import pprint
# Предполагаем, что ProxyDriver лежит в prog/proxy_server/proxy_driver.py
from proxy_server.proxy_driver import ProxyDriver

# Настройка простого вывода в консоль
logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(message)s')
logger = logging.getLogger("HAMonitor")

def start_monitor(symbol="PIXELUSDT", tf="1"):
    # Путь к вашему пайпу (как в классе ProxyDriver)
    pipe_path = "ipc:///tmp/bybit_data.pipe.v22"
    driver = ProxyDriver(logger, pipe_path=pipe_path)
    
    print(f"🚀 Запуск мониторинга HA для {symbol} (интервал: 60 сек)")
    print("-" * 60)

    try:
        while True:
            # 1. Получаем данные через драйвер
            data = driver.get_data(symbol, tf)
            
            if data and "curr_ha" in data:
                ha = data["curr_ha"]
                
                # Форматированный вывод
                print(f"\n✅ Данные HA [{time.strftime('%H:%M:%S')}]:")
                pprint(ha)
                
                # Дополнительно: проверка направления свечи
                if ha['HA_close'] > ha['HA_open']:
                    print("📈 Направление: GREEN (Buy)")
                else:
                    print("📉 Направление: RED (Sell)")
            else:
                print(f"⚠️ [{time.strftime('%H:%M:%S')}] Данные curr_ha не получены. Проверьте прокси-сервер.")

            # 2. Ждем ровно минуту
            time.sleep(60)

    except KeyboardInterrupt:
        print("\n👋 Мониторинг остановлен пользователем.")

if __name__ == "__main__":
    # Укажите нужную монету и таймфрейм
    start_monitor(symbol="PIXELUSDT", tf="1")