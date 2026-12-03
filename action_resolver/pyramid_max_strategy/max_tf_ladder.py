"""Лесенка ТФ pyramid_max с одним указателем index.

Копия модели common/timeframe/timeframe_set.py (common не меняется), но
index может стоять «за концом таблицы» (index = число ступеней):

    tf_ladder:
        index: 3
        steps:
            - tf: '1'
              bb: 0.7
            - tf: '15'
              bb: 0.5

- ТФ новой Base - ступень index (за концом - последняя ступень: на ней
  ловится сигнал, по которому бот останавливается);
- ТФ пирамиды - ступень index - 1 (при index = 0 пирамиды нет);
- после открытия Base и после промежуточного разворота index + 1;
- index за концом: пирамида на последней ступени, лесенка исчерпана.
"""
from pydantic import BaseModel, ConfigDict, model_validator

from common.timeframe.timeframe_set import TfStep


class TfLadder(BaseModel):

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    steps: list[TfStep]
    index: int

    @model_validator(mode="after")
    def _check_index(self):
        if not self.steps:
            raise ValueError("steps must not be empty")
        if not 0 <= self.index <= len(self.steps):
            raise ValueError(
                f"index={self.index} is out of range 0..{len(self.steps)} "
                f"for {len(self.steps)} steps"
            )
        return self

    @property
    def exhausted(self) -> bool:
        """Лесенка исчерпана: Base открыта на последней ступени, пирамида
        на последней ступени, новых Base больше нет."""
        return self.index >= len(self.steps)

    @property
    def base_step(self) -> TfStep:
        """Ступень поиска новой Base (исчерпана - последняя ступень)."""
        return self.steps[min(self.index, len(self.steps) - 1)]

    @property
    def tf(self) -> str:
        """ТФ поиска новой Base."""
        return self.base_step.tf

    @property
    def bb(self) -> float:
        """Фильтр Боллинджера ступени поиска новой Base."""
        return self.base_step.bb

    @property
    def pyramid_tf(self) -> str | None:
        """ТФ пирамиды: ступень index - 1. None - пирамиды нет (index 0)."""
        if self.index == 0:
            return None
        return self.steps[self.index - 1].tf

    @property
    def pyramid_on_last_step(self) -> bool:
        """Пирамида на последней ступени: разворот её заканчивает."""
        return self.exhausted

    def advance(self) -> bool:
        """index + 1 (до «за концом»). False, если уже за концом."""
        if self.exhausted:
            return False
        self.index += 1
        return True
