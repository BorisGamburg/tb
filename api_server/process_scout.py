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

        for argv in self._all_argv():
            config = self._bot_config(argv)
            if config is not None:
                counts[config] += 1

        return counts

    def _all_argv(self) -> list[list[str]]:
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
                result.append(argv)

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
