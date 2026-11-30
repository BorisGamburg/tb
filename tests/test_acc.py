import time
from prov_serv import bootstrap
from prov_serv.balance_mng import BalanceMng
from prov_serv.pos_mng import PositionMng

def test_independent_services():
    # Инициализация логов и драйвера через bootstrap
    bootstrap.prepare_paths()
    bootstrap.create_logger_telegram_driver("service_test")
    driver = bootstrap.exchange_driver

    # Создаем менеджеры. 
    # В момент создания они:
    # 1. Сделают HTTP запрос для начальных данных
    # 2. Сами откроют свои WebSocket соединения.
    balance_service = BalanceMng(driver)
    position_service = PositionMng(driver)

    print("\n" + "="*60)
    print("🚀 СЕРВИСЫ ЗАПУЩЕНЫ И МОНИТОРЯТ БИРЖУ")
    print("="*60 + "\n")

    try:
        while True:
            # Получаем актуальные данные мгновенно из памяти сервисов
            current_balance = balance_service.get_val()
            all_positions = position_service._positions # Прямой доступ к словарю для теста

            # Вывод только активных позиций
            active = [f"{k}: {v['size']}" for k, v in all_positions.items() if v['size'] > 0]
            pos_output = " | ".join(active) if active else "Нет позиций"

            print(f"\r💰 Баланс: {current_balance:.2f} | 📊 {pos_output:<80}", end="", flush=True)
            time.sleep(60)

    except KeyboardInterrupt:
        print("\n\n🔌 Остановка теста...")
        # Не забудь добавить метод stop() в классы, чтобы закрывать сокеты
        if hasattr(balance_service, 'ws'): balance_service.ws.exit()
        if hasattr(position_service, 'ws'): position_service.ws.exit()

if __name__ == "__main__":
    test_independent_services()