from datetime import datetime
from pydantic import BaseModel, ConfigDict, field_validator
from typing import Dict, Literal

from action_processor.state.stack_schema import StackData
from action_processor.state.pct import Pct
from action_processor.state.types import AllowedTimeframes


class GridHETemplate(BaseModel):

    model_config = ConfigDict(extra="forbid")

    # TF уровня: вход по пробою HA, фильтр Боллинджера, дистанция входа
    # и выход уровня по обратному пробою HA.
    tf: AllowedTimeframes
    # После входа на этом уровне tf шаблона переписывается на это значение
    # (выход, повторный вход, Боллинджер и дистанция - уже по нему).
    # Исходный tf не восстанавливается. Равно tf - сброса нет.
    tf_after_entry: AllowedTimeframes
    # Фильтр Боллинджера на вход: 0 < x <= 1 (1 - фильтр выключен)
    # Sell: цена >= upper - x * (upper - lower)
    # Buy:  цена <= lower + x * (upper - lower)
    entry_bb_zone: float
    entry_dist_multiplier_bbw: float
    qty_pct: Pct

    @field_validator("entry_bb_zone")
    @classmethod
    def _check_entry_bb_zone(cls, v: float) -> float:
        if not 0 < v <= 1:
            raise ValueError(f"entry_bb_zone={v} must be in (0, 1]")
        return v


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

    # Когда человек последний раз проверил бота (UTC). Служебное поле, не
    # настройка: пишет бот по команде MARK_REVIEWED, у остановленного бота -
    # api_server. null или нет в конфиге - ни разу не проверялся
    reviewed_at: datetime | None = None
