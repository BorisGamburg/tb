import os
from collections import Counter
from pathlib import Path

BOT_SCRIPT = "start_act_proc.py"


class ProcessScout:
    """
    Следопыт: обходит /proc и считает, сколько процессов ботов
    запущено с каждым --config. Только читает.
    """

    def __init__(self, proc_dir: Path = Path("/proc")):
        self.proc_dir = proc_dir

    # {"ARIAUSDT/aria_hedge_3.yaml": 1, ...}
    def count_by_config(self) -> Counter[str]:
        counts: Counter[str] = Counter()

        for _, argv in self._all_processes():
            config = self._bot_config(argv)
            if config is not None:
                counts[config] += 1

        return counts

    # Номера процессов бота с этим --config ("ARIAUSDT/aria_hedge_3.yaml")
    def pids(self, config: str) -> list[int]:
        return [
            pid
            for pid, argv in self._all_processes()
            if self._bot_config(argv) == config
        ]

    # Процесс еще есть. Зомби (завершился, но родитель не забрал код) - уже нет
    def is_alive(self, pid: int) -> bool:
        try:
            stat = (self.proc_dir / str(pid) / "stat").read_text()
        except OSError:
            return False
        # Формат: "pid (имя) S ...", имя может содержать пробелы и скобки
        return stat[stat.rfind(")") + 2:][:1] != "Z"

    # Прямые потомки процесса: по ним видно, занят ли bash в окне screen
    def children(self, pid: int) -> list[int]:
        result = []
        for entry in self.proc_dir.iterdir():
            if entry.name.isdigit() and self._parent(entry) == pid:
                result.append(int(entry.name))
        return result

    # Переменные окружения процесса; пусто - процесса нет или нет доступа
    def environ(self, pid: int) -> dict[str, str]:
        try:
            raw = (self.proc_dir / str(pid) / "environ").read_bytes()
        except OSError:
            return {}
        result = {}
        for part in raw.split(b"\0"):
            key, sep, value = part.decode(errors="replace").partition("=")
            if sep:
                result[key] = value
        return result

    @staticmethod
    def _parent(entry: Path) -> int | None:
        try:
            stat = (entry / "stat").read_text()
        except OSError:
            return None
        # "pid (имя) S ppid ...": имя может содержать пробелы и скобки
        return int(stat[stat.rfind(")") + 2:].split()[1])

    def _all_processes(self) -> list[tuple[int, list[str]]]:
        result = []

        for entry in self.proc_dir.iterdir():
            if not entry.name.isdigit():
                continue

            try:
                raw = (entry / "cmdline").read_bytes()
            except OSError:
                # Процесс завершился, пока мы его читали, или нет доступа
                continue

            argv = [part.decode(errors="replace") for part in raw.split(b"\0") if part]
            if argv:
                result.append((int(entry.name), argv))

        return result

    # Значение --config, если это процесс бота, иначе None
    @staticmethod
    def _bot_config(argv: list[str]) -> str | None:
        if not any(os.path.basename(arg) == BOT_SCRIPT for arg in argv):
            return None

        for i, arg in enumerate(argv):
            if arg == "--config" and i + 1 < len(argv):
                return os.path.normpath(argv[i + 1])
            if arg.startswith("--config="):
                return os.path.normpath(arg.removeprefix("--config="))

        return None
