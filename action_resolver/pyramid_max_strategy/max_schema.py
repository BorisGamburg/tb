from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from action_processor.state.pct import Pct
from action_processor.state.stack_schema import StackData
from action_processor.state.types import AllowedTimeframes
from common.timeframe.timeframe_set import TimeframeSet


class MaxSchema(BaseModel):
    """Конфиг и состояние pyramid_max (см. «pyramid_max спецификация
    стратегии.md»).

    Все поля обязательны, значений по умолчанию нет; лишние поля - ошибка
    (extra="forbid"). Поля состояния могут быть null, но должны быть в
    конфиге."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    # --- Основное ---
    symbol: str
    side: Literal["Buy", "Sell"]
    strategy: str

    # Лесенка ТФ для Base (пустой стек и новая Base в RECOVERY) и ступени
    # ТФ пирамиды. bb ступени - фильтр положения цены в канале Боллинджера
    # (1 - выкл.).
    recovery_tf: TimeframeSet

    # Объём уровня, % баланса
    open_qty_pct: Pct

    # --- Пирамида ---
    # Шаг = step_atr_mult * ATR: для расширений ATR(stack_tf), для новой
    # Base в RECOVERY - ATR(ТФ текущей ступени recovery_tf)
    step_atr_mult: float = Field(gt=0)
    # TP: цена дошла до цели следующего расширения, а в плюсе уже столько
    # уровней кроме самого прибыльного -> закрыть их вместо расширения
    take_profit_levels: int = Field(ge=1)

    # --- Аварийная защита от ликвидации ---
    # Максимальная стоимость стека (qty * цена), % от баланса.
    max_stack_pct_of_balance: Pct

    sleep_interval: float

    # Уведомления в Telegram об открытии/закрытии ордеров
    order_notifications_enabled: bool

    # --- Состояние (пишет стратегия) ---
    # ТФ пирамиды: ТФ Base, после разворота - следующая ступень recovery_tf
    stack_tf: Optional[AllowedTimeframes]
    # Фронт пирамиды: цена последнего открытого уровня (Base или
    # расширения). Цель следующего расширения = фронт + шаг (лонг)
    pyramid_front_price: Optional[float]

    # --- Stack / текущие уровни ---
    stack: StackData
