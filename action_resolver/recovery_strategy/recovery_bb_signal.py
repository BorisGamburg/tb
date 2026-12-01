"""Сигнал новой Base для стратегии recovery: пробой HA из pyramid_2 плюс
фильтр положения цены в канале Боллинджера.

bb берётся из текущей ступени лесенки recovery_tf (0 < bb <= 1):
  Buy:  цена <= lower + bb * (upper - lower)   (0.5 - нижняя половина)
  Sell: цена >= upper - bb * (upper - lower)
bb = 1 - фильтр выключен (канал не запрашивается).

Интерфейс как у HAReversalSignal (is_entry(tf, side, price) -> .ok),
поэтому PyrHaBreakoutOpener и RecoveryMode не меняются.
"""
from action_resolver.pyramid_2_strategy.pyr_ha_breakout_signal import (
    HAReversalSignal,
    HAReversResult,
)
from services.bb_service import BBService


class RecoveryBbSignal:

    def __init__(self, proxy_driver, symbol: str, tf_set, logger=None):
        self.ha_signal = HAReversalSignal(
            proxy_driver=proxy_driver,
            symbol=symbol,
        )
        self.bb_service = BBService(proxy_driver=proxy_driver, symbol=symbol)
        self.tf_set = tf_set
        self.logger = logger
        # Лог фильтра только при первом срабатывании подряд (без спама)
        self._blocked = False

    def is_entry(self, tf: str, side: str, price: float) -> HAReversResult:
        result = self.ha_signal.is_entry(tf=tf, side=side, price=price)
        if not result.ok:
            self._blocked = False
            return result

        bb_limit = float(self.tf_set.bb)
        if bb_limit >= 1:
            self._blocked = False
            return result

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
            if self.logger is not None and not self._blocked:
                self.logger.info(
                    f"[BB FILTER] {side} tf={tf} | price={price} "
                    f"| limit={limit_price:.8g} | bb={bb_limit} "
                    f"| lower={lower} upper={upper}"
                )
            self._blocked = True
            return HAReversResult(ok=False, details=result.details)

        self._blocked = False
        return result
