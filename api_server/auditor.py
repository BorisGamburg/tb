from datetime import datetime, timezone

import yaml

from api_server.librarian import Librarian


class Auditor:
    """
    Ревизор: знает, когда человек последний раз проверил бота - поле
    reviewed_at в его конфиге (пишет бот по команде MARK_REVIEWED, у
    остановленного бота - Переписчик).

    Списки ботов клиент опрашивает каждые несколько секунд, а Библиотекарь
    читает файл с паузой. Поэтому ответ запоминается по времени изменения и
    размеру файла: файл перечитывается, только если изменился.
    Только читает.
    """

    def __init__(self, librarian: Librarian):
        self.librarian = librarian
        self.cache: dict[str, tuple[tuple[int, int], str | None]] = {}

    # Время проверки в ISO 8601 (UTC). None - не проверялся или конфига нет
    def reviewed_at(self, symbol: str, bot: str) -> str | None:
        key = f"{symbol}/{bot}"
        config_file = self.librarian.config_dir / symbol / f"{bot}.yaml"
        try:
            stat = config_file.stat()
        except FileNotFoundError:
            self.cache.pop(key, None)
            return None

        stamp = (stat.st_mtime_ns, stat.st_size)
        cached = self.cache.get(key)
        if cached is not None and cached[0] == stamp:
            return cached[1]

        page = self.librarian.read(symbol, bot)
        if page is None:
            # Бот как раз пишет файл - отдаем прежнее значение, перечитаем позже
            return cached[1] if cached is not None else None

        value = self.parse(page["text"])
        self.cache[key] = (stamp, value)
        return value

    @staticmethod
    def parse(text: str) -> str | None:
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError:
            return None
        if not isinstance(data, dict):
            return None
        return Auditor.normalize(data.get("reviewed_at"))

    # В YAML время бывает строкой (так пишут бот и Переписчик) и датой-временем
    # (правка руками без кавычек). Без зоны - считаем UTC
    @staticmethod
    def normalize(value) -> str | None:
        if isinstance(value, str):
            try:
                value = datetime.fromisoformat(value)
            except ValueError:
                return None
        if not isinstance(value, datetime):
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).replace(microsecond=0).isoformat()
