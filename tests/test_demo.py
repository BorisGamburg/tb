from proxy_server.proxy_driver import ProxyDriver
import logging

logger = logging.getLogger("test")
logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)

driver = ProxyDriver(logger)

print(driver.get_balance())
print(driver.get_last_price("CHILLGUYUSDT"))