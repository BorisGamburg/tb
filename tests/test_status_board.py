"""
Табло бота (живая строка в файл) и Зритель api_server, который его читает.
"""
import json
import logging
import os
import sys
from pathlib import Path

from rich.text import Text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from action_processor.status_board import StatusBoard
from action_resolver.grid_mtf_strategy.status_line import StatusLine
from api_server.spectator import Spectator

logger = logging.getLogger(__name__)


def test_plain_string_is_one_segment():
    assert StatusBoard.split("BID/ASK: 1 — 2 | MODE: 🟢 PROFIT") == [
        {"text": "BID/ASK: 1 — 2 | MODE: 🟢 PROFIT", "style": ""}
    ]


def test_empty_status_gives_nothing():
    assert StatusBoard.split("") == []
    assert StatusBoard.split("   ") == []
    assert StatusBoard.split(None) == []
    assert StatusBoard.split(Text()) == []


def test_rich_text_keeps_styles_and_text():
    text = Text()
    text.append("BID ", style="cyan")
    text.append("plain")
    text.append(" ⬤ ", style="bold green")
    inner = Text()
    inner.append("\nEXIT ", style="cyan")
    inner.append("N/A", style="dim")
    text.append(inner)

    segments = StatusBoard.split(text)

    assert "".join(s["text"] for s in segments) == text.plain
    assert segments == [
        {"text": "BID ", "style": "cyan"},
        {"text": "plain", "style": ""},
        {"text": " ⬤ ", "style": "bold green"},
        {"text": "\nEXIT ", "style": "cyan"},
        {"text": "N/A", "style": "dim"},
    ]


def test_real_grid_mtf_status_line():
    text = StatusLine(side="Sell").build(bid=0.1, ask=0.2)
    segments = StatusBoard.split(text)
    assert "".join(s["text"] for s in segments) == text.plain
    assert {"text": "N/A", "style": "dim"} in segments


def test_show_writes_and_spectator_reads(tmp_path):
    board = StatusBoard(tmp_path / "SYM" / "bot_a.json", logger)
    board.show(Text("hello", style="red"))

    files = sorted(p.name for p in (tmp_path / "SYM").iterdir())
    assert files == ["bot_a.json"]  # временного файла не осталось

    result = Spectator(tmp_path).look("SYM", "bot_a")
    assert result["segments"] == [{"text": "hello", "style": "red"}]
    assert result["age_sec"] <= 1
    assert result["updated"]


def test_empty_status_keeps_previous(tmp_path):
    board = StatusBoard(tmp_path / "SYM" / "bot_a.json", logger)
    board.show("first")
    board.show("")
    result = Spectator(tmp_path).look("SYM", "bot_a")
    assert result["segments"] == [{"text": "first", "style": ""}]


def test_spectator_age_from_file_time(tmp_path):
    board = StatusBoard(tmp_path / "SYM" / "bot_a.json", logger)
    board.show("x")
    old = os.path.getmtime(board.status_file) - 100
    os.utime(board.status_file, (old, old))
    assert Spectator(tmp_path).look("SYM", "bot_a")["age_sec"] >= 99


def test_spectator_missing_board(tmp_path):
    assert Spectator(tmp_path).look("SYM", "nobody") is None


def test_write_failure_does_not_raise(tmp_path, caplog):
    # Каталог SYM занят обычным файлом - записать табло нельзя
    (tmp_path / "SYM").write_text("not a dir")
    board = StatusBoard(tmp_path / "SYM" / "bot_a.json", logger)

    with caplog.at_level(logging.WARNING):
        board.show("one")
        board.show("two")

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert board.write_failed
