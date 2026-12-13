import time
from datetime import datetime
from pathlib import Path

import yaml

READ_ATTEMPTS = 5
RETRY_PAUSE_SEC = 0.1
STABLE_PAUSE_SEC = 0.05


class Librarian:
    """
    Библиотекарь: выдает текст YAML-конфига бота с Полки (data/config).
    Бот перезаписывает свой конфиг на месте (сначала очищает, потом пишет),
    поэтому в неудачный момент можно прочитать пустой или недописанный файл.
    Поэтому файл читается дважды с короткой паузой: целым считается только
    неизменившийся, непустой и разбираемый YAML. Иначе перечитываем через паузу.
    Только читает.
    """

    def __init__(self, config_dir: Path):
        self.config_dir = config_dir

    # None - так и не удалось прочитать целый файл
    def read(self, symbol: str, bot: str) -> dict | None:
        config_file = self.config_dir / symbol / f"{bot}.yaml"

        for attempt in range(READ_ATTEMPTS):
            if attempt > 0:
                time.sleep(RETRY_PAUSE_SEC)

            result = self._read_once(config_file)
            if result is not None:
                return result

        return None

    @staticmethod
    def _read_once(config_file: Path) -> dict | None:
        try:
            stamp = config_file.stat().st_mtime_ns
            text = config_file.read_text(encoding="utf-8", errors="replace")
            time.sleep(STABLE_PAUSE_SEC)
            text_again = config_file.read_text(encoding="utf-8", errors="replace")
            stamp_again = config_file.stat().st_mtime_ns
        except FileNotFoundError:
            return None

        # Пока бот пишет, файл меняется: обрезанный по строке YAML тоже разбирается,
        # поэтому одной проверки разбора мало
        if stamp != stamp_again or text != text_again or not Librarian._is_whole(text):
            return None

        return {
            "text": text,
            "modified": datetime.fromtimestamp(stamp / 1e9).isoformat(timespec="seconds"),
        }

    # Целый файл: не пустой и разбирается как YAML-словарь
    @staticmethod
    def _is_whole(text: str) -> bool:
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError:
            return False
        return isinstance(data, dict) and len(data) > 0
