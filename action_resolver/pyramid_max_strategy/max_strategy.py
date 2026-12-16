"""pyramid_max: пирамида на импульсе. Спецификация: «pyramid_max
спецификация стратегии.md» в корне репозитория.

Режимы: EMPTY (стек пуст), PROFIT (есть уровни в плюсе), RECOVERY (в плюсе
ни одного уровня).

Две лесенки:
- tf_ladder (тормоз): новая Base на ступени index размером base_qty_pct
  ступени, затем index + 1; index только растёт;
- extension_ladder (термостат): ТФ якоря, разворота на закрытие и ATR
  шага; удача стеночки -> ступень вниз, неудача -> вверх.

PROFIT: разворот вниз на ТФ расширений закрывает уровни в плюсе кроме Base
и выносит вердикт якорю -> финальная свёртка (лесенка Base исчерпана и
разворот вниз на её последней ступени) -> якорь (разворот вверх на ТФ
расширений) -> расширение (фронт + шаг).
RECOVERY: только новая Base ниже всех уровней. Сигнал новой Base при
исчерпанной лесенке - остановка.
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
from common.unwind.unwinder import Unwinder
from action_resolver.pyramid_max_strategy.max_market import MaxMarket
from action_resolver.pyramid_max_strategy.max_base_signal import MaxBaseSignal
from action_resolver.pyramid_max_strategy.max_base_opener import MaxBaseOpener
from action_resolver.pyramid_max_strategy.max_recovery_base import (
    MaxRecoveryBase,
)
from action_resolver.pyramid_max_strategy.max_extension_open import (
    MaxExtensionOpen,
)
from action_resolver.pyramid_max_strategy.max_exits import (
    MaxExtensionReversal,
    MaxFinalExit,
    MaxProfitCloser,
)
from action_resolver.pyramid_max_strategy.max_anchor import MaxAnchorOpen
from action_resolver.pyramid_max_strategy.max_market import find_level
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
        self.market = MaxMarket(state_store, app_ctx)

        self._check_startup_state()

        # Base: один opener на EMPTY и RECOVERY (сигнал на ступени index)
        self.base_signal = MaxBaseSignal(
            proxy_driver=app_ctx.proxy_driver,
            symbol=data.symbol,
            tf_set=data.tf_ladder,
        )
        self.base_opener = MaxBaseOpener(
            state_store=state_store,
            app_ctx=app_ctx,
            action_service=self.action_service,
            ha_signal=self.base_signal,
            tf_set=data.tf_ladder,
        )

        self.empty_mode = MaxEmptyMode(
            state_store=state_store,
            app_ctx=app_ctx,
            market=self.market,
            base_opener=self.base_opener,
            get_qty=self.get_base_qty,
        )

        self.closer = MaxProfitCloser(
            state_store, app_ctx, trading_info, self.unwinder
        )
        self.extension_open = MaxExtensionOpen(
            state_store=state_store,
            app_ctx=app_ctx,
            action_service=self.action_service,
            market=self.market,
            get_qty=self.get_extension_qty,
        )
        self.anchor_open = MaxAnchorOpen(
            state_store=state_store,
            app_ctx=app_ctx,
            action_service=self.action_service,
            market=self.market,
            extension_open=self.extension_open,
            get_qty=self.get_extension_qty,
        )
        self.ext_reversal = MaxExtensionReversal(
            state_store, app_ctx, self.market, self.closer
        )
        self.profit_mode = MaxProfitMode(
            state_store=state_store,
            app_ctx=app_ctx,
            ext_reversal=self.ext_reversal,
            final_exit=MaxFinalExit(state_store, app_ctx, self.closer),
            anchor_open=self.anchor_open,
            extension_open=self.extension_open,
        )

        # RECOVERY: только новая Base за всеми уровнями, дистанция -
        # ATR-шаг ТФ новой Base. Компенсации и REARM нет.
        self.recovery_base = MaxRecoveryBase(
            state_store=state_store,
            app_ctx=app_ctx,
            market=self.market,
            get_qty=self.get_base_qty,
            base_opener=self.base_opener,
        )

        self._log_parameters()

    def _check_startup_state(self) -> None:
        """Противоречивое состояние - ошибка при старте."""
        data = self.state_store.data
        ladder = data.tf_ladder
        if not data.stack.entries and ladder.exhausted:
            raise ValueError(
                f"tf_ladder.index = {ladder.index} (за концом лесенки) при "
                f"пустом стеке: Base искать негде."
            )
        if (
            data.anchor_price is not None
            and find_level(data.stack.entries, data.anchor_price) is None
        ):
            raise ValueError(
                f"anchor_price = {data.anchor_price}: такого уровня в стеке "
                f"нет. Исправьте якорь или поставьте null."
            )

    def _calc_qty(self, qty_pct: float) -> float:
        _, qty = PyrQtyCalculator(
            proxy_driver=self.app_ctx.proxy_driver,
            symbol=self.state_store.data.symbol,
            qty_pct=float(qty_pct),
            trading_info=self.trading_info,
        ).calculate()
        return qty

    def get_base_qty(self) -> float:
        """Размер новой Base: base_qty_pct ступени tf_ladder.index."""
        return self._calc_qty(self.state_store.data.tf_ladder.base_qty_pct)

    def get_extension_qty(self) -> float:
        """Размер якоря и расширения: extension_qty_pct."""
        return self._calc_qty(self.state_store.data.extension_qty_pct)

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

        if mode == EMPTY_MODE:
            result = self.empty_mode.resolve()
        elif mode == PROFIT_MODE:
            result = self.profit_mode.resolve()
        else:
            result = self.recovery_base.process()

        # Финальная свёртка по развороту на последней ступени Base -> стоп
        if self.closer.pyramid_finished:
            self.app_ctx.logger.info(
                f"[PYRAMID DONE] {result.status} | бот останавливается"
            )
            self.finished = True

        # Сигнал новой Base в RECOVERY при исчерпанной лесенке -> стоп
        if self.recovery_base.ladder_exhausted:
            self.finished = True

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
        ladder = data.tf_ladder
        ticker = self.app_ctx.proxy_driver.get_ticker(data.symbol)
        status = f"BID/ASK: {ticker['bid']:.6f} — {ticker['ask']:.6f} | "

        if mode == EMPTY_MODE:
            status += "MODE: ⚪ EMPTY | "
        elif mode == PROFIT_MODE:
            status += "MODE: 🟢 PROFIT | "
        else:
            status += "MODE: 🔴 RECOVERY | "

        # ТФ расширений, якорь и поиск новой Base - всегда
        anchor = (
            f"{data.anchor_price:.6f}" if data.anchor_price is not None
            else "-"
        )
        if ladder.exhausted:
            new_base = f"EXHAUSTED (final TF={ladder.last_tf})"
        else:
            new_base = (
                f"TF={ladder.tf} BB={ladder.bb:g} "
                f"QTY={ladder.base_qty_pct:g}%"
            )
        status += (
            f"EXT TF: {data.extension_ladder.tf} | ANCHOR: {anchor} | "
            f"NEW BASE: {new_base} | "
        )

        if mode == EMPTY_MODE:
            return (status + mode_status).rstrip(" |")

        in_profit = len(self.closer.get_levels(current_price))
        total = len(data.stack.entries)
        status += f"LEVELS: {total} (in profit {in_profit}) | "

        if mode == PROFIT_MODE:
            target = self.extension_open.get_target_price()
            if target is not None:
                status += f"NEXT: {target:.6f} | "
            # где сработает разворот расширений (откат)
            pull = self.ext_reversal.last_result
            if pull is not None and pull.peak is not None:
                bound = "LOW" if data.side == "Buy" else "HIGH"
                status += (
                    f"PEAK: {pull.peak:.6f} (-{pull.peak_index}) | "
                    f"TRAIL AT: {pull.trigger:.6f} | {bound}: {pull.prev_low:.6f} | "
                )

        return (status + mode_status).rstrip(" |")

    def _log_parameters(self) -> None:
        data = self.state_store.data
        ladder = data.tf_ladder
        base_steps = ", ".join(
            f"{step.tf}(bb={step.bb:g}, qty={step.base_qty_pct:g}%)"
            for step in ladder.steps
        )
        ext = data.extension_ladder
        ext_steps = ", ".join(step.tf for step in ext.steps)
        base_tf = "исчерпана" if ladder.exhausted else ladder.tf
        self.app_ctx.logger.info(
            f"ЗАГРУЖЕННЫЕ ПАРАМЕТРЫ\n"
            f"Symbol: {data.symbol}\n"
            f"Side: {data.side}\n"
            f"Strategy: {data.strategy}\n"
            f"Base ladder: {base_steps} | index: {ladder.index} "
            f"(новая Base: {base_tf})\n"
            f"Extension ladder: {ext_steps} | index: {ext.index} "
            f"(ТФ расширений: {ext.tf})\n"
            f"Extension qty: {data.extension_qty_pct}% of balance\n"
            f"Step: {data.step_atr_mult} ATR (якорь и расширения: ТФ "
            f"расширений)\n"
            f"Base min distance: {data.base_min_distance_atr_mult} ATR "
            f"(новая Base в RECOVERY до уровней стека: ТФ новой Base)\n"
            f"Pullback: {data.pullback_atr_mult} ATR (разворот расширений: "
            f"откат от вершины или пробой Low/High)\n"
            f"Max stack: {data.max_stack_pct_of_balance}% of balance\n"
            f"Front: {data.pyramid_front_price} | Anchor: {data.anchor_price}\n"
            f"Sleep interval: {data.sleep_interval}\n"
        )
