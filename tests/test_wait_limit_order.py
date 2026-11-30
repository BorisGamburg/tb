import sys
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parent.parent / "prog"),
)

from rich.console import Console

from action_processor.bootstrap import (
    init_loggers,
    prepare_dirs,
)
from action_processor.execution.open_limit_order_mng import OpenLimitOrderMng
from common.market_service import MarketService
from proxy_server.proxy_driver import ProxyDriver


SYMBOL = "CHILLGUYUSDT"
SIDE = "Sell"
QTY = 1.0

TIMEOUT = 30
POLL_INTERVAL = 1


dir_ctx = prepare_dirs()
console = Console()

logger, _ = init_loggers(
    "test_wait_limit_order.yaml",
    dir_ctx,
    console,
)

proxy_driver = ProxyDriver(
    logger=logger,
)

price_service = MarketService(
    proxy_driver=proxy_driver,
)

limit_order_mng = OpenLimitOrderMng(
    proxy_driver=proxy_driver,
    price_service=price_service,
    logger=logger,
)

ticker = proxy_driver.get_ticker(SYMBOL)
print("TICKER:", ticker)


# Для этого теста намеренно выставляем Sell по BID.
price_service.get_limit_price = (
    lambda symbol, side: float(
        proxy_driver.get_ticker(symbol)["bid"]
    )
)


print()
print("PLACE LIMIT ORDER")

result = limit_order_mng.wait_limit_order(
    symbol=SYMBOL,
    side=SIDE,
    qty=QTY,
    timeout=TIMEOUT,
    poll_interval=POLL_INTERVAL,
)

print()
print("RESULT:", result)

order_data = limit_order_mng.get_order_status(
    symbol=SYMBOL,
    order_id=result.order_id,
)

print("CUM FEE DETAIL:", order_data["cumFeeDetail"])