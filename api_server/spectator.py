import json
import time
from pathlib import Path


class Spectator:
    """
    Зритель: смотрит на табло бота data/status/<СИМВОЛ>/<бот>.json.
    Бот пишет табло атомарно, поэтому файл читается целиком за раз.
    Возраст табло считается здесь по времени файла: часы клиента
    могут не совпадать с часами сервера. Только читает.
    """

    def __init__(self, status_dir: Path):
        self.status_dir = status_dir

    # None - табло нет (бот на старом коде или ни разу не запускался)
    def look(self, symbol: str, bot: str) -> dict | None:
        status_file = self.status_dir / symbol / f"{bot}.json"
        try:
            text = status_file.read_text(encoding="utf-8")
            modified = status_file.stat().st_mtime
        except FileNotFoundError:
            return None

        board = json.loads(text)
        return {
            "updated": board["updated"],
            "age_sec": max(0, round(time.time() - modified)),
            "segments": board["segments"],
        }
