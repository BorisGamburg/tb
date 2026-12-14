import os
import re
import subprocess
import time
from pathlib import Path

from api_server.process_scout import ProcessScout

APPEAR_WAIT_SEC = 3
POLL_SEC = 0.1
COMMAND_TIMEOUT_SEC = 5

# Метка в окружении bash окна, которое открыл сервер: имя окна (бота).
# Номер окна (WINDOW) для поиска не годится: окно, открытое командой screen
# из другого окна, наследует его WINDOW, и у разных окон он бывает одинаковый
MARK = "TB_BOT_WINDOW"
SHELL = "/bin/bash"

# Строка списка "screen -ls": "\t3645036.aria\t(10/23/2026 05:01:05 PM)\t(Detached)"
SESSION_LINE = re.compile(r"^\s+(\d+)\.(\S+)\s")

# Управляющие коды терминала: цвета и курсор (CSI), заголовки (OSC), прочие ESC
TERMINAL_CODES = re.compile(
    r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][0-9A-Za-z]|\x1b[=>78]"
)


class ScreenKeeper:
    """
    Смотритель screen: находит и создает сессии и окна screen, печатает
    команду в bash окна, записывает вывод окна. Окно ищется по имени (title),
    его bash - по метке TB_BOT_WINDOW=<имя окна> в окружении.
    Ожидаемые ситуации - через код возврата: (результат, None) или (None, "проблема").
    """

    def __init__(self, scout: ProcessScout, screen: str = "screen"):
        self.scout = scout
        self.screen = screen

    # Сессия по имени ("aria"), если нет - создается. Ответ: "3645036.aria"
    def session(self, name: str) -> tuple[str | None, str | None]:
        found = self._sessions(name)
        if not found:
            self._run("-dmS", name)
            found = self._wait(lambda: self._sessions(name))
            if not found:
                return None, "screen session not created"
        if len(found) >= 2:
            # Какая из одноименных сессий нужна - решает человек
            return None, "screen session ambiguous"
        return found[0], None

    # Номер окна с этим именем, если нет - создается: bash с меткой имени окна
    def window(self, session: str, title: str) -> tuple[int | None, str | None]:
        if self._window_count(session, title) >= 2:
            # В какое из одноименных окон печатать - решает человек
            return None, "screen window ambiguous"
        number = self._window_number(session, title)
        if number is None:
            # env кладет метку и заменяет себя на bash: у bash тот же pid и метка в окружении
            self._run("-S", session, "-X", "screen", "-t", title, "env", f"{MARK}={title}", SHELL)
            number = self._wait(lambda: self._window_number(session, title))
            if number is None:
                return None, "screen window not created"
        return number, None

    # Процесс оболочки (bash) окна: потомок сервера screen с меткой имени окна.
    # Окно с таким именем открыто не сервером (метки нет) - отказ: печатать некуда
    def shell(self, session: str, title: str) -> tuple[int | None, str | None]:
        server_pid = int(session.split(".", 1)[0])

        def find() -> list[int]:
            return [
                pid for pid in self.scout.children(server_pid)
                if self.scout.environ(pid).get(MARK) == title
            ]

        found = self._wait(find)
        if not found:
            return None, "screen window not ours"
        if len(found) >= 2:
            return None, "screen window ambiguous"
        return found[0], None

    # В окне что-то выполняется: у оболочки есть потомки
    def busy(self, shell_pid: int) -> bool:
        return bool(self.scout.children(shell_pid))

    # Напечатать строку в окно и нажать Enter, как человек
    def type(self, session: str, number: int, line: str) -> None:
        self._run("-S", session, "-p", str(number), "-X", "stuff", line + "\n")

    # Записывать вывод окна в файл (как есть, в UTF-8). Снимок окна (hardcopy)
    # в screen 4 портит кириллицу, поэтому пишем вывод только на время запуска
    def record_on(self, session: str, number: int, file: Path) -> None:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.unlink(missing_ok=True)
        self._run("-S", session, "-X", "logfile", str(file))
        self._run("-S", session, "-X", "logfile", "flush", "1")
        self._run("-S", session, "-p", str(number), "-X", "log", "on")

    def record_off(self, session: str, number: int) -> None:
        self._run("-S", session, "-p", str(number), "-X", "log", "off")

    # Записанный вывод окна строками, без управляющих кодов терминала
    @staticmethod
    def read_record(file: Path) -> list[str]:
        try:
            raw = file.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return []

        lines = []
        for line in TERMINAL_CODES.sub("", raw).split("\n"):
            # \r - возврат каретки: на экране остается последнее написанное
            parts = [part for part in line.split("\r") if part.strip()]
            lines.append(parts[-1].rstrip() if parts else "")
        while lines and not lines[-1]:
            lines.pop()
        return lines

    def _sessions(self, name: str) -> list[str]:
        output = self._run("-ls").stdout
        return [
            f"{m.group(1)}.{m.group(2)}"
            for m in map(SESSION_LINE.match, output.splitlines())
            if m and m.group(2) == name
        ]

    def _window_number(self, session: str, title: str) -> int | None:
        # Ответ: "1 (aria_pyr_max_sell)"; окна нет - код возврата не 0
        result = self._run("-S", session, "-p", title, "-Q", "number")
        match = re.match(r"(\d+) \((.*)\)$", result.stdout.strip())
        if result.returncode != 0 or match is None or match.group(2) != title:
            return None
        return int(match.group(1))

    def _window_count(self, session: str, title: str) -> int:
        # Ответ: "0*$ aria_pyr_max_sell  2$ grid_mtf_sell_2  3-$ hedge_3"
        output = self._run("-S", session, "-Q", "windows").stdout
        return len(re.findall(r"(?:^|  )\d+\S*\s" + re.escape(title) + r"(?=  |$)", output.strip()))

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        # Без STY/WINDOW api_server: команды адресуются только через -S
        env = {k: v for k, v in os.environ.items() if k not in ("STY", "WINDOW")}
        return subprocess.run(
            [self.screen, *args],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT_SEC,
        )

    @staticmethod
    def _wait(probe):
        deadline = time.monotonic() + APPEAR_WAIT_SEC
        while True:
            result = probe()
            # Окно номер 0 - тоже находка
            if result or result == 0 or time.monotonic() >= deadline:
                return result
            time.sleep(POLL_SEC)
