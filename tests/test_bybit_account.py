from pybit.unified_trading import HTTP

from accounts.bybit_demo import ACCOUNT


client = HTTP(
    demo=ACCOUNT.demo,
    api_key=ACCOUNT.api_key,
    api_secret=ACCOUNT.api_secret,
)


print("Подключение создано")


# баланс
balance = client.get_wallet_balance(
    accountType="UNIFIED"
)

print("BALANCE:")
print(balance)


# цена
ticker = client.get_tickers(
    category="linear",
    symbol="BTCUSDT",
)

print("PRICE:")
print(ticker)