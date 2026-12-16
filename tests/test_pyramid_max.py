"""pyramid_max (спецификация 2026-12-13): прогон стратегии на поддельном
proxy и исполнении.

Лесенка Base: 15 / 60 / 240 (размеры Base 1% / 2% / 3%).
Лесенка расширений: 1 / 3 / 5 (расширения и якорь 0.5%).

Запуск из корня проекта:
    python -m pytest tests/test_pyramid_max.py -v
"""
import copy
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


# Нет сигнала ни вверх, ни вниз
QUIET = {
    "prev2": ha("green", 1.0, 1000.0),
    "prev1": ha("green", 0.5, 1001.0),
    "curr": ha("green", 1.0, 1000.0),
}


def up(level):
    """Пробой HA вверх (по лонгу): откат и цена выше prev1 HA_high = level."""
    return {
        "prev2": ha("red", level - 3.0, level + 1.0),
        "prev1": ha("red", level - 3.5, level),
        "curr": ha("green", level - 1.0, level + 0.5),
    }


def down(level):
    """Пробой HA вниз (против лонга): цена ниже prev1 HA_low = level."""
    return {
        "prev2": ha("green", level - 1.0, level + 1.0),
        "prev1": ha("green", level, level + 1.5),
        "curr": ha("red", level - 0.5, level + 0.5),
    }


def candle(high, low):
    return {"open": high, "high": high, "low": low, "close": high, "start": 0}


BASE_TFS = ("15", "60", "240")
EXT_TFS = ("1", "3", "5")


class FakeProxy:
    def __init__(self):
        self.bid, self.ask = 100.49, 100.51
        self.ha = {tf: QUIET for tf in BASE_TFS + EXT_TFS}
        # откат (PullbackSignal) на ТФ расширений: tf -> Low последней
        # закрытой свечи (цена ниже -> сигнал), None - тихо
        self.pull = {tf: None for tf in EXT_TFS}
        # готовые свечи для ТФ (перекрывают pull)
        self.candles = {}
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
        if tf in self.candles:
            return {"candles": self.candles[tf], "atr": [ATR, ATR, 0.0]}
        level = self.pull.get(tf)
        if level is None:
            # тихо: живая свеча - вершина у цены, Low закрытой далеко внизу
            candles = [candle(self.bid, self.bid - 50.0),
                       candle(self.bid + 0.01, self.bid - 0.01)]
        else:
            # Low последней закрытой = level: цена ниже -> пробой минимума
            candles = [candle(level + 0.2, level),
                       candle(level + 0.1, min(self.bid, level) - 0.01)]
        return {"candles": candles, "atr": [ATR, ATR, 0.0]}

    def get_bb_ohlc(self, symbol, tf):
        return {"bb": [{"high": self.bb["upper"], "low": self.bb["lower"],
                        "mid": self.bb["mid"]}]}


class FakeExecution:
    """Ордер исполняется сразу и целиком: OPEN по ask, CLOSE по
    limit_price (или bid)."""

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
    "tf_ladder": {"index": 0, "steps": [
        {"tf": "15", "bb": 0.5, "base_qty_pct": "1%"},
        {"tf": "60", "bb": 0.5, "base_qty_pct": "2%"},
        {"tf": "240", "bb": 0.5, "base_qty_pct": "3%"},
    ]},
    "extension_ladder": {"index": 0, "steps": [
        {"tf": "1"}, {"tf": "3"}, {"tf": "5"},
    ]},
    "extension_qty_pct": "0.5%",
    "step_atr_mult": 2.0,
    "base_min_distance_atr_mult": 2.0,
    "pullback_atr_mult": 1.0,
    "max_stack_pct_of_balance": "90%",
    "sleep_interval": 1.0, "order_notifications_enabled": False,
    "pyramid_front_price": None,
    "anchor_price": None,
    "stack": {"entries": []},
}


def make_bot(tmp_path, monkeypatch, config=None):
    monkeypatch.setattr(max_strategy, "ActionService", FakeActionService)
    cfg = tmp_path / "max.yaml"
    cfg.write_text(yaml.safe_dump(config or CONFIG), encoding="utf-8")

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


@pytest.fixture
def bot(tmp_path, monkeypatch):
    return make_bot(tmp_path, monkeypatch)


def prices(bot):
    return sorted(round(level.price, 6) for level in bot.data.stack.entries)


def qty_at(bot, price):
    for level in bot.data.stack.entries:
        if round(level.price, 6) == price:
            return level.qty
    raise AssertionError(f"нет уровня {price}")


def add_level(bot, price, qty=1.0):
    bot.data.stack.entries.append(StackElem(
        price=price, qty=qty, initial_qty=qty, fee=qty * price * FEE))


def start_stack(bot):
    """Base 100.51 на ступени 15 (1% -> 0.9 монеты), лесенка Base -> 60."""
    bot.proxy.ha["15"] = up(100.0)
    bot.strategy.resolve()
    bot.proxy.ha["15"] = QUIET
    assert prices(bot) == [100.51]


def build(bot, *price_list):
    for p in price_list:
        bot.proxy.set_price(p)
        bot.strategy.resolve()


# ---------------------------------------------------------------- Конфиг


@pytest.mark.parametrize("field", ["open_qty_pct", "take_profit_levels",
                                   "open_step_pct", "tp_atr_mult",
                                   "tp_anchor", "stack_tf", "recovery_tf"])
def test_obsolete_config_field_is_error(field):
    cfg = copy.deepcopy(CONFIG)
    cfg[field] = 1.0
    with pytest.raises(ValidationError, match=field):
        MaxSchema.model_validate(cfg)


@pytest.mark.parametrize("field", sorted(CONFIG))
def test_every_config_field_is_required(field):
    cfg = copy.deepcopy(CONFIG)
    del cfg[field]
    with pytest.raises(ValidationError, match=field):
        MaxSchema.model_validate(cfg)


def test_base_step_needs_base_qty_pct():
    cfg = copy.deepcopy(CONFIG)
    del cfg["tf_ladder"]["steps"][1]["base_qty_pct"]
    with pytest.raises(ValidationError, match="base_qty_pct"):
        MaxSchema.model_validate(cfg)


def test_extension_ladder_index_out_of_range_is_error():
    cfg = copy.deepcopy(CONFIG)
    cfg["extension_ladder"]["index"] = 3
    with pytest.raises(ValidationError, match="index"):
        MaxSchema.model_validate(cfg)


def test_startup_error_exhausted_with_empty_stack(tmp_path, monkeypatch):
    cfg = copy.deepcopy(CONFIG)
    cfg["tf_ladder"]["index"] = 3
    with pytest.raises(ValueError, match="пустом стеке"):
        make_bot(tmp_path, monkeypatch, cfg)


def test_startup_error_anchor_not_in_stack(tmp_path, monkeypatch):
    cfg = copy.deepcopy(CONFIG)
    cfg["tf_ladder"]["index"] = 1
    cfg["anchor_price"] = 101.0
    cfg["stack"]["entries"] = [
        {"price": 100.0, "qty": 1.0, "initial_qty": 1.0, "fee": 0.05}]
    with pytest.raises(ValueError, match="anchor_price"):
        make_bot(tmp_path, monkeypatch, cfg)


def test_index_zero_with_stack_is_allowed(tmp_path, monkeypatch):
    """Прежняя ошибка «index = 0 при непустом стеке» больше не нужна."""
    cfg = copy.deepcopy(CONFIG)
    cfg["stack"]["entries"] = [
        {"price": 100.0, "qty": 1.0, "initial_qty": 1.0, "fee": 0.05}]
    make_bot(tmp_path, monkeypatch, cfg)


# ---------------------------------------------------------------- Base


def test_base_opens_with_step_size_and_moves_base_ladder(bot):
    bot.strategy.resolve()
    assert bot.data.stack.entries == []

    start_stack(bot)

    assert bot.orders[-1][2] == pytest.approx(0.9)   # 1% от 10000 / 100.5
    assert bot.data.tf_ladder.index == 1
    assert bot.data.tf_ladder.tf == "60"
    assert bot.data.pyramid_front_price == pytest.approx(100.51)
    assert bot.data.anchor_price is None
    assert bot.data.extension_ladder.index == 0


def test_base_blocked_by_bollinger(bot):
    bot.proxy.ha["15"] = up(100.0)
    bot.proxy.bb = {"lower": 80.0, "upper": 104.0, "mid": 92.0}

    res = bot.strategy.resolve()

    assert bot.data.stack.entries == []
    assert "BB FILTER" in res.status


def test_nothing_in_profit_is_recovery(bot):
    start_stack(bot)
    bot.proxy.set_price(99.0)
    res = bot.strategy.resolve()
    assert "RECOVERY" in res.status


def test_recovery_base_uses_next_step_size_and_resets_anchor(bot):
    start_stack(bot)
    build(bot, 102.6)                                  # расширение 102.61
    bot.data.anchor_price = 102.61                     # условный якорь
    bot.proxy.set_price(95.0)
    bot.proxy.ha["60"] = up(94.0)

    bot.strategy.resolve()

    assert prices(bot) == [95.01, 100.51, 102.61]
    assert qty_at(bot, 95.01) == pytest.approx(2.1)    # 2% / 95
    assert bot.data.tf_ladder.index == 2
    assert bot.data.pyramid_front_price == pytest.approx(95.01)
    assert bot.data.anchor_price is None


def test_recovery_base_distance_is_atr_step_of_base_tf(bot):
    start_stack(bot)
    bot.proxy.set_price(99.0)                          # 100.51 - 99.01 < 2
    bot.proxy.ha["60"] = up(98.0)

    res = bot.strategy.resolve()

    assert prices(bot) == [100.51]
    assert "TOO CLOSE" in res.status


def test_recovery_base_distance_by_own_mult_not_step(tmp_path, monkeypatch):
    """Дистанция новой Base - base_min_distance_atr_mult, шаг расширений
    (step_atr_mult = 2) на неё не влияет."""
    cfg = copy.deepcopy(CONFIG)
    cfg["base_min_distance_atr_mult"] = 1.0
    bot = make_bot(tmp_path, monkeypatch, cfg)
    start_stack(bot)
    bot.proxy.set_price(99.0)                          # 100.51 - 99.01 >= 1
    bot.proxy.ha["60"] = up(98.0)

    bot.strategy.resolve()

    assert prices(bot) == [99.01, 100.51]


def test_base_min_distance_atr_mult_required():
    cfg = copy.deepcopy(CONFIG)
    del cfg["base_min_distance_atr_mult"]
    with pytest.raises(ValidationError):
        MaxSchema.model_validate(cfg)


def test_recovery_base_on_last_step_notifies(bot):
    start_stack(bot)
    bot.data.tf_ladder.index = 2
    bot.proxy.set_price(95.0)
    bot.proxy.ha["240"] = up(94.0)

    bot.strategy.resolve()

    assert bot.data.tf_ladder.exhausted
    assert any("последней" in m for m in bot.telegram)


def test_recovery_signal_with_exhausted_ladder_stops(bot):
    start_stack(bot)
    bot.data.tf_ladder.index = 3
    bot.proxy.set_price(95.0)
    bot.proxy.ha["240"] = up(94.0)

    res = bot.strategy.resolve()

    assert prices(bot) == [100.51]
    assert bot.strategy.finished
    assert "EXHAUSTED" in res.status


# ---------------------------------------------------------------- Расширения


def test_extension_from_front_by_ext_tf_atr_step(bot):
    start_stack(bot)                                   # фронт 100.51, шаг 2

    bot.proxy.set_price(102.0)
    bot.strategy.resolve()
    assert prices(bot) == [100.51]

    bot.proxy.set_price(102.6)
    bot.strategy.resolve()
    assert prices(bot) == [100.51, 102.61]
    assert qty_at(bot, 102.61) == pytest.approx(0.4)   # 0.5% / 102.6
    assert bot.data.pyramid_front_price == pytest.approx(102.61)


def test_no_extension_below_front(bot):
    start_stack(bot)
    build(bot, 102.6, 104.7)
    bot.proxy.set_price(103.5)
    res = bot.strategy.resolve()
    assert prices(bot) == [100.51, 102.61, 104.71]
    assert "EXT AT" in res.status


def test_extension_skipped_near_old_level(bot):
    start_stack(bot)
    add_level(bot, 103.5, qty=0.5)                     # старый висящий
    bot.proxy.set_price(102.6)
    res = bot.strategy.resolve()
    assert "TOO CLOSE" in res.status


# ---------------------------------------------------------------- Якорь


def test_anchor_opens_on_up_reversal_of_ext_tf(bot):
    start_stack(bot)
    bot.data.pyramid_front_price = 106.0               # фронт высоко
    bot.proxy.set_price(103.0)
    bot.proxy.ha["1"] = up(102.5)

    res = bot.strategy.resolve()

    assert "ANCHOR: OPENED" in res.status
    assert prices(bot) == [100.51, 103.01]
    assert qty_at(bot, 103.01) == pytest.approx(0.4)
    assert bot.data.anchor_price == pytest.approx(103.01)
    assert bot.data.pyramid_front_price == pytest.approx(103.01)
    assert bot.data.tf_ladder.index == 1               # лесенка Base не тронута


def test_anchor_signal_on_other_tf_ignored(bot):
    start_stack(bot)
    bot.data.pyramid_front_price = 106.0
    bot.proxy.set_price(103.0)
    bot.proxy.ha["3"] = up(102.5)                      # не текущая ступень

    bot.strategy.resolve()

    assert bot.data.anchor_price is None
    assert prices(bot) == [100.51]


def test_anchor_too_close_to_level(bot):
    start_stack(bot)
    bot.data.pyramid_front_price = 106.0
    bot.proxy.set_price(101.5)                         # до Base < шага
    bot.proxy.ha["1"] = up(101.0)

    res = bot.strategy.resolve()

    assert "ANCHOR: TOO CLOSE" in res.status
    assert bot.data.anchor_price is None


def test_second_anchor_not_opened_while_anchor_exists(bot):
    start_stack(bot)
    bot.data.pyramid_front_price = 106.0
    bot.proxy.set_price(103.0)
    bot.proxy.ha["1"] = up(102.5)
    bot.strategy.resolve()                             # якорь 103.01

    bot.proxy.set_price(106.0)                         # сигнал ещё активен
    bot.strategy.resolve()

    # Второго якоря нет, открыто обычное расширение от фронта
    assert bot.data.anchor_price == pytest.approx(103.01)
    assert prices(bot) == [100.51, 103.01, 106.01]
    assert bot.data.pyramid_front_price == pytest.approx(106.01)


# ---------------------------------------------------------------- Вердикт


def anchored(bot):
    """Base 100.51, якорь 103.01, расширение 105.11."""
    start_stack(bot)
    bot.data.pyramid_front_price = 106.0
    bot.proxy.set_price(103.0)
    bot.proxy.ha["1"] = up(102.5)
    bot.strategy.resolve()
    bot.proxy.ha["1"] = QUIET
    build(bot, 105.1)
    assert prices(bot) == [100.51, 103.01, 105.11]


def test_verdict_success_closes_all_but_base_and_steps_down(bot):
    anchored(bot)
    bot.data.extension_ladder.index = 1                # ТФ расширений 3
    bot.proxy.set_price(105.5)
    bot.proxy.pull["3"] = 106.0

    res = bot.strategy.resolve()

    assert "SUCCESS" in res.status
    assert prices(bot) == [100.51]                     # Base осталась
    assert bot.data.extension_ladder.index == 0
    assert bot.data.anchor_price is None
    assert bot.data.tf_ladder.index == 1


def test_verdict_fail_keeps_anchor_level_and_steps_up(bot):
    anchored(bot)
    bot.proxy.set_price(102.5)                         # якорь и 105.11 в минусе
    bot.proxy.pull["1"] = 103.0

    res = bot.strategy.resolve()

    assert "FAIL" in res.status
    assert prices(bot) == [100.51, 103.01, 105.11]     # ничего не закрыто
    assert bot.data.extension_ladder.index == 1
    assert bot.data.extension_ladder.tf == "3"
    assert bot.data.anchor_price is None
    assert bot.data.tf_ladder.index == 1


def test_verdict_fail_still_closes_lower_levels_in_profit(bot):
    """Якорь в минусе, но ниже него есть уровень в плюсе (кроме Base) -
    он закрывается, вердикт - неудача."""
    start_stack(bot)
    build(bot, 102.6)                                  # 102.61
    bot.data.pyramid_front_price = 110.0
    bot.proxy.set_price(106.0)
    bot.proxy.ha["1"] = up(105.5)
    bot.strategy.resolve()                             # якорь 106.01
    bot.proxy.ha["1"] = QUIET

    bot.proxy.set_price(104.0)
    bot.proxy.pull["1"] = 104.5
    res = bot.strategy.resolve()

    assert "FAIL" in res.status
    assert prices(bot) == [100.51, 106.01]
    assert bot.data.extension_ladder.index == 1


def test_reversal_without_anchor_closes_but_keeps_ladder(bot):
    start_stack(bot)
    build(bot, 102.6, 104.7)                           # без якоря
    bot.proxy.set_price(105.0)                         # 104.71 в плюсе
    bot.proxy.pull["1"] = 105.5

    res = bot.strategy.resolve()

    assert prices(bot) == [100.51]
    assert bot.data.extension_ladder.index == 0
    assert bot.data.tf_ladder.index == 1
    assert "SUCCESS" not in res.status and "FAIL" not in res.status


def test_reversal_with_nothing_to_close_and_no_anchor_does_nothing(bot):
    start_stack(bot)
    bot.proxy.set_price(101.0)
    bot.proxy.pull["1"] = 102.0

    bot.strategy.resolve()

    assert prices(bot) == [100.51]
    assert bot.data.extension_ladder.index == 0


def test_extension_ladder_clamped_at_ends(bot):
    anchored(bot)
    bot.data.extension_ladder.index = 2                # последняя ступень (5)
    bot.proxy.set_price(102.5)
    bot.proxy.pull["5"] = 103.0

    bot.strategy.resolve()

    assert bot.data.extension_ladder.index == 2        # выше некуда
    assert bot.data.anchor_price is None


def test_after_verdict_new_anchor_on_new_ext_tf(bot):
    anchored(bot)
    bot.proxy.set_price(102.5)
    bot.proxy.pull["1"] = 103.0
    bot.strategy.resolve()                             # FAIL -> ТФ 3
    bot.proxy.ha["1"] = QUIET

    bot.data.pyramid_front_price = 112.0               # расширений не будет
    bot.proxy.set_price(107.5)
    bot.proxy.ha["1"] = up(107.0)                      # старый ТФ - мимо
    bot.strategy.resolve()
    assert bot.data.anchor_price is None

    bot.proxy.ha["1"] = QUIET
    bot.proxy.ha["3"] = up(107.0)
    bot.strategy.resolve()
    assert bot.data.anchor_price == pytest.approx(107.51)


# ---------------------------------------------------------------- Финал


def test_final_exit_folds_losing_and_stops(bot):
    start_stack(bot)
    build(bot, 102.6, 104.7)                           # 100.51, 102.61, 104.71
    bot.data.tf_ladder.index = 3                       # лесенка Base исчерпана
    add_level(bot, 103.0, qty=0.3)                     # убыточные
    add_level(bot, 110.0, qty=0.3)
    qty_before = sum(lv.qty for lv in bot.data.stack.entries)

    bot.proxy.set_price(102.0)
    bot.proxy.ha["240"] = down(102.5)
    res = bot.strategy.resolve()

    assert "FINAL EXIT: FILLED" in res.status
    assert bot.strategy.finished
    assert 100.51 not in prices(bot)
    assert bot.strategy.closer.get_levels(bot.proxy.bid) == []
    closed_qty = qty_before - sum(lv.qty for lv in bot.data.stack.entries)
    assert closed_qty > 0.9 + 1e-9                     # больше одной Base


def test_down_on_last_base_step_before_exhausted_does_nothing(bot):
    start_stack(bot)
    bot.data.tf_ladder.index = 2                       # не исчерпана
    bot.proxy.set_price(101.5)
    bot.proxy.ha["240"] = down(102.0)

    bot.strategy.resolve()

    assert prices(bot) == [100.51]
    assert not bot.strategy.finished


def test_down_on_base_tf_is_not_a_cleanup(bot):
    """Разворот вниз на ступени последней Base (не последней в лесенке)
    ничего не закрывает: чистки в безубыток нет."""
    start_stack(bot)
    build(bot, 102.6, 104.7)
    bot.proxy.set_price(104.8)
    bot.proxy.ha["15"] = down(105.0)

    bot.strategy.resolve()

    assert prices(bot) == [100.51, 102.61, 104.71]


# ---------------------------------------------------------------- Прочее


def test_stack_limit_raises(bot):
    start_stack(bot)
    bot.data.max_stack_pct_of_balance = "0.5%"
    with pytest.raises(Exception, match="лимит"):
        bot.strategy.resolve()


def test_state_saved_to_yaml(bot):
    anchored(bot)
    saved = yaml.safe_load(bot.state.config_file.read_text())
    assert saved["anchor_price"] == pytest.approx(103.01)
    assert saved["extension_ladder"]["index"] == 0
    assert saved["tf_ladder"]["steps"][0]["base_qty_pct"] == "1.0%"


# ------------------------------------------------- Откат (PullbackSignal)

def test_pullback_atr_mult_required():
    cfg = copy.deepcopy(CONFIG)
    del cfg["pullback_atr_mult"]
    with pytest.raises(ValidationError):
        MaxSchema.model_validate(cfg)


def test_ext_pullback_by_peak_without_low_break(bot):
    """Выстрел до 107, откат на 1 ATR (до 105.9) без пробоя Low прошлой
    свечи: расширения в плюсе закрываются (вердикта нет - якоря нет)."""
    start_stack(bot)
    build(bot, 102.6, 104.7)                           # 102.61, 104.71
    bot.proxy.set_price(105.9)
    bot.proxy.candles["1"] = [candle(104.0, 103.0), candle(107.0, 105.0),
                              candle(106.5, 105.85)]   # Low закрытой 105 < цены
    bot.strategy.resolve()

    assert prices(bot) == [100.51]
    pull = bot.strategy.ext_reversal.last_result
    assert pull.by == "peak" and pull.peak == 107.0 and pull.peak_index == 1


def test_status_line_shows_peak_and_trail(bot):
    start_stack(bot)
    build(bot, 102.6)
    bot.proxy.set_price(103.0)                         # 102.61 в плюсе, тихо
    res = bot.strategy.resolve()
    assert "PEAK:" in res.status and "TRAIL AT:" in res.status and "LOW:" in res.status
