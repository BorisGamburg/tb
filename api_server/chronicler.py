from datetime import datetime
from pathlib import Path

BLOCK_SIZE = 64 * 1024


class Chronicler:
    """
    Летописец: читает хвост лога бота data/log/<СИМВОЛ>/<бот>.log.
    Файл читается с конца, поэтому скорость не зависит от его размера.
    Только читает.
    """

    def __init__(self, log_dir: Path):
        self.log_dir = log_dir

    # None - лога нет
    def tail(self, symbol: str, bot: str, max_lines: int) -> dict | None:
        log_file = self.log_dir / symbol / f"{bot}.log"
        if not log_file.is_file():
            return None

        stat = log_file.stat()
        return {
            "lines": self._last_lines(log_file, max_lines),
            "size": stat.st_size,
            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        }

    @staticmethod
    def _last_lines(log_file: Path, max_lines: int) -> list[str]:
        with log_file.open("rb") as f:
            f.seek(0, 2)
            position = f.tell()
            data = b""

            # Читаем блоками с конца, пока не наберем max_lines переводов строки
            while position > 0 and data.count(b"\n") <= max_lines:
                step = min(BLOCK_SIZE, position)
                position -= step
                f.seek(position)
                data = f.read(step) + data

        lines = data.decode("utf-8", errors="replace").splitlines()

        # Если начали не с начала файла, первая строка обрезана - выбрасываем
        if position > 0 and lines:
            lines = lines[1:]

        return lines[-max_lines:]
