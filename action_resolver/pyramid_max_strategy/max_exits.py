"""Выходы pyramid_max, закрывающие весь стек: Take Profit и разворот."""
from action_resolver.resolve_result import ResolveResult
from action_resolver.pyramid_2_strategy.pyr_ha_breakout_signal import (
    HAReversalSignal,
)
from utils.utils import get_inverse_side


class MaxStackCloser:
    """Закрытие всего стека одним ордером через Unwinder."""

    def __init__(self, state_store, app_ctx, unwinder):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.unwinder = unwinder

    def close_all(self, price: float, label: str) -> ResolveResult:
        data = self.state_store.data
        entries = data.stack.entries

        exec_result = self.unwinder.run(
            levels=entries,
            side=data.side,
            symbol=data.symbol,
            qty=sum(level.qty for level in entries),
            price=price,
            min_pnl=0.0,
        )
        if exec_result is None:
            return ResolveResult(False, f"{label}: SKIPPED (QTY < MIN)")
        if not exec_result.executed:
            return ResolveResult(False, f"{label}: NOT FILLED")

        left = len(data.stack.entries)
        status = "FILLED" if left == 0 else f"PARTIAL (left {left})"
        return ResolveResult(
            True,
            f"{label}: {status} | price={exec_result.price} "
            f"| qty={exec_result.qty}",
        )


class MaxTakeProfit:
    """bid >= tp_anchor + tp_atr_mult * ATR(stack_tf) (лонг). Условие по
    уровню: неважно, цена дошла до линии или линия опустилась к цене."""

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
            f"| levels={len(data.stack.entries)}"
        )
        return self.closer.close_all(close_price, "TP CLOSE")


class MaxReversal:
    """Пробой HA против позиции на stack_tf (зеркально пробою входа из
    pyramid_2). Закрывает только выше BE стека; ниже - ждёт возврата."""

    def __init__(self, state_store, app_ctx, trading_info, market, closer):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.trading_info = trading_info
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

        stack_be = self.state_store.stack_mng.calculate_break_even_price(
            data.side,
            self.trading_info.fee_taker,
        )
        if stack_be is None:
            return None

        if data.side == "Buy":
            above_be = close_price > stack_be
        else:
            above_be = close_price < stack_be

        if not above_be:
            return ResolveResult(
                False, f"REVERSAL: WAIT BE | be={stack_be:.6f}"
            )

        self.app_ctx.logger.info(
            f"[REVERSAL CLOSE] price={close_price} | be={stack_be} "
            f"| tf={tf} | ha_level={result.details.level} "
            f"| levels={len(data.stack.entries)}"
        )
        return self.closer.close_all(close_price, "REVERSAL CLOSE")


class MaxTwoLevelDistance:
    """Стек из двух уровней закрывается по BE, только если дистанция между
    ними не меньше two_levels_close_min_steps текущих шагов (step_atr_mult * ATR)."""

    def __init__(self, state_store, market):
        self.state_store = state_store
        self.market = market

    def check(self) -> ResolveResult | None:
        """None - дистанция достаточна (или уровней не два)."""
        entries = self.state_store.data.stack.entries
        if len(entries) != 2:
            return None

        min_steps = float(self.state_store.data.two_levels_close_min_steps)
        distance = abs(entries[0].price - entries[1].price)
        steps = distance / self.market.get_step()
        if steps >= min_steps:
            return None

        return ResolveResult(
            False,
            f"BE CLOSE: WAITING FOR DISTANCE | {steps:.2f} < {min_steps:g}",
        )
