from dataclasses import dataclass

from action_processor.state.state import State
from action_processor.state.stack_schema import StackElem
from common.market_service import MarketService
from action_resolver.grid_he_strategy.grid_he_map_mng import GridHEMapMng
from action_resolver.grid_he_strategy.ha_reversal import HAReversalSignal


@dataclass
class HAExitDetails:
    tf: str
    price: float          # текущая цена закрытия
    ha_level: float       # граница последней закрытой HA свечи (Sell: HA_high, Buy: HA_low)
    entry_price: float    # цена самого прибыльного уровня
    distance: float       # текущая прибыль уровня в цене
    min_distance: float   # минимальная прибыль уровня в цене (min_profit_pct)
    breakout_ok: bool
    profit_ok: bool


class HAExit:
    """
    Выход самого прибыльного уровня по обратному пробою HA
    на TF, по которому этот уровень открывался.

    TF уровня: шаблон len(entries) - 1 (самый свежий уровень
    открывался при len(entries) - 1 уровнях в стеке).
    """

    def __init__(
        self,
        state_store: State,
        map_mng: GridHEMapMng,
        proxy_driver,
        price_service: MarketService,
        side: str,
        symbol: str,
    ):
        self.state_store = state_store
        self.map_mng = map_mng
        self.price_service = price_service
        self.side = side
        self.symbol = symbol

        self.ha_signal = HAReversalSignal(
            proxy_driver=proxy_driver,
            symbol=symbol,
        )

    def _get_most_profitable_level(self, entries) -> StackElem:
        if self.side == "Sell":
            return max(entries, key=lambda e: e.price)
        return min(entries, key=lambda e: e.price)

    def _get_distance(self, price: float, entry: StackElem) -> float:
        if self.side == "Sell":
            return entry.price - price
        return price - entry.price

    def get_tf(self) -> str:
        entries = self.state_store.stack_mng.data.entries
        return self.map_mng.get_tf_for_level(len(entries) - 1)

    def check(self) -> tuple[bool, StackElem | None, HAExitDetails | None]:
        entries = self.state_store.stack_mng.data.entries

        # Уровней нет -> выходить нечем
        if not entries:
            return False, None, None

        # Самый прибыльный уровень
        prof_level = self._get_most_profitable_level(entries)

        # Текущая цена закрытия
        price = self.price_service.get_market_close_price(
            symbol=self.symbol,
            side=self.side,
        )

        # Пробой HA в обратную сторону на TF уровня
        tf = self.get_tf()
        ha_result = self.ha_signal.is_exit_breakout(tf, self.side, price)

        # Прибыль уровня не меньше min_profit_pct
        distance = self._get_distance(price, prof_level)
        min_distance = (
            prof_level.price
            * self.state_store.data.min_profit_pct / 100
        )
        profit_ok = distance >= min_distance

        details = HAExitDetails(
            tf=tf,
            price=price,
            ha_level=ha_result.details.level,
            entry_price=prof_level.price,
            distance=distance,
            min_distance=min_distance,
            breakout_ok=ha_result.ok,
            profit_ok=profit_ok,
        )

        if ha_result.ok and profit_ok:
            return True, prof_level, details

        return False, None, details
