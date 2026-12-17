from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field
from typing import Dict, Literal

from action_processor.state.stack_schema import StackData
from action_processor.state.pct import Pct
from action_processor.state.types import AllowedTimeframes


class GridMTFTemplate(BaseModel):

    model_config = ConfigDict(extra="forbid")

    entry_tf: AllowedTimeframes  # ТФ входа: RSI, сигнал отката и его ATR
    entry_tf_threshold_rsi: float
    entry_bb_rearm_rsi_htf: AllowedTimeframes
    rearm_rsi_htf_threshold: float
    entry_dist_tf_bbw: AllowedTimeframes
    entry_dist_multiplier_bbw: float
    exit_tf_bbw: AllowedTimeframes
    qty_pct: Pct


class GridMTFSchema(BaseModel):

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    # --- GENERAL ---
    symbol: str
    side: Literal["Buy", "Sell"]
    strategy: str
    min_rearm_distance_pct: Pct
    min_profit_pct: Pct
    max_profit_bb_pct: Pct
    sleep_interval: int  # Интервал сна в секундах
    exit_guard_enabled: bool
    merge_threshold_pct: Pct
    # Вход по откату: откат от ближайшей вершины на k * ATR(ТФ входа)
    pullback_atr_mult: float = Field(gt=0)

    # Уведомления в Telegram об открытии/закрытии ордеров (опционально)
    order_notifications_enabled: bool = False

    # --- TP ---
    tp_price: float = 0.0
    tp_enabled: bool = False

    # --- STACK ---
    stack: StackData

    # --- TEMPLATE STAGES ---
    templates: Dict[int, GridMTFTemplate]

    # Когда человек последний раз проверил бота (UTC). Служебное поле, не
    # настройка: пишет бот по команде MARK_REVIEWED, у остановленного бота -
    # api_server. null или нет в конфиге - ни разу не проверялся
    reviewed_at: datetime | None = None
