from pybit.unified_trading import HTTP
from accounts.bybit_demo import ACCOUNT

client = HTTP(
    demo=ACCOUNT.demo,
    api_key=ACCOUNT.api_key,
    api_secret=ACCOUNT.api_secret,
)

print(
    client.get_fee_rates(
        category="linear",
        symbol="BTCUSDT",
    )
)