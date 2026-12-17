"""
Регистратор: сделки одного бота для отметок на графике. База подставная.
"""
import logging
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api_server.registrar import MAX_TRADES, Registrar

LOG = logging.getLogger("test")


def test_trades_converted_and_filtered_by_bot_and_since():
    calls = []

    def load(dsn, table, symbol, bot, since, limit):
        calls.append((table, symbol, bot, since, limit))
        return [{"exec_id": "e1", "exec_time": datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc),
                 "side": "Sell", "price": Decimal("0.17453"), "qty": Decimal("15")}]

    rep = Registrar("dsn", LOG, load).trades("ARIAUSDT", "aria_grid_mtf_sell_2", 1766000000)
    assert rep == {"ok": True, "trades": [
        {"id": "e1", "time": 1797508800, "side": "Sell", "price": 0.17453, "qty": 15.0}]}
    assert calls == [("bybit_executions", "ARIAUSDT", "aria_grid_mtf_sell_2",
                      datetime.fromtimestamp(1766000000, tz=timezone.utc), MAX_TRADES)]


def test_no_database_and_database_error():
    assert Registrar(None, LOG).trades("ARIAUSDT", "b", 0) == {"ok": False, "error": "no database"}

    def broken(*args):
        raise RuntimeError("down")

    rep = Registrar("dsn", LOG, broken).trades("ARIAUSDT", "b", 0)
    assert rep["ok"] is False and "down" in rep["error"]


def test_api_endpoint():
    from fastapi.testclient import TestClient
    from api_server.api_app import create_app

    class Shelf:
        def bot_configs(self, symbol):
            return [] if symbol == "ARIAUSDT" else None

        def has_bot(self, symbol, bot):
            return bot == "aria_bot"

    class Roster:
        shelf = Shelf()

    seen = []

    def load(dsn, table, symbol, bot, since, limit):
        seen.append(since)
        return []

    client = TestClient(create_app(Roster(), None, None, None, None, None, None, None, None,
                                   Registrar("dsn", LOG, load)))
    r = client.get("/symbols/ARIAUSDT/bots/aria_bot/trades?since=60")
    assert r.status_code == 200 and r.json() == {"ok": True, "trades": []}
    assert seen == [datetime.fromtimestamp(60, tz=timezone.utc)]
    assert client.get("/symbols/ARIAUSDT/bots/other/trades").status_code == 404
    assert client.get("/symbols/NOPEUSDT/bots/aria_bot/trades").status_code == 404

    plain = TestClient(create_app(Roster(), None, None, None, None, None, None, None, None))
    assert plain.get("/symbols/ARIAUSDT/bots/aria_bot/trades").json() == {"ok": False, "error": "no database"}
