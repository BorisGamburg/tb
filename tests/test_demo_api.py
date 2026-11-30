from pybit.unified_trading import HTTP

from accounts.bybit_demo import ACCOUNT


client = HTTP(
    demo=ACCOUNT.demo,
    api_key=ACCOUNT.api_key,
    api_secret=ACCOUNT.api_secret,
)

tests = [

    (
        "get_wallet_balance",
        lambda: client.get_wallet_balance(
            accountType="UNIFIED"
        ),
    ),

    (
        "get_tickers",
        lambda: client.get_tickers(
            category="linear",
            symbol="BTCUSDT",
        ),
    ),

    (
        "get_positions",
        lambda: client.get_positions(
            category="linear",
            symbol="BTCUSDT",
        ),
    ),

    (
        "get_open_orders",
        lambda: client.get_open_orders(
            category="linear",
            symbol="BTCUSDT",
        ),
    ),

    (
        "get_closed_pnl",
        lambda: client.get_closed_pnl(
            category="linear",
            symbol="BTCUSDT",
        ),
    ),

    (
        "get_instruments_info",
        lambda: client.get_instruments_info(
            category="linear",
            symbol="BTCUSDT",
        ),
    ),

    (
        "get_kline",
        lambda: client.get_kline(
            category="linear",
            symbol="BTCUSDT",
            interval="1",
            limit=10,
        ),
    ),

    (
        "get_order_history",
        lambda: client.get_order_history(
            category="linear",
        ),
    ),

    (
        "get_executions",
        lambda: client.get_executions(
            category="linear",
        ),
    ),

    (
        "get_fee_rates",
        lambda: client.get_fee_rates(
            category="linear",
            symbol="BTCUSDT",
        ),
    ),

    (
        "place_order (dry test)",
        lambda: client.place_order(
            category="linear",
            symbol="BTCUSDT",
            side="Buy",
            orderType="Limit",
            qty="0.001",
            price="1000",
            positionIdx=1,
        ),
    ),

    (
        "cancel_order (fake)",
        lambda: client.cancel_order(
            category="linear",
            symbol="BTCUSDT",
            orderId="123456789",
        ),
    ),

    (
        "amend_order (fake)",
        lambda: client.amend_order(
            category="linear",
            symbol="BTCUSDT",
            orderId="123456789",
            price="1000",
        ),
    ),
]


print("=" * 70)

for name, func in tests:

    print(f"\n{name}")

    try:
        result = func()

        if isinstance(result, dict):
            print("OK")
            print("retCode =", result.get("retCode"))
            print("retMsg  =", result.get("retMsg"))
        else:
            print("OK")
            print(result)

    except Exception as e:
        print("FAIL")
        print(type(e).__name__)
        print(e)

print("\nDone.")