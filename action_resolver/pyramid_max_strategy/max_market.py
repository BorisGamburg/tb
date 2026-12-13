"""Рыночные величины pyramid_max: ATR, шаг, фронт пирамиды, якорь, сдвиг
лесенок, BE произвольного набора уровней."""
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
    """Уровни, которые сейчас в плюсе. Только с ними работает разворот;
    остальные уровни стратегия не трогает (кроме финальной свёртки)."""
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
    """Набор без самого прибыльного уровня (Base: разворот на ТФ
    расширений её не закрывает)."""
    best = get_most_profitable_level(levels, side)
    return [level for level in levels if level is not best]


PRICE_EPS = 1e-12


def find_level(entries, price: float):
    """Уровень стека с ценой price (якорь) или None."""
    for level in entries:
        if abs(level.price - price) <= PRICE_EPS * max(1.0, abs(price)):
            return level
    return None


class MaxMarket:
    """ATR и шаг по ТФ лесенки расширений с кэшем на один шаг бота, фронт
    пирамиды, якорь и сдвиг лесенок."""

    def __init__(self, state_store, app_ctx):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self._atr_cache: dict[str, float] = {}
        self._warned_no_front = False

    def begin_tick(self) -> None:
        self._atr_cache.clear()

    def get_extension_tf(self) -> str:
        """ТФ расширений: текущая ступень extension_ladder."""
        return self.state_store.data.extension_ladder.tf

    def get_atr(self, tf: str | None = None) -> float:
        """ATR последней закрытой свечи tf (по умолчанию ТФ расширений)."""
        data = self.state_store.data
        tf = tf or self.get_extension_tf()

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
        """Шаг якоря и расширений: step_atr_mult * ATR(ТФ расширений)."""
        return self.state_store.data.step_atr_mult * self.get_atr()

    def find_too_close(self, price: float, step: float):
        """Уровень стека ближе step к price или None."""
        for level in self.state_store.data.stack.entries:
            if abs(level.price - price) < step:
                return level
        return None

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

    def get_anchor_level(self):
        """Уровень якоря или None (якоря нет). Якорь задан, а уровня в
        стеке нет - ошибка: снять якорь может только вердикт."""
        data = self.state_store.data
        if data.anchor_price is None:
            return None
        level = find_level(data.stack.entries, data.anchor_price)
        if level is None:
            raise RuntimeError(
                f"Якорь {data.anchor_price} не найден в стеке"
            )
        return level

    def advance_base_ladder(self, reason: str) -> bool:
        """tf_ladder.index + 1 (после открытия Base), сохранение и лог.
        False - лесенка уже исчерпана."""
        ladder = self.state_store.data.tf_ladder
        old_index = ladder.index
        if not ladder.advance():
            return False

        self.state_store.save()

        base = "исчерпана" if ladder.exhausted else ladder.tf
        self.app_ctx.logger.info(
            f"[BASE LADDER] {reason} | index {old_index} -> {ladder.index} "
            f"| новая Base: {base}"
        )
        return True

    def move_extension_ladder(self, success: bool) -> None:
        """Вердикт стеночки: удача - ступень вниз, неудача - вверх (в
        пределах лесенки). Сохранение и лог."""
        ladder = self.state_store.data.extension_ladder
        old_tf = ladder.tf
        moved = ladder.down() if success else ladder.up()
        if moved:
            self._atr_cache.clear()
        self.state_store.save()

        verdict = "SUCCESS" if success else "FAIL"
        self.app_ctx.logger.info(
            f"[EXT LADDER] {verdict} | tf {old_tf} -> {ladder.tf}"
            f"{'' if moved else ' (край лесенки)'}"
        )
