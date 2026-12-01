"""Рыночные величины pyramid_max: ATR, шаг, BE произвольного набора уровней."""
from math import fsum, isfinite


# Период ATR (в конфиг не выносится)
ATR_PERIOD = 14


def calc_break_even(levels, side: str, fee_taker: float) -> float | None:
    """BE набора уровней с комиссиями (та же формула, что
    StackMng.calculate_break_even_price, но для любых уровней)."""
    if not levels:
        return None

    if side not in ("Buy", "Sell"):
        raise ValueError(f"Unsupported side: {side}")

    if not isfinite(fee_taker) or not 0 <= fee_taker < 1:
        raise ValueError(f"Invalid taker fee rate: {fee_taker}")

    total_qty = 0.0
    weighted = []

    for level in levels:
        if level.qty <= 0 or level.price <= 0:
            raise ValueError(
                f"Invalid level: price={level.price} qty={level.qty}"
            )
        base_qty = level.initial_qty if level.initial_qty > 0 else level.qty
        fee_per_coin = level.fee / base_qty

        if side == "Buy":
            weighted.append(level.qty * (level.price + fee_per_coin))
        else:
            weighted.append(level.qty * (level.price - fee_per_coin))

        total_qty += level.qty

    if side == "Buy":
        return fsum(weighted) / (total_qty * (1.0 - fee_taker))

    return fsum(weighted) / (total_qty * (1.0 + fee_taker))


def get_base_level(entries, side: str):
    """Base: самый нижний уровень для Buy, самый верхний для Sell."""
    if side == "Buy":
        return min(entries, key=lambda level: level.price)
    return max(entries, key=lambda level: level.price)


def get_top_levels(entries, side: str, count: int):
    """count крайних уровней со стороны прибыли (Buy: самые верхние),
    от крайнего внутрь."""
    reverse = side == "Buy"
    return sorted(entries, key=lambda level: level.price, reverse=reverse)[
        :count
    ]


class MaxMarket:
    """ATR и шаг по ТФ стека с кэшем на один шаг бота."""

    def __init__(self, state_store, app_ctx):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self._atr_cache: dict[str, float] = {}
        self._warned_no_stack_tf = False

    def begin_tick(self) -> None:
        self._atr_cache.clear()

    def get_stack_tf(self) -> str:
        """ТФ последней открытой Base. Если не записан (стек от старого
        состояния), берётся первая ступень лесенки с предупреждением."""
        data = self.state_store.data
        if data.stack_tf is not None:
            return data.stack_tf

        tf = data.recovery_tf.steps[0].tf
        if not self._warned_no_stack_tf:
            self.app_ctx.logger.warning(
                f"stack_tf не задан, используется первая ступень "
                f"recovery_tf: {tf}"
            )
            self._warned_no_stack_tf = True
        return tf

    def get_atr(self, tf: str | None = None) -> float:
        """ATR последней закрытой свечи tf (по умолчанию stack_tf)."""
        data = self.state_store.data
        tf = tf or self.get_stack_tf()

        if tf in self._atr_cache:
            return self._atr_cache[tf]

        response = self.app_ctx.proxy_driver.get_atr_ohlc(
            symbol=data.symbol,
            tf=tf,
            length=ATR_PERIOD,
        )
        if not response or not response.get("atr"):
            raise RuntimeError(f"ATR response is empty | tf={tf}")

        atr = float(response["atr"][-2])
        if not isfinite(atr) or atr <= 0:
            raise RuntimeError(f"Invalid ATR: {atr} | tf={tf}")

        self._atr_cache[tf] = atr
        return atr

    def get_step(self) -> float:
        """Шаг расширений в цене: step_atr_mult * ATR(stack_tf)."""
        return self.state_store.data.step_atr_mult * self.get_atr()

    def get_tp_price(self) -> float | None:
        """Линия TP. None - якоря нет."""
        data = self.state_store.data
        if data.tp_anchor is None:
            return None

        distance = data.tp_atr_mult * self.get_atr()
        if data.side == "Buy":
            return data.tp_anchor + distance
        return data.tp_anchor - distance
