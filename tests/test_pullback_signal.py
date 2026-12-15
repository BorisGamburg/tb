"""
PullbackSignal: ближайшая вершина, откат от пика ИЛИ пробой минимума,
зеркально для "up". Свечи подставные, прокси не нужен.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.pullback_signal import PullbackSignal, evaluate, find_peak


def candles_from_highs(highs, low_gap=0.5):
    """Свечи по High; Low = High - low_gap (если не задано иначе)."""
    return [{"open": h, "high": h, "low": h - low_gap, "close": h, "start": i}
            for i, h in enumerate(highs)]


# --- ближайшая вершина: примеры из спецификации ---

def test_peak_examples_from_spec():
    cases = [
        ([3, 4, 5, 6, 7], 7, 0),          # рост: живая
        ([3, 5, 7, 6, 5], 7, 2),          # рост и откат
        ([3, 9, 7, 8, 7, 7], 8, 2),       # выстрел, бугорок закрывает выстрел
        ([3, 9, 8, 7, 6, 5], 9, 4),       # ровное падение
        ([3, 7, 7, 6, 5], 7, 3),          # равные High -> левая
        ([9, 8, 7, 6, 5], 9, 4),          # вершины нет в данных -> первая
    ]
    for highs, peak, back in cases:
        idx = find_peak(highs)
        assert highs[idx] == peak, highs
        assert len(highs) - 1 - idx == back, highs


# --- сигнал down ---

def test_shot_fires_by_peak():
    # выстрел до 110, цена 108.9 <= 110 - 1*1; Low последней закрытой 109.5
    c = candles_from_highs([100, 110, 109.8])
    c[-2]["low"] = 108.5
    res = evaluate(c, atr=1.0, direction="down", atr_mult=1.0, price=108.9)
    assert res.ok and res.by == "peak"
    assert res.peak == 110 and res.trigger == 109 and res.peak_index == 1


def test_slow_rise_fires_by_low():
    # плавный рост мелкими свечами, ATR большой: откат от пика не достигнут,
    # но цена ниже Low последней закрытой
    c = candles_from_highs([100, 100.2, 100.4, 100.6], low_gap=0.1)
    res = evaluate(c, atr=2.0, direction="down", atr_mult=1.0, price=100.25)
    assert res.ok and res.by == "low"
    assert res.prev_low == 100.4 - 0.1


def test_both_fire():
    c = candles_from_highs([100, 110, 109])
    res = evaluate(c, atr=1.0, direction="down", atr_mult=1.0, price=108.0)
    assert res.ok and res.by == "peak+low"


def test_no_pullback():
    c = candles_from_highs([100, 101, 102])
    res = evaluate(c, atr=1.0, direction="down", atr_mult=1.0, price=101.8)
    assert not res.ok and res.by is None and res.reason is None
    assert res.peak == 102 and res.peak_index == 0


def test_bump_hides_shot():
    # выстрел 9, потом бугорок 8: пик 8, откат меряется от него
    c = candles_from_highs([3, 9, 7, 8, 7, 7], low_gap=0.2)
    res = evaluate(c, atr=1.0, direction="down", atr_mult=1.0, price=7.0)
    assert res.peak == 8 and res.trigger == 7 and res.ok and res.by == "peak"


def test_live_candle_is_peak_on_rise():
    # живая выше предыдущей (как в момент открытия якоря) -> пик = живая
    c = candles_from_highs([110, 105, 106.3])
    res = evaluate(c, atr=1.0, direction="down", atr_mult=1.0, price=106.0)
    assert res.peak == 106.3 and res.peak_index == 0
    assert not res.ok


# --- зеркально up ---

def test_up_mirror():
    # падение до 90 (Low), откат вверх 91.2 >= 90 + 1
    c = [{"open": 100, "high": 100.5, "low": 100, "close": 100, "start": 0},
         {"open": 95, "high": 96, "low": 90, "close": 91, "start": 1},
         {"open": 91, "high": 91.5, "low": 90.3, "close": 91, "start": 2}]
    res = evaluate(c, atr=1.0, direction="up", atr_mult=1.0, price=91.2)
    assert res.ok and res.by == "peak"
    assert res.peak == 90 and res.trigger == 91 and res.peak_index == 1


def test_up_breaks_prev_high():
    c = [{"open": 100, "high": 100.2, "low": 99.8, "close": 100, "start": 0},
         {"open": 99.8, "high": 100.0, "low": 99.6, "close": 99.7, "start": 1},
         {"open": 99.7, "high": 99.9, "low": 99.5, "close": 99.8, "start": 2}]
    res = evaluate(c, atr=5.0, direction="up", atr_mult=1.0, price=100.05)
    assert res.ok and res.by == "low" and res.prev_low == 100.0


# --- данные ---

def test_bad_data():
    assert evaluate([], 1.0, "down", 1.0, 1.0).reason
    assert evaluate(candles_from_highs([1]), 1.0, "down", 1.0, 1.0).reason
    assert evaluate(candles_from_highs([1, 2]), 0.0, "down", 1.0, 1.0).reason
    assert evaluate(candles_from_highs([1, 2]), 1.0, "sideways", 1.0, 1.0).reason


class FakeProxy:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    def get_atr_ohlc(self, symbol, tf, length):
        self.calls.append((symbol, tf, length))
        if self.error:
            raise RuntimeError(self.error)
        return self.response


def test_check_uses_last_closed_atr():
    c = candles_from_highs([100, 110, 109.8])
    c[-2]["low"] = 108.5
    proxy = FakeProxy({"candles": c, "atr": [0.5, 1.0, 7.0]})
    res = PullbackSignal(proxy).check("ARIAUSDT", "5", "down", 1.0, 108.9)
    assert proxy.calls == [("ARIAUSDT", "5", 14)]
    assert res.atr == 1.0 and res.ok and res.by == "peak"


def test_check_no_data_no_exception():
    assert PullbackSignal(FakeProxy(None)).check("X", "5", "down", 1.0, 1.0).reason
    assert PullbackSignal(FakeProxy({"candles": [], "atr": []})).check("X", "5", "down", 1.0, 1.0).reason
    res = PullbackSignal(FakeProxy(error="timeout")).check("X", "5", "down", 1.0, 1.0)
    assert not res.ok and "timeout" in res.reason
