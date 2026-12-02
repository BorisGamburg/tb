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
from common.market_service import MarketService  # noqa: E402
from common.trading_info import TradingInfo  # noqa: E402
from action_resolver.pyramid_max_strategy import max_strategy  # noqa: E402
from action_resolver.pyramid_max_strategy.max_schema import MaxSchema  # noqa: E402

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
    "max_stack_pct_of_balance": "90%",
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


def test_extension_skipped_near_old_level(bot):
    """Висящий старый уровень ближе шага - расширение не ставится."""
    start_stack(bot)                       # base 100.51
    add_level(bot, 103.0)                  # старый уровень в минусе

    bot.proxy.set_price(102.6)             # цель 102.51 пройдена, но 103.0 рядом
    res = bot.strategy.resolve()
    assert "TOO CLOSE TO LEVEL 103.0" in res.status
    assert prices(bot) == [100.51, 103.0]

    # Цена ушла выше старого уровня на шаг: расширение от него
    bot.proxy.set_price(105.1)
    bot.strategy.resolve()
    assert prices(bot) == [100.51, 103.0, 105.11]


def assert_new_cycle(bot):
    """После закрытия по TP/развороту: бот не останавливается, лесенка на
    первой ступени, состояние прошлой пирамиды обнулено."""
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


def test_take_profit_closes_only_profitable_levels(bot):
    """Старый уровень выше цены в минусе - остаётся в стеке."""
    start_stack(bot)
    add_level(bot, 110.0)                  # старый висящий уровень
    bot.proxy.set_price(102.6)
    bot.strategy.resolve()                 # расширение 102.61
    assert prices(bot) == [100.51, 102.61, 110.0]

    bot.proxy.set_price(107.6)             # TP 107.5
    res = bot.strategy.resolve()

    assert "TP CLOSE: FILLED" in res.status
    assert prices(bot) == [110.0]
    assert_new_cycle(bot)


REVERSAL_DOWN = {
    "prev2": ha("green", 101.0, 103.0),
    "prev1": ha("green", 102.8, 103.5),
    "curr": ha("red", 102.0, 103.0),
}


def test_reversal_closes_profitable(bot):
    start_stack(bot)
    bot.proxy.set_price(102.6)
    bot.strategy.resolve()
    bot.proxy.set_price(102.7)
    bot.proxy.ha["15"] = REVERSAL_DOWN     # пробой вниз на stack_tf=15
    res = bot.strategy.resolve()

    # 100.51 в плюсе - закрыт; 102.61 с комиссиями ещё в минусе - висит
    assert "REVERSAL CLOSE: FILLED" in res.status
    assert prices(bot) == [102.61]
    assert_new_cycle(bot)


def test_reversal_ignores_stack_be(bot):
    """BE всего стека выше цены из-за старого уровня, но разворот всё равно
    забирает уровни в плюсе."""
    start_stack(bot)                       # base 100.51
    add_level(bot, 106.0)                  # старый уровень, BE стека ~103.4
    bot.proxy.set_price(102.0)
    bot.proxy.ha["15"] = {
        "prev2": ha("green", 101.0, 103.0),
        "prev1": ha("green", 102.5, 103.5),
        "curr": ha("red", 101.5, 102.5),
    }
    res = bot.strategy.resolve()

    assert "REVERSAL CLOSE: FILLED" in res.status
    assert prices(bot) == [106.0]
    assert_new_cycle(bot)


def test_no_be_close_and_no_collapse(bot):
    """Откат к BE стека и к BE верхней пары ничего не закрывает."""
    start_stack(bot)
    for p in (102.6, 104.7, 106.8):
        bot.proxy.set_price(p)
        bot.strategy.resolve()
    assert len(bot.data.stack.entries) == 4

    for p in (105.9, 105.5, 104.0):
        bot.proxy.set_price(p)
        bot.strategy.resolve()
    assert len(bot.data.stack.entries) == 4


def test_nothing_in_profit_is_recovery(bot):
    start_stack(bot)
    bot.proxy.set_price(99.0)
    res = bot.strategy.resolve()
    assert bot.strategy._resolve_mode(bot.proxy.bid) == max_strategy.RECOVERY_MODE
    assert "RECOVERY" in res.status
    assert len(bot.data.stack.entries) == 1
    assert not bot.strategy.finished


def test_recovery_new_base_rewrites_tf_and_anchor_without_compensation(bot):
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

    # Новая Base в плюсе: компенсации нет, старая Base висит
    bot.proxy.ha["60"] = {                 # ни входа, ни разворота
        "prev2": ha("green", 90.0, 101.0),
        "prev1": ha("green", 89.0, 100.0),
        "curr": ha("green", 95.0, 99.0),
    }
    bot.proxy.set_price(98.8)
    bot.strategy.resolve()
    assert prices(bot) == [97.01, 100.51]

    # Цель расширения 99.01 пройдена, но 100.51 ближе шага
    bot.proxy.set_price(99.1)
    res = bot.strategy.resolve()
    assert "TOO CLOSE TO LEVEL 100.51" in res.status
    assert prices(bot) == [97.01, 100.51]
