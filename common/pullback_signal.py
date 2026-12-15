"""
PullbackSignal - общий сигнал отката: «движение закончилось, цена пошла
обратно?». Спецификация: «pullback_signal спецификация.md».

direction="down" - откат после подъёма (цена пошла вниз);
direction="up"   - откат после падения, зеркально.

Для "down" сигнал срабатывает, если выполнено хотя бы одно (ИЛИ):
  1. откат от пика:     price <= peak - atr_mult * ATR
  2. пробой минимума:   price <  Low последней закрытой свечи

peak - High ближайшей вершины: идём от живой свечи назад, пока High
предыдущей свечи не ниже текущей; останавливаемся на свече, у которой
левый сосед ниже. Без памяти и без параметров.

Свечи и ATR - одним запросом прокси get_atr_ohlc (последняя свеча - живая,
atr[-2] - ATR последней закрытой). Исключений наружу нет: нет данных ->
ok=False и reason.
"""
from dataclasses import dataclass
from math import isfinite
from typing import Literal

ATR_PERIOD = 14

Direction = Literal["down", "up"]


@dataclass(frozen=True)
class PullbackResult:
    ok: bool
    by: str | None = None          # "peak", "low", "peak+low" или None
    peak: float | None = None      # down: High вершины; up: Low впадины
    trigger: float | None = None   # уровень отката: peak -/+ atr_mult * ATR
    prev_low: float | None = None  # down: Low последней закрытой; up: её High
    atr: float | None = None
    peak_index: int | None = None  # сколько свечей назад от живой (0 = живая)
    reason: str | None = None      # почему нет ответа (нет данных)


def find_peak(values: list[float]) -> int:
    """Индекс ближайшей вершины: от последнего (живого) элемента назад,
    пока предыдущий не ниже текущего. Равные - идём дальше (берётся левая)."""
    i = len(values) - 1
    while i > 0 and values[i - 1] >= values[i]:
        i -= 1
    return i


def evaluate(
    candles: list[dict],
    atr: float,
    direction: Direction,
    atr_mult: float,
    price: float,
) -> PullbackResult:
    """Чистая логика сигнала по готовым свечам (последняя - живая)."""
    if len(candles) < 2:
        return PullbackResult(ok=False, reason=f"мало свечей: {len(candles)}")
    if not isfinite(atr) or atr <= 0:
        return PullbackResult(ok=False, reason=f"плохой ATR: {atr}")

    last_closed = candles[-2]

    if direction == "down":
        highs = [float(c["high"]) for c in candles]
        idx = find_peak(highs)
        peak = highs[idx]
        trigger = peak - atr_mult * atr
        bound = float(last_closed["low"])
        by_peak = price <= trigger
        by_low = price < bound
    elif direction == "up":
        # зеркально: впадина по Low (ищем вершину у -Low)
        lows = [float(c["low"]) for c in candles]
        idx = find_peak([-x for x in lows])
        peak = lows[idx]
        trigger = peak + atr_mult * atr
        bound = float(last_closed["high"])
        by_peak = price >= trigger
        by_low = price > bound
    else:
        return PullbackResult(ok=False, reason=f"неизвестное направление: {direction!r}")

    if by_peak and by_low:
        by = "peak+low"
    elif by_peak:
        by = "peak"
    elif by_low:
        by = "low"
    else:
        by = None

    return PullbackResult(
        ok=by is not None,
        by=by,
        peak=peak,
        trigger=trigger,
        prev_low=bound,
        atr=atr,
        peak_index=len(candles) - 1 - idx,
    )


class PullbackSignal:
    def __init__(self, proxy_driver):
        self.proxy_driver = proxy_driver

    def check(
        self,
        symbol: str,
        tf: str,
        direction: Direction,
        atr_mult: float,
        price: float,
    ) -> PullbackResult:
        try:
            response = self.proxy_driver.get_atr_ohlc(
                symbol=symbol, tf=tf, length=ATR_PERIOD)
        except Exception as e:
            return PullbackResult(ok=False, reason=f"прокси: {e}")

        if not response or not response.get("candles") or not response.get("atr"):
            return PullbackResult(ok=False, reason=f"пустой ответ get_atr_ohlc | tf={tf}")

        atr_values = response["atr"]
        if len(atr_values) < 2:
            return PullbackResult(ok=False, reason=f"мало значений ATR | tf={tf}")

        return evaluate(
            candles=response["candles"],
            atr=float(atr_values[-2]),
            direction=direction,
            atr_mult=atr_mult,
            price=price,
        )
