import time

from proxy_server.bybit_ws import BybitWS
from proxy_server.ticker_mng import TickerManager


def main():
    # Создаем объекты
    ticker_manager = TickerManager()
    ws = BybitWS()

    # Связываем их между собой
    ticker_manager.set_driver(ws)
    ws.set_callback(ticker_manager.on_ticker)

    # Подписываемся
    btc = ticker_manager.get("BTCUSDT")
    eth = ticker_manager.get("ETHUSDT")

    print("Subscriptions completed.\n")

    while True:
        print(
            f"BTC: bid={btc.bid:<10} "
            f"ask={btc.ask:<10} "
            f"last={btc.last:<10}"
        )

        print(
            f"ETH: bid={eth.bid:<10} "
            f"ask={eth.ask:<10} "
            f"last={eth.last:<10}"
        )

        print("-" * 60)

        time.sleep(1)


if __name__ == "__main__":
    main()