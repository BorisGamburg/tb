"""
Отметка «бот проверен» (reviewed_at): команда боту MARK_REVIEWED, поле во всех
схемах стратегий, запись Переписчиком у остановленного бота, чтение Ревизором,
маршрут POST /symbols/{symbol}/bots/{bot}/review и поля в списках.
"""
import copy
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel, ConfigDict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from action_processor.external_command_processor import ExternalCommandProcessor
from action_processor.process_result import ProcessResult
from action_processor.review_marker import ReviewMarker
from action_processor.state.state import State
from action_resolver.config_schemas import SCHEMAS, schema_for
from action_resolver.pyramid_max_strategy.max_schema import MaxSchema
from api_server import scribe as scribe_module
from api_server.auditor import Auditor
from api_server.bot_roster import BotRoster
from api_server.config_shelf import ConfigShelf
from api_server.librarian import Librarian
from api_server.scribe import Scribe
from test_pyramid_max import CONFIG as MAX_CONFIG

logger = logging.getLogger(__name__)


def max_state(tmp_path, config=None) -> State:
    cfg = tmp_path / "max.yaml"
    cfg.write_text(yaml.safe_dump(config or MAX_CONFIG), encoding="utf-8")
    data = MaxSchema.model_validate(yaml.safe_load(cfg.read_text()))
    return State(config_file=cfg, config_data=data, logger=logger)


# ---------------- Бот: ReviewMarker и команда ----------------

def test_marker_writes_reviewed_at_to_config(tmp_path):
    state = max_state(tmp_path)
    before = datetime.now(timezone.utc).replace(microsecond=0)

    reply = ReviewMarker(state, logger).mark()

    assert reply["ok"] is True
    marked = datetime.fromisoformat(reply["reviewed_at"])
    assert marked.tzinfo is not None and marked >= before

    # В файле - то же время, и конфиг снова проходит схему (как при старте бота)
    saved = yaml.safe_load(state.config_file.read_text())
    assert datetime.fromisoformat(saved["reviewed_at"]) == marked
    assert MaxSchema.model_validate(saved).reviewed_at == marked


def test_marker_refuses_schema_without_field():
    class NoField(BaseModel):
        side: str

    class FakeState:
        data = NoField(side="Buy")
        saves = 0

        def save(self):
            self.saves += 1

    state = FakeState()
    reply = ReviewMarker(state, logger).mark()
    assert reply["ok"] is False and "reviewed_at" in reply["error"]
    assert state.saves == 0


def test_command_is_not_a_trade(tmp_path):
    state = max_state(tmp_path)
    processor = ExternalCommandProcessor(
        symbol="TESTUSDT", side="Buy", action_service=None, level_welder=None,
        review_marker=ReviewMarker(state, logger), logger=logger,
    )
    result = processor.process(ProcessResult(
        external_command={"command": "MARK_REVIEWED"}, action_command=None,
        status="", executed=False, signal=False, price=0.0, qty=0.0, fee=0.0,
    ))
    # Не торговое действие: без новой итерации, но с ответом
    assert result.executed is False
    assert result.reply["ok"] is True
    assert state.data.reviewed_at is not None


# ---------------- Схемы ----------------

@pytest.mark.parametrize("strategy", sorted(SCHEMAS))
def test_every_schema_has_optional_reviewed_at(strategy):
    field = schema_for(strategy).model_fields.get("reviewed_at")
    assert field is not None, "без поля бот с отметкой не стартует (extra=forbid)"
    assert field.is_required() is False and field.default is None


def test_old_config_without_field_still_loads():
    assert MaxSchema.model_validate(copy.deepcopy(MAX_CONFIG)).reviewed_at is None


# ---------------- Переписчик: остановленный бот ----------------

def test_with_reviewed_at_appends_then_replaces():
    when = datetime(2026, 12, 17, 13, 5, tzinfo=timezone.utc)
    text = Scribe.with_reviewed_at("symbol: SYM\nstep: 1", when)
    assert text == "symbol: SYM\nstep: 1\nreviewed_at: '2026-12-17T13:05:00Z'\n"

    later = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)
    again = Scribe.with_reviewed_at(text, later)
    assert again == "symbol: SYM\nstep: 1\nreviewed_at: '2026-12-18T08:00:00Z'\n"


def test_with_reviewed_at_ignores_nested_key():
    when = datetime(2026, 12, 17, 13, 5, tzinfo=timezone.utc)
    text = "symbol: SYM\nnested:\n    reviewed_at: x\n"
    assert Scribe.with_reviewed_at(text, when).endswith(
        "    reviewed_at: x\nreviewed_at: '2026-12-17T13:05:00Z'\n"
    )


@pytest.fixture
def config_dir(tmp_path):
    (tmp_path / "config" / "SYM").mkdir(parents=True)
    return tmp_path / "config"


def test_scribe_marks_real_config_without_backup(config_dir, tmp_path):
    config = config_dir / "SYM" / "max.yaml"
    config.write_text(yaml.safe_dump(MAX_CONFIG, sort_keys=False))
    scribe = Scribe(config_dir, tmp_path / "backup", logger)

    reply = scribe.mark_reviewed("SYM", "max")

    assert reply["ok"] is True
    data = yaml.safe_load(config.read_text())
    assert MaxSchema.model_validate(data).reviewed_at == datetime.fromisoformat(reply["reviewed_at"])
    assert not (tmp_path / "backup").exists()
    assert sorted(p.name for p in config.parent.iterdir()) == ["max.yaml"]


class StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str
    strategy: str


def test_scribe_refuses_when_schema_rejects(config_dir, tmp_path, monkeypatch):
    # Стратегия, чья схема не знает reviewed_at: файл не трогаем
    monkeypatch.setattr(scribe_module, "schema_for", lambda name: StrictSchema)
    config = config_dir / "SYM" / "bot.yaml"
    config.write_text("symbol: SYM\nstrategy: strict\n")

    reply = Scribe(config_dir, tmp_path / "backup", logger).mark_reviewed("SYM", "bot")

    assert reply["ok"] is False and reply["error"] == "config invalid"
    assert config.read_text() == "symbol: SYM\nstrategy: strict\n"


# ---------------- Ревизор ----------------

@pytest.mark.parametrize("value, expected", [
    ("'2026-12-17T13:05:00Z'", "2026-12-17T13:05:00+00:00"),
    ("'2026-12-17T14:05:00+01:00'", "2026-12-17T13:05:00+00:00"),
    ("2026-12-17 13:05:00", "2026-12-17T13:05:00+00:00"),  # без кавычек - datetime
    ("null", None),
    ("'не время'", None),
])
def test_auditor_parse(value, expected):
    assert Auditor.parse(f"symbol: SYM\nreviewed_at: {value}\n") == expected


def test_auditor_parse_without_field():
    assert Auditor.parse("symbol: SYM\n") is None


class CountingLibrarian(Librarian):
    def __init__(self, config_dir):
        super().__init__(config_dir)
        self.reads = 0

    def read(self, symbol, bot):
        self.reads += 1
        return super().read(symbol, bot)


def test_auditor_rereads_only_changed_file(config_dir):
    config = config_dir / "SYM" / "bot.yaml"
    config.write_text("symbol: SYM\nreviewed_at: '2026-12-17T13:05:00Z'\n")
    librarian = CountingLibrarian(config_dir)
    auditor = Auditor(librarian)

    assert auditor.reviewed_at("SYM", "bot") == "2026-12-17T13:05:00+00:00"
    assert auditor.reviewed_at("SYM", "bot") == "2026-12-17T13:05:00+00:00"
    assert librarian.reads == 1

    config.write_text("symbol: SYM\nreviewed_at: '2026-12-18T09:30:00Z'\n")
    assert auditor.reviewed_at("SYM", "bot") == "2026-12-18T09:30:00+00:00"
    assert librarian.reads == 2

    config.unlink()
    assert auditor.reviewed_at("SYM", "bot") is None


def test_auditor_keeps_last_value_while_file_unreadable(config_dir, monkeypatch):
    config = config_dir / "SYM" / "bot.yaml"
    config.write_text("symbol: SYM\nreviewed_at: '2026-12-17T13:05:00Z'\n")
    librarian = Librarian(config_dir)
    auditor = Auditor(librarian)
    assert auditor.reviewed_at("SYM", "bot") == "2026-12-17T13:05:00+00:00"

    # Бот пишет файл: Библиотекарь не смог прочитать целый
    config.write_text("symbol: SYM\nstep: 2\n")
    monkeypatch.setattr(librarian, "read", lambda symbol, bot: None)
    assert auditor.reviewed_at("SYM", "bot") == "2026-12-17T13:05:00+00:00"


# ---------------- Списки ----------------

class FakeScout:
    def __init__(self, counts):
        self.counts = counts

    def count_by_config(self):
        from collections import Counter
        return Counter(self.counts)


def test_roster_lists_reviews(config_dir):
    (config_dir / "SYM" / "a.yaml").write_text("symbol: SYM\nreviewed_at: '2026-12-17T13:05:00Z'\n")
    (config_dir / "SYM" / "b.yaml").write_text("symbol: SYM\n")
    (config_dir / "SYM" / "c.yaml").write_text("symbol: SYM\nreviewed_at: '2026-12-01T00:00:00Z'\n")
    roster = BotRoster(
        shelf=ConfigShelf(config_dir),
        scout=FakeScout({"SYM/a.yaml": 1, "SYM/b.yaml": 1}),  # c остановлен
        auditor=Auditor(Librarian(config_dir)),
    )

    bots = {b["name"]: b["reviewed_at"] for b in roster.bots("SYM")}
    assert bots == {"a": "2026-12-17T13:05:00+00:00", "b": None, "c": "2026-12-01T00:00:00+00:00"}

    # В сводке символа - только работающие
    assert roster.symbols()[0]["reviews"] == ["2026-12-17T13:05:00+00:00", None]


# ---------------- Маршрут ----------------

class RouteRoster:
    def __init__(self, processes):
        self.shelf = self
        self._processes = processes

    def bot_configs(self, symbol):
        return ["SYM/bot.yaml"] if symbol == "SYM" else None

    def processes(self, symbol, bot):
        return self._processes if bot == "bot" else None


class FakeCourier:
    def __init__(self, reply=None, problem=None):
        self.reply, self.problem, self.sent = reply, problem, []

    def deliver(self, bot, command):
        self.sent.append((bot, command))
        return self.reply, self.problem


class FakeDispatcher:
    def __init__(self, running=False):
        self.running = running

    def while_stopped(self, symbol, bot, action):
        return {"ok": False, "error": "bot running"} if self.running else action()


class FakeScribe:
    def __init__(self):
        self.marked = []

    def mark_reviewed(self, symbol, bot):
        self.marked.append((symbol, bot))
        return {"ok": True, "reviewed_at": "2026-12-17T13:05:00+00:00"}


def client_for(processes, courier=None, dispatcher=None, scribe=None):
    from fastapi.testclient import TestClient
    from api_server.api_app import create_app
    app = create_app(RouteRoster(processes), None, None, courier, None,
                     dispatcher or FakeDispatcher(), scribe, None, None)
    return TestClient(app)


def test_route_running_bot_gets_command():
    courier = FakeCourier(reply={"ok": True, "reviewed_at": "2026-12-17T13:05:00+00:00"})
    scribe = FakeScribe()
    r = client_for(1, courier=courier, scribe=scribe).post("/symbols/SYM/bots/bot/review")
    assert r.status_code == 200 and r.json()["ok"] is True
    assert courier.sent == [("bot", {"command": "MARK_REVIEWED"})]
    assert scribe.marked == []


def test_route_stopped_bot_marked_by_scribe():
    courier, scribe = FakeCourier(), FakeScribe()
    r = client_for(0, courier=courier, scribe=scribe).post("/symbols/SYM/bots/bot/review")
    assert r.json() == {"ok": True, "reviewed_at": "2026-12-17T13:05:00+00:00"}
    assert scribe.marked == [("SYM", "bot")] and courier.sent == []


def test_route_stopped_bot_started_meanwhile():
    scribe = FakeScribe()
    r = client_for(0, dispatcher=FakeDispatcher(running=True), scribe=scribe).post(
        "/symbols/SYM/bots/bot/review")
    assert r.json() == {"ok": False, "error": "bot running"} and scribe.marked == []


@pytest.mark.parametrize("problem, status", [("no mailbox", 409), ("no answer", 504)])
def test_route_bot_unreachable(problem, status):
    r = client_for(1, courier=FakeCourier(problem=problem)).post("/symbols/SYM/bots/bot/review")
    assert r.status_code == status


def test_route_refusals():
    assert client_for(2).post("/symbols/SYM/bots/bot/review").status_code == 409
    assert client_for(1).post("/symbols/SYM/bots/nope/review").status_code == 404
    assert client_for(1).post("/symbols/NOPE/bots/bot/review").status_code == 404
