"""Выходы pyramid_max: Take Profit, разворот и финальная свёртка.

- TP и разворот на промежуточной ступени закрывают все уровни в плюсе,
  кроме самого прибыльного (Base). Base остаётся, пирамида строится
  дальше.
- Разворот на промежуточной ступени переводит ТФ пирамиды (stack_tf) на
  следующую ступень recovery_tf.
- Разворот на последней ступени заканчивает пирамиду: один ордер на все
  уровни в плюсе и на столько убыточных, сколько они покрывают (итог >= 0,
  убыточные от самых убыточных, допускается частичное закрытие). После
  этого бот останавливается.
"""
from math import floor

from action_resolver.resolve_result import ResolveResult
from action_resolver.pyramid_2_strategy.pyr_ha_breakout_signal import (
    HAReversalSignal,
)
from action_resolver.pyramid_max_strategy.max_market import (
    get_profitable_levels,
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


class MaxTakeProfit:
    """Цена дошла до цели следующего расширения, а в плюсе уже
    take_profit_levels уровней кроме самого прибыльного -> закрыть их
    вместо открытия расширения. Base и фронт не меняются: на следующем
    шаге расширение откроется по обычной логике."""

    def __init__(self, state_store, app_ctx, extension_open, closer):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.extension_open = extension_open
        self.closer = closer

    def process(self, close_price: float) -> ResolveResult | None:
        data = self.state_store.data

        active_price = self.extension_open.get_active_price()
        if not self.extension_open.is_target_reached(active_price):
            return None

        levels = self.closer.get_levels_except_best(close_price)
        if len(levels) < data.take_profit_levels:
            return None

        self.app_ctx.logger.info(
            f"[TP CLOSE] price={close_price} "
            f"| target={self.extension_open.get_target_price()} "
            f"| levels={len(levels)} >= {data.take_profit_levels} "
            f"| stack={len(data.stack.entries)}"
        )
        return self.closer.close_levels(levels, close_price, "TP CLOSE")


class MaxReversal:
    """Пробой HA против позиции на ТФ пирамиды (зеркально пробою входа из
    pyramid_2).

    Промежуточная ступень recovery_tf: закрыть уровни в плюсе кроме самого
    прибыльного и перейти на следующую ступень. Если в плюсе только самый
    прибыльный - ничего (защита от каскада: сразу после перехода сигнал
    старшего ТФ может быть уже активен).

    Последняя ступень: финальная свёртка, пирамида закончена.
    """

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
        is_last = self.market.is_last_stack_tf()

        if not is_last:
            # Без сигнала дёргать proxy незачем, но и с сигналом закрывать
            # нечего, если в плюсе только самый прибыльный уровень.
            levels = self.closer.get_levels_except_best(close_price)
            if not levels:
                return None

        result = self.signal.is_entry(
            tf=tf,
            side=get_inverse_side(data.side),
            price=close_price,
        )
        if not result.ok:
            return None

        if is_last:
            self.app_ctx.logger.info(
                f"[FINAL EXIT] price={close_price} | tf={tf} "
                f"| ha_level={result.details.level} "
                f"| in_profit={len(self.closer.get_levels(close_price))} "
                f"of {len(data.stack.entries)}"
            )
            return self.closer.final_fold(close_price, "FINAL EXIT")

        self.app_ctx.logger.info(
            f"[REVERSAL CLOSE] price={close_price} | tf={tf} "
            f"| ha_level={result.details.level} "
            f"| close={len(levels)} | keep best "
            f"| stack={len(data.stack.entries)}"
        )
        close_result = self.closer.close_levels(
            levels, close_price, "REVERSAL CLOSE"
        )

        # Все выбранные уровни закрыты -> ТФ пирамиды на ступень выше.
        # При частичном исполнении остаёмся на этом ТФ и повторяем.
        if close_result.executed and not any(
            lv in data.stack.entries for lv in levels
        ):
            new_tf = self.market.escalate_stack_tf()
            if new_tf is not None:
                self.state_store.save()
                self.app_ctx.logger.info(
                    f"[ESCALATE] stack_tf {tf} -> {new_tf}"
                )
                return ResolveResult(
                    True, f"{close_result.status} | stack_tf -> {new_tf}"
                )

        return close_result
