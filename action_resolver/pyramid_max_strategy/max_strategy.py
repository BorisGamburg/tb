"""pyramid_max: пирамида на импульсе. Спецификация: «pyramid_max
спецификация стратегии.md» в корне репозитория.

Режимы: EMPTY (стек пуст), PROFIT (есть уровни в плюсе), RECOVERY (в плюсе
ни одного уровня). TP и разворот закрывают только уровни в плюсе, уровни в
минусе остаются висеть, стратегия их не трогает. Компенсации, REARM,
BE-закрытия стека и сворачивания пары нет.

После закрытия по TP или развороту бот не останавливается: лесенка
сбрасывается на первую ступень, stack_tf и tp_anchor обнуляются, и
стратегия начинает новый цикл (даже если старые уровни остались в стеке).
"""
from action_resolver.base_strategy import BaseStrategy
from action_processor.action_service import ActionService
from action_resolver.resolve_result import ResolveResult
from action_resolver.pyramid_2_strategy.pyr_qty_calculator import (
    PyrQtyCalculator,
)
from action_resolver.pyramid_2_strategy.pyramid_strategy import (
    StackLimitExceededError,
)
from common.recovery.base_open import BaseOpen
from common.unwind.unwinder import Unwinder
from action_resolver.pyramid_max_strategy.max_market import MaxMarket
from action_resolver.pyramid_max_strategy.max_base_signal import MaxBaseSignal
from action_resolver.pyramid_max_strategy.max_base_opener import MaxBaseOpener
from action_resolver.pyramid_max_strategy.max_extension_open import (
    MaxExtensionOpen,
)
from action_resolver.pyramid_max_strategy.max_exits import (
    MaxProfitCloser,
    MaxReversal,
    MaxTakeProfit,
)
from action_resolver.pyramid_max_strategy.max_modes import (
    MaxEmptyMode,
    MaxProfitMode,
)


EMPTY_MODE = "EMPTY_MODE"
PROFIT_MODE = "PROFIT_MODE"
RECOVERY_MODE = "RECOVERY_MODE"


class PyramidMaxStrategy(BaseStrategy):

    def __init__(self, state_store, app_ctx, trading_info):
        super().__init__()

        self.state_store = state_store
        self.app_ctx = app_ctx
        self.trading_info = trading_info
        data = state_store.data

        self.action_service = ActionService(
            app_ctx=app_ctx,
            state_store=state_store,
            trading_info=trading_info,
        )
        self.unwinder = Unwinder(
            action_service=self.action_service,
            trading_info=trading_info,
            logger=app_ctx.logger,
        )
        self.qty_calculator = PyrQtyCalculator(
            proxy_driver=app_ctx.proxy_driver,
            symbol=data.symbol,
            qty_pct=float(data.open_qty_pct),
            trading_info=trading_info,
        )
        self.market = MaxMarket(state_store, app_ctx)

        # Base: один opener на EMPTY и RECOVERY (лесенка recovery_tf)
        self.base_signal = MaxBaseSignal(
            proxy_driver=app_ctx.proxy_driver,
            symbol=data.symbol,
            tf_set=data.recovery_tf,
        )
        self.base_opener = MaxBaseOpener(
            state_store=state_store,
            app_ctx=app_ctx,
            action_service=self.action_service,
            ha_signal=self.base_signal,
            tf_set=data.recovery_tf,
        )

        self.empty_mode = MaxEmptyMode(
            state_store=state_store,
            app_ctx=app_ctx,
            base_opener=self.base_opener,
            get_qty=self.get_qty,
        )

        self.closer = MaxProfitCloser(
            state_store, app_ctx, trading_info, self.unwinder
        )
        self.extension_open = MaxExtensionOpen(
            state_store=state_store,
            app_ctx=app_ctx,
            action_service=self.action_service,
            market=self.market,
            get_qty=self.get_qty,
        )
        self.take_profit = MaxTakeProfit(
            state_store, app_ctx, self.market, self.closer
        )
        self.profit_mode = MaxProfitMode(
            state_store=state_store,
            app_ctx=app_ctx,
            take_profit=self.take_profit,
            reversal=MaxReversal(
                state_store, app_ctx, self.market, self.closer
            ),
            extension_open=self.extension_open,
        )

        # RECOVERY: только новая Base ниже всех уровней (общий BaseOpen:
        # сигнал, «новая Base», дистанция open_step_pct, сдвиг лесенки).
        # Компенсации и REARM нет.
        self.recovery_base = BaseOpen(
            state_store=state_store,
            app_ctx=app_ctx,
            get_qty=self.get_qty,
            step_ratio=float(data.open_step_pct) / 100,
            ha_opener=self.base_opener,
        )

        self._log_parameters()

    def get_qty(self) -> float:
        _, qty = self.qty_calculator.calculate()
        return qty

    # ------------------------------------------------------------------

    def resolve(self) -> ResolveResult:
        data = self.state_store.data
        self.market.begin_tick()

        current_price = float(
            self.app_ctx.price_service.get_market_close_price(
                symbol=data.symbol,
                side=data.side,
            )
        )

        # Аварийная защита от ликвидации: до любой другой логики.
        self._check_stack_limit(current_price)

        mode = self._resolve_mode(current_price)

        self.closer.cycle_done = False
        if mode == EMPTY_MODE:
            result = self.empty_mode.resolve()
        elif mode == PROFIT_MODE:
            result = self.profit_mode.resolve()
        else:
            result = self.recovery_base.process()

        # Закрытие по TP или развороту -> новый цикл
        if self.closer.cycle_done:
            self._start_new_cycle(result.status)

        return ResolveResult(
            executed=result.executed,
            status=self._build_status_line(mode, current_price, result.status),
        )

    def _resolve_mode(self, current_price: float) -> str:
        entries = self.state_store.data.stack.entries
        if not entries:
            return EMPTY_MODE
        if self.closer.get_levels(current_price):
            return PROFIT_MODE
        return RECOVERY_MODE

    def _start_new_cycle(self, close_status: str) -> None:
        """Закрытие по TP или развороту: лесенка на первую ступень,
        состояние прошлой пирамиды обнуляется. Старые уровни в минусе
        (если есть) остаются в стеке."""
        data = self.state_store.data

        data.reset_tf()
        data.stack_tf = None
        data.tp_anchor = None
        self.state_store.save()

        self.app_ctx.logger.info(
            f"[CYCLE DONE] {close_status} | "
            f"лесенка -> {data.recovery_tf.tf}, жду новую Base"
        )

    def _check_stack_limit(self, current_price: float) -> None:
        """Стоимость стека больше max_stack_pct_of_balance от баланса -> исключение
        (как в pyramid_2): лог, Telegram, остановка бота."""
        data = self.state_store.data
        entries = data.stack.entries
        if not entries:
            return

        stack_qty = sum(lv.qty for lv in entries)
        stack_value = stack_qty * current_price
        balance = self.app_ctx.proxy_driver.get_balance()
        stack_pct = stack_value / balance * 100 if balance > 0 else float("inf")

        if stack_pct > data.max_stack_pct_of_balance:
            raise StackLimitExceededError(
                f"АВАРИЯ: стек превысил лимит. "
                f"{data.symbol} {data.side} | "
                f"стек {stack_pct:.1f}% > лимит {data.max_stack_pct_of_balance}% "
                f"от баланса | уровней: {len(entries)}, qty: {stack_qty}, "
                f"стоимость: {stack_value:.2f} USDT, баланс: {balance:.2f} "
                f"USDT, цена: {current_price}. Бот остановлен. Лимитные "
                f"ордера на бирже не отменены - проверьте вручную."
            )

    # ------------------------------------------------------------------

    def _build_status_line(
        self,
        mode: str,
        current_price: float,
        mode_status: str,
    ) -> str:
        data = self.state_store.data
        ticker = self.app_ctx.proxy_driver.get_ticker(data.symbol)
        status = f"BID/ASK: {ticker['bid']:.6f} — {ticker['ask']:.6f} | "

        if mode == EMPTY_MODE:
            status += "MODE: ⚪ EMPTY | "
            status += f"HA({data.recovery_tf.tf}) "
            status += f"BB({data.recovery_tf.bb:g}) | "
            return (status + mode_status).rstrip(" |")

        in_profit = len(self.closer.get_levels(current_price))
        total = len(data.stack.entries)

        if mode == PROFIT_MODE:
            status += "MODE: 🟢 PROFIT | "
        else:
            status += "MODE: 🔴 RECOVERY | "
            status += f"HA({data.recovery_tf.tf}) "
            status += f"BB({data.recovery_tf.bb:g}) | "

        status += f"LEVELS: {total} (in profit {in_profit}) | "

        if mode == PROFIT_MODE:
            status += f"TF: {self.market.get_stack_tf()} | "
            tp_price = self.market.get_tp_price()
            if tp_price is not None:
                status += f"TP: {tp_price:.6f} | "

        return (status + mode_status).rstrip(" |")

    def _log_parameters(self) -> None:
        data = self.state_store.data
        steps = ", ".join(
            f"{step.tf}(bb={step.bb:g})" for step in data.recovery_tf.steps
        )
        self.app_ctx.logger.info(
            f"ЗАГРУЖЕННЫЕ ПАРАМЕТРЫ\n"
            f"Symbol: {data.symbol}\n"
            f"Side: {data.side}\n"
            f"Strategy: {data.strategy}\n"
            f"Recovery TF: {steps} | текущая: {data.recovery_tf.tf}\n"
            f"Open qty: {data.open_qty_pct}% of balance\n"
            f"Recovery step: {data.open_step_pct}%\n"
            f"Step: {data.step_atr_mult} ATR\n"
            f"TP: {data.tp_atr_mult} ATR от якоря\n"
            f"Max stack: {data.max_stack_pct_of_balance}% of balance\n"
            f"Stack TF: {data.stack_tf} | TP anchor: {data.tp_anchor}\n"
            f"Sleep interval: {data.sleep_interval}\n"
        )
