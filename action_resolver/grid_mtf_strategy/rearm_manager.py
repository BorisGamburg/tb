from dataclasses import dataclass, replace

from services.distance_service import (
    is_distance_ok,
)
from common.trading_info import TradingInfo
from common.market_service import MarketService
from proxy_server.proxy_driver import ProxyDriver
from action_processor.action_service import ActionService
from action_processor.action import Action, ActionCommand
from action_processor.execution.execution_result import ExecutionResult
from action_processor.execution.limit_order_result import LimitOrderStatus


@dataclass
class RearmCheckResult:
    distance_ok: bool
    rsi_ok: bool
    rsi: float
    rsi_threshold: float
    rsi_tf: int

@dataclass
class RearmRSIStatus:
    rsi: float
    rsi_threshold: float
    rsi_tf: int
    rsi_ok: bool    

class RearmMng:
    # Попыток добрать остаток REARM после частичного исполнения
    FILL_REMAINDER_ATTEMPTS = 5
    QTY_EPS = 1e-9

    def __init__(
        self,
        state_store,
        map_mng,
        proxy_driver: ProxyDriver,
        price_service: MarketService,
        logger,
        symbol,
        side,
        trading_info: TradingInfo,
        action_service: ActionService,
        telegram,
    ):
        self.state_store = state_store
        self.telegram = telegram
        self.map_mng = map_mng
        self.proxy_driver = proxy_driver
        self.price_service = price_service
        self.logger = logger
        self.symbol = symbol
        self.side = side
        self.trading_info = trading_info
        self.action_service = action_service

    def _get_rsi_last_closed(
        self,
        tf,
    ):

        data = self.proxy_driver.get_rsi(
            symbol=self.symbol,
            tf=tf,
        )

        return data.get(
            "rsi_last_closed"
        )

    def _is_rearm_distance_ok(
        self,
        chase_price,
        entries,
    ):
        min_distance_ratio = (
            self.state_store.data.min_rearm_distance_pct / 100
        )

        required_distance = (
            chase_price * min_distance_ratio
        )

        distance_ok = is_distance_ok(
            price=chase_price,
            entries=entries,
            required_distance=required_distance,
        )

        return distance_ok    

    def is_rearm_rsi_ok(self, entries):
        status = self.get_rsi_status(entries)

        return status.rsi_ok, status.rsi, status.rsi_threshold, status.rsi_tf

    def get_rsi_status(self, entries=None):
        if entries is None:
            entries = self.state_store.stack_mng.data.entries

        level = len(entries)
        tpl = self.map_mng.get_template_by_level(level)
        rsi_tf = tpl.entry_bb_rearm_rsi_htf
        rsi = self._get_rsi_last_closed(rsi_tf)
        threshold = tpl.rearm_rsi_htf_threshold
        rsi_ok = self._is_rsi_ok(rsi, threshold)

        return RearmRSIStatus(
            rsi=rsi,
            rsi_threshold=threshold,
            rsi_tf=rsi_tf,
            rsi_ok=rsi_ok,
        )

    def check(self):

        entries = self.state_store.stack_mng.data.entries

        market_price = self.price_service.get_active_price(
            self.symbol,
            self.side,
        )

        distance_ok = self._is_rearm_distance_ok(
            market_price,
            entries,
        )

        rsi_ok, rsi, rsi_threshold, rsi_tf = self.is_rearm_rsi_ok(entries)

        return RearmCheckResult(
            distance_ok=distance_ok,
            rsi_ok=rsi_ok,
            rsi=rsi,
            rsi_threshold=rsi_threshold,
            rsi_tf=rsi_tf,
        )

    def _get_qty(self, level: int) -> float:
        """Объём REARM - из шаблона уровня (как у обычного входа), а не из
        закрытого уровня: новый qty_pct действует с первого же REARM."""
        cur_map_elem = self.map_mng.get_template_by_level(level)
        qty_factor = cur_map_elem.qty_pct / 100

        balance = self.proxy_driver.get_balance()
        price = self.proxy_driver.get_last_price(self.symbol)

        qty_in_usd = qty_factor * balance
        qty = qty_in_usd / price

        qty = self.trading_info.get_valid_order_qty(qty)

        if qty <= 0:
            raise RuntimeError(
                f"Invalid REARM qty: {qty} "
                f"(level={level}, qty_factor={qty_factor})"
            )

        return qty        

    def _is_rsi_ok(
        self,
        rsi,
        threshold,
    ):

        if rsi is None:
            raise RuntimeError(
                f"RSI is unavailable: symbol={self.symbol}"
            )

        if self.side == "Sell":
            return rsi >= threshold

        return rsi <= threshold    

    def _build_rearm_action(self, initial_qty: float) -> ActionCommand:
        """initial_qty - объём к открытию (полный REARM или остаток)."""
        qty = self.trading_info.get_valid_order_qty(initial_qty)

        if qty <= 0:
            raise RuntimeError(
                f"Invalid REARM qty: {qty} (initial_qty={initial_qty})"
            )

        return ActionCommand(
            action=Action.OPEN,
            symbol=self.symbol,
            side=self.side,
            qty=qty,
            reason="REARM",
        )

    def _execute_rearm(
        self,
        initial_qty: float
    ) -> ExecutionResult:
        action = self._build_rearm_action(initial_qty=initial_qty)

        return self.action_service.process_action(
            action,
        )

    def _resolve_rearm(
        self,
        level: int
    ) -> tuple[ExecutionResult | None, RearmCheckResult]:
        """level - номер закрытого уровня в стеке (с нуля), он же номер
        шаблона."""
        while True:
            # Проверяем, нужно ли выполнять REARM
            check_result = self.check()

            if not check_result.distance_ok or not check_result.rsi_ok:
                # REARM не нужен -> выходим из цикла
                return None, check_result
            else:
                # REARM нужен -> выполняем его
                exec_result = self._execute_rearm(
                    initial_qty=self._get_qty(level)
                )

                # Проверяем, выполнен ли REARM
                if exec_result.executed:
                    # Исполнен частично -> добираем остаток в этом же цикле
                    exec_result = self._fill_remainder(
                        first_result=exec_result,
                        target_qty=exec_result.action_command.qty,
                    )
                    # REARM выполнен -> выходим из цикла
                    return exec_result, check_result
                else:
                    # REARM не выполнен -> повторно проверяем условия
                    self.logger.warning(
                        "REARM не выполнен, повторная попытка..."
                    )

    def _fill_remainder(
        self,
        first_result: ExecutionResult,
        target_qty: float,
    ) -> ExecutionResult:
        """Добор остатка REARM после частичного исполнения.

        Остаток открывается новыми ордерами (обычный process_action), пока
        он не меньше минимального объёма биржи, попыток не больше
        FILL_REMAINDER_ATTEMPTS и выполняется дистанция min_rearm_distance_pct
        до уровней стека, не считая уже открытых частей этого REARM. RSI
        повторно не проверяется: решение о REARM уже принято.

        Все части сливаются в один уровень (StackMng.merge_multiple_levels).
        Возвращает результат по всему REARM: средняя цена, общий объём и
        комиссия; status PARTIALLY_FILLED, если добрать до конца не удалось.
        """
        stack_mng = self.state_store.stack_mng
        parts = [self._find_opened_level(first_result)]
        results = [first_result]

        def filled_qty():
            return sum(r.qty for r in results)

        for attempt in range(1, self.FILL_REMAINDER_ATTEMPTS + 1):
            remainder = self.trading_info.get_valid_order_qty(
                target_qty - filled_qty()
            )
            if remainder <= self.QTY_EPS:
                break

            # Дистанция до остальных уровней (части этого REARM не считаем)
            other_levels = [
                e for e in stack_mng.data.entries
                if not any(e is part for part in parts)
            ]
            price = self.price_service.get_active_price(self.symbol, self.side)
            if not self._is_rearm_distance_ok(price, other_levels):
                self.logger.warning(
                    f"[REARM] добор остатка остановлен: дистанция "
                    f"| price={price} | remainder={remainder}"
                )
                break

            self.logger.info(
                f"[REARM] добор остатка {remainder} "
                f"| попытка {attempt}/{self.FILL_REMAINDER_ATTEMPTS} "
                f"| открыто {filled_qty()} из {target_qty}"
            )
            exec_result = self._execute_rearm(initial_qty=remainder)
            if not exec_result.executed:
                continue

            parts.append(self._find_opened_level(exec_result))
            results.append(exec_result)

        # Части этого REARM -> один уровень
        if len(parts) > 1:
            stack_mng.merge_multiple_levels(parts)
            self.state_store.save()

        total_qty = filled_qty()
        total_fee = sum(r.fee for r in results)
        avg_price = sum(r.price * r.qty for r in results) / total_qty
        complete = total_qty >= target_qty - self.QTY_EPS

        if len(results) > 1 or not complete:
            self.logger.info(
                f"[REARM] итог: {total_qty} из {target_qty} "
                f"| частей {len(results)} | avg_price={avg_price}"
            )

        if not complete:
            msg = (
                f"{self.symbol} | {self.side} | REARM открыт частично: "
                f"{total_qty} из {target_qty} по {avg_price:.6g}"
            )
            self.logger.warning(f"[REARM] {msg}")
            self.telegram.send_telegram_message(msg)

        return replace(
            first_result,
            price=avg_price,
            qty=total_qty,
            fee=total_fee,
            status=(
                LimitOrderStatus.FILLED if complete
                else LimitOrderStatus.PARTIALLY_FILLED
            ),
        )

    def _find_opened_level(self, exec_result: ExecutionResult):
        """Уровень, который учёт добавил по этому исполнению (последний
        в стеке с той же ценой и объёмом)."""
        for entry in reversed(self.state_store.stack_mng.data.entries):
            if (abs(entry.price - exec_result.price) <= self.QTY_EPS
                    and abs(entry.qty - exec_result.qty) <= self.QTY_EPS):
                return entry
        raise RuntimeError(
            f"REARM: открытый уровень не найден в стеке "
            f"| price={exec_result.price} | qty={exec_result.qty}"
        )
