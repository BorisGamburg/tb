"""Текущие цены символа с Bybit (публичный API, ключи не нужны)."""
import json
import os
import sys
import urllib.parse
import urllib.request

from .lot_matcher import D

BYBIT_API = os.environ.get("BYBIT_API_URL", "https://api.bybit.com")


def fetch_ticker(symbol):
    """Тикер с Bybit (публичный API, ключи не нужны).

    Возвращает dict цен (Decimal): lastPrice, markPrice, bid1Price, ask1Price.
    При ошибке возвращает None.
    """
    url = f"{BYBIT_API}/v5/market/tickers?" + urllib.parse.urlencode(
        {"category": "linear", "symbol": symbol})
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            data = json.load(resp)
        if data.get("retCode") != 0:
            raise ValueError(data.get("retMsg"))
        item = data["result"]["list"][0]
        return {k: D(item[k]) for k in
                ("lastPrice", "markPrice", "bid1Price", "ask1Price")}
    except Exception as err:
        print(f"Не удалось получить цену с биржи: {err}", file=sys.stderr)
        return None
