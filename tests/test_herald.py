"""
Глашатай витрины: снимок работающих ботов в один JSON-файл.
"""
import json
import logging
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api_server.bot_roster import BotRoster
from api_server.chronicler import Chronicler
from api_server.config_shelf import ConfigShelf
from api_server.herald import LOG_LINES, Herald
from api_server.librarian import Librarian
from api_server.spectator import Spectator

CONFIG = "symbol: ARIAUSDT\nside: Sell\nstack:\n    entries:\n    -   price: 0.177\n        qty: 44.0\n"


class FakeScout:
    def __init__(self, counts: dict[str, int]):
        self.counts = counts

    def count_by_config(self) -> Counter[str]:
        return Counter(self.counts)


def make_herald(tmp_path: Path, counts: dict[str, int], logger=None) -> Herald:
    return Herald(
        roster=BotRoster(shelf=ConfigShelf(config_dir=tmp_path / "config"), scout=FakeScout(counts)),
        chronicler=Chronicler(log_dir=tmp_path / "log"),
        librarian=Librarian(config_dir=tmp_path / "config"),
        spectator=Spectator(status_dir=tmp_path / "status"),
        logger=logger or logging.getLogger("test_herald"),
    )


def put(tmp_path: Path, kind: str, symbol: str, name: str, text: str) -> None:
    path = tmp_path / kind / symbol / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def add_bot(tmp_path: Path, symbol: str, bot: str, config: str = CONFIG, log_lines: int = 3) -> None:
    put(tmp_path, "config", symbol, f"{bot}.yaml", config)
    put(tmp_path, "log", symbol, f"{bot}.log", "".join(f"line {i}\n" for i in range(log_lines)))
    board = {"updated": "2026-12-15T10:00:00", "segments": [{"text": "BID ", "style": "cyan"}]}
    put(tmp_path, "status", symbol, f"{bot}.json", json.dumps(board))


def test_only_running_bots_and_symbols(tmp_path):
    add_bot(tmp_path, "ARIAUSDT", "aria_hedge_3")
    add_bot(tmp_path, "ARIAUSDT", "aria_old")
    add_bot(tmp_path, "BEAMUSDT", "beam_stopped")
    herald = make_herald(tmp_path, {"ARIAUSDT/aria_hedge_3.yaml": 1})

    snapshot = herald.snapshot()

    assert [s["symbol"] for s in snapshot["symbols"]] == ["ARIAUSDT"]
    [bot] = snapshot["symbols"][0]["bots"]
    assert bot["name"] == "aria_hedge_3"
    assert bot["processes"] == 1
    assert bot["status"]["segments"] == [{"text": "BID ", "style": "cyan"}]
    assert bot["log"]["lines"] == ["line 0", "line 1", "line 2"]
    assert bot["config"]["text"] == CONFIG


def test_duplicate_is_shown_with_its_count(tmp_path):
    add_bot(tmp_path, "ARIAUSDT", "aria_hedge_3")
    snapshot = make_herald(tmp_path, {"ARIAUSDT/aria_hedge_3.yaml": 2}).snapshot()
    assert snapshot["symbols"][0]["bots"][0]["processes"] == 2


def test_log_is_cut_to_last_lines(tmp_path):
    add_bot(tmp_path, "ARIAUSDT", "aria_hedge_3", log_lines=LOG_LINES + 50)
    bot = make_herald(tmp_path, {"ARIAUSDT/aria_hedge_3.yaml": 1}).snapshot()["symbols"][0]["bots"][0]
    assert len(bot["log"]["lines"]) == LOG_LINES
    assert bot["log"]["lines"][-1] == f"line {LOG_LINES + 49}"


def test_missing_parts_are_null(tmp_path):
    put(tmp_path, "config", "ARIAUSDT", "aria_new.yaml", CONFIG)
    bot = make_herald(tmp_path, {"ARIAUSDT/aria_new.yaml": 1}).snapshot()["symbols"][0]["bots"][0]
    assert bot["status"] is None
    assert bot["log"] is None
    assert bot["config"]["text"] == CONFIG


def test_broken_status_does_not_break_snapshot(tmp_path):
    add_bot(tmp_path, "ARIAUSDT", "aria_hedge_3")
    put(tmp_path, "status", "ARIAUSDT", "aria_hedge_3.json", "{not json")
    bot = make_herald(tmp_path, {"ARIAUSDT/aria_hedge_3.yaml": 1}).snapshot()["symbols"][0]["bots"][0]
    assert bot["status"] is None
    assert bot["log"] is not None


def test_secret_looking_field_withholds_config(tmp_path, caplog):
    secret_value = "s3cr3t-value"
    config = CONFIG + f"exchange:\n    Api_Key: {secret_value}\n"
    add_bot(tmp_path, "ARIAUSDT", "aria_hedge_3", config=config)
    herald = make_herald(tmp_path, {"ARIAUSDT/aria_hedge_3.yaml": 1})

    with caplog.at_level(logging.WARNING, logger="test_herald"):
        first = herald.snapshot()
        herald.snapshot()

    bot = first["symbols"][0]["bots"][0]
    assert bot["config"] is None
    assert bot["log"] is not None
    assert secret_value not in json.dumps(first)
    # Предупреждение одно, с именем поля, но без значения
    warnings = [r.getMessage() for r in caplog.records if "похоже на секрет" in r.getMessage()]
    assert len(warnings) == 1
    assert "Api_Key" in warnings[0] and secret_value not in warnings[0]


def test_secret_field_names():
    assert Herald.secret_field(CONFIG) is None
    assert Herald.secret_field("a:\n  - b: 1\n    telegram_token: x\n") == "telegram_token"
    assert Herald.secret_field("password: x\n") == "password"
    assert Herald.secret_field("api_secret: x\n") == "api_secret"
    # По значению не судим: слово в значении - не секрет
    assert Herald.secret_field("note: my key is here\n") is None


def test_publish_writes_whole_file_atomically(tmp_path):
    add_bot(tmp_path, "ARIAUSDT", "aria_hedge_3")
    out = tmp_path / "showcase" / "showcase.json"
    herald = make_herald(tmp_path, {"ARIAUSDT/aria_hedge_3.yaml": 1})

    herald.publish(out)
    herald.publish(out)

    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["symbols"][0]["bots"][0]["name"] == "aria_hedge_3"
    assert "generated" in data
    assert not out.with_name(out.name + ".tmp").exists()
    assert sorted(p.name for p in out.parent.iterdir()) == ["showcase.json"]
