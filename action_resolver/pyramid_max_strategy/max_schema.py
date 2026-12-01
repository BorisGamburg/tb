from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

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
    # Дистанция (доля от цены) в RECOVERY: новая Base, REARM
    open_step_pct: Pct

    # --- ATR (по ТФ последней открытой Base: stack_tf) ---
    atr_period: int = Field(default=14, gt=0)
    # Шаг расширений = step_atr_mult * ATR
    step_atr_mult: float = Field(gt=0)
    # Линия TP = tp_anchor + tp_atr_mult * ATR (лонг)
    tp_atr_mult: float = Field(gt=0)

    # ТФ фильтра цвета HA для расширений
    build_trend_tf: AllowedTimeframes

    # --- Закрытия ---
    # Полоса сворачивания над BE верхней пары (узкая)
    collapse_buffer_pct: Pct
    # Полоса закрытия над BE стека (шире, чем у пары)
    be_close_buffer_pct: Pct
    # Мин. дистанция двух уровней для закрытия по BE, в текущих шагах
    min_close_steps: float = Field(ge=0)
    # Мин. итог закрытия при сворачивании и компенсации, USDT
    min_pnl: float = 0.0

    # --- Аварийная защита от ликвидации ---
    # Максимальная стоимость стека (qty * цена), % от баланса.
    max_stack_pct: Pct

    sleep_interval: float

    # Уведомления в Telegram об открытии/закрытии ордеров
    order_notifications_enabled: bool = False

    # --- Состояние (пишет стратегия) ---
    # ТФ последней открытой Base
    stack_tf: Optional[AllowedTimeframes] = None
    # Якорь TP: минимум HA_low трёх свечей при открытии Base (лонг)
    tp_anchor: Optional[float] = None

    # --- Stack / текущие уровни ---
    stack: StackData

    def reset_tf(self) -> bool:
        """Лесенка на первую ступень (вызывается PyrBeClose после полного
        закрытия). Бот после этого всё равно завершается."""
        return self.recovery_tf.reset()
