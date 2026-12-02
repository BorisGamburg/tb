from pydantic import BaseModel, ConfigDict
from typing import Dict, Literal

from action_processor.state.stack_schema import StackData
from action_processor.state.pct import Pct
from action_processor.state.types import AllowedTimeframes


class GridHETemplate(BaseModel):

    model_config = ConfigDict(extra="forbid")

    # TF входа по пробою HA и RSI.
    # Этот же TF используется для выхода уровня по обратному пробою HA.
    entry_tf_ha_rsi: AllowedTimeframes
    entry_tf_threshold_rsi: float
    entry_dist_tf_bbw: AllowedTimeframes
    entry_dist_multiplier_bbw: float
    qty_pct: Pct


class GridHESchema(BaseModel):

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    # --- GENERAL ---
    symbol: str
    side: Literal["Buy", "Sell"]
    strategy: str
    # Минимальная прибыль уровня (% от цены уровня) для выхода по пробою HA
    min_profit_pct: Pct
    sleep_interval: int  # Интервал сна в секундах
    exit_guard_enabled: bool

    # Уведомления в Telegram об открытии/закрытии ордеров (опционально)
    order_notifications_enabled: bool = False

    # --- TP ---
    tp_price: float = 0.0
    tp_enabled: bool = False

    # --- STACK ---
    stack: StackData

    # --- TEMPLATE STAGES ---
    templates: Dict[int, GridHETemplate]
