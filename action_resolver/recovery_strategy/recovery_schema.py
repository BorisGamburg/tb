from datetime import datetime
from pydantic import BaseModel, ConfigDict
from typing import Literal

from action_processor.state.pct import Pct
from action_processor.state.stack_schema import StackData
from common.timeframe.timeframe_set import TimeframeSet


class RecoverySchema(BaseModel):

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    # --- Основное ---
    symbol: str
    side: Literal["Buy", "Sell"]
    strategy: str

    # Набор таймфреймов нового Base (с коэффициентом Боллинджера)
    recovery_tf: TimeframeSet

    # Шаг и объём нового уровня (новый Base, REARM)
    open_step_pct: Pct
    open_qty_pct: Pct

    # Минимальный итог компенсации, USDT
    min_pnl: float = 0.0

    sleep_interval: float

    # Уведомления в Telegram об открытии/закрытии ордеров
    order_notifications_enabled: bool = False

    # --- Stack / текущие уровни ---
    stack: StackData

    # Когда человек последний раз проверил бота (UTC). Служебное поле, не
    # настройка: пишет бот по команде MARK_REVIEWED, у остановленного бота -
    # api_server. null или нет в конфиге - ни разу не проверялся
    reviewed_at: datetime | None = None

    def reset_tf(self) -> bool:
        """После полного закрытия стека: лесенка на первую ступень."""
        return self.recovery_tf.reset()
