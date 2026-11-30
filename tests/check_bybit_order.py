import hashlib
import hmac
import os
import time
from urllib.parse import urlencode

import requests


API_KEY = os.environ["BYBIT_API_KEY"]
API_SECRET = os.environ["BYBIT_API_SECRET"]

BASE_URL = "https://api.bybit.com"
CATEGORY = "linear"
SYMBOL = "CHILLGUYUSDT"
ORDER_ID = "3253723b-8c64-478d-a9b3-c982fa542215"
RECV_WINDOW = "5000"


def get_signed(path, params):
    timestamp = str(int(time.time() * 1000))

    query_string = urlencode(params)
    sign_payload = timestamp + API_KEY + RECV_WINDOW + query_string

    signature = hmac.new(
        API_SECRET.encode(),
        sign_payload.encode(),
        hashlib.sha256,
    ).hexdigest()

    headers = {
        "X-BAPI-API-KEY": API_KEY,
        "X-BAPI-TIMESTAMP": timestamp,
        "X-BAPI-RECV-WINDOW": RECV_WINDOW,
        "X-BAPI-SIGN": signature,
    }

    response = requests.get(
        BASE_URL + path,
        params=params,
        headers=headers,
        timeout=10,
    )

    response.raise_for_status()

    return response.json()


def print_result(title, result):
    print()
    print("=" * 80)
    print(title)
    print("=" * 80)

    print("retCode:", result.get("retCode"))
    print("retMsg :", result.get("retMsg"))

    result_data = result.get("result", {})
    print()
    print(result_data)


def main():
    order_history = get_signed(
        "/v5/order/history",
        {
            "category": CATEGORY,
            "symbol": SYMBOL,
            "orderId": ORDER_ID,
        },
    )

    print_result(
        "ORDER HISTORY",
        order_history,
    )

    execution_history = get_signed(
        "/v5/execution/list",
        {
            "category": CATEGORY,
            "symbol": SYMBOL,
            "orderId": ORDER_ID,
        },
    )

    print_result(
        "EXECUTION HISTORY",
        execution_history,
    )


if __name__ == "__main__":
    main()