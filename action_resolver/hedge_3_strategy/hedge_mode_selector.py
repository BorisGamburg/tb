from enum import Enum
from typing import Callable

from action_resolver.hedge_3_strategy.protect_calc import (
    calc_required_protect_ratio,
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
        main_cash: float,
        main_cf_qty: float,
        hedge_qty: float,
        hedge_entry: float,
        bid: float,
        ask: float,
        hedge_fee: float = 0.0,
    ) -> tuple[float, float]:
        """(текущая, требуемая) защита; main_qty > 0.

        main_qty            - объём основной позиции на бирже (для текущей защиты);
        main_cash, main_cf_qty - кэшфлоу основной позиции из proxy.
        """
        curr_ratio = hedge_qty / main_qty

        required_ratio = calc_required_protect_ratio(
            main_side=self.main_side,
            main_cash=main_cash,
            main_qty=main_cf_qty,
            hedge_qty=hedge_qty,
            hedge_entry=hedge_entry,
            bid=bid,
            ask=ask,
            balance=self.get_balance(),
            max_loss_ratio=self.max_loss_ratio,
            hedge_fee=hedge_fee,
        )

        return curr_ratio, required_ratio
