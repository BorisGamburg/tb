import os
import shlex
import signal
import threading
import time
from pathlib import Path

from api_server.process_scout import BOT_SCRIPT, ProcessScout
from api_server.screen_keeper import ScreenKeeper

STOP_WAIT_SEC = 30
START_CHECK_SEC = 5
POLL_SEC = 0.2
SCREEN_TAIL_LINES = 40


class Dispatcher:
    """
    Диспетчер: запускает и останавливает ботов.

    Запуск - как руками: в сессии screen символа (ARIAUSDT -> aria) в окне
    с именем бота печатается команда запуска. Нет сессии или окна - создаются.
    Бот остается в screen, его можно смотреть и останавливать там же.
    Упал при старте - в ответе вывод окна за время запуска
    (остается в data/log/<СИМВОЛ>/<бот>.start.txt).

    Остановка - SIGINT, то же, что Ctrl+C: бот сохраняет состояние.
    Принудительно (kill -9) не убиваем никогда.

    Ожидаемые отказы возвращаются как {"ok": False, "error": ...}.
    """

    def __init__(
        self,
        scout: ProcessScout,
        keeper: ScreenKeeper,
        prog_dir: Path,
        python: str,
        log_dir: Path,
        logger,
        bot_script: str = BOT_SCRIPT,
        stop_wait_sec: float = STOP_WAIT_SEC,
        start_check_sec: float = START_CHECK_SEC,
    ):
        self.scout = scout
        self.keeper = keeper
        self.prog_dir = prog_dir
        self.python = python
        self.log_dir = log_dir
        self.logger = logger
        self.bot_script = bot_script
        self.stop_wait_sec = stop_wait_sec
        self.start_check_sec = start_check_sec
        # Одно действие за раз: два быстрых клика не запустят двух ботов
        self.lock = threading.Lock()

    # ARIAUSDT -> aria: так названы сессии screen на сервере
    @staticmethod
    def session_name(symbol: str) -> str:
        name = symbol.lower()
        return name.removesuffix("usdt") or name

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

        session_name = self.session_name(symbol)
        place = f"{session_name} / {bot}"

        session, problem = self.keeper.session(session_name)
        if problem:
            return self._refuse(config, "start", problem, place)

        window, problem = self.keeper.window(session, bot)
        if problem:
            return self._refuse(config, "start", problem, place)

        shell = self.keeper.shell(session, window)
        if shell is None:
            return self._refuse(config, "start", "screen window has no shell", place)
        if self.keeper.busy(shell):
            # Там что-то выполняется - напечатанное ушло бы в чужую программу
            return self._refuse(config, "start", "screen window busy", place)

        # Вывод окна на время запуска: если бот упадет, покажем клиенту, что было в окне
        record = self.log_dir / symbol / f"{bot}.start.txt"
        self.keeper.record_on(session, window, record)

        # Как набрал бы человек: стрелка вверх в окне повторит запуск
        self.keeper.type(session, window, (
            f"cd {shlex.quote(str(self.prog_dir))} && "
            f"{shlex.quote(self.python)} {self.bot_script} --config {shlex.quote(config)}"
        ))

        # Бот, упавший на старте (например, ошибка в конфиге), за это время завершится
        time.sleep(self.start_check_sec)
        pids = self.scout.pids(config)
        self.keeper.record_off(session, window)

        if not pids:
            screen_text = self.keeper.read_record(record)
            self.logger.warning(f"START {config}: бот не работает через {self.start_check_sec:g} с после запуска ({place})")
            return {
                "ok": False,
                "error": "bot exited at start",
                "screen": place,
                "screen_text": screen_text[-SCREEN_TAIL_LINES:],
            }

        record.unlink(missing_ok=True)
        self.logger.info(f"START {config}: запущен в screen {place}, pid {pids[0]}")
        return {"ok": True, "pid": pids[0], "screen": place}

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

    def _refuse(self, config: str, action: str, error: str, place: str | None = None) -> dict:
        where = f" ({place})" if place else ""
        self.logger.info(f"{action.upper()} {config}: отказ - {error}{where}")
        result = {"ok": False, "error": error}
        if place:
            result["screen"] = place
        return result
