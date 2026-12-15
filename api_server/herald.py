import json
import logging
import os
from datetime import datetime
from pathlib import Path

import yaml

from api_server.bot_roster import BotRoster
from api_server.chronicler import Chronicler
from api_server.librarian import Librarian
from api_server.spectator import Spectator

LOG_LINES = 100
# Поле конфига с таким словом в имени - конфиг в витрину не уходит
SECRET_WORDS = ("key", "secret", "token", "password")


class Herald:
    """
    Глашатай: собирает снимок работающих ботов для витрины - строку статуса,
    хвост лога и конфиг каждого - и пишет его в один JSON-файл. Наружу
    файл отвозит кто-то другой; к серверу никто не подключается.
    Только читает: ботам ничего не шлет и их файлы не трогает.
    """

    def __init__(
        self,
        roster: BotRoster,
        chronicler: Chronicler,
        librarian: Librarian,
        spectator: Spectator,
        logger: logging.Logger,
    ):
        self.roster = roster
        self.chronicler = chronicler
        self.librarian = librarian
        self.spectator = spectator
        self.logger = logger
        # О каждом поле-секрете предупреждаем один раз, а не каждые 10 с
        self._warned: set[tuple[str, str]] = set()

    # Снимок: только символы, где работает хотя бы один бот, и только работающие боты
    def snapshot(self) -> dict:
        symbols = []
        for summary in self.roster.symbols():
            symbol = summary["symbol"]
            running = [b for b in self.roster.bots(symbol) or [] if b["processes"] >= 1]
            if running:
                symbols.append({
                    "symbol": symbol,
                    "bots": [self._bot(symbol, b["name"], b["processes"]) for b in running],
                })

        return {
            "generated": datetime.now().isoformat(timespec="seconds"),
            "symbols": symbols,
        }

    # Снимок в файл out. Сначала во временный файл рядом, потом переименование:
    # читатель видит либо старый файл, либо новый целиком
    def publish(self, out: Path) -> dict:
        snapshot = self.snapshot()
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".tmp")
        tmp.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, out)
        return snapshot

    def _bot(self, symbol: str, bot: str, processes: int) -> dict:
        return {
            "name": bot,
            "processes": processes,
            "status": self._part(bot, "status", lambda: self.spectator.look(symbol, bot)),
            "log": self._part(bot, "log", lambda: self.chronicler.tail(symbol, bot, LOG_LINES)),
            "config": self._part(bot, "config", lambda: self._config(symbol, bot)),
        }

    # Часть снимка бота. Сбой в одной части (битый файл) не роняет весь снимок: null
    def _part(self, bot: str, what: str, read):
        try:
            return read()
        except Exception:
            self.logger.exception(f"[HERALD] {bot}: {what} не прочитан")
            return None

    def _config(self, symbol: str, bot: str) -> dict | None:
        config = self.librarian.read(symbol, bot)
        if config is None:
            return None

        field = self.secret_field(config["text"])
        if field is not None:
            if (bot, field) not in self._warned:
                self._warned.add((bot, field))
                self.logger.warning(
                    f"[HERALD] {symbol}/{bot}: поле «{field}» похоже на секрет - конфиг в витрину не отправлен"
                )
            return None

        return config

    # Имя первого поля, похожего на секрет (по имени, не по значению). None - таких нет
    @staticmethod
    def secret_field(text: str) -> str | None:
        def walk(node) -> str | None:
            if isinstance(node, dict):
                for name, value in node.items():
                    if any(word in str(name).lower() for word in SECRET_WORDS):
                        return str(name)
                    found = walk(value)
                    if found is not None:
                        return found
            elif isinstance(node, list):
                for item in node:
                    found = walk(item)
                    if found is not None:
                        return found
            return None

        return walk(yaml.safe_load(text))
