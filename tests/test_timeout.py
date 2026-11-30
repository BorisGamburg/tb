import time
from pybit.unified_trading import HTTP

session = HTTP(testnet=False)

def test_real_timeout(seconds):
    print(f"--- Тестирую установку через session.timeout = {seconds} сек ---")
    # Меняем таймаут в самом объекте
    session.timeout = seconds 
    
    start = time.time()
    try:
        res = session.get_tickers(category="linear", symbol="BTCUSDT")
        print("✅ Успех")
    except Exception as e:
        print(f"❌ Сработал таймаут через {time.time() - start:.3f} сек")
        # print(f"Тип ошибки: {type(e)}") # Раскомментируй, если хочешь увидеть тип ошибки

# 1. Проверяем невыполнимый таймаут
test_real_timeout(0.001)

# 2. Проверяем нормальный таймаут
test_real_timeout(5.0)