"""
Диспетчер (запуск ботов в окнах screen и остановка), Переписчик (запись
конфига) и карта схем стратегий. Вместо бота - подставной скрипт
start_act_proc.py во временном каталоге: Следопыт узнает его по имени.

Тесты Диспетчера гоняют настоящий screen: путь к нему - в TB_TEST_SCREEN
(или screen из PATH). Нет screen - эти тесты пропускаются.
"""
import logging
import os
import re
import shutil
import signal
import subprocess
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
from api_server.screen_keeper import ScreenKeeper

logger = logging.getLogger(__name__)

SCREEN = os.environ.get("TB_TEST_SCREEN") or shutil.which("screen")
needs_screen = pytest.mark.skipif(SCREEN is None, reason="нет screen")

SYMBOL = "TSTSYMUSDT"
SESSION = "tstsym"

FAKE_BOT = textwrap.dedent("""
    import argparse, signal, sys, time
    p = argparse.ArgumentParser()
    p.add_argument("--config")
    config = p.parse_args().config
    print("бот стартовал", config, flush=True)
    if "broken" in config:
        raise ValueError("конфиг сломан")
    if "stubborn" in config:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        while True:
            time.sleep(0.1)
    except KeyboardInterrupt:
        print("состояние сохранено", flush=True)
""")


def screen(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([SCREEN, *args], capture_output=True, text=True, timeout=5)


def quit_test_sessions() -> None:
    for line in screen("-ls").stdout.splitlines():
        m = re.match(r"^\s+(\d+\.%s)\s" % SESSION, line)
        if m:
            screen("-S", m.group(1), "-X", "quit")


@pytest.fixture
def prog(tmp_path):
    # Как на сервере: в пути есть $ (/home/bg25al$/...)
    prog_dir = tmp_path / "bg25al$" / "prog"
    prog_dir.mkdir(parents=True)
    (prog_dir / "start_act_proc.py").write_text(FAKE_BOT)
    return prog_dir


@pytest.fixture
def dispatcher(prog, tmp_path):
    quit_test_sessions()
    scout = ProcessScout()
    d = Dispatcher(
        scout=scout,
        keeper=ScreenKeeper(scout=scout, screen=SCREEN),
        prog_dir=prog,
        python=sys.executable,
        log_dir=tmp_path / "log",
        logger=logger,
        stop_wait_sec=3,
        start_check_sec=1.5,
    )
    yield d
    # Подчищаем свои подставные процессы и сессии, если тест упал посередине
    for name in ("stubborn_bot", "good_bot"):
        for pid in scout.pids(f"{SYMBOL}/{name}.yaml"):
            os.kill(pid, signal.SIGKILL)
    quit_test_sessions()


def window_output(d: Dispatcher, bot: str, tmp_path: Path, action) -> str:
    # Что окно бота вывело, пока выполнялось action
    session, _ = d.keeper.session(SESSION)
    number, _ = d.keeper.window(session, bot)
    file = tmp_path / "rec.txt"
    d.keeper.record_on(session, number, file)
    action()
    time.sleep(1.5)
    d.keeper.record_off(session, number)
    return "\n".join(d.keeper.read_record(file))


def test_session_name():
    assert Dispatcher.session_name("ARIAUSDT") == "aria"
    assert Dispatcher.session_name("BEAMUSDT") == "beam"
    assert Dispatcher.session_name("USDT") == "usdt"


@needs_screen
def test_start_in_screen_then_stop(dispatcher, tmp_path):
    config = f"{SYMBOL}/good_bot.yaml"

    result = dispatcher.start(SYMBOL, "good_bot")
    assert result["ok"] is True, result
    assert result["screen"] == f"{SESSION} / good_bot"
    assert dispatcher.scout.pids(config) == [result["pid"]]

    # Бот - потомок bash в окне good_bot сессии tstsym, как запущенный руками
    session, _ = dispatcher.keeper.session(SESSION)
    number, _ = dispatcher.keeper.window(session, "good_bot")
    shell, _ = dispatcher.keeper.shell(session, "good_bot")
    assert dispatcher.scout.children(shell) == [result["pid"]]

    # Второй запуск - отказ, дубля нет
    assert dispatcher.start(SYMBOL, "good_bot") == {"ok": False, "error": "bot already running"}

    # Бот завершился по Ctrl+C своим путем, в окне остался bash
    output = window_output(
        dispatcher, "good_bot", tmp_path,
        lambda: dispatcher.stop(SYMBOL, "good_bot") == {"ok": True} or pytest.fail("не остановлен"),
    )
    assert "состояние сохранено" in output
    assert dispatcher.scout.pids(config) == []
    assert dispatcher.keeper.shell(session, "good_bot") == (shell, None)
    assert not (tmp_path / "log" / SYMBOL / "good_bot.start.txt").exists()

    # Повторный запуск - в том же окне
    again = dispatcher.start(SYMBOL, "good_bot")
    assert again["ok"] is True
    assert dispatcher.keeper.window(session, "good_bot") == (number, None)
    assert dispatcher.scout.children(shell) == [again["pid"]]


@needs_screen
def test_stop_not_running(dispatcher):
    assert dispatcher.stop(SYMBOL, "good_bot") == {"ok": False, "error": "bot not running"}


@needs_screen
def test_start_crash_shows_screen(dispatcher):
    result = dispatcher.start(SYMBOL, "broken_bot")
    assert result["ok"] is False
    assert result["error"] == "bot exited at start"
    text = "\n".join(result["screen_text"])
    assert "ValueError: конфиг сломан" in text
    assert "бот стартовал" in text
    assert "\x1b" not in text and "\r" not in text


@needs_screen
def test_busy_window_refused(dispatcher):
    session, _ = dispatcher.keeper.session(SESSION)
    number, _ = dispatcher.keeper.window(session, "good_bot")
    dispatcher.keeper.type(session, number, "sleep 30")
    time.sleep(0.5)

    result = dispatcher.start(SYMBOL, "good_bot")
    assert result == {"ok": False, "error": "screen window busy", "screen": f"{SESSION} / good_bot"}
    assert dispatcher.scout.pids(f"{SYMBOL}/good_bot.yaml") == []


def window_shells(session: str) -> dict[str, str]:
    # pid bash окон сессии -> WINDOW в его окружении
    scout = ProcessScout()
    server_pid = int(session.split(".", 1)[0])
    return {pid: scout.environ(pid).get("WINDOW") for pid in scout.children(server_pid)}


@needs_screen
def test_same_window_variable_in_all_windows(dispatcher):
    # Как на сервере: окна, открытые командой screen из окна 0, наследуют WINDOW=0.
    # Занятое чужое окно с тем же WINDOW не должно мешать запуску в окне бота
    session, _ = dispatcher.keeper.session(SESSION)
    screen("-S", session, "-X", "screen", "-t", "hedge_3", "env", "WINDOW=0", "/bin/bash")
    time.sleep(0.5)
    screen("-S", session, "-p", "hedge_3", "-X", "stuff", "sleep 30\n")
    screen("-S", session, "-X", "screen", "-t", "good_bot", "env", "WINDOW=0", "TB_BOT_WINDOW=good_bot", "/bin/bash")
    time.sleep(0.5)
    assert set(window_shells(session).values()) == {"0"}

    result = dispatcher.start(SYMBOL, "good_bot")
    assert result["ok"] is True, result
    shell, _ = dispatcher.keeper.shell(session, "good_bot")
    assert dispatcher.scout.children(shell) == [result["pid"]]


@needs_screen
def test_foreign_window_refused(dispatcher):
    # Окно с именем бота открыто руками (без метки): сервер в него не печатает
    session, _ = dispatcher.keeper.session(SESSION)
    screen("-S", session, "-X", "screen", "-t", "good_bot")
    time.sleep(0.5)

    result = dispatcher.start(SYMBOL, "good_bot")
    assert result == {"ok": False, "error": "screen window not ours", "screen": f"{SESSION} / good_bot"}
    assert dispatcher.scout.pids(f"{SYMBOL}/good_bot.yaml") == []
    number, _ = dispatcher.keeper.window(session, "good_bot")
    assert number is not None


@needs_screen
def test_two_windows_same_title_refused(dispatcher):
    session, _ = dispatcher.keeper.session(SESSION)
    for _ in range(2):
        screen("-S", session, "-X", "screen", "-t", "good_bot", "env", "TB_BOT_WINDOW=good_bot", "/bin/bash")
    time.sleep(0.5)

    result = dispatcher.start(SYMBOL, "good_bot")
    assert result == {"ok": False, "error": "screen window ambiguous", "screen": f"{SESSION} / good_bot"}
    assert dispatcher.scout.pids(f"{SYMBOL}/good_bot.yaml") == []


@needs_screen
def test_ambiguous_session_refused(dispatcher):
    screen("-dmS", SESSION)
    screen("-dmS", SESSION)
    time.sleep(0.5)
    result = dispatcher.start(SYMBOL, "good_bot")
    assert result["error"] == "screen session ambiguous"


@needs_screen
def test_stop_timeout_does_not_kill(dispatcher):
    assert dispatcher.start(SYMBOL, "stubborn_bot")["ok"] is True
    result = dispatcher.stop(SYMBOL, "stubborn_bot")
    assert result["ok"] is False
    assert result["error"] == "bot still running"
    # Не убит: решает человек
    assert dispatcher.scout.pids(f"{SYMBOL}/stubborn_bot.yaml") == [result["pid"]]


@needs_screen
def test_while_stopped(dispatcher):
    assert dispatcher.while_stopped(SYMBOL, "good_bot", lambda: {"ok": True}) == {"ok": True}
    dispatcher.start(SYMBOL, "good_bot")
    assert dispatcher.while_stopped(SYMBOL, "good_bot", lambda: {"ok": True}) == {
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
