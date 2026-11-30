import logging
import time

from proxy_server.proxy_driver import ProxyDriver


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s.%(msecs)03d [%(threadName)s] %(message)s",
    datefmt="%H:%M:%S",
)


class DummyLogger:
    def debug(self, *args, **kwargs): pass
    def info(self, *args, **kwargs): pass
    def warning(self, *args, **kwargs): pass
    def error(self, *args, **kwargs): print(*args)


driver = ProxyDriver(logger=DummyLogger())


while True:
    ticker = driver.get_ticker("CHILLGUYUSDT")

    print(
        f"bid={ticker['bid']:.6f}  "
        f"ask={ticker['ask']:.6f}  "
        f"last={ticker['last']:.6f}"
    )

    time.sleep(1)