import time

from proxy_server.proxy_driver import ProxyDriver
from common.market_service import MarketService


class DummyLogger:
    def debug(self, *args, **kwargs):
        pass

    def info(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        print(*args)


driver = ProxyDriver(logger=DummyLogger())
market_service = MarketService(driver)

symbol = "CHILLGUYUSDT"

while True:
    buy_price = market_service.get_limit_price(
        symbol=symbol,
        side="Buy",
    )

    sell_price = market_service.get_limit_price(
        symbol=symbol,
        side="Sell",
    )

    print(
        f"Buy={buy_price!r}  "
        f"Sell={sell_price!r}"
    )

    time.sleep(1)