import logging
import time
from pybit.unified_trading import WebSocket
from ks.keys import API_KEY, DB_PASSWORD

# 1. Включаем максимальный уровень отладки
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

def handle_message(msg):
    print("\n--- [ПОЛУЧЕНО СООБЩЕНИЕ] ---")
    print(msg)
    print("---------------------------\n")

def test_connection():
    print("🚀 Запуск теста WebSocket...")
    
    try:
        # Используем ключи из твоего существующего конфига
        api_key = API_KEY
        api_secret = DB_PASSWORD
        
        ws = WebSocket(
            testnet=False,
            api_key=api_key,
            api_secret=api_secret,
            channel_type="private"
        )
        
        #print("📡 Подписываемся на канал позиций...")
        ws.position_stream(callback=handle_message)
        
        # Ждем и проверяем статус
        # for i in range(10):
        #     status = ws.is_connected()
        #     print(f"Попытка {i+1}: Статус соединения = {status}")
        #     if status:
        #         print("✅ СОЕДИНЕНИЕ УСТАНОВЛЕНО!")
        #     time.sleep(2)
            
        print("⏳ Ждем сообщений 100 секунд (попробуй двинуть стоп-лосс в приложении)...")
        time.sleep(100)
        
        ws.exit()
        print("🏁 Тест завершен.")

    except Exception as e:
        print(f"❌ КРИТИЧЕСКАЯ ОШИБКА: {e}")

if __name__ == "__main__":
    test_connection()