from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from action_processor.state.pct import Pct
from action_processor.state.stack_schema import StackData
from action_processor.state.types import AllowedTimeframes


class Hedge2Schema(BaseModel):
    """Минимальная конфигурация для DD-хеджа."""
    
    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    # --- Основное ---
    symbol: str
    side: Literal["Buy", "Sell"]
    strategy: str

    hedge_step_pct: Pct
    hedge_qty_pct: Pct

    profit_tolerance_pct: Pct
    loss_tolerance_pct: Pct

    protect_ratio_factor: float = Field(
        default=1.0,
        ge=0.0,
    )
    max_hedge_ratio: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
    )
        
    # Start
    start_tf: AllowedTimeframes | None

    # --- Recovery ---
    recovery_enabled: bool
    recovery_timeframe: AllowedTimeframes

    sleep_interval: float

    # Уведомления в Telegram об открытии/закрытии ордеров (опционально)
    order_notifications_enabled: bool = False


    # --- Stack / текущие уровни ---
    stack: StackData

    # Когда человек последний раз проверил бота (UTC). Служебное поле, не
    # настройка: пишет бот по команде MARK_REVIEWED, у остановленного бота -
    # api_server. null или нет в конфиге - ни разу не проверялся
    reviewed_at: datetime | None = None
