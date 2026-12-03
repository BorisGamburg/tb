"""Рыночные величины pyramid_max: ATR, шаг, фронт пирамиды, сдвиг лесенки
ТФ, BE произвольного набора уровней."""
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


def is_level_in_profit(level, side: str, price: float, fee_taker: float) -> bool:
    """Закрытие уровня по price даёт плюс с учётом комиссий открытия и
    закрытия (цена выше BE уровня для Buy, ниже - для Sell)."""
    be = calc_break_even([level], side, fee_taker)
    if side == "Buy":
        return price > be
    return price < be


def get_profitable_levels(entries, side: str, price: float, fee_taker: float):
    """Уровни, которые сейчас в плюсе. Только с ними работают TP и
    разворот; остальные уровни стратегия не трогает."""
    return [
        level for level in entries
        if is_level_in_profit(level, side, price, fee_taker)
    ]


def get_most_profitable_level(levels, side: str):
    """Самый прибыльный уровень набора (Buy: самый нижний, Sell: самый
    верхний). None - набор пуст. В пирамиде это Base."""
    if not levels:
        return None
    if side == "Buy":
        return min(levels, key=lambda level: level.price)
    return max(levels, key=lambda level: level.price)


def without_most_profitable(levels, side: str):
    """Набор без самого прибыльного уровня (его TP и промежуточный
    разворот не закрывают)."""
    best = get_most_profitable_level(levels, side)
    return [level for level in levels if level is not best]


class MaxMarket:
    """ATR и шаг по ТФ пирамиды с кэшем на один шаг бота, фронт пирамиды
    и сдвиг лесенки tf_ladder (ТФ пирамиды = ступень index - 1)."""

    def __init__(self, state_store, app_ctx):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self._atr_cache: dict[str, float] = {}
        self._warned_no_front = False

    def begin_tick(self) -> None:
        self._atr_cache.clear()

    def get_stack_tf(self) -> str:
        """ТФ пирамиды: ступень tf_ladder.index - 1."""
        tf = self.state_store.data.tf_ladder.pyramid_tf
        if tf is None:
            raise RuntimeError(
                "ТФ пирамиды не определён: tf_ladder.index = 0 при "
                "непустом стеке"
            )
        return tf

    def get_atr(self, tf: str | None = None) -> float:
        """ATR последней закрытой свечи tf (по умолчанию ТФ пирамиды)."""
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
        """Шаг расширений в цене: step_atr_mult * ATR(ТФ пирамиды)."""
        return self.state_store.data.step_atr_mult * self.get_atr()

    def get_front_price(self) -> float | None:
        """Фронт пирамиды. Если не записан (стек от старого состояния),
        берётся самый прибыльный уровень стека с предупреждением. None -
        стек пуст."""
        data = self.state_store.data
        if data.pyramid_front_price is not None:
            return data.pyramid_front_price

        level = get_most_profitable_level(data.stack.entries, data.side)
        if level is None:
            return None

        if not self._warned_no_front:
            self.app_ctx.logger.warning(
                f"pyramid_front_price не задан, фронт = самый прибыльный "
                f"уровень стека: {level.price}"
            )
            self._warned_no_front = True
        return level.price

    def is_last_stack_tf(self) -> bool:
        """Пирамида на последней ступени: разворот её заканчивает."""
        return self.state_store.data.tf_ladder.pyramid_on_last_step

    def advance_ladder(self, reason: str) -> bool:
        """tf_ladder.index + 1 (после Base или промежуточного разворота),
        сохранение и лог. False - лесенка уже исчерпана."""
        ladder = self.state_store.data.tf_ladder
        old_index = ladder.index
        if not ladder.advance():
            return False

        self._atr_cache.clear()
        self.state_store.save()

        base = "исчерпана" if ladder.exhausted else ladder.tf
        self.app_ctx.logger.info(
            f"[LADDER] {reason} | index {old_index} -> {ladder.index} "
            f"| пирамида: {ladder.pyramid_tf} | новая Base: {base}"
        )
        return True
