from datetime import datetime

from pydantic import BaseModel, Field, ConfigDict
from typing import List


class StackElem(BaseModel):
    price: float
    qty: float
    fee: float = Field(default=0.0)
    initial_qty: float = Field(default=0.0)  # добавлено
    # Когда уровень открыт (UTC, до секунды) - с него начинается луч уровня
    # на графике клиента. У объединенного уровня и у уровней, открытых до
    # появления поля, времени нет: None, его не придумываем
    created_at: datetime | None = None
    
class StackData(BaseModel):

    model_config = ConfigDict(extra="forbid")

    entries: List[StackElem] = Field(default_factory=list)