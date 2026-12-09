"""Подписка тикера: подписаться (с повторами) и отписаться.

ЧЕРНОВИК новой модели тикеров (proxy_server/tickers/ticker_model.md).

Состояний нет: кто и когда подписывает или отписывает, решает тикер.
Здесь только как это делается.

От WebSocketManager нужно только:
  subscribe(symbol)   - отправить подписку: True - отправлена, False - нельзя
                        сейчас (сокета нет, не подключён, меняют) - штатно;
  unsubscribe(symbol) - отписать: True - подтверждено, False - подтверждения
                        не дождались за 5 с (считаем отписанным);
  has_subscription(symbol) - есть ли сейчас подписка на symbol.
Исключение из WebSocketManager - настоящая ошибка, здесь не ловится.
Данные по подписке WebSocketManager кладёт через пул в TickerData тикера:
по ним здесь и видно, что подписка заработала.
"""
import time

from prog.proxy_server.tickers.ticker_data import TickerData


class TickerSubscription:
    ATTEMPTS = 3                # попыток подписки
    FIRST_DATA_TIMEOUT = 5.0    # сколько ждём первые данные после подписки, с
    RETRY_PAUSE = 1.0           # пауза, если подписка отказала сразу, с

    def __init__(self, symbol: str, data: TickerData, websocket_manager, logger):
        self.symbol = symbol
        self.data = data
        self.websocket_manager = websocket_manager
        self.logger = logger

    def subscribe(self) -> bool:
        """До ATTEMPTS попыток: отправить подписку и дождаться первых данных.
        Между попытками - отписаться. True - подписан. False - не вышло
        (неудачная подписка уже убрана)."""
        for attempt in range(1, self.ATTEMPTS + 1):
            started = time.time()
            if not self.websocket_manager.subscribe(self.symbol):
                self.logger.warning(
                    f"[TICKER] {self.symbol}: попытка "
                    f"{attempt}/{self.ATTEMPTS}: подписку сейчас не отправить"
                )
                time.sleep(self.RETRY_PAUSE)
                continue

            if self._wait_first_data(started):
                self.logger.info(f"[TICKER] {self.symbol}: подписан")
                return True

            self.logger.warning(
                f"[TICKER] {self.symbol}: попытка {attempt}/{self.ATTEMPTS}: "
                f"нет данных за {self.FIRST_DATA_TIMEOUT:g} с"
            )
            # Перед следующей попыткой - убрать неудачную подписку
            self.unsubscribe()

        # Все попытки неудачны: убрать то, что могло остаться
        self.unsubscribe()
        return False

    def unsubscribe(self) -> None:
        """Отписать. Не подтвердили - только в лог: считаем, что отписались."""
        if not self.websocket_manager.unsubscribe(self.symbol):
            self.logger.warning(
                f"[TICKER] {self.symbol}: отписка не подтверждена - "
                f"считаем отписанным"
            )

    def is_active(self) -> bool:
        """Подписка сейчас есть. Нет - её сняли: заменили feed или кто-то
        отписал символ."""
        return self.websocket_manager.has_subscription(self.symbol)

    def _wait_first_data(self, started: float) -> bool:
        deadline = started + self.FIRST_DATA_TIMEOUT
        while time.time() < deadline:
            if self.data.arrived_since(started):
                return True
            time.sleep(0.01)
        return False
