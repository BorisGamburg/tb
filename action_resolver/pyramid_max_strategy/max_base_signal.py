"""Сигнал открытия Base в pyramid_max.

Три условия по трём HA-свечам get_ha (prev2, prev1 - закрытые, curr - живая),
все на ТФ текущей ступени лесенки (лонг, шорт зеркально):
  1. пробой из pyramid_2: HA_high prev1 ниже HA_high prev2 (откат) и цена
     выше HA_high prev1;
  2. смена цвета: одна из закрытых свечей красная, живая - зелёная;
  3. Боллинджер: цена ниже lower + bb * (upper - lower) живого канала
     (bb текущей ступени; bb = 1 - фильтр выключен).

Интерфейс как у HAReversalSignal из pyramid_2 (is_entry(tf, side, price)
-> результат с полем ok), поэтому сигнал подходит для PyrHaBreakoutOpener
и модуля RecoveryMode без их изменения.
"""
from dataclasses import dataclass, field

from services.bb_service import BBService


@dataclass
class MaxBaseSignalResult:
    ok: bool
    reason: str
    tf: str
    price: float
    # Якорь TP по этим трём свечам (Buy: min HA_low, Sell: max HA_high)
    anchor: float | None = None
    details: dict = field(default_factory=dict)


class MaxBaseSignal:

    def __init__(self, proxy_driver, symbol: str, tf_set):
        self.proxy_driver = proxy_driver
        self.symbol = symbol
        # Лесенка, из которой берётся bb текущей ступени
        self.tf_set = tf_set
        self.bb_service = BBService(proxy_driver=proxy_driver, symbol=symbol)
        # Последний результат is_entry (для якоря TP при открытии)
        self.last_result: MaxBaseSignalResult | None = None

    def is_entry(self, tf: str, side: str, price: float) -> MaxBaseSignalResult:
        result = self._check(tf, side, price)
        self.last_result = result
        return result

    def _check(self, tf: str, side: str, price: float) -> MaxBaseSignalResult:
        if side not in ("Buy", "Sell"):
            raise RuntimeError(f"Invalid side: {side}")

        ha = self.proxy_driver.get_ha(symbol=self.symbol, tf=tf)
        if not ha or not all(k in ha for k in ("prev2", "prev1", "curr")):
            raise RuntimeError(f"Invalid HA data | tf={tf}")

        prev2, prev1, curr = ha["prev2"], ha["prev1"], ha["curr"]
        anchor = self._get_anchor(side, (prev2, prev1, curr))

        def result(ok: bool, reason: str, **details) -> MaxBaseSignalResult:
            return MaxBaseSignalResult(
                ok=ok, reason=reason, tf=tf, price=price,
                anchor=anchor, details=details,
            )

        # 1. Пробой с откатом (как в pyramid_2)
        if side == "Buy":
            level = float(prev1["HA_high"])
            pullback = level < float(prev2["HA_high"])
            breakout = price > level
        else:
            level = float(prev1["HA_low"])
            pullback = level > float(prev2["HA_low"])
            breakout = price < level

        if not (pullback and breakout):
            return result(False, "NO BREAKOUT", level=level)

        # 2. Смена цвета: одна из закрытых против нас, живая - по нам
        against, along = ("red", "green") if side == "Buy" else ("green", "red")
        closed_colors = (prev2["color"], prev1["color"])
        if against not in closed_colors or curr["color"] != along:
            return result(
                False,
                f"NO COLOR CHANGE ({prev2['color']}/{prev1['color']}"
                f"/{curr['color']})",
            )

        # 3. Положение в канале Боллинджера
        bb_limit = float(self.tf_set.bb)
        if bb_limit < 1:
            bb = self.bb_service.get_live(tf)
            lower, upper = float(bb["lower"]), float(bb["upper"])
            width = upper - lower
            if side == "Buy":
                limit_price = lower + bb_limit * width
                in_zone = price <= limit_price
            else:
                limit_price = upper - bb_limit * width
                in_zone = price >= limit_price

            if not in_zone:
                return result(
                    False,
                    f"BB FILTER (price {price} beyond {limit_price:.6g}, "
                    f"bb={bb_limit})",
                )

        return result(True, "SIGNAL", level=level)

    @staticmethod
    def _get_anchor(side: str, candles) -> float:
        if side == "Buy":
            return min(float(c["HA_low"]) for c in candles)
        return max(float(c["HA_high"]) for c in candles)
