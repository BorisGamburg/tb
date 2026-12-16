from datetime import date
from pathlib import PurePosixPath

import yaml

from api_server.config_shelf import ConfigShelf
from api_server.librarian import Librarian

HEDGE_STRATEGY = "hedge_3"


class Timekeeper:
    """
    Хранитель даты: с какого дня считать лоты символа. Берёт cashflow_since
    из конфига Hedge 3 этого символа (на эту дату обе позиции нулевые).
    Свою дату не придумывает: нет Hedge 3 или даты разные - отказ с причиной.
    """

    def __init__(self, shelf: ConfigShelf, librarian: Librarian):
        self.shelf = shelf
        self.librarian = librarian

    # ("YYYY-MM-DD", None) или (None, причина)
    def since(self, symbol: str) -> tuple[str | None, str | None]:
        dates = {}  # бот -> дата
        for config in self.shelf.bot_configs(symbol) or []:
            bot = PurePosixPath(config).stem
            page = self.librarian.read(symbol, bot)
            if page is None:
                # Без этого конфига нельзя сказать, одна ли дата
                return None, f"config {bot} is unreadable, try again"

            data = yaml.safe_load(page["text"])
            if data.get("strategy") != HEDGE_STRATEGY:
                continue

            day = self._as_day(data.get("cashflow_since"))
            if day is None:
                return None, f"config {bot}: no valid cashflow_since"
            dates[bot] = day

        if not dates:
            return None, "no Hedge 3 config for this symbol, start date unknown"
        if len(set(dates.values())) > 1:
            listed = ", ".join(f"{bot}: {day}" for bot, day in dates.items())
            return None, f"Hedge 3 configs have different cashflow_since: {listed}"
        return next(iter(dates.values())), None

    # В YAML дата бывает строкой (так пишет бот) и датой (правка руками без кавычек)
    @staticmethod
    def _as_day(value) -> str | None:
        try:
            return date.fromisoformat(str(value)).isoformat()
        except ValueError:
            return None
