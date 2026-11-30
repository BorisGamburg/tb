import redis
import time
import threading
from pybit.unified_trading import HTTP
from ks.keys import AP, DB_PASSWORD

# ВСТАВЬТЕ ВАШИ ТЕСТОВЫЕ КЛЮЧИ ТУТ (Или подтяните из своего конфига)
AK = AP
AS = DB_PASSWORD

class BybitPrivateBot:
    def __init__(self, bot_id):
        self.bot_id = bot_id
        self.redis_client = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
        self.lock_name = "bybit_private_lock"
        # Создаем приватную сессию
        self.session = HTTP(
            testnet=False,
            api_key=AK,
            api_secret=AS,
        )

    def get_wallet_balance(self):
        """Приватный запрос баланса."""
        try:
            # Этот эндпоинт имеет жесткие лимиты (часто 5-10 запросов в сек)
            response = self.session.get_wallet_balance(accountType="UNIFIED", coin="USDT")
            balance = response['result']['list'][0]['coin'][0]['walletBalance']
            print(f"Бот {self.bot_id}: Баланс получен = {balance}")
        except Exception as e:
            print(f"\n[!] ОШИБКА ЛИМИТА ОТ BYBIT: {e}")
            # Если поймали лимит, ставим "Стоп-кран" в Redis на 30 секунд
            self.redis_client.setex("api_blocked", 30, "true")
            return False
        return True

    def run_stress_test(self, use_lock=False):
        for i in range(20):
            # Проверяем, не заблокирован ли API глобально
            if self.redis_client.get("api_blocked"):
                print(f"Бот {self.bot_id}: API заблокирован биржей, жду...")
                time.sleep(1)
                continue

            if use_lock:
                # ВАРИАНТ С ЗАМКОМ (БЕЗОПАСНЫЙ)
                try:
                    with self.redis_client.lock(self.lock_name, timeout=5):
                        self.get_wallet_balance()
                        time.sleep(0.1) # Гарантируем 10 RPS максимум
                except redis.exceptions.LockError:
                    pass
            else:
                # ВАРИАНТ БЕЗ ЗАМКА (АГРЕССИВНЫЙ)
                self.get_wallet_balance()

# Запуск теста БЕЗ ЗАМКА (чтобы увидеть ошибку)
print("--- ЗАПУСК АГРЕССИВНОГО ТЕСТА (БЕЗ REDIS LOCK) ---")
threads = []
for i in range(1, 6): # 5 ботов одновременно
    bot = BybitPrivateBot(i)
    t = threading.Thread(target=bot.run_stress_test, args=(False,))
    threads.append(t)
    t.start()

for t in threads:
    t.join()