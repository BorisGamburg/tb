import logging
import sys

from proxy_server.proxy_driver import ProxyDriver


def main():
    symbol = sys.argv[1]
    order_id = sys.argv[2]

    logger = logging.getLogger("test_order_details")
    logger.setLevel(logging.INFO)

    proxy_driver = ProxyDriver(logger=logger)

    result = proxy_driver.execute(
        "get_order_execution_details",
        symbol=symbol,
        order_id=order_id,
    )

    if result is None:
        print("NO EXECUTION")
    else:
        print("EXECUTION FOUND")
        print(f"qty   = {result['totalQty']}")
        print(f"price = {result['avgPrice']}")
        print(f"fee   = {result['execFee']}")
        print(f"time  = {result.get('lastExecTime')}")


if __name__ == "__main__":
    main()
