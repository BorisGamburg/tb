import os
import signal
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from api_server.process_scout import BOT_SCRIPT, ProcessScout

STOP_WAIT_SEC = 30
START_CHECK_SEC = 5
POLL_SEC = 0.2
STDERR_TAIL_LINES = 40


class Dispatcher:
    """
    Диспетчер: запускает и останавливает ботов вместо screen.

    Запуск - отдельный процесс в своей сессии (setsid): Ctrl+C или перезапуск
    api_server его не задевает. Обычный вывод выбрасываем (лог бот пишет сам),
    вывод ошибок - в data/log/<СИМВОЛ>/<бот>.err, там видно падение при старте.

    Остановка - SIGINT, то же, что Ctrl+C: бот сохраняет состояние.
    Принудительно (kill -9) не убиваем никогда.

    Ожидаемые отказы возвращаются как {"ok": False, "error": ...}.
    """

    def __init__(
        self,
        scout: ProcessScout,
        prog_dir: Path,
        python: str,
        log_dir: Path,
        logger,
        bot_script: str = BOT_SCRIPT,
        stop_wait_sec: float = STOP_WAIT_SEC,
        start_check_sec: float = START_CHECK_SEC,
    ):
        self.scout = scout
        self.prog_dir = prog_dir
        self.python = python
        self.log_dir = log_dir
        self.logger = logger
        self.bot_script = bot_script
        self.stop_wait_sec = stop_wait_sec
        self.start_check_sec = start_check_sec
        # Одно действие за раз: два быстрых клика не запустят двух ботов
        self.lock = threading.Lock()

    def start(self, symbol: str, bot: str) -> dict:
        with self.lock:
            return self._start(symbol, bot)

    def stop(self, symbol: str, bot: str) -> dict:
        with self.lock:
            return self._stop(symbol, bot)

    # Действие, пока бот гарантированно остановлен: запуск ждет, пока оно не закончится
    def while_stopped(self, symbol: str, bot: str, action) -> dict:
        with self.lock:
            config = f"{symbol}/{bot}.yaml"
            if self.scout.pids(config):
                return {"ok": False, "error": "bot running"}
            return action()

    def _start(self, symbol: str, bot: str) -> dict:
        config = f"{symbol}/{bot}.yaml"
        running = len(self.scout.pids(config))
        if running == 1:
            return self._refuse(config, "start", "bot already running")
        if running >= 2:
            return self._refuse(config, "start", "bot duplicated")

        err_file = self.log_dir / symbol / f"{bot}.err"
        err_file.parent.mkdir(parents=True, exist_ok=True)

        with err_file.open("w", encoding="utf-8") as err:
            process = subprocess.Popen(
                [self.python, self.bot_script, "--config", config],
                cwd=self.prog_dir,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=err,
                start_new_session=True,
            )

        # Забираем код завершения, иначе завершившийся бот висит зомби
        waiter = threading.Thread(target=process.wait, daemon=True)
        waiter.start()

        # Бот, упавший на старте (например, ошибка в конфиге), завершается сразу
        waiter.join(self.start_check_sec)
        if not waiter.is_alive():
            self.logger.warning(
                f"START {config}: бот завершился при старте, код {process.returncode}"
            )
            return {
                "ok": False,
                "error": "bot exited at start",
                "exit_code": process.returncode,
                "stderr": self._tail(err_file),
            }

        self.logger.info(f"START {config}: запущен, pid {process.pid}")
        return {"ok": True, "pid": process.pid}

    def _stop(self, symbol: str, bot: str) -> dict:
        config = f"{symbol}/{bot}.yaml"
        pids = self.scout.pids(config)
        if not pids:
            return self._refuse(config, "stop", "bot not running")
        if len(pids) >= 2:
            # Какой из двух останавливать - решает человек
            return self._refuse(config, "stop", "bot duplicated")

        pid = pids[0]
        try:
            os.kill(pid, signal.SIGINT)
        except ProcessLookupError:
            self.logger.info(f"STOP {config}: pid {pid} уже завершился")
            return {"ok": True}

        deadline = time.monotonic() + self.stop_wait_sec
        while time.monotonic() < deadline:
            if not self.scout.is_alive(pid):
                self.logger.info(f"STOP {config}: остановлен, pid {pid}")
                return {"ok": True}
            time.sleep(POLL_SEC)

        self.logger.warning(
            f"STOP {config}: pid {pid} не завершился за {self.stop_wait_sec:g} с"
        )
        return {"ok": False, "error": "bot still running", "pid": pid}

    def _refuse(self, config: str, action: str, error: str) -> dict:
        self.logger.info(f"{action.upper()} {config}: отказ - {error}")
        return {"ok": False, "error": error}

    @staticmethod
    def _tail(file: Path) -> list[str]:
        try:
            with file.open(encoding="utf-8", errors="replace") as f:
                return list(deque((line.rstrip("\n") for line in f), STDERR_TAIL_LINES))
        except OSError:
            return []
