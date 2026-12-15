"""Выходы pyramid_max: разворот на ТФ расширений (вердикт стеночки) и
финальная свёртка.

- Разворот вниз на ТФ расширений (откат PullbackSignal: от ближайшей
  вершины на pullback_atr_mult * ATR или пробой Low последней закрытой
  свечи) закрывает все уровни в плюсе, кроме
  самого прибыльного (Base). Если есть якорь - вердикт: якорь был в плюсе
  -> удача (лесенка расширений вниз), в минусе -> неудача (вверх); якорь
  снимается. Лесенка Base не меняется.
- Лесенка Base исчерпана и пришёл разворот вниз на её последней ступени -
  финальная свёртка: один ордер на все уровни в плюсе и на столько
  убыточных, сколько они покрывают (итог >= 0). После этого бот
  останавливается.
"""
from math import floor

from action_resolver.resolve_result import ResolveResult
from common.pullback_signal import PullbackSignal
from action_resolver.pyramid_2_strategy.pyr_ha_breakout_signal import (
    HAReversalSignal,
)
from action_resolver.pyramid_max_strategy.max_market import (
    get_profitable_levels,
    is_level_in_profit,
    without_most_profitable,
)
from utils.utils import get_inverse_side


EPS = 1e-9


class MaxProfitCloser:
    """Закрытие уровней через Unwinder. pyramid_finished = True после
    финальной свёртки: стратегия останавливает бота."""

    def __init__(self, state_store, app_ctx, trading_info, unwinder):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.trading_info = trading_info
        self.unwinder = unwinder
        self.pyramid_finished = False

    def get_levels(self, price: float):
        """Уровни в плюсе (с комиссиями)."""
        data = self.state_store.data
        return get_profitable_levels(
            data.stack.entries, data.side, price, self.trading_info.fee_taker
        )

    def get_levels_except_best(self, price: float):
        """Уровни в плюсе без самого прибыльного (Base)."""
        return without_most_profitable(
            self.get_levels(price), self.state_store.data.side
        )

    def close_levels(self, levels, price: float, label: str) -> ResolveResult:
        """Один ордер на уровни levels. ok=True в статусе FILLED - все
        закрыты."""
        data = self.state_store.data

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

        return ResolveResult(
            True,
            f"{label}: {status} | closed {len(levels) - len(left_closed)} "
            f"levels, {left_total} left in stack | price={exec_result.price} "
            f"| qty={exec_result.qty}",
        )

    def final_fold(self, price: float, label: str) -> ResolveResult:
        """Финальная свёртка: все уровни в плюсе и максимум убыточных,
        который они покрывают (итог ордера >= 0). Если после ордера в
        плюсе ничего не осталось - pyramid_finished."""
        data = self.state_store.data
        entries = data.stack.entries

        qty = self._max_breakeven_qty(price)
        if qty is None:
            return ResolveResult(False, f"{label}: NOTHING TO CLOSE")

        exec_result = self.unwinder.run(
            levels=entries,
            side=data.side,
            symbol=data.symbol,
            qty=qty,
            price=price,
            min_pnl=0.0,
            profit_order="most_first",
        )
        if exec_result is None:
            return ResolveResult(False, f"{label}: SKIPPED (QTY < MIN)")
        if not exec_result.executed:
            return ResolveResult(False, f"{label}: NOT FILLED")

        left_in_profit = self.get_levels(price)
        if left_in_profit:
            status = f"PARTIAL (in profit left {len(left_in_profit)})"
        else:
            status = "FILLED"
            self.pyramid_finished = True

        return ResolveResult(
            True,
            f"{label}: {status} | {len(entries)} left in stack "
            f"| price={exec_result.price} | qty={exec_result.qty}",
        )

    def _max_breakeven_qty(self, price: float) -> float | None:
        """Наибольший объём закрытия по price с итогом >= 0: все уровни в
        плюсе плюс убыточные, сколько покрывает прибыль (оценка теми же
        формулами и оптимизатором, что и списание в Unwinder). None -
        закрывать нечего."""
        data = self.state_store.data
        entries = data.stack.entries
        step = self.trading_info.qty_step

        profit_qty = sum(level.qty for level in self.get_levels(price))
        total_qty = sum(level.qty for level in entries)
        lo = floor(profit_qty / step + EPS)
        hi = floor(total_qty / step + EPS)
        if lo <= 0:
            return None

        def ok(units: int) -> bool:
            res = self.unwinder.check_breakeven(
                levels=entries,
                side=data.side,
                qty=units * step,
                price=price,
                min_pnl=0.0,
                profit_order="most_first",
            )
            return res is not None and res.breakeven

        if not ok(lo):
            # Даже одни прибыльные не дают >= 0 (округления): закрываем их
            return round(lo * step, 12)

        # Наибольшее units в [lo, hi] с итогом >= 0 (итог не растёт с units)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if ok(mid):
                lo = mid
            else:
                hi = mid - 1
        return round(lo * step, 12)


class MaxExtensionReversal:
    """Откат против позиции на ТФ расширений (PullbackSignal; лонг - вниз,
    шорт - вверх): закрыть уровни в плюсе кроме Base и вынести вердикт
    стеночке.

    Вердикт выносится по состоянию якоря до закрытия и только когда
    закрывать нечего или всё выбранное закрыто (при частичном исполнении
    закрытие повторяется на следующем шаге, вердикт - после него).
    """

    def __init__(self, state_store, app_ctx, market, closer):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.market = market
        self.closer = closer
        self.signal = PullbackSignal(proxy_driver=app_ctx.proxy_driver)
        # последний результат сигнала - для строки статуса
        self.last_result = None

    def process(self, close_price: float) -> ResolveResult | None:
        data = self.state_store.data
        self.last_result = None
        anchor = self.market.get_anchor_level()
        levels = self.closer.get_levels_except_best(close_price)

        # Ни якоря, ни уровней на закрытие: разворот ничего не делает
        if anchor is None and not levels:
            return None

        tf = self.market.get_extension_tf()
        result = self.signal.check(
            symbol=data.symbol,
            tf=tf,
            direction="down" if data.side == "Buy" else "up",
            atr_mult=data.pullback_atr_mult,
            price=close_price,
        )
        self.last_result = result
        if not result.ok:
            if result.reason:
                self.app_ctx.logger.warning(
                    f"[EXT PULLBACK] нет данных: {result.reason}")
            return None

        anchor_in_profit = (
            anchor is not None
            and is_level_in_profit(
                anchor, data.side, close_price,
                self.closer.trading_info.fee_taker,
            )
        )

        self.app_ctx.logger.info(
            f"[EXT PULLBACK] price={close_price} | tf={tf} | by={result.by} "
            f"| peak={result.peak} (-{result.peak_index}) "
            f"| trigger={result.trigger} | bound={result.prev_low} "
            f"| close={len(levels)} "
            f"| anchor={data.anchor_price} "
            f"({'in profit' if anchor_in_profit else 'none' if anchor is None else 'in loss'}) "
            f"| stack={len(data.stack.entries)}"
        )

        close_result = None
        if levels:
            close_result = self.closer.close_levels(
                levels, close_price, "EXT CLOSE"
            )
            all_closed = close_result.executed and not any(
                lv in data.stack.entries for lv in levels
            )
            if not all_closed:
                return close_result

        status = close_result.status if close_result else "EXT PULLBACK"
        if anchor is not None:
            data.anchor_price = None
            self.market.move_extension_ladder(success=anchor_in_profit)
            verdict = "SUCCESS" if anchor_in_profit else "FAIL"
            status += f" | {verdict} -> ext tf {self.market.get_extension_tf()}"

        return ResolveResult(True, status)


class MaxFinalExit:
    """Лесенка Base исчерпана (Base открыта на последней ступени) и пришёл
    разворот вниз на последней ступени: финальная свёртка, пирамида
    закончена."""

    def __init__(self, state_store, app_ctx, closer):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.closer = closer
        self.signal = HAReversalSignal(
            proxy_driver=app_ctx.proxy_driver,
            symbol=state_store.data.symbol,
        )

    def process(self, close_price: float) -> ResolveResult | None:
        data = self.state_store.data
        ladder = data.tf_ladder
        if not ladder.exhausted:
            return None

        tf = ladder.last_tf
        result = self.signal.is_entry(
            tf=tf,
            side=get_inverse_side(data.side),
            price=close_price,
        )
        if not result.ok:
            return None

        self.app_ctx.logger.info(
            f"[FINAL EXIT] price={close_price} | tf={tf} "
            f"| ha_level={result.details.level} "
            f"| in_profit={len(self.closer.get_levels(close_price))} "
            f"of {len(data.stack.entries)}"
        )
        return self.closer.final_fold(close_price, "FINAL EXIT")
