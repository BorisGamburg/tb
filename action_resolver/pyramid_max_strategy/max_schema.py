from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from action_processor.state.pct import Pct
from action_processor.state.stack_schema import StackData
from action_resolver.pyramid_max_strategy.max_tf_ladder import (
    ExtensionLadder,
    TfLadder,
)


class MaxSchema(BaseModel):
    """Конфиг и состояние pyramid_max (см. «pyramid_max спецификация
    стратегии.md»).

    Все поля обязательны, значений по умолчанию нет (кроме служебного
    reviewed_at); лишние поля - ошибка
    (extra="forbid"). Поля состояния могут быть null, но должны быть в
    конфиге."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    # --- Основное ---
    symbol: str
    side: Literal["Buy", "Sell"]
    strategy: str

    # Лесенка Base (тормоз): новая Base на ступени index размером
    # base_qty_pct ступени, затем index + 1. bb - фильтр Боллинджера.
    tf_ladder: TfLadder

    # Лесенка расширений (термостат): ТФ якоря, разворота на закрытие и
    # ATR шага. Удача стеночки -> index - 1, неудача -> index + 1.
    extension_ladder: ExtensionLadder

    # Размер якоря и расширения, % баланса
    extension_qty_pct: Pct

    # Шаг расширений и якоря = step_atr_mult * ATR(ТФ ступени расширений)
    step_atr_mult: float = Field(gt=0)

    # Минимальная дистанция новой Base в RECOVERY до каждого уровня стека =
    # base_min_distance_atr_mult * ATR(ТФ ступени Base)
    base_min_distance_atr_mult: float = Field(gt=0)

    # Разворот на ТФ расширений (закрытие и вердикт): откат от ближайшей
    # вершины на pullback_atr_mult * ATR(ТФ расширений) ИЛИ пробой Low
    # последней закрытой свечи (common/pullback_signal)
    pullback_atr_mult: float = Field(gt=0)

    # --- Аварийная защита от ликвидации ---
    # Максимальная стоимость стека (qty * цена), % от баланса.
    max_stack_pct_of_balance: Pct

    sleep_interval: float

    # Уведомления в Telegram об открытии/закрытии ордеров
    order_notifications_enabled: bool

    # --- Состояние (пишет стратегия) ---
    # Фронт пирамиды: цена последнего открытого уровня (Base, якоря или
    # расширения). Цель следующего расширения = фронт + шаг (лонг)
    pyramid_front_price: Optional[float]

    # Якорь: первое расширение стеночки, открытое по развороту вверх на
    # ТФ расширений. null - якоря нет. По нему решается удача стеночки.
    anchor_price: Optional[float]

    # --- Stack / текущие уровни ---
    stack: StackData

    # Когда человек последний раз проверил бота (UTC). Служебное поле, не
    # настройка: пишет бот по команде MARK_REVIEWED, у остановленного бота -
    # api_server. null или нет в конфиге - ни разу не проверялся
    reviewed_at: datetime | None = None
