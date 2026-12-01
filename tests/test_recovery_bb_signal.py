"""Стратегия recovery: фильтр Боллинджера на сигнал новой Base.

Запуск из корня проекта:
    python -m pytest tests/test_recovery_bb_signal.py -v
"""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from action_resolver.recovery_strategy.recovery_bb_signal import (  # noqa: E402
    RecoveryBbSignal,
)


class FakeProxy:
    def __init__(self):
        self.bb_calls = 0
        self.lower, self.upper = 90.0, 110.0

    def get_ha(self, symbol, tf):
        # Buy: откат (101 < 102), пробой при цене > 101
        # Sell: откат (99 > 98), пробой при цене < 99
        return {
            "prev2": {"HA_high": 102.0, "HA_low": 98.0},
            "prev1": {"HA_high": 101.0, "HA_low": 99.0},
        }

    def get_bb_ohlc(self, symbol, tf):
        self.bb_calls += 1
        return {"bb": [{"high": self.upper, "low": self.lower,
                        "mid": (self.upper + self.lower) / 2}]}


def make(bb):
    proxy = FakeProxy()
    signal = RecoveryBbSignal(proxy, "TESTUSDT", NS(bb=bb))
    return signal, proxy


def test_no_breakout_no_bb_request():
    signal, proxy = make(0.5)
    assert not signal.is_entry("15", "Buy", 100.0).ok
    assert proxy.bb_calls == 0


def test_buy_lower_half_allowed():
    signal, proxy = make(0.6)          # граница 90 + 0.6 * 20 = 102
    assert signal.is_entry("15", "Buy", 101.5).ok


def test_buy_upper_part_blocked():
    signal, proxy = make(0.5)          # граница 100
    assert not signal.is_entry("15", "Buy", 101.5).ok


def test_sell_mirror():
    signal, proxy = make(0.5)          # граница 110 - 10 = 100
    proxy.lower, proxy.upper = 80.0, 100.0   # граница 90
    assert signal.is_entry("15", "Sell", 98.5).ok
    proxy.lower, proxy.upper = 96.0, 116.0   # граница 106
    assert not signal.is_entry("15", "Sell", 98.5).ok


def test_bb_one_disables_filter():
    signal, proxy = make(1.0)
    proxy.lower, proxy.upper = 50.0, 60.0    # цена выше канала
    assert signal.is_entry("15", "Buy", 101.5).ok
    assert proxy.bb_calls == 0
