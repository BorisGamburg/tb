from pathlib import PurePosixPath

from api_server.config_shelf import ConfigShelf
from api_server.process_scout import ProcessScout


class BotRoster:
    """
    Перекличка: сводит Полку (какие боты есть) и Следопыта
    (сколько процессов у каждого) в ответы API.
    """

    def __init__(self, shelf: ConfigShelf, scout: ProcessScout):
        self.shelf = shelf
        self.scout = scout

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
            }
            for config in configs
        ]

    # Сколько процессов у бота. None - такого символа или бота нет
    def processes(self, symbol: str, bot: str) -> int | None:
        if not self.shelf.has_bot(symbol, bot):
            return None
        return self.scout.count_by_config()[f"{symbol}/{bot}.yaml"]
