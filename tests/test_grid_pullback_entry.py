"""
grid_mtf: вход по откату (PullbackSignal) вместо HA.
Дистанция по пику, цена не ближе 0.35% к уровню, RSI как раньше.
Прокси, цены и стек подставные.
"""
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from pydantic import ValidationError

from action_resolver.grid_mtf_strategy.entry_checker import EntryChecker
from action_resolver.grid_mtf_strategy.grid_mtf_map_mng import GridMTFMapMng
from action_resolver.grid_mtf_strategy.grid_mtf_schema import GridMTFSchema
from action_resolver.grid_mtf_strategy.status_line import StatusLine

logger = logging.getLogger(__name__)


def tpl(**kw):
    base = dict(
        entry_tf="5", entry_tf_threshold_rsi=40.0,
        entry_bb_rearm_rsi_htf="5", rearm_rsi_htf_threshold=0.0,
        entry_dist_tf_bbw="5", entry_dist_multiplier_bbw=0.5,
        exit_tf_bbw="5", qty_pct="5%",
    )
    base.update(kw)
    return base


def config(side="Sell", entries=(), **kw):
    data = dict(
        symbol="TESTUSDT", side=side, strategy="grid_mtf",
        min_rearm_distance_pct="0.3%", min_profit_pct="0.3%",
        max_profit_bb_pct="35%", sleep_interval=1, exit_guard_enabled=False,
        merge_threshold_pct="100%", pullback_atr_mult=1.0,
        stack={"entries": [
            {"price": p, "qty": 1.0, "fee": 0.0, "initial_qty": 1.0} for p in entries]},
        templates={0: tpl(), 1: tpl(), 2: tpl()},
    )
    data.update(kw)
    return data


class FakeProxy:
    def __init__(self, highs, lows=None, atr=1.0, rsi=50.0, bb_width=2.0):
        lows = lows or [h - 0.5 for h in highs]
        self.candles = [{"open": h, "high": h, "low": l, "close": h, "start": i}
                        for i, (h, l) in enumerate(zip(highs, lows))]
        self.atr = atr
        self.rsi = rsi
        self.bb_width = bb_width

    def get_atr_ohlc(self, symbol, tf, length):
        return {"candles": self.candles, "atr": [self.atr] * len(self.candles)}

    def get_rsi(self, symbol, tf):
        return {"rsi_last_closed": self.rsi}

    def get_bb_ohlc(self, symbol, tf):
        w = self.bb_width
        return {"bb": [{"high": 100 + w / 2, "low": 100 - w / 2, "mid": 100}] * 3}


def make(cfg, proxy, price):
    data = GridMTFSchema(**cfg)
    state = SimpleNamespace(data=data, stack_mng=SimpleNamespace(data=data.stack))
    map_mng = GridMTFMapMng(data.symbol, data.side, data.templates, data.stack, proxy, logger)
    prices = SimpleNamespace(get_active_price=lambda symbol, side: price)
    return EntryChecker(state, map_mng, proxy, prices, data.symbol, data.side)


# --- схема ---

def test_old_field_name_is_error():
    cfg = config()
    cfg["templates"][0] = tpl()
    cfg["templates"][0]["entry_tf_ha_rsi"] = cfg["templates"][0].pop("entry_tf")
    with pytest.raises(ValidationError):
        GridMTFSchema(**cfg)


def test_pullback_atr_mult_required_and_positive():
    cfg = config()
    del cfg["pullback_atr_mult"]
    with pytest.raises(ValidationError):
        GridMTFSchema(**cfg)
    with pytest.raises(ValidationError):
        GridMTFSchema(**config(pullback_atr_mult=0))


# --- вход шорт ---

def test_empty_stack_enters_on_pullback():
    proxy = FakeProxy([100, 105, 104.5])
    res = make(config(), proxy, price=103.9).check()
    assert res.pullback_result.ok and res.distance_check_result.ok
    assert res.entry_allowed and res.pullback_tf == "5"


def test_rsi_still_blocks():
    proxy = FakeProxy([100, 105, 104.5], rsi=30.0)
    res = make(config(), proxy, price=103.9).check()
    assert res.pullback_result.ok and not res.rsi_check_result.ok
    assert not res.entry_allowed


def test_distance_by_peak_not_by_price():
    # уровень 100, required_move = max(0.5*2, 0.35%*~104) = 1 -> порог 101
    # пик 105 > 101, цена 103.9 > 100 + 0.36 -> вход, хотя цена ниже пика
    proxy = FakeProxy([100, 105, 104.5])
    res = make(config(entries=[100.0]), proxy, price=103.9).check()
    d = res.distance_check_result.details
    assert d.threshold == pytest.approx(101.0)
    assert d.rise_ok and d.min_ok and res.entry_allowed


def test_no_rise_no_entry():
    # пик 100.8 не дошёл до порога 101
    proxy = FakeProxy([100, 100.8, 100.6], atr=0.3)
    res = make(config(entries=[100.0]), proxy, price=100.45).check()
    assert res.pullback_result.ok
    assert not res.distance_check_result.details.rise_ok
    assert not res.entry_allowed


def test_too_close_to_level_no_entry():
    # пик 105 был, но цена откатилась почти к уровню 100
    proxy = FakeProxy([100, 105, 101], lows=[99.5, 104, 100.2])
    res = make(config(entries=[100.0]), proxy, price=100.2).check()
    d = res.distance_check_result.details
    assert d.rise_ok and not d.min_ok and not res.entry_allowed


def test_no_double_entry_on_same_shot():
    # выстрел 110, вход по 109, потом откат и подскок: ближайшая вершина
    # 109.5 < порог 109 + 1 -> второго входа нет
    proxy = FakeProxy([100, 110, 109.2, 108.6, 109.5], atr=1.0)
    res = make(config(entries=[100.0, 109.0]), proxy, price=109.4).check()
    assert res.pullback_result.peak == 109.5
    assert not res.distance_check_result.details.rise_ok
    assert not res.entry_allowed


# --- вход лонг (зеркально) ---

def test_long_mirror():
    # уровень 100, падение до 95 (Low), откат вверх 96.1 >= 95 + 1
    highs = [100.5, 96, 95.8]
    lows = [100, 95, 95.3]
    proxy = FakeProxy(highs, lows=lows, rsi=30.0)
    res = make(config(side="Buy", entries=[100.0], templates={
        0: tpl(entry_tf_threshold_rsi=40.0), 1: tpl(entry_tf_threshold_rsi=40.0),
        2: tpl()}), proxy, price=96.1).check()
    assert res.pullback_result.ok and res.pullback_result.peak == 95
    assert res.distance_check_result.ok and res.entry_allowed


# --- строка статуса ---

def test_status_line_shows_pullback():
    proxy = FakeProxy([100, 105, 104.5])
    res = make(config(entries=[100.0]), proxy, price=103.9).check()
    text = StatusLine(side="Sell").build(bid=103.9, ask=104.0, entry_check_result=res).plain
    assert "PULLBACK: (5m) peak=105.0000000(-1)" in text
    assert "[peak]" in text or "[peak+low]" in text
    assert "DIST: peak>101.0000000" in text


def test_status_line_shows_template():
    from action_resolver.grid_mtf_strategy.grid_mtf_map_mng import GridMTFMapMng
    mng = GridMTFMapMng("X", "Sell", {2: object(), 1: object()}, None, None, None)
    assert mng.get_template_status(0) == (1, 1, 2)
    assert mng.get_template_status(1) == (2, 2, 2)
    assert mng.get_template_status(2) is None

    line = StatusLine(side="Sell")
    assert "TEMPLATE: 2 (2/2)" in line.build(bid=1, ask=1, template=(2, 2, 2)).plain
    assert "TEMPLATE: MAX" in line.build(bid=1, ask=1).plain
