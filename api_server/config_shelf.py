from pathlib import Path


class ConfigShelf:
    """
    Полка с конфигами: папка data/config.
    Символ = подпапка, бот = YAML-файл в подпапке символа.
    Только читает, ничего не создает и не меняет.
    """

    def __init__(self, config_dir: Path):
        self.config_dir = config_dir

    def symbols(self) -> list[str]:
        if not self.config_dir.is_dir():
            return []

        return sorted(
            entry.name
            for entry in self.config_dir.iterdir()
            if entry.is_dir() and not entry.name.startswith(".")
        )

    # Относительные пути конфигов символа, как их передают в --config:
    # "ARIAUSDT/aria_hedge_3.yaml". None - такого символа нет.
    def bot_configs(self, symbol: str) -> list[str] | None:
        if symbol not in self.symbols():
            return None

        symbol_dir = self.config_dir / symbol
        return sorted(
            f"{symbol}/{entry.name}"
            for entry in symbol_dir.iterdir()
            if entry.is_file() and entry.suffix == ".yaml"
        )

    def has_bot(self, symbol: str, bot: str) -> bool:
        configs = self.bot_configs(symbol)
        return configs is not None and f"{symbol}/{bot}.yaml" in configs
