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
from pydantic import ValidationError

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
        self.ha = {"15": NO_SIGNAL, "60": NO_SIGNAL, "240": NO_SIGNAL}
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


class FakeTelegram:
    def __init__(self):
        self.messages = []

    def send_telegram_message(self, msg):
        self.messages.append(msg)


CONFIG = {
    "symbol": "TESTUSDT", "side": "Buy", "strategy": "pyramid_max",
    "tf_ladder": {"index": 0, "steps": [{"tf": "15", "bb": 0.5},
                                          {"tf": "60", "bb": 0.5},
                                          {"tf": "240", "bb": 0.5}]},
    "open_qty_pct": "1%",
    "step_atr_mult": 2.0, "take_profit_levels": 2,
    "max_stack_pct_of_balance": "90%",
    "sleep_interval": 1.0, "order_notifications_enabled": False,
    "pyramid_front_price": None,
    "stack": {"entries": []},
}


@pytest.fixture
def bot(tmp_path, monkeypatch):
    monkeypatch.setattr(max_strategy, "ActionService", FakeActionService)
    cfg = tmp_path / "max.yaml"
    cfg.write_text(yaml.safe_dump(CONFIG), encoding="utf-8")

    logger = logging.getLogger("test_pyramid_max")
    proxy = FakeProxy()
    telegram = FakeTelegram()
    app_ctx = NS(proxy_driver=proxy, logger=logger,
                 price_service=MarketService(proxy), telegram=telegram)
    data = MaxSchema.model_validate(yaml.safe_load(cfg.read_text()))
    state = State(config_file=cfg, config_data=data, logger=logger)
    ti = TradingInfo(symbol="TESTUSDT", qty_step=0.1, min_qty=0.1,
                     fee_taker=FEE)
    strategy = max_strategy.PyramidMaxStrategy(state, app_ctx, ti)
    return NS(strategy=strategy, proxy=proxy, state=state, data=data,
              orders=strategy.action_service.execution.orders,
              telegram=telegram.messages)


def prices(bot):
    return sorted(round(level.price, 6) for level in bot.data.stack.entries)


def add_level(bot, price, qty=1.0):
    bot.data.stack.entries.append(StackElem(
        price=price, qty=qty, initial_qty=qty, fee=qty * price * FEE))


# ---------------------------------------------------------------- Base


def test_base_opens_on_signal_and_records_tf_and_front(bot):
    bot.strategy.resolve()
    assert bot.data.stack.entries == []

    bot.proxy.ha["15"] = BUY_SIGNAL
    bot.strategy.resolve()

    assert prices(bot) == [100.51]
    assert bot.data.tf_ladder.index == 1
    assert bot.data.tf_ladder.pyramid_tf == "15"   # пирамида на ступени Base
    assert bot.data.tf_ladder.tf == "60"           # новая Base - следующая
    assert bot.data.pyramid_front_price == pytest.approx(100.51)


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

    bot.data.tf_ladder.steps[0].bb = 1.0  # фильтр выключен
    bot.strategy.resolve()
    assert len(bot.data.stack.entries) == 1


# ---------------------------------------------------------------- Конфиг


@pytest.mark.parametrize("field", ["open_step_pct", "tp_atr_mult",
                                   "tp_anchor", "stack_tf",
                                   "recovery_tf"])
def test_obsolete_config_field_is_error(field):
    """Устаревшее поле в конфиге - ошибка загрузки, а не тихий отброс."""
    cfg = dict(CONFIG)
    cfg[field] = 1.0

    with pytest.raises(ValidationError, match=field):
        MaxSchema.model_validate(cfg)


@pytest.mark.parametrize("field", sorted(CONFIG))
def test_every_config_field_is_required(field):
    """Значений по умолчанию нет: пропущенное поле - ошибка."""
    cfg = dict(CONFIG)
    del cfg[field]

    with pytest.raises(ValidationError, match=field):
        MaxSchema.model_validate(cfg)


# ---------------------------------------------------------------- Расширения


def start_stack(bot):
    bot.proxy.ha["15"] = BUY_SIGNAL
    bot.strategy.resolve()
    bot.proxy.ha["15"] = NO_SIGNAL
    bot.proxy.ha["60"] = NO_SIGNAL


def build(bot, *price_list):
    for p in price_list:
        bot.proxy.set_price(p)
        bot.strategy.resolve()


def test_extension_from_front_by_atr_step(bot):
    start_stack(bot)                       # base 100.51, шаг 2.0

    bot.proxy.set_price(102.0)             # ask 102.01 < 102.51
    bot.strategy.resolve()
    assert len(bot.data.stack.entries) == 1

    bot.proxy.set_price(102.6)
    bot.strategy.resolve()
    assert prices(bot) == [100.51, 102.61]
    assert bot.data.pyramid_front_price == pytest.approx(102.61)


def test_extension_skipped_near_old_level(bot):
    """Висящий старый уровень ближе шага - расширение не ставится, но цель
    от фронта остаётся: открывается, когда цена отойдёт от него на шаг."""
    start_stack(bot)                       # base 100.51
    add_level(bot, 103.0)                  # старый уровень в минусе

    bot.proxy.set_price(102.6)             # цель 102.51 пройдена, но 103.0 рядом
    res = bot.strategy.resolve()
    assert "TOO CLOSE TO LEVEL 103.0" in res.status
    assert prices(bot) == [100.51, 103.0]

    bot.proxy.set_price(105.1)
    bot.strategy.resolve()
    assert prices(bot) == [100.51, 103.0, 105.11]
    assert bot.data.pyramid_front_price == pytest.approx(105.11)


def test_old_level_far_ahead_does_not_block(bot):
    """Старый висящий уровень далеко впереди не мешает строить пирамиду
    от новой Base (раньше цель считалась от ближайшего уровня)."""
    start_stack(bot)                       # base 100.51
    add_level(bot, 120.0)

    build(bot, 102.6, 104.7)
    assert prices(bot) == [100.51, 102.61, 104.71, 120.0]


def test_front_fallback_for_old_state(bot):
    """Стек от старого состояния без фронта: фронт = самый прибыльный."""
    add_level(bot, 106.0)
    add_level(bot, 100.51)
    bot.data.tf_ladder.index = 1           # пирамида на 15
    assert bot.data.pyramid_front_price is None

    bot.proxy.set_price(102.6)             # цель 100.51 + 2 = 102.51
    bot.strategy.resolve()
    assert prices(bot) == [100.51, 102.61, 106.0]
    assert bot.data.pyramid_front_price == pytest.approx(102.61)


def test_no_be_close_and_no_collapse(bot):
    """Откат к BE стека и к BE верхней пары ничего не закрывает."""
    bot.data.take_profit_levels = 10
    start_stack(bot)
    build(bot, 102.6, 104.7, 106.8)
    assert len(bot.data.stack.entries) == 4

    build(bot, 105.9, 105.5, 104.0)
    assert len(bot.data.stack.entries) == 4


# ---------------------------------------------------------------- Take Profit


def test_take_profit_waits_for_level_count(bot):
    """Цель расширения пройдена, но в плюсе меньше take_profit_levels
    уровней кроме Base - открывается расширение."""
    start_stack(bot)
    res = None
    for p in (102.6, 104.7):
        bot.proxy.set_price(p)
        res = bot.strategy.resolve()
    assert "EXT: OPENED" in res.status
    assert prices(bot) == [100.51, 102.61, 104.71]


def test_take_profit_keeps_base_and_front(bot):
    start_stack(bot)
    build(bot, 102.6, 104.7)               # 2 расширения

    # Цель третьего расширения 106.71: вместо него TP
    bot.proxy.set_price(106.8)
    res = bot.strategy.resolve()

    assert "TP CLOSE: FILLED" in res.status
    assert prices(bot) == [100.51]         # Base осталась
    assert bot.data.pyramid_front_price == pytest.approx(104.71)
    assert bot.data.tf_ladder.pyramid_tf == "15"
    assert not bot.strategy.finished

    # Следующий шаг: цель всё ещё пройдена - расширение сразу
    res = bot.strategy.resolve()
    assert "EXT: OPENED" in res.status
    assert prices(bot) == [100.51, 106.81]


def test_below_front_without_breakout_nothing_opens(bot):
    """После TP цена откатывается ниже фронта: без пробоя на ТФ пирамиды
    уровни там не ставятся."""
    start_stack(bot)
    build(bot, 102.6, 104.7, 106.8)        # TP, Base 100.51, фронт 104.71
    assert prices(bot) == [100.51]

    build(bot, 105.0, 103.5)
    bot.proxy.set_price(102.6)
    res = bot.strategy.resolve()
    assert "EXT: BELOW FRONT, NO BREAKOUT" in res.status
    assert prices(bot) == [100.51]


def test_take_profit_leaves_losing_levels(bot):
    start_stack(bot)
    add_level(bot, 110.0)                  # старый висящий уровень
    build(bot, 102.6, 104.7, 106.8)

    assert prices(bot) == [100.51, 110.0]


# ---------------------------------------------------------------- Разворот


def reversal_down(level):
    """Пробой HA вниз (против лонга) с уровнем prev1 HA_low = level."""
    return {
        "prev2": ha("green", level - 1.0, level + 1.0),
        "prev1": ha("green", level, level + 1.5),
        "curr": ha("red", level - 0.5, level + 0.5),
    }


def test_reversal_closes_all_but_base_and_escalates(bot):
    start_stack(bot)
    build(bot, 102.6, 104.7)               # 102.61, 104.71
    bot.proxy.set_price(104.8)
    bot.proxy.ha["15"] = reversal_down(105.0)
    res = bot.strategy.resolve()

    # 102.61 в плюсе - закрыт; 104.71 с комиссиями в минусе - висит;
    # Base 100.51 - самый прибыльный, остаётся
    assert "REVERSAL CLOSE: FILLED" in res.status
    assert prices(bot) == [100.51, 104.71]
    assert bot.data.tf_ladder.pyramid_tf == "60"
    assert bot.data.tf_ladder.tf == "240"
    assert bot.data.pyramid_front_price == pytest.approx(104.71)
    assert not bot.strategy.finished


def test_reversal_no_cascade(bot):
    """После перехода на 60 сигнал 60 уже активен, но в плюсе только Base -
    ничего не происходит."""
    start_stack(bot)
    build(bot, 102.6)
    bot.proxy.set_price(104.0)
    bot.proxy.ha["15"] = reversal_down(104.5)
    bot.proxy.ha["60"] = reversal_down(104.5)
    bot.strategy.resolve()
    assert prices(bot) == [100.51]
    assert bot.data.tf_ladder.pyramid_tf == "60"

    for _ in range(3):
        bot.strategy.resolve()
    assert prices(bot) == [100.51]
    assert bot.data.tf_ladder.pyramid_tf == "60"
    assert not bot.strategy.finished


def test_reversal_ignores_stack_be(bot):
    """BE всего стека выше цены из-за старого уровня, но разворот всё равно
    забирает уровни в плюсе (кроме Base)."""
    start_stack(bot)
    build(bot, 102.6)                      # 102.61
    add_level(bot, 110.0)
    bot.proxy.set_price(104.0)
    bot.proxy.ha["15"] = reversal_down(104.5)
    res = bot.strategy.resolve()

    assert "REVERSAL CLOSE: FILLED" in res.status
    assert prices(bot) == [100.51, 110.0]


# ---------------------------------------------------------------- Финал


def test_final_exit_folds_losing_and_stops(bot):
    start_stack(bot)
    build(bot, 102.6, 104.7)               # 100.51, 102.61, 104.71
    bot.data.tf_ladder.index = 3           # пирамида на последней (240)
    add_level(bot, 103.0, qty=0.5)         # убыточные
    add_level(bot, 110.0, qty=0.5)
    qty_before = sum(lv.qty for lv in bot.data.stack.entries)

    bot.proxy.set_price(102.0)
    bot.proxy.ha["240"] = reversal_down(102.5)
    res = bot.strategy.resolve()

    assert "FINAL EXIT: FILLED" in res.status
    assert bot.strategy.finished
    left = bot.data.stack.entries
    # Base закрыта, в плюсе ничего не осталось
    assert 100.51 not in prices(bot)
    assert bot.strategy.closer.get_levels(bot.proxy.bid) == []
    # Закрыты все прибыльные и часть убыточных - одним ордером
    closed_qty = qty_before - sum(lv.qty for lv in left)
    profit_qty = bot.orders[0][2]          # в плюсе только Base
    assert closed_qty > profit_qty + 1e-9
    assert bot.orders[-1][2] == pytest.approx(closed_qty)


def test_final_exit_with_base_only(bot):
    """На последней ступени разворот закрывает и одну Base."""
    start_stack(bot)
    bot.data.tf_ladder.index = 3
    bot.proxy.set_price(101.5)
    bot.proxy.ha["240"] = reversal_down(102.0)
    res = bot.strategy.resolve()

    assert "FINAL EXIT: FILLED" in res.status
    assert bot.data.stack.entries == []
    assert bot.strategy.finished


# ---------------------------------------------------------------- RECOVERY


def test_nothing_in_profit_is_recovery(bot):
    start_stack(bot)
    bot.proxy.set_price(99.5)
    res = bot.strategy.resolve()
    assert bot.strategy._resolve_mode(bot.proxy.bid) == max_strategy.RECOVERY_MODE
    assert "RECOVERY" in res.status
    assert len(bot.data.stack.entries) == 1
    assert not bot.strategy.finished


def test_recovery_new_base_rewrites_tf_and_front(bot):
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
    assert bot.data.tf_ladder.pyramid_tf == "60"
    assert bot.data.pyramid_front_price == pytest.approx(97.01)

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


def buy_signal_60(level):
    """Сигнал Base (лонг) на 60 с пробоем prev1 HA_high = level."""
    return {
        "prev2": ha("red", level - 2.0, level + 1.0),
        "prev1": ha("red", level - 2.5, level),
        "curr": ha("green", level - 1.0, level + 0.5),
    }


def test_recovery_base_distance_is_atr_step(bot):
    """Новая Base в RECOVERY не ближе step_atr_mult * ATR(ТФ ступени)
    к уровням стека (шаг 2.0), а не процента от цены."""
    start_stack(bot)                       # base 100.51, лесенка -> 60
    bot.proxy.bb = {"lower": 94.0, "upper": 110.0, "mid": 102.0}

    bot.proxy.set_price(98.7)              # ask 98.71: до 100.51 = 1.8 < 2
    bot.proxy.ha["60"] = buy_signal_60(98.5)
    res = bot.strategy.resolve()
    assert "BASE: TOO CLOSE TO LEVEL 100.51" in res.status
    assert prices(bot) == [100.51]

    bot.proxy.set_price(98.4)              # ask 98.41: 2.1 >= 2
    bot.proxy.ha["60"] = buy_signal_60(98.2)
    bot.strategy.resolve()
    assert prices(bot) == [98.41, 100.51]
    assert bot.data.tf_ladder.pyramid_tf == "60"
    assert bot.data.tf_ladder.tf == "240"


# ---------------------------------------------------------------- Лесенка


def make_bot(tmp_path, monkeypatch, **overrides):
    """Бот с изменённым конфигом (для проверок при старте)."""
    cfg = dict(CONFIG)
    cfg.update(overrides)
    monkeypatch.setitem(globals(), "CONFIG", cfg)
    return bot.__wrapped__(tmp_path, monkeypatch)


ONE_LEVEL = {"entries": [{"price": 100.0, "qty": 1.0, "fee": 0.055,
                          "initial_qty": 1.0}]}


def test_startup_error_index_zero_with_stack(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="index = 0"):
        make_bot(tmp_path, monkeypatch, stack=ONE_LEVEL)


def test_startup_error_exhausted_with_empty_stack(tmp_path, monkeypatch):
    ladder = dict(CONFIG["tf_ladder"], index=3)
    with pytest.raises(ValueError, match="Base искать негде"):
        make_bot(tmp_path, monkeypatch, tf_ladder=ladder)


def test_ladder_index_out_of_range_is_error():
    cfg = dict(CONFIG)
    cfg["tf_ladder"] = dict(CONFIG["tf_ladder"], index=4)
    with pytest.raises(ValidationError, match="out of range"):
        MaxSchema.model_validate(cfg)


def recovery_setup(bot):
    """Base 100.51 на 15, цена ушла ниже: RECOVERY."""
    start_stack(bot)
    bot.proxy.bb = {"lower": 94.0, "upper": 110.0, "mid": 102.0}


def test_recovery_base_on_last_step_notifies(bot):
    recovery_setup(bot)
    bot.data.tf_ladder.index = 2           # новая Base на последней (240)

    bot.proxy.set_price(97.0)
    bot.proxy.ha["240"] = buy_signal_60(96.8)
    bot.strategy.resolve()

    assert prices(bot) == [97.01, 100.51]
    assert bot.data.tf_ladder.exhausted
    assert bot.data.tf_ladder.pyramid_tf == "240"
    assert any("последней ступени" in m for m in bot.telegram)
    assert not bot.strategy.finished


def test_recovery_signal_with_exhausted_ladder_stops(bot):
    recovery_setup(bot)
    bot.data.tf_ladder.index = 3           # лесенка исчерпана

    bot.proxy.set_price(97.0)
    bot.proxy.ha["240"] = buy_signal_60(96.8)
    res = bot.strategy.resolve()

    assert "LADDER EXHAUSTED -> STOP" in res.status
    assert prices(bot) == [100.51]         # Base не открыта
    assert bot.strategy.finished
    assert any("исчерпана" in m for m in bot.telegram)


def test_empty_base_on_last_step_no_message(bot):
    """Base при пустом стеке на последней ступени: без сообщения."""
    bot.data.tf_ladder.index = 2
    bot.proxy.ha["240"] = BUY_SIGNAL
    bot.strategy.resolve()

    assert prices(bot) == [100.51]
    assert bot.data.tf_ladder.exhausted
    assert bot.telegram == []


# ---------------------------------------------------------------- Ниже фронта


def breakout_up(level):
    """Пробой HA вверх (по лонгу) с уровнем prev1 HA_high = level."""
    return {
        "prev2": ha("red", level - 3.0, level + 1.0),
        "prev1": ha("red", level - 3.5, level),
        "curr": ha("green", level - 1.0, level + 0.5),
    }


def reversed_pyramid(bot):
    """Пирамида 100.51, 102.61, 104.71; разворот закрыл 102.61, лесенка
    сдвинулась: пирамида на 60, фронт 104.71."""
    start_stack(bot)
    build(bot, 102.6, 104.7)
    bot.proxy.set_price(104.8)
    bot.proxy.ha["15"] = reversal_down(105.0)
    bot.strategy.resolve()
    bot.proxy.ha["15"] = NO_SIGNAL
    assert prices(bot) == [100.51, 104.71]
    assert bot.data.tf_ladder.pyramid_tf == "60"
    assert bot.data.pyramid_front_price == pytest.approx(104.71)


def test_below_front_breakout_opens_and_moves_front(bot):
    """Ниже фронта пробой вверх на ТФ пирамиды и шаг до всех уровней -
    уровень открывается, фронт опускается на него, дальше пирамида
    строится от нового фронта."""
    reversed_pyramid(bot)

    bot.proxy.set_price(102.6)             # ask 102.61: шаг до 100.51 и 104.71
    res = bot.strategy.resolve()
    assert "EXT: BELOW FRONT, NO BREAKOUT" in res.status

    bot.proxy.ha["60"] = breakout_up(102.0)
    res = bot.strategy.resolve()
    assert "EXT: OPENED BY BREAKOUT" in res.status
    assert "tf -> 240" in res.status
    assert prices(bot) == [100.51, 102.61, 104.71]
    assert bot.data.pyramid_front_price == pytest.approx(102.61)
    assert bot.data.tf_ladder.pyramid_tf == "240"

    # Следующая цель - новый фронт + шаг
    assert bot.strategy.extension_open.get_target_price() == pytest.approx(
        104.61
    )


def test_below_front_breakout_on_old_tf_ignored(bot):
    """Пробой на старом ТФ (15) не считается: пирамида уже на 60."""
    reversed_pyramid(bot)
    bot.proxy.ha["15"] = breakout_up(102.0)

    bot.proxy.set_price(102.6)
    res = bot.strategy.resolve()
    assert "EXT: BELOW FRONT, NO BREAKOUT" in res.status
    assert prices(bot) == [100.51, 104.71]


def test_below_front_breakout_too_close_to_level(bot):
    """Пробой ниже фронта, но до уровня меньше шага - не открывается."""
    reversed_pyramid(bot)
    bot.proxy.ha["60"] = breakout_up(103.0)

    bot.proxy.set_price(103.5)             # до 104.71 меньше шага 2.0
    res = bot.strategy.resolve()
    assert "TOO CLOSE TO LEVEL 104.71" in res.status
    assert prices(bot) == [100.51, 104.71]
    assert bot.data.pyramid_front_price == pytest.approx(104.71)


def test_below_front_next_breakout_needs_higher_tf(bot):
    """После уровня по пробою ниже фронта лесенка сдвинута: пробой на
    прежнем ТФ следующий уровень ниже фронта не открывает, на новом ТФ
    пирамиды - открывает и снова сдвигает лесенку."""
    start_stack(bot)                       # Base 100.51, пирамида на 15
    add_level(bot, 110.0)
    bot.data.pyramid_front_price = 110.0

    bot.proxy.ha["15"] = breakout_up(105.5)
    bot.proxy.set_price(106.0)
    res = bot.strategy.resolve()
    assert "EXT: OPENED BY BREAKOUT | tf -> 60" in res.status
    assert prices(bot) == [100.51, 106.01, 110.0]
    assert bot.data.tf_ladder.pyramid_tf == "60"

    bot.proxy.ha["15"] = breakout_up(102.5)
    bot.proxy.set_price(103.0)             # ниже фронта 106.01
    res = bot.strategy.resolve()
    assert "EXT: BELOW FRONT, NO BREAKOUT" in res.status
    assert prices(bot) == [100.51, 106.01, 110.0]

    bot.proxy.ha["60"] = breakout_up(102.5)
    res = bot.strategy.resolve()
    assert "EXT: OPENED BY BREAKOUT | tf -> 240" in res.status
    assert prices(bot) == [100.51, 103.01, 106.01, 110.0]
    assert bot.data.pyramid_front_price == pytest.approx(103.01)


def test_below_front_on_last_step_does_not_open(bot):
    """Пирамида на последней ступени: пробой ниже фронта уровень не
    открывает, лесенка не меняется."""
    reversed_pyramid(bot)
    bot.data.tf_ladder.index = 3           # пирамида на 240, лесенка исчерпана
    bot.proxy.ha["240"] = breakout_up(102.0)

    bot.proxy.set_price(102.6)
    res = bot.strategy.resolve()
    assert "EXT: BELOW FRONT, LADDER EXHAUSTED" in res.status
    assert prices(bot) == [100.51, 104.71]
    assert bot.data.pyramid_front_price == pytest.approx(104.71)
    assert bot.data.tf_ladder.index == 3


def test_extension_above_front_keeps_ladder(bot):
    """Расширение по фронт + шаг лесенку не сдвигает."""
    start_stack(bot)
    build(bot, 102.6, 104.7)
    assert bot.data.tf_ladder.pyramid_tf == "15"
