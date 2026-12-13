"""Две лесенки ТФ pyramid_max (спецификация 2026-12-13).

Свои модели ступеней (копия идеи common/timeframe/timeframe_set.py,
common не меняется).

Лесенка Base (tf_ladder) - тормоз, index только растёт:

    tf_ladder:
        index: 0
        steps:
            - tf: '60'
              bb: 0.5
              base_qty_pct: 0.5%

- новая Base ищется на ступени index и открывается размером base_qty_pct
  этой ступени, затем index + 1;
- index может стоять «за концом таблицы» (= числу ступеней): Base открыта
  на последней ступени, лесенка исчерпана; тогда разворот вниз на
  последней ступени - финальная свёртка.

Лесенка расширений (extension_ladder) - термостат:

    extension_ladder:
        index: 0
        steps:
            - tf: '5'
            - tf: '15'

- текущая ступень - ТФ якоря, разворота на закрытие и ATR шага;
- удача стеночки: index - 1 (не ниже 0), неудача: index + 1 (не выше
  последней ступени).
"""
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from action_processor.state.pct import Pct
from action_processor.state.types import AllowedTimeframes


class BaseStep(BaseModel):
    """Ступень лесенки Base."""

    model_config = ConfigDict(extra="forbid")

    tf: AllowedTimeframes
    # Фильтр Боллинджера: 0 < bb <= 1 (1 - фильтр ничего не отсекает)
    bb: float
    # Размер Base на этой ступени, % баланса
    base_qty_pct: Pct

    @field_validator("bb")
    @classmethod
    def _check_bb(cls, v: float) -> float:
        if not 0 < v <= 1:
            raise ValueError(f"bb={v} must be in (0, 1]")
        return v

    @field_validator("base_qty_pct")
    @classmethod
    def _check_qty(cls, v: float) -> float:
        if v <= 0:
            raise ValueError(f"base_qty_pct={v} must be > 0")
        return v


class TfLadder(BaseModel):
    """Лесенка Base (tf_ladder)."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    steps: list[BaseStep]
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
        """Base открыта на последней ступени, новых Base больше нет."""
        return self.index >= len(self.steps)

    @property
    def base_step(self) -> BaseStep:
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
    def base_qty_pct(self) -> float:
        """Размер новой Base, % баланса."""
        return self.base_step.base_qty_pct

    @property
    def last_tf(self) -> str:
        """ТФ последней ступени: на нём разворот финальной свёртки."""
        return self.steps[-1].tf

    def advance(self) -> bool:
        """index + 1 (до «за концом»). False, если уже за концом."""
        if self.exhausted:
            return False
        self.index += 1
        return True


class ExtensionStep(BaseModel):
    """Ступень лесенки расширений."""

    model_config = ConfigDict(extra="forbid")

    tf: AllowedTimeframes


class ExtensionLadder(BaseModel):
    """Лесенка расширений (extension_ladder)."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    steps: list[ExtensionStep]
    index: int

    @model_validator(mode="after")
    def _check_index(self):
        if not self.steps:
            raise ValueError("steps must not be empty")
        if not 0 <= self.index < len(self.steps):
            raise ValueError(
                f"index={self.index} is out of range 0..{len(self.steps) - 1} "
                f"for {len(self.steps)} steps"
            )
        return self

    @property
    def tf(self) -> str:
        """ТФ расширений: якорь, разворот на закрытие, ATR шага."""
        return self.steps[self.index].tf

    def up(self) -> bool:
        """Неудача: index + 1. False, если уже на последней ступени."""
        if self.index >= len(self.steps) - 1:
            return False
        self.index += 1
        return True

    def down(self) -> bool:
        """Удача: index - 1. False, если уже на первой ступени."""
        if self.index <= 0:
            return False
        self.index -= 1
        return True
