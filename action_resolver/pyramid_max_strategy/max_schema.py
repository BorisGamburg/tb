from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from action_processor.state.pct import Pct
from action_processor.state.stack_schema import StackData
from action_processor.state.types import AllowedTimeframes
from common.timeframe.timeframe_set import TimeframeSet


class MaxSchema(BaseModel):
    """Конфиг и состояние pyramid_max (см. «pyramid_max спецификация
    стратегии.md»)."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    # --- Основное ---
    symbol: str
    side: Literal["Buy", "Sell"]
    strategy: str

    # Лесенка ТФ для Base (пустой стек и новая нижняя Base в RECOVERY).
    # bb ступени - фильтр положения цены в канале Боллинджера (1 - выкл.).
    recovery_tf: TimeframeSet

    # Объём уровня, % баланса
    open_qty_pct: Pct
    # Дистанция (доля от цены) в RECOVERY: новая Base ниже всех уровней
    open_step_pct: Pct

    # --- Пирамида (ATR по ТФ пирамиды: stack_tf) ---
    # Шаг расширений = step_atr_mult * ATR
    step_atr_mult: float = Field(gt=0)
    # TP: цена дошла до цели следующего расширения, а в плюсе уже столько
    # уровней кроме самого прибыльного -> закрыть их вместо расширения
    take_profit_levels: int = Field(default=5, ge=1)

    # --- Аварийная защита от ликвидации ---
    # Максимальная стоимость стека (qty * цена), % от баланса.
    max_stack_pct_of_balance: Pct

    sleep_interval: float

    # Уведомления в Telegram об открытии/закрытии ордеров
    order_notifications_enabled: bool = False

    # --- Состояние (пишет стратегия) ---
    # ТФ пирамиды: ТФ Base, после разворота - следующая ступень recovery_tf
    stack_tf: Optional[AllowedTimeframes] = None
    # Фронт пирамиды: цена последнего открытого уровня (Base или
    # расширения). Цель следующего расширения = фронт + шаг (лонг)
    pyramid_front_price: Optional[float] = None

    # --- Stack / текущие уровни ---
    stack: StackData

    @model_validator(mode="before")
    @classmethod
    def _drop_obsolete_fields(cls, values):
        """Старые конфиги: поля TP по якорю (до 2026-12-03) отбрасываются,
        при следующем сохранении их в YAML уже не будет."""
        if isinstance(values, dict):
            values = dict(values)
            for key in ("tp_atr_mult", "tp_anchor"):
                values.pop(key, None)
        return values
