import logging
from proxy_server.proxy_driver import ProxyDriver


def main():
    # --- logger ---
    logger = logging.getLogger("cci_test")
    logger.setLevel(logging.INFO)
    logger.addHandler(logging.StreamHandler())

    # --- proxy driver ---
    proxy = ProxyDriver(logger)

    symbol = "ENJUSDT"
    tf = "5"

    try:
        result = proxy.get_cci(symbol, tf)

        print("\n=== CCI RESULT ===")
        print(result)

        if result:
            print(f"CCI: {result.get('cci')}")
            print(f"CCI slope: {result.get('cci_slope')}")

    except Exception as e:
        print(f"ERROR: {e}")


if __name__ == "__main__":
    main()