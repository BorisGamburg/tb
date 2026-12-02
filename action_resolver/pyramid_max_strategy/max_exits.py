"""Выходы pyramid_max: Take Profit и разворот.

Оба закрывают все уровни, которые сейчас в плюсе (с комиссиями), одним
ордером. Уровни в минусе остаются в стеке: стратегия их не трогает
(их можно вручную перенести в стратегию компенсации). BE всего стека
не используется.
"""
from action_resolver.resolve_result import ResolveResult
from action_resolver.pyramid_2_strategy.pyr_ha_breakout_signal import (
    HAReversalSignal,
)
from action_resolver.pyramid_max_strategy.max_market import (
    get_profitable_levels,
)
from utils.utils import get_inverse_side


class MaxProfitCloser:
    """Закрытие уровней в плюсе через Unwinder. cycle_done = True, если
    все выбранные уровни закрыты: стратегия начинает новый цикл."""

    def __init__(self, state_store, app_ctx, trading_info, unwinder):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.trading_info = trading_info
        self.unwinder = unwinder
        self.cycle_done = False

    def get_levels(self, price: float):
        data = self.state_store.data
        return get_profitable_levels(
            data.stack.entries, data.side, price, self.trading_info.fee_taker
        )

    def close_profitable(self, price: float, label: str) -> ResolveResult:
        data = self.state_store.data
        levels = self.get_levels(price)
        if not levels:
            return ResolveResult(False, f"{label}: NOTHING IN PROFIT")

        exec_result = self.unwinder.run(
            levels=levels,
            side=data.side,
            symbol=data.symbol,
            qty=sum(level.qty for level in levels),
            price=price,
            min_pnl=0.0,
        )
        if exec_result is None:
            return ResolveResult(False, f"{label}: SKIPPED (QTY < MIN)")
        if not exec_result.executed:
            return ResolveResult(False, f"{label}: NOT FILLED")

        left_closed = [lv for lv in levels if lv in data.stack.entries]
        left_total = len(data.stack.entries)
        if left_closed:
            status = f"PARTIAL (left {len(left_closed)} of {len(levels)})"
        else:
            status = "FILLED"
            self.cycle_done = True

        return ResolveResult(
            True,
            f"{label}: {status} | closed {len(levels) - len(left_closed)} "
            f"levels, {left_total} left in stack | price={exec_result.price} "
            f"| qty={exec_result.qty}",
        )


class MaxTakeProfit:
    """bid >= tp_anchor + tp_atr_mult * ATR(stack_tf) (лонг) -> закрыть
    уровни в плюсе. Условие по уровню: неважно, цена дошла до линии или
    линия опустилась к цене."""

    def __init__(self, state_store, app_ctx, market, closer):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.market = market
        self.closer = closer

    def process(self, close_price: float) -> ResolveResult | None:
        data = self.state_store.data
        tp_price = self.market.get_tp_price()
        if tp_price is None:
            return None

        if data.side == "Buy":
            reached = close_price >= tp_price
        else:
            reached = close_price <= tp_price

        if not reached:
            return None

        self.app_ctx.logger.info(
            f"[TP CLOSE] price={close_price} | tp={tp_price} "
            f"| anchor={data.tp_anchor} | atr={self.market.get_atr()} "
            f"| tf={self.market.get_stack_tf()} "
            f"| in_profit={len(self.closer.get_levels(close_price))} "
            f"of {len(data.stack.entries)}"
        )
        return self.closer.close_profitable(close_price, "TP CLOSE")


class MaxReversal:
    """Пробой HA против позиции на stack_tf (зеркально пробою входа из
    pyramid_2) -> закрыть уровни в плюсе. BE стека не проверяется."""

    def __init__(self, state_store, app_ctx, market, closer):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.market = market
        self.closer = closer
        self.signal = HAReversalSignal(
            proxy_driver=app_ctx.proxy_driver,
            symbol=state_store.data.symbol,
        )

    def process(self, close_price: float) -> ResolveResult | None:
        data = self.state_store.data
        tf = self.market.get_stack_tf()

        result = self.signal.is_entry(
            tf=tf,
            side=get_inverse_side(data.side),
            price=close_price,
        )
        if not result.ok:
            return None

        self.app_ctx.logger.info(
            f"[REVERSAL CLOSE] price={close_price} | tf={tf} "
            f"| ha_level={result.details.level} "
            f"| in_profit={len(self.closer.get_levels(close_price))} "
            f"of {len(data.stack.entries)}"
        )
        return self.closer.close_profitable(close_price, "REVERSAL CLOSE")
