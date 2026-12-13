import os
from datetime import datetime
from pathlib import Path

import yaml
from pydantic import ValidationError

from action_resolver.config_schemas import schema_for


class Scribe:
    """
    Переписчик: записывает правку конфига остановленного бота.
    Пишет, только если:
      - файл не изменился с начала правки (текст совпадает с исходным);
      - новый текст проходит ту же схему стратегии, что и при старте бота.
    Прежняя версия кладется в data/config_backup/<СИМВОЛ>/<бот>_<время>.yaml.
    Запись атомарная: временный файл и переименование.
    Что бот остановлен - проверяет маршрут до вызова.
    Ожидаемые отказы возвращаются как {"ok": False, "error": ...}.
    """

    def __init__(self, config_dir: Path, backup_dir: Path, logger):
        self.config_dir = config_dir
        self.backup_dir = backup_dir
        self.logger = logger

    def write(self, symbol: str, bot: str, original_text: str, new_text: str) -> dict:
        config_file = self.config_dir / symbol / f"{bot}.yaml"
        current_text = config_file.read_text(encoding="utf-8")
        if current_text != original_text:
            return {"ok": False, "error": "config changed"}

        problems = self.check(new_text)
        if problems:
            return {"ok": False, "error": "config invalid", "problems": problems}

        backup_file = (
            self.backup_dir / symbol
            / f"{bot}_{datetime.now().strftime('%Y%m%d-%H%M%S')}.yaml"
        )
        backup_file.parent.mkdir(parents=True, exist_ok=True)
        backup_file.write_text(current_text, encoding="utf-8")

        tmp_file = config_file.with_name(config_file.name + ".tmp")
        tmp_file.write_text(new_text, encoding="utf-8")
        os.replace(tmp_file, config_file)

        self.logger.info(f"CONFIG {symbol}/{bot}.yaml: записан, прежний - {backup_file}")
        return {"ok": True}

    # Список проблем понятным текстом; пустой - конфиг годный
    @staticmethod
    def check(text: str) -> list[str]:
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as e:
            return [f"YAML не разбирается: {e}"]

        if not isinstance(data, dict):
            return ["конфиг должен быть словарем ключ: значение"]

        strategy = data.get("strategy")
        schema = schema_for(strategy) if isinstance(strategy, str) else None
        if schema is None:
            return [f"неизвестная стратегия: {strategy!r}"]

        try:
            schema.model_validate(data)
        except ValidationError as e:
            return [
                f"{'.'.join(str(part) for part in err['loc']) or '(весь конфиг)'}: {err['msg']}"
                for err in e.errors()
            ]

        return []
