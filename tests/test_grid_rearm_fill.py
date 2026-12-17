"""grid_mtf REARM: объём из шаблона, добор остатка после частичного
исполнения."""
import logging
from math import floor
from types import SimpleNamespace as NS

from action_processor.action import Action
from action_processor.execution.execution_result import ExecutionResult
from action_processor.execution.limit_order_result import LimitOrderStatus
from action_processor.state.stack_mng import StackMng
from action_processor.state.stack_schema import StackData
from action_resolver.grid_mtf_strategy.grid_mtf_strategy import (
    GridMTFStrategy,
)
from action_resolver.grid_mtf_strategy.rearm_manager import (
    RearmCheckResult,
    RearmMng,
)


class FakeTradingInfo:
    min_qty = 1.0

    def get_valid_order_qty(self, qty):
        q = floor(qty + 1e-9)
        return float(q) if q >= self.min_qty else 0.0


class FakeActionService:
    """Каждый OPEN исполняет fills[i] монет по prices[i] и, как учёт,
    добавляет уровень в конец стека."""

    def __init__(self, stack_mng, fills, prices):
        self.stack_mng = stack_mng
        self.fills = list(fills)
        self.prices = list(prices)
        self.commands = []

    def process_action(self, command):
        assert command.action == Action.OPEN
        self.commands.append(command)
        qty = self.fills.pop(0)
        price = self.prices.pop(0)
        if qty > 0:
            self.stack_mng.push(price=price, qty=qty, initial_qty=qty,
                                fee=0.01 * qty)
        status = (LimitOrderStatus.FILLED if qty >= command.qty
                  else LimitOrderStatus.PARTIALLY_FILLED if qty > 0
                  else LimitOrderStatus.NOT_FILLED)
        return ExecutionResult(action_command=command, price=price, qty=qty,
                               fee=0.01 * qty, executed=qty > 0,
                               status=status)


class FakeTelegram:
    def __init__(self):
        self.messages = []

    def send_telegram_message(self, msg):
        self.messages.append(msg)


def make_rearm(levels, fills, prices, market_prices, side="Sell",
               min_dist_pct=1.0, qty_pcts=(1.7,)):
    """Баланс 100, цена 0.1: qty_pct 1.7% -> 17 монет."""
    logger = logging.getLogger("test")
    stack = StackData(entries=[])
    stack_mng = StackMng(stack, logger)
    for p in levels:
        stack_mng.push(price=p, qty=5.0, initial_qty=5.0)

    state_store = NS(
        stack_mng=stack_mng,
        data=NS(min_rearm_distance_pct=min_dist_pct),
        save=lambda: None,
    )
    market = iter(market_prices)
    price_service = NS(get_active_price=lambda symbol, side: next(market))
    action_service = FakeActionService(stack_mng, fills, prices)
    telegram = FakeTelegram()

    mng = RearmMng(
        state_store=state_store,
        map_mng=NS(get_template_by_level=lambda n: NS(qty_pct=qty_pcts[n])),
        proxy_driver=NS(get_balance=lambda: 100.0,
                        get_last_price=lambda symbol: 0.1),
        price_service=price_service, logger=logger, symbol="ARIAUSDT",
        side=side, trading_info=FakeTradingInfo(),
        action_service=action_service, telegram=telegram,
    )
    # Условия первой попытки REARM выполнены
    mng.check = lambda: RearmCheckResult(True, True, 70.0, 60.0, 15)
    return mng, stack_mng, action_service, telegram


def rearm_levels(stack_mng, exclude=(0.19852,)):
    return [e for e in stack_mng.data.entries if e.price not in exclude]


def test_full_fill_no_remainder():
    mng, stack, svc, tg = make_rearm(
        levels=[0.19852], fills=[17], prices=[0.21843], market_prices=[])

    res, _ = mng._resolve_rearm(level=0)

    assert res.qty == 17 and res.status == LimitOrderStatus.FILLED
    assert len(svc.commands) == 1
    assert tg.messages == []


def test_partial_fill_remainder_merged_into_one_level():
    # 2 из 17, затем добор 10 и 5; цена остаётся у первой части
    mng, stack, svc, tg = make_rearm(
        levels=[0.19852], fills=[2, 10, 5],
        prices=[0.21843, 0.21840, 0.21838],
        market_prices=[0.21840, 0.21838])

    res, _ = mng._resolve_rearm(level=0)

    assert [c.qty for c in svc.commands] == [17, 15, 5]
    levels = rearm_levels(stack)
    assert len(levels) == 1                       # один уровень
    assert levels[0].qty == 17 and levels[0].initial_qty == 17
    expected = (2 * 0.21843 + 10 * 0.21840 + 5 * 0.21838) / 17
    assert abs(levels[0].price - expected) < 1e-12
    assert res.qty == 17 and abs(res.price - expected) < 1e-12
    assert res.status == LimitOrderStatus.FILLED
    assert tg.messages == []


def test_remainder_stops_on_distance():
    # Шорт: уровень ниже 0.21700; цена падает к нему ближе 1%
    mng, stack, svc, tg = make_rearm(
        levels=[0.21700], fills=[2, 3], prices=[0.22000, 0.21950],
        market_prices=[0.21950, 0.21800])

    res, _ = mng._resolve_rearm(level=0)

    # 1-й добор при 0.21950 (дистанция 1.14%), 2-й при 0.21800 - стоп
    assert [c.qty for c in svc.commands] == [17, 15]
    levels = rearm_levels(stack, exclude=(0.21700,))
    assert len(levels) == 1 and levels[0].qty == 5
    assert res.qty == 5 and res.status == LimitOrderStatus.PARTIALLY_FILLED
    assert len(tg.messages) == 1 and "5" in tg.messages[0]


def test_own_partial_level_does_not_block_remainder():
    # Без других уровней: часть REARM рядом с ценой не мешает добору
    mng, stack, svc, tg = make_rearm(
        levels=[], fills=[2, 15], prices=[0.21843, 0.21843],
        market_prices=[0.21843])

    res, _ = mng._resolve_rearm(level=0)

    assert res.qty == 17
    assert len(stack.data.entries) == 1


def test_remainder_attempts_limited():
    # Каждый добор исполняет 1 монету: 1 + 5 попыток
    mng, stack, svc, tg = make_rearm(
        levels=[], fills=[1] * 6, prices=[0.2] * 6,
        market_prices=[0.2] * 5)

    res, _ = mng._resolve_rearm(level=0)

    assert len(svc.commands) == 1 + RearmMng.FILL_REMAINDER_ATTEMPTS
    assert res.qty == 6 and res.status == LimitOrderStatus.PARTIALLY_FILLED
    assert len(stack.data.entries) == 1 and stack.data.entries[0].qty == 6
    assert len(tg.messages) == 1


def test_unfilled_remainder_attempt_is_retried():
    # Добор не исполнился (0), следующая попытка добирает
    mng, stack, svc, tg = make_rearm(
        levels=[], fills=[2, 0, 15], prices=[0.2, 0.2, 0.2],
        market_prices=[0.2, 0.2])

    res, _ = mng._resolve_rearm(level=0)

    assert [c.qty for c in svc.commands] == [17, 15, 15]
    assert res.qty == 17


def test_qty_from_template_of_the_level():
    # Уровень 1 -> шаблон 1 (3% = 30 монет), сколько бы уровней ни осталось
    for levels in ([0.15], [0.15, 0.16]):
        mng, stack, svc, tg = make_rearm(
            levels=levels, fills=[30], prices=[0.2], market_prices=[],
            qty_pcts=(1.7, 3.0))

        res, _ = mng._resolve_rearm(level=1)

        assert svc.commands[0].qty == 30 and res.qty == 30


def test_strategy_rearms_closed_level_by_its_template():
    """Выход BBW: REARM получает номер закрытого уровня, даже если уровень
    закрылся частично и остался в стеке."""
    for closed_whole in (True, False):
        entries = [NS(qty=100.0, initial_qty=100.0) for _ in range(3)]
        calls = []

        def close(entry, reason, details):
            if closed_whole:
                entries.remove(entry)
            return NS(executed=True)

        strategy = NS(
            state_store=NS(stack_mng=NS(data=NS(entries=entries))),
            _execute_close=close,
            rearm_manager=NS(_resolve_rearm=lambda level: (
                calls.append(level), (None, None))[1]),
        )
        GridMTFStrategy._execute_bbw_exit(strategy, entries[-1], None)

        assert calls == [2]
