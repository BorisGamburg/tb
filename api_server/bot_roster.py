from pathlib import PurePosixPath

from api_server.auditor import Auditor
from api_server.config_shelf import ConfigShelf
from api_server.process_scout import ProcessScout


class BotRoster:
    """
    Перекличка: сводит Полку (какие боты есть), Следопыта
    (сколько процессов у каждого) и Ревизора (когда бот проверен)
    в ответы API.
    """

    def __init__(self, shelf: ConfigShelf, scout: ProcessScout, auditor: Auditor | None = None):
        self.shelf = shelf
        self.scout = scout
        self.auditor = auditor

    # None - не проверялся (или Ревизора нет)
    def _reviewed_at(self, config: str) -> str | None:
        if self.auditor is None:
            return None
        path = PurePosixPath(config)
        return self.auditor.reviewed_at(path.parent.name, path.stem)

    def symbols(self) -> list[dict]:
        counts = self.scout.count_by_config()
        result = []

        for symbol in self.shelf.symbols():
            configs = self.shelf.bot_configs(symbol) or []
            processes = [counts[config] for config in configs]
            result.append({
                "symbol": symbol,
                "bots_total": len(configs),
                "bots_running": sum(1 for n in processes if n >= 1),
                "bots_duplicated": sum(1 for n in processes if n >= 2),
                # Время проверки каждого работающего бота (null - не проверялся):
                # что считать давним, решает клиент
                "reviews": [
                    self._reviewed_at(config)
                    for config, n in zip(configs, processes)
                    if n >= 1
                ],
            })

        return result

    # None - такого символа нет
    def bots(self, symbol: str) -> list[dict] | None:
        configs = self.shelf.bot_configs(symbol)
        if configs is None:
            return None

        counts = self.scout.count_by_config()
        return [
            {
                "name": PurePosixPath(config).stem,
                "config": config,
                "processes": counts[config],
                "reviewed_at": self._reviewed_at(config),
            }
            for config in configs
        ]

    # Сколько процессов у бота. None - такого символа или бота нет
    def processes(self, symbol: str, bot: str) -> int | None:
        if not self.shelf.has_bot(symbol, bot):
            return None
        return self.scout.count_by_config()[f"{symbol}/{bot}.yaml"]
