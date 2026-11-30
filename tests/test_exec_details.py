import logging
import sys

from proxy_server.proxy_driver import ProxyDriver


def setup_logger():
    logger = logging.getLogger("TEST_EXEC_DETAILS")
    logger.setLevel(logging.DEBUG)

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s | %(levelname)s | %(message)s"
        )
    )

    logger.addHandler(handler)
    return logger


def run_test():

    logger = setup_logger()

    driver = ProxyDriver(logger=logger)

    symbol = "CHILLGUYUSDT"

    # сюда вставляем orderId из ошибки
    order_id = "1a46f171-8858-4a81-aed5-6ff25dd2e8df"

    print("=" * 60)
    print("TEST get_order_execution_details")
    print("=" * 60)

    result = driver.execute(
        "get_order_execution_details",
        symbol=symbol,
        order_id=order_id,
    )

    print("RESULT:")
    print(result)


if __name__ == "__main__":
    run_test()