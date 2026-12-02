"""Hedge 3 + кэшфлоу обеих сторон: прогон HedgeModeMng на поддельном proxy.

Запуск из корня проекта:
    python -m pytest tests/test_hedge3_cashflow.py -v
"""
import logging
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parents[1]      # prog
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))            # V22: импорты вида prog.xxx

from action_resolver.hedge_3_strategy.hedge_mode_mng import HedgeModeMng   # noqa: E402
from action_resolver.hedge_3_strategy.hedge_mode_selector import HedgeMode  # noqa: E402

# Стек хеджа ARIA (из конфига): 22 монеты
ARIA_STACK = [(0.37535, 2, 0.00123866, 3), (0.37365, 3, 0.00123305, 3),
              (0.36277, 3, 0.00119715, 3), (0.36038, 3, 0.00118926, 3),
              (0.358, 3, 0.0011814, 3), (0.3554, 2, 0.00117282, 3),
              (0.36553, 2, 0.00080417, 2), (0.36755, 2, 0.00080861, 2),
              (0.37033, 2, 0.00081473, 2)]


def cashflow(status="ok", cash=1.987266, qty=136.0, exchange_qty=136.0, msg=""):
    return {"status": status, "message": msg, "cash": cash,
            "trades_cash": 0.708630, "fees": -1.254294, "funding": 2.532930,
            "qty": qty, "exchange_qty": exchange_qty,
            "qty_diff": qty - exchange_qty, "updated_at": 0.0}


# Кэшфлоу хеджевой стороны, совпадающий со стеком ARIA (только Hedge 3):
# лонг 22 монеты, cash = -(покупки) - комиссии
ARIA_HEDGE_QTY = float(sum(q for _, q, _, _ in ARIA_STACK))
ARIA_HEDGE_CASH = -sum(p * q for p, q, _, _ in ARIA_STACK) - sum(
    f * q / i for _, q, f, i in ARIA_STACK)


def hedge_cashflow(qty=ARIA_HEDGE_QTY, cash=ARIA_HEDGE_CASH, status="ok",
                   exchange_qty=None, msg=""):
    exchange_qty = qty if exchange_qty is None else exchange_qty
    return {"status": status, "message": msg, "cash": cash,
            "trades_cash": cash, "fees": 0.0, "funding": 0.0,
            "qty": qty, "exchange_qty": exchange_qty,
            "qty_diff": qty - exchange_qty, "updated_at": 0.0}


class FakeProxy:
    """Как proxy_driver для ARIA 30.11: шорт 136, Bybit показывает ~-2$.
    cf - кэшфлоу основной стороны, hedge_cf - хеджевой."""

    def __init__(self, main_side="Sell"):
        self.main_side = main_side
        self.cf = cashflow()
        self.hedge_cf = hedge_cashflow()
        self.bid, self.ask = 0.35445, 0.35465
        self.calls = []
        self.ha_color = "green"
        self.ha_calls = []

    def get_ticker(self, symbol):
        return {"bid": self.bid, "ask": self.ask}

    def get_ha(self, symbol, tf):
        self.ha_calls.append(tf)
        return {"curr": {"color": self.ha_color}}

    def get_position(self, symbol, side):
        assert side == self.main_side, "хедж берётся из кэшфлоу, не с биржи"
        return {"size": 136.0, "entry_price": 0.34025432}

    def get_balance(self):
        return 290.0

    def get_side_cashflow(self, symbol, side, since):
        self.calls.append((symbol, side, since))
        return self.cf if side == self.main_side else self.hedge_cf


class TI:
    def get_valid_order_qty(self, q):
        return round(q)


def make(proxy=None, hedge_side="Buy", trend_tf="5"):
    proxy = proxy or FakeProxy()
    data = NS(symbol="ARIAUSDT", side=hedge_side, hedge_step_pct=0.5, hedge_qty_pct=2.0,
              profit_tolerance_pct=0.2, loss_tolerance_pct=0.05,
              protect_max_loss_pct=10.0, cashflow_since=date(2026, 10, 1),
              build_trend_tf=trend_tf)
    entries = [NS(price=p, qty=q, fee=f, initial_qty=i) for p, q, f, i in ARIA_STACK]
    ss = NS(data=data, stack_mng=NS(data=NS(entries=entries)))
    app_ctx = NS(proxy_driver=proxy, logger=logging.getLogger("test_hedge3"))
    return HedgeModeMng(app_ctx, ss, TI(), unwinder=NS()), proxy


def test_init_calls_cashflow_both_sides_with_config_date():
    mng, proxy = make()
    assert proxy.calls == [("ARIAUSDT", "Sell", "2026-10-01"),
                           ("ARIAUSDT", "Buy", "2026-10-01")]


@pytest.mark.parametrize("status", ["error", "mismatch"])
def test_init_fails_on_error_or_mismatch(status):
    proxy = FakeProxy()
    proxy.cf = cashflow(status=status, msg="тест")
    with pytest.raises(RuntimeError):
        make(proxy)


def test_real_loss_drives_protection():
    """Bybit: -2$ (хедж избыточен). Реально: -46$ > лимита 29$ -> защита 100%."""
    mng, proxy = make()
    ctx = mng._load_context()
    assert ctx.main_unrealised_pnl == pytest.approx(-1.97, abs=0.02)   # картинка Bybit
    assert ctx.main_result == pytest.approx(1.987266 - 136 * 0.35465)  # ~ -46.24
    result, status = mng._check_with_context(ctx)
    assert status.scheme == "A"
    assert status.protection_current == pytest.approx(22 / 136)
    assert status.protection_required == pytest.approx(1.0)
    assert status.mode == HedgeMode.BUILD
    assert status.pnl == pytest.approx(ctx.main_result)
    assert status.bybit_pnl == pytest.approx(ctx.main_unrealised_pnl)
    assert status.breakeven == pytest.approx(1.987266 / 136)


def test_small_mismatch_works_with_warning():
    mng, proxy = make()
    proxy.cf = cashflow(status="mismatch", qty=136.0, exchange_qty=137.0, msg="тест")
    ctx = mng._load_context()          # 1 монета * 0.355 = 0.35$ < 5% от 29$
    assert ctx.main_cf_qty == 136.0


def test_big_mismatch_stops():
    mng, proxy = make()
    proxy.cf = cashflow(status="mismatch", qty=136.0, exchange_qty=146.0, msg="тест")
    with pytest.raises(RuntimeError):  # 10 монет * 0.355 = 3.5$ >= 1.45$
        mng._load_context()


def test_error_in_cycle_stops():
    mng, proxy = make()
    proxy.cf = cashflow(status="error", msg="тест")
    with pytest.raises(RuntimeError):
        mng._load_context()


def test_real_profit_gives_scheme_b():
    """Реальный результат основной в плюсе -> схема B, даже если Bybit в минусе."""
    mng, proxy = make()
    proxy.cf = cashflow(cash=136 * 0.36)             # продано дороже текущей цены
    mng.unwind_advisor = NS(check=lambda config, entries: None)
    ctx = mng._load_context()
    assert ctx.main_result > 0
    _, status = mng._check_with_context(ctx)
    assert status.scheme == "B"


def test_status_line():
    from action_resolver.hedge_3_strategy.hedge_3_strategy import Hedge3Strategy
    mng, proxy = make()
    _, status = mng._check_with_context(mng._load_context())
    fake_self = NS(state_store=NS(data=NS(recovery_enabled=False, recovery_timeframe="120",
                                          build_trend_tf="5")))
    line = Hedge3Strategy._Hedge3Strategy__build_status_line(fake_self, status)
    assert "PNL: -46.2" in line and "(Bybit -1.9" in line and "BE: 0.014612" in line



# --- Фильтр тренда на достройку ----------------------------------------------

def far_from_levels(proxy):
    """Цена далеко от уровней стека - дистанция позволяет ставить уровень."""
    proxy.bid, proxy.ask = 0.3450, 0.3452


@pytest.mark.parametrize("color,allowed", [("green", True), ("red", False), ("doji", False)])
def test_trend_filter_long_hedge(color, allowed):
    mng, proxy = make()
    far_from_levels(proxy)
    proxy.ha_color = color
    result, status = mng._check_with_context(mng._load_context())
    assert status.mode == HedgeMode.BUILD
    assert result.distance_allowed
    assert result.allowed is allowed
    assert status.trend_blocked is (not allowed)
    assert status.trend_color == color
    assert proxy.ha_calls == ["5"]


@pytest.mark.parametrize("color,allowed", [("red", True), ("green", False), ("doji", False)])
def test_trend_filter_short_hedge_mirror(color, allowed):
    """Основная в лонге, хедж шорт: достройка только на красной свече."""
    proxy = FakeProxy(main_side="Buy")
    proxy.cf = cashflow(cash=-136 * 0.40)            # лонг куплен дороже - реальный убыток
    proxy.hedge_cf = hedge_cashflow(qty=0.0, cash=0.0)   # шортов нет
    mng, _ = make(proxy, hedge_side="Sell")
    proxy.bid, proxy.ask = 0.3450, 0.3452
    proxy.ha_color = color
    mng.state_store.stack_mng.data.entries = []      # хеджа нет - дистанция свободна
    result, status = mng._check_with_context(mng._load_context())
    assert status.mode == HedgeMode.BUILD
    assert result.allowed is allowed
    assert status.trend_blocked is (not allowed)


def test_trend_not_asked_when_distance_blocked():
    """Цена рядом с уровнем - уровень и так не ставится, свечу не спрашиваем."""
    mng, proxy = make()                              # 0.3546 - рядом с уровнем 0.3554
    result, status = mng._check_with_context(mng._load_context())
    assert status.mode == HedgeMode.BUILD and not result.distance_allowed
    assert proxy.ha_calls == []


def test_trend_not_asked_without_build():
    """Реальный результат в плюсе - схема B, свечу не спрашиваем."""
    mng, proxy = make()
    proxy.cf = cashflow(cash=136 * 0.36)
    mng.unwind_advisor = NS(check=lambda config, entries: None)
    mng._check_with_context(mng._load_context())
    assert proxy.ha_calls == []


def test_warning_for_big_trend_tf(caplog):
    with caplog.at_level(logging.WARNING):
        make(trend_tf="60")
    assert "build_trend_tf=60" in caplog.text
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        make(trend_tf="15")
    assert "build_trend_tf" not in caplog.text


def test_status_line_trend_blocked():
    from action_resolver.hedge_3_strategy.hedge_3_strategy import Hedge3Strategy
    mng, proxy = make()
    far_from_levels(proxy)
    proxy.ha_color = "red"
    _, status = mng._check_with_context(mng._load_context())
    fake_self = NS(state_store=NS(data=NS(recovery_enabled=False, recovery_timeframe="120",
                                          build_trend_tf="5")))
    line = Hedge3Strategy._Hedge3Strategy__build_status_line(fake_self, status)
    assert "MODE: BUILD ⏸ TREND 🔴 5" in line


# --- Защита по всей хеджевой стороне (все боты) ------------------------------

def test_protection_counts_whole_hedge_side():
    """Другие боты держат лонг: защита считается по всей стороне, не по стеку."""
    proxy = FakeProxy()
    proxy.hedge_cf = hedge_cashflow(qty=60.0, cash=-60 * 0.355)
    mng, _ = make(proxy)
    _, status = mng._check_with_context(mng._load_context())
    assert status.protection_current == pytest.approx(60 / 136)
    assert status.hedge_side_qty == 60.0
    assert status.own_hedge_qty == ARIA_HEDGE_QTY


def test_symbol_result_includes_hedge_side_cash():
    """Прибыль хеджевой стороны (в т.ч. чужая) уменьшает чистый убыток."""
    proxy = FakeProxy()
    # Лонг 22 куплен дёшево: прибыль ~ 22 * (0.35445 - 0.20) = +3.4$
    proxy.hedge_cf = hedge_cashflow(qty=22.0, cash=-22 * 0.20)
    mng, _ = make(proxy)
    ctx = mng._load_context()
    assert ctx.hedge_result == pytest.approx(-22 * 0.20 + 22 * 0.35445)
    assert ctx.symbol_result == pytest.approx(ctx.main_result + ctx.hedge_result)


def test_overprotected_without_own_levels_holds():
    """Перезащита за счёт чужих лонгов, своих уровней нет -> ничего не делаем."""
    proxy = FakeProxy()
    proxy.hedge_cf = hedge_cashflow(qty=136.0, cash=-136 * 0.3545)
    proxy.cf = cashflow(cash=136 * 0.3540)            # убыток небольшой
    mng, _ = make(proxy)
    mng.state_store.stack_mng.data.entries = []
    result, status = mng._check_with_context(mng._load_context())
    assert status.scheme == "A"
    assert status.mode == HedgeMode.HOLD
    assert status.unwind_no_own


def test_unwind_steps_capped_by_own_stack():
    """Сворачивать можно не больше своего стека."""
    proxy = FakeProxy()
    proxy.hedge_cf = hedge_cashflow(qty=136.0, cash=-136 * 0.3545)
    proxy.cf = cashflow(cash=136 * 0.3540)
    mng, _ = make(proxy)
    calls = []

    def check_breakeven(levels, side, qty, price, min_pnl, profit_order):
        calls.append(qty)
        return None

    mng.unwinder = NS(check_breakeven=check_breakeven)
    mng._check_with_context(mng._load_context())
    # шаг = 2% от 136 ~ 3 монеты, свой стек 22 -> не больше 8 шагов (24)
    assert calls and max(calls) <= 24


def test_wait_cashflow_after_own_fill():
    """Своё исполнение: пока кэшфлоу его не учёл - HOLD (WAIT CASHFLOW)."""
    mng, proxy = make()
    far_from_levels(proxy)
    mng._check_with_context(mng._load_context())       # цикл 1: BUILD

    # Исполнился свой уровень 3 монеты, кэшфлоу ещё старый (22)
    entries = mng.state_store.stack_mng.data.entries
    entries.append(NS(price=0.3451, qty=3, fee=0.001, initial_qty=3))
    proxy.hedge_cf = hedge_cashflow(qty=ARIA_HEDGE_QTY, exchange_qty=25.0,
                                    status="mismatch")
    _, status = mng._check_with_context(mng._load_context())
    assert status.mode == HedgeMode.HOLD and status.cashflow_wait

    # Кэшфлоу учёл исполнение и совпал с биржей -> регулятор снова работает
    proxy.hedge_cf = hedge_cashflow(qty=25.0, cash=ARIA_HEDGE_CASH - 3 * 0.3451)
    _, status = mng._check_with_context(mng._load_context())
    assert not status.cashflow_wait
    assert status.mode == HedgeMode.BUILD
    assert status.hedge_side_qty == 25.0


def test_wait_cashflow_timeout_releases(monkeypatch):
    mng, proxy = make()
    far_from_levels(proxy)
    mng._check_with_context(mng._load_context())
    mng.state_store.stack_mng.data.entries.append(
        NS(price=0.3451, qty=3, fee=0.001, initial_qty=3))
    _, status = mng._check_with_context(mng._load_context())
    assert status.cashflow_wait
    mng._cf_wait_started -= mng.CF_WAIT_WARN_AFTER + 1
    _, status = mng._check_with_context(mng._load_context())
    assert not status.cashflow_wait


def test_status_line_shows_hedge_side_and_symbol_pnl():
    from action_resolver.hedge_3_strategy.hedge_3_strategy import Hedge3Strategy
    proxy = FakeProxy()
    proxy.hedge_cf = hedge_cashflow(qty=60.0, cash=-60 * 0.355)
    mng, _ = make(proxy)
    _, status = mng._check_with_context(mng._load_context())
    fake_self = NS(state_store=NS(data=NS(recovery_enabled=False, recovery_timeframe="120",
                                          build_trend_tf="5")))
    line = Hedge3Strategy._Hedge3Strategy__build_status_line(fake_self, status)
    assert "HEDGE: 60 (own 22)" in line
    assert "HEDGE PNL:" in line and "SYMBOL PNL:" in line
