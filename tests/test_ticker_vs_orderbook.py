import requests


SYMBOL = "CHILLGUYUSDT"
BASE_URL = "https://api.bybit.com"


def get_ticker():
    response = requests.get(
        f"{BASE_URL}/v5/market/tickers",
        params={
            "category": "linear",
            "symbol": SYMBOL,
        },
        timeout=5,
    )
    response.raise_for_status()

    data = response.json()["result"]["list"][0]

    return (
        float(data["bid1Price"]),
        float(data["ask1Price"]),
    )


def get_orderbook():
    response = requests.get(
        f"{BASE_URL}/v5/market/orderbook",
        params={
            "category": "linear",
            "symbol": SYMBOL,
            "limit": 1,
        },
        timeout=5,
    )
    response.raise_for_status()

    data = response.json()["result"]

    bid_price = float(data["b"][0][0])
    ask_price = float(data["a"][0][0])

    return bid_price, ask_price


def main():
    ticker_bid, ticker_ask = get_ticker()
    book_bid, book_ask = get_orderbook()

    print(f"SYMBOL: {SYMBOL}")
    print()

    print("TICKER API:")
    print(f"  BID: {ticker_bid}")
    print(f"  ASK: {ticker_ask}")
    print()

    print("ORDERBOOK API:")
    print(f"  BID: {book_bid}")
    print(f"  ASK: {book_ask}")
    print()

    print("COMPARISON:")
    print(f"  BID: {'MATCH' if ticker_bid == book_bid else 'DIFFER'}")
    print(f"  ASK: {'MATCH' if ticker_ask == book_ask else 'DIFFER'}")


if __name__ == "__main__":
    main()