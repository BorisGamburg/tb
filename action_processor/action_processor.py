import json
import socket
import threading
from typing import Any
from action_processor.state.state import State 
import time
import zmq
from action_processor.bootstrap import AppContext
from rich.live import Live
from rich.text import Text
from action_processor.notifier import Notifier
from action_resolver.strategy_factory import StrategyFactory
from action_processor.action_service import ActionService
from action_processor.external_command_processor import ExternalCommandProcessor
from action_processor.level_welder import LevelWelder
from action_processor.review_marker import ReviewMarker
from action_processor.process_result import ProcessResult
from action_processor.status_board import StatusBoard
from action_resolver.resolve_result import ResolveResult


class ActionProcessor:
    # Явное объявление типов для IDE и линтеров
    state_store: State
    strategy: Any

    def __init__(
        self,
        app_ctx: AppContext,
    ):
        # 1. Базовая конфигурация
        self.shutdown_event = threading.Event()
        self.iteration = 0
        self.app_ctx = app_ctx
        self.logger = app_ctx.logger
        self.proxy_driver = app_ctx.proxy_driver
        self.config_file_path = app_ctx.config_file
        self.telegram = app_ctx.telegram

        # 2. Инициализация стратегии и состояния
        self.state_store, self.strategy, self.trading_info = StrategyFactory.initialize(
            config_file=self.config_file_path,
            app_ctx=self.app_ctx,
        )        

        # 3. Инициализация модуля для execution и accounting
        self.action_service = ActionService(
            app_ctx=self.app_ctx,
            state_store=self.state_store,
            trading_info=self.trading_info,
        )

        # Инициализация модуля для обработки внешних команд
        self.external_command_processor = ExternalCommandProcessor(
            symbol=self.state_store.data.symbol,
            side=self.state_store.data.side,
            action_service=self.action_service,
            level_welder=LevelWelder(
                state_store=self.state_store,
                logger=self.logger,
            ),
            review_marker=ReviewMarker(
                state_store=self.state_store,
                logger=self.logger,
            ),
            logger=self.logger,
        )   

        # 4. Инициализация ZMQ сервера для внешних команд
        self._initialize_external_server()

        # 6. Инициализация Notifier
        self.notifier = Notifier(
            logger=self.logger,
            telegram=self.telegram,
            state_store=self.state_store,
        )
        self.app_ctx.notifier = self.notifier

        # 7. Табло: живая строка в файл data/status/<СИМВОЛ>/<бот>.json для клиента
        self.status_board = StatusBoard(
            status_file=(
                self.app_ctx.dir_ctx.status_dir
                / self.config_file_path.parent.name
                / f"{self.config_file_path.stem}.json"
            ),
            logger=self.logger,
        )


    def _get_external_command(self) -> dict | None:
        if not self.zmq_socket.poll(0):
            return None

        raw = self.zmq_socket.recv()
        try:
            command = json.loads(raw)
        except ValueError:
            command = None

        # Кривое сообщение не должно ронять бота: отвечаем отказом и работаем дальше
        if not isinstance(command, dict):
            self.logger.warning(f"Внешняя команда не JSON-объект: {raw[:200]!r}")
            self._send_external_reply(
                {"ok": False, "error": "команда должна быть JSON-объектом"}
            )
            return None

        return command

    def _send_external_reply(self, reply: dict) -> None:
        # REP-сокет обязан ответить на каждую команду: иначе отправитель ждет
        # до таймаута, а сокет не примет следующую команду
        self.zmq_socket.send_json(reply)

    def _get_external_socket_path(self) -> str:
        # Имя конфига уникально, поэтому у каждого бота свой адрес
        return f"/tmp/{self.config_file_path.stem}.sock"

    def _initialize_external_server(self):
        socket_path = self._get_external_socket_path()

        # ZMQ молча забирает занятый адрес себе - тогда команды другому боту
        # пришли бы сюда. Если адрес слушает живой процесс - не стартуем.
        if self._is_socket_listened(socket_path):
            msg = f"Адрес внешних команд {socket_path} занят другим процессом"
            self.logger.error(msg)
            raise RuntimeError(msg)

        self.zmq_context = zmq.Context()
        self.zmq_socket = self.zmq_context.socket(zmq.REP)
        self.zmq_socket.bind(f"ipc://{socket_path}")

    @staticmethod
    def _is_socket_listened(socket_path: str) -> bool:
        # Файл, оставшийся от упавшего процесса, соединение не принимает
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            probe.connect(socket_path)
            return True
        except (FileNotFoundError, ConnectionRefusedError):
            return False
        finally:
            probe.close()

    def stop(self) -> None:
        self.logger.info("Остановка TradeOverBot...")

        # Завершаем работу
        self.shutdown_event.set()

        # Сохраняем состояние при остановке
        self.state_store.save()
             
        self.logger.info("TradeOverBot остановлен.")

    def _on_iteration(self) -> None:
        self.notifier.log_iteration(self.iteration)
        self.notifier.log(
            self.notifier.build_stack_report()
        )   

    def run(self) -> None:
        self.iteration = 1
        self._on_iteration()

        try:
            with Live(
                Text(),
                console=self.app_ctx.console,
                refresh_per_second=10,
                screen=False,
            ) as self.live:
                while not self.shutdown_event.is_set():
                    # Логика цикла
                    resolve_result = self._process_cycle()

                    # Обновляем строку статуса 
                    self.live.update(resolve_result.status)
                    self.status_board.show(resolve_result.status)

                    # Стратегия сообщила о завершении работы
                    if self.strategy.finished:
                        msg = (
                            f"{self.state_store.data.symbol} | "
                            f"{self.state_store.data.side} | "
                            f"Стратегия завершила работу"
                        )
                        self.logger.info(msg)
                        self.telegram.send_telegram_message(msg)
                        break

                    # Sleep, если не отменен
                    time.sleep(
                        self.state_store.data.sleep_interval
                    )

        except KeyboardInterrupt:
            self.logger.info("Остановлено пользователем")

        except Exception as e:
            self.logger.exception(f"Критическая ошибка: {e}")
            self.telegram.send_telegram_message(
                f"{self.state_store.data.symbol} | Ошибка: {e}"
            )

        finally:
            self.stop()

    def _process_cycle(
        self,
    ) -> ResolveResult:
        # 1. Проверяем внешние команды
        external_command, resolve_result = self._process_external_logic()

        # Если внешней команды нет, продолжаем с внутренней логикой
        if external_command is None:
            resolve_result = self._process_internal_logic()

        # 2. Если было выполнено действие, увеличиваем итерацию и вызываем on_iteration
        if resolve_result.executed:
            self.iteration += 1
            self._on_iteration()

        return resolve_result

    def _process_external_logic(
        self,
    ) -> tuple[dict | None, ResolveResult]:
        external_command = self._get_external_command()

        if external_command is None:
            return (
                None,
                ResolveResult(
                    executed=False,
                    status="",
                ),
            )

        # Ответ отправляем всегда, даже если обработка упала
        reply = {"ok": False, "error": "внутренняя ошибка бота"}
        try:
            process_result = self.external_command_processor.process(
                ProcessResult(
                    external_command=external_command,
                    action_command=None,
                    status="",
                    executed=False,
                    signal=False,
                    price=0.0,
                    qty=0.0,
                    fee=0.0,
                )
            )
            reply = process_result.reply or {"ok": process_result.executed}
        finally:
            self._send_external_reply(reply)

        result = ResolveResult(
            executed=process_result.executed,
            status=process_result.status,
        )

        return external_command, result

    def _process_internal_logic(
        self,
    ) -> ResolveResult:
        return self.strategy.resolve()
