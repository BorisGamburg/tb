import logging
from proxy_server.proxy_driver import ProxyDriver

# -----------------------------------
# Логгер
# -----------------------------------

logger = logging.getLogger("ema_test")
logger.setLevel(logging.INFO)

handler = logging.StreamHandler()
formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
handler.setFormatter(formatter)

logger.addHandler(handler)

# -----------------------------------
# ProxyDriver
# -----------------------------------

proxy_driver = ProxyDriver(logger=logger)

symbol = "SAFEUSDT"
tf = "5"

# -----------------------------------
# Тест EMA
# -----------------------------------

res = proxy_driver.get_ema(
    symbol=symbol,
    tf=tf,
    length=20
)

print("\nEMA RESULT:")
print(f"EMA curr:         {res['ema_curr']}")
print(f"EMA last closed:  {res['ema_last_closed']}")
print(f"EMA prev closed:  {res['ema_prev_closed']}")
print(f"EMA slope:        {res['ema_slope']}")