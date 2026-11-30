import time
import logging
from pybit.unified_trading import WebSocket
# Использую строго твои названия
from ks.keys import API_KEY, DB_PASSWORD

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')

class PnLCalculator:
    def __init__(self):
        self.entry_price = 0.0
        self.size = 0.0
        self.side = ""
        self.symbol = "BTRUSDT"
        
        # 1. ПРИВАТНЫЙ WS
        self.ws_private = WebSocket(
            testnet=False,
            api_key=API_KEY,      # Как в импорте
            api_secret=DB_PASSWORD, # Как в импорте
            channel_type="private"
        )
        
        # 2. ПУБЛИЧНЫЙ WS
        self.ws_public = WebSocket(
            testnet=False,
            channel_type="linear" 
        )
        
        self.ws_private.position_stream(callback=self.handle_position)
        self.ws_public.ticker_stream(symbol=self.symbol, callback=self.handle_ticker)

    def handle_position(self, msg):
        if "data" in msg:
            for p in msg['data']:
                if p['symbol'] == self.symbol:
                    # Поля из документации Bybit V5
                    self.entry_price = float(p.get('avgPrice') or p.get('entryPrice', 0))
                    self.size = float(p.get('size', 0))
                    self.side = p.get('side')
                    print(f"\n📦 ПОЗИЦИЯ: {self.side} {self.size} @ {self.entry_price}")

    def handle_ticker(self, msg):
        print(f"DEBUG: Ticker message received: {msg}")
        if "data" in msg and self.size > 0:
            curr_price = float(msg["data"].get("lastPrice", 0))
            if curr_price == 0: return

            mult = 1 if self.side == "Buy" else -1
            pnl = (curr_price - self.entry_price) * self.size * mult
            
            # Живое обновление строки
            print(f"📈 Цена: {curr_price} | 💰 PnL: {pnl:.6f} USDT", end='\r')

    def run(self):
        print(f"🚀 Мониторинг {self.symbol} запущен...")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            self.ws_private.exit()
            self.ws_public.exit()
            print("\n🏁 Тест остановлен.")

if __name__ == "__main__":
    # Убираем bootstrap, если ты хочешь чистый тест только на твоих ключах
    calc = PnLCalculator()
    calc.run()