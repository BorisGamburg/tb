import requests
import json
from pprint import pprint

# Настройки
SYMBOL = "BTCUSDT"
URL = f"http://127.0.0.1:8001/data?symbol={SYMBOL}&tf=60"

def test_provider():
    try:
        print(f"🔍 Запрос данных для {SYMBOL}...")
        response = requests.get(URL)
        
        if response.status_code != 200:
            print(f"❌ Ошибка сервера: {response.status_code}")
            return

        full_res = response.json()
        data = full_res.get('data')
        
        if full_res.get("status") == "success":
            data = full_res.get("data", {})
            curr = data.get('curr_ha', {})
            prev = data.get('prev_ha', {})
            
            print(f"\n--- 🧊 СВЕРКА HEIKIN ASHI ({data.get('symbol')}) ---")
            
            print(f"ПОДТВЕРЖДЕННАЯ (Предыдущая):")
            print(f"  Open:  {prev.get('open'):.2f}")
            print(f"  Close: {prev.get('close'):.2f}")
            
            print(f"\nТЕКУЩАЯ (В реальном времени):")
            print(f"  Open:  {curr.get('open'):.2f}")
            print(f"  Close: {curr.get('close'):.2f}")
            print(f"----------------------------------------")

    except Exception as e:
        print(f"💥 Критическая ошибка при тесте: {e}")

if __name__ == "__main__":
    test_provider()