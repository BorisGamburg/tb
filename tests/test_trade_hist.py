import time
import logging
from pprint import pprint
from drivers.bybit_driver import BybitDriver
from ks.keys import API_KEY, DB_PASSWORD

def setup_test_logger():
    logger = logging.getLogger("TestDriver")
    logger.setLevel(logging.DEBUG)
    handler = logging.StreamHandler()
    formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    handler.setFormatter(formatter)
    if not logger.handlers:
        logger.addHandler(handler)
    return logger

def test_trade_history_loading(driver):
    """Тестовая функция для проверки сбора Trade History (Executions)."""
    print("\n" + "="*60)
    print("🚀 ЗАПУСК ТЕСТА: get_trade_history (REAL EXECUTIONS)")
    print("="*60)

    try:
        start_t = time.time()
        # Вызываем новый метод сбора сделок
        trades = driver.get_trade_history(days_back=2)
        end_t = time.time()

        if trades is None:
            print("❌ Метод вернул None.")
            return
        
        if not trades:
            print("⚠️ Сделок не найдено за этот период.")
            return

        print(f"⏱ Время выполнения: {round(end_t - start_t, 2)} сек.")
        print(f"📦 Всего найдено сделок (Executions): {len(trades)}")

        print("\nСписок сделок (Trade History):")
        print("-" * 110)
        # Сортировка по времени сделки
        trades.sort(key=lambda x: int(x['execTime']))
        
        for t in trades:
            # Для Executions поля называются немного иначе
            t_id = t.get('execId')
            o_id = t.get('orderId')
            symbol = t.get('symbol')
            side = t.get('side')
            qty = t.get('execQty')
            price = t.get('execPrice')
            fee = t.get('execFee')
            time_str = t.get('execTime')
            
            print(f"Time: {time_str} | {symbol} | {side:4} | Price: {price:8} | Qty: {qty:6} | Fee: {fee:8} | OrderID: {o_id}")
        
    except Exception as e:
        print(f"💥 Тест упал: {e}")
        import traceback
        traceback.print_exc()
    
    print("="*60 + "\n")

if __name__ == "__main__":
    test_logger = setup_test_logger()
    driver = BybitDriver(
        api_key=API_KEY, 
        api_secret=DB_PASSWORD,
        logger=test_logger,
        telegram=None    
    )
    test_trade_history_loading(driver)