import logging
from pprint import pprint
from datetime import datetime
from proxy_server.proxy_driver import ProxyDriver

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("Test")

def format_time(ts):
    """Преобразует миллисекунды в строку ГГГГ-ММ-ДД ЧЧ:ММ"""
    return datetime.fromtimestamp(ts / 1000).strftime('%Y-%m-%d %H:%M')

def test_atr_function():
    driver = ProxyDriver(logger, pipe_path="ipc:///tmp/bybit_data.pipe.v22")
    
    symbol = "ENJUSDT"
    tf = "1"
    atr_period = 14

    print(f"--- Тестирование get_atr_ohlc для {symbol} (TF: {tf}, Period: {atr_period}) ---")

    try:
        response = driver.get_atr_ohlc(symbol, tf, length=atr_period)

        if "error" in response:
            print(f"❌ Ошибка от сервера: {response['error']}")
            return

        candles = response.get("candles", [])
        atr_values = response.get("atr", [])

        print(f"✅ Получено свечей: {len(candles)}")
        print(f"✅ Получено значений ATR: {len(atr_values)}")

        print("\nПоследние 3 точки данных (Время -> Close -> ATR):")
        for i in range(-3, 0):
            c = candles[i]
            a = atr_values[i]
            
            # Превращаем страшные цифры 1773923... в ЧЧ:ММ
            human_time = format_time(c['start'])
            
            print(f"Time: {human_time} | Close: {c['close']:.6f} | ATR: {a:.8f}")

    except Exception as e:
        print(f"💥 Критическая ошибка при тесте: {e}")

if __name__ == "__main__":
    test_atr_function()