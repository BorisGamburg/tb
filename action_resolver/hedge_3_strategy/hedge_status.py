from dataclasses import dataclass
from action_resolver.hedge_3_strategy.hedge_mode_selector import HedgeMode
from action_resolver.hedge_3_strategy.optimization_mng import Band


@dataclass
class HedgeStatus:
    bid: float
    ask: float
    protection_current: float
    protection_required: float
    pnl: float                  # реальный результат основной позиции (кэшфлоу)
    mode: HedgeMode
    band: Band | None = None
    # Схема A: границы зоны нечувствительности по текущей защите
    # (достраиваем при cur <= zone_low, сворачиваем при cur >= zone_high).
    zone_low: float | None = None
    zone_high: float | None = None
    unwind_wait: bool = False   # сворачивать пора, но безубытка нет
    scheme: str = "A"
    scheme_info: str = ""   # схема B: L/P и объём к закрытию
    bybit_pnl: float | None = None     # результат основной по средней цене Bybit
    breakeven: float | None = None     # реальная цена безубытка основной
    trend_blocked: bool = False        # достройка ждёт тренда (HA-свеча не того цвета)
    trend_color: str | None = None     # цвет HA-свечи фильтра: green | red | doji
    # Хеджевая сторона целиком (все боты) и собственный стек Hedge 3
    hedge_side_qty: float | None = None   # объём хеджевой стороны по кэшфлоу
    own_hedge_qty: float | None = None    # объём собственного стека
    hedge_pnl: float | None = None        # результат хеджевой стороны (кэшфлоу)
    symbol_pnl: float | None = None       # итог по символу: основная + хеджевая
    cashflow_wait: bool = False   # ждём, пока кэшфлоу учтёт своё исполнение
    unwind_no_own: bool = False   # сворачивать пора, но своих уровней нет
