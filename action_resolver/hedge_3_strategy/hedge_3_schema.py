from datetime import date, datetime

from pydantic import BaseModel, ConfigDict
from typing import Literal
from action_processor.state.pct import Pct
from action_processor.state.stack_schema import StackData
from action_processor.state.types import AllowedTimeframes


class Hedge3Schema(BaseModel):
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

    # Лимит чистого убытка (основная + хедж) в % от депозита, например "10%".
    # Требуемая защита = чистый убыток / лимит (0..100%).
    protect_max_loss_pct: Pct

    # Дата начала счёта обеих сторон символа (YYYY-MM-DD, начало дня UTC).
    # С неё proxy считает реальный денежный поток основной и хеджевой
    # стороны (get_side_cashflow). На эту дату обе позиции должны быть нулевыми.
    cashflow_since: date

    # Фильтр тренда на достройку хеджа: таймфрейм HA-свечи (текущей, живой).
    # Лонговый хедж достраивается только на зелёной свече, шортовый - только
    # на красной; доджи - ждём. Сворачивание не фильтруется.
    # Таймфреймы больше 15 минут допустимы, но при запуске - предупреждение.
    build_trend_tf: AllowedTimeframes
        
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
