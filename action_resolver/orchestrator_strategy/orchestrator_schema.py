from datetime import datetime

from pydantic import BaseModel, ConfigDict


class OrchestratorSchema(BaseModel):

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    symbol: str
    strategy: str
    managed_strategies: list[str]
    sleep_interval: float

    # Уведомления в Telegram об открытии/закрытии ордеров (опционально)
    order_notifications_enabled: bool = False

    # Когда человек последний раз проверил бота (UTC). Служебное поле, не
    # настройка: пишет бот по команде MARK_REVIEWED, у остановленного бота -
    # api_server. null или нет в конфиге - ни разу не проверялся
    reviewed_at: datetime | None = None
