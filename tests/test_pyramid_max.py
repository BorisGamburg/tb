"""pyramid_max: прогон стратегии на поддельном proxy и исполнении.

Запуск из корня проекта:
    python -m pytest tests/test_pyramid_max.py -v
"""
import logging
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from action_processor.accounting import Accounting  # noqa: E402
from action_processor.action import Action  # noqa: E402
from action_processor.execution.execution_result import ExecutionResult  # noqa: E402
from action_processor.execution.limit_order_result import LimitOrderStatus  # noqa: E402
from action_processor.state.stack_schema import StackElem  # noqa: E402
from action_processor.state.state import State  # noqa: E402
from common.compensation.compensation_planner import CompensationPlanner  # noqa: E402
from common.market_service import MarketService  # noqa: E402
from common.trading_info import TradingInfo  # noqa: E402
from action_resolver.pyramid_max_strategy import max_strategy  # noqa: E402
from action_resolver.pyramid_max_strategy.max_schema import MaxSchema  # noqa: E402
from action_resolver.pyramid_2_strategy.pyramid_mode_resolver import (  # noqa: E402
    PyramidModeResolver,
)

FEE = 0.00055
ATR = 1.0  # шаг = 2 ATR = 2.0


def ha(color, low, high):
    return {"color": color, "HA_low": low, "HA_high": high,
            "HA_open": 0, "HA_close": 0, "start": 0}


# Сигнал Base (лонг): откат (HA_high prev1 < prev2), пробой
BUY_SIGNAL = {
    "prev2": ha("red", 98.0, 101.0),
    "prev1": ha("red", 97.5, 100.0),
    "curr": ha("green", 99.0, 100.6),
}
NO_SIGNAL = {
    "prev2": ha("green", 98.0, 101.0),
    "prev1": ha("green", 99.0, 102.0),
    "curr": ha("green", 101.0, 103.0),
}


class FakeProxy:
    def __init__(self):
        self.bid, self.ask = 100.49, 100.51
        self.ha = {"15": NO_SIGNAL, "60": NO_SIGNAL}
        self.bb = {"lower": 95.0, "upper": 115.0, "mid": 105.0}
        self.balance = 10_000.0

    def set_price(self, price):
        self.bid, self.ask = price - 0.01, price + 0.01

    def get_ticker(self, symbol):
        return {"bid": self.bid, "ask": self.ask}

    def get_last_price(self, symbol):
        return (self.bid + self.ask) / 2

    def get_balance(self):
        return self.balance

    def get_ha(self, symbol, tf):
        return self.ha[tf]

    def get_atr_ohlc(self, symbol, tf, length=14):
        return {"candles": [], "atr": [ATR, ATR, 0.0]}

    def get_bb_ohlc(self, symbol, tf):
        return {"bb": [{"high": self.bb["upper"], "low": self.bb["lower"],
                        "mid": self.bb["mid"]}]}


class FakeExecution:
    """Лимитный ордер исполняется сразу и целиком: OPEN по ask,
    CLOSE по limit_price (или bid)."""

    def __init__(self, proxy):
        self.proxy = proxy
        self.orders = []

    def execute(self, command, exit_type=None):
        if command.action == Action.OPEN:
            price = self.proxy.ask
        else:
            price = command.limit_price or self.proxy.bid
        self.orders.append((command.action, command.reason, command.qty, price))
        return ExecutionResult(
            action_command=command, price=price, qty=command.qty,
            fee=command.qty * price * FEE, executed=True,
            status=LimitOrderStatus.FILLED,
        )


class FakeActionService:
    def __init__(self, app_ctx, state_store, trading_info):
        self.execution = FakeExecution(app_ctx.proxy_driver)
        self.accounting = Accounting(state_store, app_ctx.logger)

    def process_action(self, command, exit_type=None):
        res = self.execution.execute(command)
        self.accounting.apply(action=res.action_command.action, price=res.price,
                              qty=res.qty, fee=res.fee,
                              levels=res.action_command.levels)
        return res


CONFIG = {
    "symbol": "TESTUSDT", "side": "Buy", "strategy": "pyramid_max",
    "recovery_tf": {"index": 0, "steps": [{"tf": "15", "bb": 0.5},
                                          {"tf": "60", "bb": 0.5}]},
    "open_qty_pct": "1%", "open_step_pct": "1%",
    "step_atr_mult": 2.0, "tp_atr_mult": 10.0,
    "pair_close_band_pct": "0.1%", "stack_close_band_pct": "0.3%",
    "two_levels_close_min_steps": 1.5, "min_pnl": 0.0, "max_stack_pct_of_balance": "90%",
    "sleep_interval": 1.0, "stack": {"entries": []},
}


@pytest.fixture
def bot(tmp_path, monkeypatch):
    monkeypatch.setattr(max_strategy, "ActionService", FakeActionService)
    cfg = tmp_path / "max.yaml"
    cfg.write_text(yaml.safe_dump(CONFIG), encoding="utf-8")

    logger = logging.getLogger("test_pyramid_max")
    proxy = FakeProxy()
    app_ctx = NS(proxy_driver=proxy, logger=logger,
                 price_service=MarketService(proxy))
    data = MaxSchema.model_validate(yaml.safe_load(cfg.read_text()))
    state = State(config_file=cfg, config_data=data, logger=logger)
    ti = TradingInfo(symbol="TESTUSDT", qty_step=0.1, min_qty=0.1,
                     fee_taker=FEE)
    strategy = max_strategy.PyramidMaxStrategy(state, app_ctx, ti)
    return NS(strategy=strategy, proxy=proxy, state=state, data=data,
              orders=strategy.action_service.execution.orders)


def prices(bot):
    return sorted(level.price for level in bot.data.stack.entries)


def add_level(bot, price, qty=1.0):
    bot.data.stack.entries.append(StackElem(
        price=price, qty=qty, initial_qty=qty, fee=qty * price * FEE))


# ---------------------------------------------------------------- Base


def test_base_opens_on_signal_and_records_tf_and_anchor(bot):
    bot.strategy.resolve()
    assert bot.data.stack.entries == []

    bot.proxy.ha["15"] = BUY_SIGNAL
    bot.strategy.resolve()

    assert prices(bot) == [100.51]
    assert bot.data.stack_tf == "15"          # ТФ Base, не следующей ступени
    assert bot.data.recovery_tf.tf == "60"    # лесенка сдвинулась
    assert bot.data.tp_anchor == 97.5         # min HA_low трёх свечей


def test_base_opens_without_color_change(bot):
    # Смена цвета больше не требуется: все свечи зелёные, Base открывается
    signal = dict(BUY_SIGNAL)
    signal["prev2"] = ha("green", 98.0, 101.0)
    signal["prev1"] = ha("green", 97.5, 100.0)
    bot.proxy.ha["15"] = signal

    bot.strategy.resolve()

    assert len(bot.data.stack.entries) == 1


def test_base_blocked_by_bollinger(bot):
    bot.proxy.ha["15"] = BUY_SIGNAL
    bot.proxy.bb = {"lower": 80.0, "upper": 104.0, "mid": 92.0}  # 92 < 100.5

    res = bot.strategy.resolve()

    assert bot.data.stack.entries == []
    assert "BB FILTER" in res.status

    bot.data.recovery_tf.steps[0].bb = 1.0  # фильтр выключен
    bot.strategy.resolve()
    assert len(bot.data.stack.entries) == 1


# ---------------------------------------------------------------- PROFIT


def start_stack(bot):
    bot.proxy.ha["15"] = BUY_SIGNAL
    bot.strategy.resolve()
    bot.proxy.ha["15"] = NO_SIGNAL
    bot.proxy.ha["60"] = NO_SIGNAL


def test_extension_by_atr_step(bot):
    start_stack(bot)                       # base 100.51, шаг 2.0

    bot.proxy.set_price(102.0)             # ask 102.01 < 102.51
    bot.strategy.resolve()
    assert len(bot.data.stack.entries) == 1

    # Фильтра цвета нет: открывается только по цене
    bot.proxy.set_price(102.6)
    bot.strategy.resolve()
    assert prices(bot) == [100.51, 102.61]


def test_collapse_full_pair_then_reopen_by_price(bot):
    start_stack(bot)
    for p in (102.6, 104.7, 106.8):
        bot.proxy.set_price(p)
        bot.strategy.resolve()
    assert len(bot.data.stack.entries) == 4   # 100.51 102.61 104.71 106.81

    # Колебание у вершины выше полосы пары: ничего
    bot.proxy.set_price(106.5)
    bot.strategy.resolve()
    assert len(bot.data.stack.entries) == 4

    # Откат в полосу пары: BE с комиссиями ~105.88, верх полосы ~105.98
    bot.proxy.set_price(105.95)
    res = bot.strategy.resolve()
    assert "COLLAPSE: FULL" in res.status
    assert prices(bot) == [100.51, 102.61]

    # Фильтра цвета нет: цена выше 102.61 + шаг -> уровень открывается снова
    bot.strategy.resolve()
    assert len(bot.data.stack.entries) == 3


def test_collapse_partial_on_gap(bot):
    start_stack(bot)
    for p in (102.6, 104.7, 106.8):
        bot.proxy.set_price(p)
        bot.strategy.resolve()
    # 100.51, 102.61, 104.71, 106.81. Пара 104.71/106.81, BE ~105.88.
    # Гэп до 105.5: донор +0.79, верхний -1.31 -> частично.
    # BE стека ~103.7 далеко: закрытия по BE нет.
    bot.proxy.set_price(105.5)
    res = bot.strategy.resolve()

    assert "COLLAPSE: PARTIAL" in res.status
    levels = sorted(bot.data.stack.entries, key=lambda lv: lv.price)
    assert [lv.price for lv in levels] == [100.51, 102.61, 106.81]
    assert levels[0].qty == levels[1].qty == 0.9   # Base и 2-й не тронуты
    assert 0 < levels[2].qty < 0.9                 # остаток верхнего


def assert_new_cycle(bot):
    """После полного закрытия: бот не останавливается, лесенка на первой
    ступени, состояние прошлой пирамиды обнулено."""
    assert not bot.strategy.finished
    assert bot.data.recovery_tf.tf == "15"
    assert bot.data.stack_tf is None
    assert bot.data.tp_anchor is None


def test_take_profit_closes_all_and_starts_new_cycle(bot):
    start_stack(bot)
    bot.proxy.set_price(102.6)
    bot.strategy.resolve()
    assert not bot.strategy.finished

    # TP = anchor 97.5 + 10 * ATR = 107.5
    bot.proxy.set_price(107.6)
    res = bot.strategy.resolve()

    assert "TP CLOSE: FILLED" in res.status
    assert bot.data.stack.entries == []
    assert_new_cycle(bot)

    # Новый цикл: Base снова открывается на первой ступени
    bot.proxy.set_price(100.5)
    bot.proxy.ha["15"] = BUY_SIGNAL
    bot.strategy.resolve()
    assert prices(bot) == [100.51]
    assert bot.data.stack_tf == "15"


def test_reversal_closes_above_be(bot):
    start_stack(bot)
    bot.proxy.set_price(102.6)
    bot.strategy.resolve()
    bot.proxy.set_price(102.7)
    # Пробой вниз на stack_tf=15: HA_low prev1 выше prev2, цена ниже
    bot.proxy.ha["15"] = {
        "prev2": ha("green", 101.0, 103.0),
        "prev1": ha("green", 102.8, 103.5),
        "curr": ha("red", 102.0, 103.0),
    }
    res = bot.strategy.resolve()

    assert "REVERSAL CLOSE: FILLED" in res.status
    assert_new_cycle(bot)


def test_be_close_two_levels_respects_two_levels_close_min_steps(bot):
    start_stack(bot)
    bot.proxy.set_price(102.6)
    bot.strategy.resolve()               # 100.51 / 102.61 = 1.05 шага

    be = bot.state.stack_mng.calculate_break_even_price("Buy", FEE)
    bot.proxy.set_price(be * 1.001 + 0.01)   # bid в полосе 0.3 % над BE
    res = bot.strategy.resolve()
    assert "WAITING FOR DISTANCE" in res.status
    assert len(bot.data.stack.entries) == 2

    bot.data.two_levels_close_min_steps = 1.0
    bot.strategy.resolve()
    assert bot.data.stack.entries == []
    assert_new_cycle(bot)


def test_single_base_below_be_goes_to_recovery(bot):
    start_stack(bot)
    bot.proxy.set_price(99.0)
    bot.strategy.resolve()
    mode = PyramidModeResolver.resolve(
        "Buy", bot.proxy.bid, bot.state.stack_mng, FEE)
    assert mode == PyramidModeResolver.RECOVERY_MODE
    assert len(bot.data.stack.entries) == 1
    assert not bot.strategy.finished


def test_recovery_new_base_rewrites_tf_and_anchor(bot):
    start_stack(bot)                       # base 100.51 на 15, лесенка -> 60
    bot.proxy.set_price(97.0)
    bot.proxy.ha["60"] = {
        "prev2": ha("red", 96.0, 99.0),
        "prev1": ha("red", 95.5, 96.9),
        "curr": ha("green", 96.5, 97.2),
    }
    bot.proxy.bb = {"lower": 94.0, "upper": 110.0, "mid": 102.0}
    bot.strategy.resolve()

    assert prices(bot) == [97.01, 100.51]
    assert bot.data.stack_tf == "60"
    assert bot.data.tp_anchor == 95.5


# ---------------------------------------------------------------- planner


def lv(price, qty=1.0):
    return NS(price=price, qty=qty, fee=0.0, initial_qty=qty)


def test_planner_plan_unchanged_uses_base_as_donor():
    planner = CompensationPlanner(qty_step=0.1, min_qty=0.1, fee_taker=0.0)
    base, mid, top = lv(100), lv(110), lv(120)
    plan = planner.plan([top, mid, base], "Buy", 105.0, 0.0)
    assert plan.base_level is base
    assert [r.level for r in plan.reductions] == [top]   # самый убыточный
    assert plan.reductions[0].qty == pytest.approx(0.3)


def test_planner_pair_uses_lower_level_as_donor():
    """Сворачивание передаёт планировщику только пару: донор - нижний."""
    planner = CompensationPlanner(qty_step=0.1, min_qty=0.1, fee_taker=0.0)
    donor, top = lv(110), lv(120)
    plan = planner.plan([top, donor], "Buy", 115.0, 0.0)
    assert plan.base_level is donor
    assert plan.reductions[0].qty == pytest.approx(1.0)
    plan = planner.plan([top, donor], "Buy", 112.0, 0.0)
    assert plan.reductions[0].qty == pytest.approx(0.2)
