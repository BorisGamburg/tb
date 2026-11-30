from proxy_server.proxy_driver import ProxyDriver
import logging

# Настройка логов
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("TestQty")

def test_new_logic():
    # Инициализация драйвера. Logger — первый, pipe_path по умолчанию.
    proxy = ProxyDriver(logger=logger)
    
    symbol = "SIGNUSDT" 
    
    # 1. Сначала узнаем правила биржи для понимания контекста
    try:
        rules = proxy.execute("get_symbol_info", symbol=symbol)
        filters = rules['result']['list'][0]['lotSizeFilter']
        step = float(filters['qtyStep'])
        min_q = float(filters['minOrderQty'])
        eps = step * 0.01
        print(f"\n--- ПРАВИЛА БИРЖИ ДЛЯ {symbol} ---")
        print(f"Step: {step} | MinQty: {min_q} | Epsilon (отсечка): {eps}")
    except Exception as e:
        print(f"Не удалось получить правила: {e}")
        return

    # 2. Тестовые кейсы согласно новой логике
    test_cases = [
        (eps / 2,     "Ниже epsilon (должно быть 0.0)"),
        (min_q / 2,   "Между epsilon и min_qty (должно стать min_qty)"),
        (min_q * 1.1, "Чуть больше min_qty (округление к ближайшему)"),
        (1.234567,    "Обычный объем (округление по шагу)"),
        (24.234567,    "Обычный объем (округление по шагу)"),
    ]
    
    print(f"\n--- ТЕСТ НОВОЙ ЛОГИКИ ОКРУГЛЕНИЯ ---")
    
    for raw_qty, desc in test_cases:
        try:
            valid_qty = proxy.execute("get_valid_order_qty", symbol=symbol, qty=raw_qty)
            
            # Логика проверки для печати
            status = "✅ OK"
            if raw_qty < eps and valid_qty != 0: status = "❌ ОШИБКА (должен быть 0)"
            elif eps < raw_qty < min_q and valid_qty != min_q: status = f"❌ ОШИБКА (должен быть {min_q})"
            
            print(f"🔹 {desc}:")
            print(f"   Вход: {raw_qty}")
            print(f"   Выход: {valid_qty} {status}")
            print("-" * 40)
            
        except Exception as e:
            print(f"💥 Сбой при вызове: {e}")

if __name__ == "__main__":
    test_new_logic()