"""
Диспетчер (запуск и остановка ботов), Переписчик (запись конфига)
и карта схем стратегий. Вместо бота - подставной скрипт start_act_proc.py
во временном каталоге: Следопыт узнает его по имени, как настоящего.
"""
import logging
import os
import re
import signal
import sys
import textwrap
import time
from pathlib import Path

import pytest
from pydantic import BaseModel, ConfigDict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import api_server.scribe as scribe_module
from action_resolver.config_schemas import SCHEMAS, schema_for
from api_server.dispatcher import Dispatcher
from api_server.process_scout import ProcessScout
from api_server.scribe import Scribe

logger = logging.getLogger(__name__)

FAKE_BOT = textwrap.dedent("""
    import argparse, signal, sys, time
    p = argparse.ArgumentParser()
    p.add_argument("--config")
    config = p.parse_args().config
    if "broken" in config:
        raise ValueError("конфиг сломан")
    if "stubborn" in config:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        while True:
            time.sleep(0.1)
    except KeyboardInterrupt:
        print("состояние сохранено", file=sys.stderr)
""")


@pytest.fixture
def prog(tmp_path):
    prog_dir = tmp_path / "prog"
    prog_dir.mkdir()
    (prog_dir / "start_act_proc.py").write_text(FAKE_BOT)
    return prog_dir


@pytest.fixture
def dispatcher(prog, tmp_path):
    d = Dispatcher(
        scout=ProcessScout(),
        prog_dir=prog,
        python=sys.executable,
        log_dir=tmp_path / "log",
        logger=logger,
        stop_wait_sec=3,
        start_check_sec=1,
    )
    yield d
    # Подчищаем свои подставные процессы, если тест упал посередине
    for pid in d.scout.pids("TSTSYM/stubborn_bot.yaml") + d.scout.pids("TSTSYM/good_bot.yaml"):
        os.kill(pid, signal.SIGKILL)


def test_start_then_stop(dispatcher, tmp_path):
    result = dispatcher.start("TSTSYM", "good_bot")
    assert result["ok"] is True
    assert dispatcher.scout.pids("TSTSYM/good_bot.yaml") == [result["pid"]]

    # Второй запуск - отказ, дубля нет
    assert dispatcher.start("TSTSYM", "good_bot") == {"ok": False, "error": "bot already running"}
    assert len(dispatcher.scout.pids("TSTSYM/good_bot.yaml")) == 1

    assert dispatcher.stop("TSTSYM", "good_bot") == {"ok": True}
    assert dispatcher.scout.pids("TSTSYM/good_bot.yaml") == []

    # Бот завершился по Ctrl+C своим путем (сохранил состояние)
    err = (tmp_path / "log" / "TSTSYM" / "good_bot.err").read_text()
    assert "состояние сохранено" in err


def test_stop_not_running(dispatcher):
    assert dispatcher.stop("TSTSYM", "good_bot") == {"ok": False, "error": "bot not running"}


def test_start_crash_shows_stderr(dispatcher):
    result = dispatcher.start("TSTSYM", "broken_bot")
    assert result["ok"] is False
    assert result["error"] == "bot exited at start"
    assert result["exit_code"] == 1
    assert any("конфиг сломан" in line for line in result["stderr"])


def test_stop_timeout_does_not_kill(dispatcher):
    assert dispatcher.start("TSTSYM", "stubborn_bot")["ok"] is True
    result = dispatcher.stop("TSTSYM", "stubborn_bot")
    assert result["ok"] is False
    assert result["error"] == "bot still running"
    # Не убит: решает человек
    assert dispatcher.scout.pids("TSTSYM/stubborn_bot.yaml") == [result["pid"]]


def test_bot_survives_its_starter_session(dispatcher):
    # Бот в своей сессии: Ctrl+C в терминале api_server до него не доходит
    pid = dispatcher.start("TSTSYM", "good_bot")["pid"]
    assert os.getsid(pid) == pid
    assert os.getsid(pid) != os.getsid(0)


def test_while_stopped(dispatcher):
    assert dispatcher.while_stopped("TSTSYM", "good_bot", lambda: {"ok": True}) == {"ok": True}
    dispatcher.start("TSTSYM", "good_bot")
    assert dispatcher.while_stopped("TSTSYM", "good_bot", lambda: {"ok": True}) == {
        "ok": False,
        "error": "bot running",
    }


# ---------------- Переписчик ----------------

class FakeSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str
    strategy: str
    step: float


@pytest.fixture
def scribe(tmp_path, monkeypatch):
    monkeypatch.setattr(
        scribe_module, "schema_for", lambda name: FakeSchema if name == "fake" else None
    )
    (tmp_path / "config" / "SYM").mkdir(parents=True)
    return Scribe(tmp_path / "config", tmp_path / "backup", logger)


ORIGINAL = "symbol: SYM\nstrategy: fake\nstep: 1.0\n"


def test_scribe_writes_and_backs_up(scribe, tmp_path):
    config = tmp_path / "config" / "SYM" / "bot.yaml"
    config.write_text(ORIGINAL)

    new = "symbol: SYM\nstrategy: fake\nstep: 2.5\n"
    assert scribe.write("SYM", "bot", ORIGINAL, new) == {"ok": True}
    assert config.read_text() == new
    assert [p.read_text() for p in (tmp_path / "backup" / "SYM").iterdir()] == [ORIGINAL]
    assert sorted(p.name for p in config.parent.iterdir()) == ["bot.yaml"]


def test_scribe_refuses_changed_file(scribe, tmp_path):
    config = tmp_path / "config" / "SYM" / "bot.yaml"
    config.write_text(ORIGINAL)
    result = scribe.write("SYM", "bot", "symbol: OTHER\n", "symbol: SYM\nstrategy: fake\nstep: 2\n")
    assert result == {"ok": False, "error": "config changed"}
    assert config.read_text() == ORIGINAL


@pytest.mark.parametrize(
    "text, expected",
    [
        ("symbol: SYM\nstrategy: fake\nstep: abc\n", "step:"),
        ("symbol: SYM\nstrategy: fake\n", "step: Field required"),
        ("symbol: SYM\nstrategy: fake\nstep: 1\nold_param: 5\n", "old_param:"),
        ("symbol: SYM\nstrategy: nope\nstep: 1\n", "неизвестная стратегия: 'nope'"),
        ("symbol: [SYM\n", "YAML не разбирается"),
        ("- a\n- b\n", "конфиг должен быть словарем"),
    ],
)
def test_scribe_refuses_invalid(scribe, tmp_path, text, expected):
    config = tmp_path / "config" / "SYM" / "bot.yaml"
    config.write_text(ORIGINAL)
    result = scribe.write("SYM", "bot", ORIGINAL, text)
    assert result["ok"] is False
    assert result["error"] == "config invalid"
    assert any(p.startswith(expected) for p in result["problems"]), result["problems"]
    assert config.read_text() == ORIGINAL


# ---------------- Карта схем ----------------

def test_schemas_match_strategy_factory():
    factory = (Path(__file__).resolve().parents[1] / "action_resolver" / "strategy_factory.py").read_text()
    branches = re.findall(r'strategy_name == "(\w+)"', factory)
    assert sorted(SCHEMAS) == sorted(branches)

    for name in SCHEMAS:
        schema = schema_for(name)
        # Та же схема, что валидирует фабрика в ветке этой стратегии
        branch = factory.split(f'strategy_name == "{name}"')[1].split("strategy_name ==")[0]
        assert f"{schema.__name__}.model_validate" in branch
        assert schema.__module__ in branch
