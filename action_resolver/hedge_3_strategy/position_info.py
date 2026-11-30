from dataclasses import dataclass


@dataclass
class PositionInfo:
    side: str
    qty: float
    entry_price: float
    # Комиссия открытия (для хеджа из стека), положительная = заплачено
    fee: float = 0.0
