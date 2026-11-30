from ks.keys import API_KEY, DB_PASSWORD
from drivers.bybit_driver import BybitDriver


class Logger:
    def info(self, *args, **kwargs):
        print(*args)

    def error(self, *args, **kwargs):
        print(*args)

    def warning(self, *args, **kwargs):
        print(*args)


class Telegram:
    def send_telegram_message(self, *args, **kwargs):
        pass


driver = BybitDriver(
    demo=False,
    api_key=API_KEY,
    api_secret=DB_PASSWORD,
    logger=Logger(),
    telegram=Telegram(),
)

symbol = "CHILLGUYUSDT"

result = driver.get_fee_rates(symbol)

print("RESULT:", result)
print("TAKER:", result["taker"])
print("MAKER:", result["maker"])