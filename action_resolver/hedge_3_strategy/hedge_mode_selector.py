from enum import Enum
from typing import Callable

from action_resolver.hedge_3_strategy.protect_calc import (
    calc_ratio_from_net_loss,
)


class HedgeMode(Enum):
    BUILD = "build"
    OPTIMIZATION = "optimization"
    UNWIND = "unwind"
    HOLD = "hold"

class HedgeProtectCheck:
    def __init__(
        self,
        hedge_side: str,
        max_loss_ratio: float,
        get_balance: Callable[[], float],
    ):
        self.hedge_side = hedge_side
        self.main_side = "Sell" if hedge_side == "Buy" else "Buy"
        # Лимит чистого убытка в долях депозита (10% -> 0.10)
        self.max_loss_ratio = max_loss_ratio
        self.get_balance = get_balance

    def loss_limit(self) -> float:
        """Лимит чистого убытка в долларах: max_loss_ratio * баланс."""
        return self.max_loss_ratio * self.get_balance()

    def get_ratios(
        self,
        main_qty: float,
        hedge_qty: float,
        net_loss: float,
    ) -> tuple[float, float]:
        """(текущая, требуемая) защита; main_qty > 0.

        main_qty  - объём основной стороны по кэшфлоу;
        hedge_qty - объём всей хеджевой стороны по кэшфлоу (все боты);
        net_loss  - чистый убыток по символу (убыток > 0).
        """
        curr_ratio = hedge_qty / main_qty

        required_ratio = calc_ratio_from_net_loss(
            net_loss=net_loss,
            balance=self.get_balance(),
            max_loss_ratio=self.max_loss_ratio,
        )

        return curr_ratio, required_ratio
