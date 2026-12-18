"""Тест расчёта защиты по лимиту чистого убытка.

Основная позиция задаётся кэшфлоу (cash, qty), как её отдаёт proxy:
шорт 1 монета, проданная по 100 -> cash = +100, qty = 1;
лонг 1 монета, купленная по 100 -> cash = -100, qty = 1.

Запуск из корня проекта:
    python -m pytest tests/test_protect_calc.py -v
"""
import pytest

from common.cashflow.position_calc import calc_breakeven, calc_side_result
from action_resolver.hedge_3_strategy.protect_calc import (
    calc_net_loss,
    calc_required_protect_ratio as calc_ratio,
)

BALANCE = 1000.0
HEDGE_STEP = 0.1  # хедж-уровень = 10% основной позиции

# Таблица из обсуждения: основная шорт 1 монета по 100, лимит 10% депозита
# ($100). Цена, при которой чистый убыток достигает 10, 20, ... 100$
# и ставится очередной хедж.
SHORT_TABLE = [
    110.0, 121.1111, 133.6111, 147.8968, 164.5635,
    184.5635, 209.5635, 242.8968, 292.8968, 392.8968,
]


def _hedge_state(prices):
    """Объём и средняя цена хеджа из списка цен уровней."""
    if not prices:
        return 0.0, 0.0
    qty = HEDGE_STEP * len(prices)
    return qty, sum(prices) / len(prices)


@pytest.mark.parametrize("k", range(1, 11))
def test_short_table(k):
    """На цене k-го хеджа (до его выставления) защита = k * 10%."""
    price = SHORT_TABLE[k - 1]
    hedge_qty, hedge_entry = _hedge_state(SHORT_TABLE[: k - 1])

    ratio = calc_ratio(
        main_side="Sell", main_cash=100.0, main_qty=1.0,
        hedge_qty=hedge_qty, hedge_entry=hedge_entry,
        bid=price, ask=price,
        balance=BALANCE, max_loss_ratio=0.10,
    )
    assert ratio == pytest.approx(k * 0.1, abs=1e-4)


@pytest.mark.parametrize("k", range(1, 11))
def test_long_mirror(k):
    """Лонг зеркально шорту: лимит 1% ($10), расстояния в 10 раз меньше."""
    dist = [(p - 100.0) / 10 for p in SHORT_TABLE]
    prices = [100.0 - d for d in dist]
    price = prices[k - 1]
    hedge_qty, hedge_entry = _hedge_state(prices[: k - 1])

    ratio = calc_ratio(
        main_side="Buy", main_cash=-100.0, main_qty=1.0,
        hedge_qty=hedge_qty, hedge_entry=hedge_entry,
        bid=price, ask=price,
        balance=BALANCE, max_loss_ratio=0.01,
    )
    assert ratio == pytest.approx(k * 0.1, abs=1e-4)


def test_full_hedge_loss_frozen():
    """После 10 хеджей чистый убыток заморожен на лимите при любой цене."""
    hedge_qty, hedge_entry = _hedge_state(SHORT_TABLE)
    for price in (392.9, 500.0, 1000.0, 300.0):
        loss = calc_net_loss("Sell", 100.0, 1.0, hedge_qty, hedge_entry,
                             price, price)
        assert loss == pytest.approx(100.0, abs=1e-2)


def test_profit_gives_zero():
    for side, cash, price in (("Sell", 100.0, 90.0), ("Buy", -100.0, 110.0)):
        assert calc_ratio(side, cash, 1.0, 0.0, 0.0, price, price,
                          BALANCE, 0.10) == 0.0


def test_beyond_limit_capped():
    assert calc_ratio("Sell", 100.0, 1.0, 0.0, 0.0, 300.0, 300.0,
                      BALANCE, 0.10) == 1.0


def test_irregular_hedge():
    """Хедж «какой попало»: 0.3 монеты по средней 150, цена 160 (шорт).
    Убыток основной 60, прибыль хеджа 0.3 * 10 = 3, чистый 57 -> 57%."""
    ratio = calc_ratio("Sell", 100.0, 1.0, 0.3, 150.0, 160.0, 160.0,
                       BALANCE, 0.10)
    assert ratio == pytest.approx(0.57)


def test_hedge_in_loss_increases_requirement():
    """Цена ушла ниже средней хеджа: хедж сам в минусе (шорт).
    Убыток основной 40, убыток хеджа 0.3 * 10 = 3, чистый 43 -> 43%."""
    ratio = calc_ratio("Sell", 100.0, 1.0, 0.3, 150.0, 140.0, 140.0,
                       BALANCE, 0.10)
    assert ratio == pytest.approx(0.43)


def test_spread_sides():
    """Шорт основной закрывается по ask, хедж-лонг по bid."""
    loss = calc_net_loss("Sell", 100.0, 1.0, 0.5, 105.0, bid=109.0, ask=111.0)
    # 1 * (111 - 100) - 0.5 * (109 - 105) = 11 - 2 = 9
    assert loss == pytest.approx(9.0)
    loss = calc_net_loss("Buy", -100.0, 1.0, 0.5, 95.0, bid=89.0, ask=91.0)
    # 1 * (100 - 89) - 0.5 * (95 - 91) = 11 - 2 = 9
    assert loss == pytest.approx(9.0)


@pytest.mark.parametrize("balance,limit", [(0.0, 0.1), (1000.0, 0.0)])
def test_invalid_input(balance, limit):
    with pytest.raises(ValueError):
        calc_ratio("Sell", 100.0, 1.0, 0.0, 0.0, 110.0, 110.0, balance, limit)


def test_hedge_fee_increases_loss():
    """Комиссии открытия хеджа увеличивают чистый убыток.
    Шорт: убыток основной 60, прибыль хеджа 3, комиссии хеджа 2 -> 59%."""
    ratio = calc_ratio("Sell", 100.0, 1.0, 0.3, 150.0, 160.0, 160.0,
                       BALANCE, 0.10, hedge_fee=2.0)
    assert ratio == pytest.approx(0.59)


def test_cashflow_shows_hidden_loss():
    """Пример из обсуждения: продали 100 по 0.30, откупили 50 по 0.40,
    снова продали 50 по 0.40. Bybit покажет 0 (средняя 0.35), реально -5."""
    cash = 100 * 0.30 - 50 * 0.40 + 50 * 0.40      # = 30
    assert calc_side_result("Sell", cash, 100, bid=0.35, ask=0.35) == pytest.approx(-5.0)
    assert calc_breakeven("Sell", cash, 100) == pytest.approx(0.30)
    # без хеджа весь этот убыток идёт в защиту: 5 / (10% от 100) = 50%
    assert calc_ratio("Sell", cash, 100, 0.0, 0.0, 0.35, 0.35, 100.0, 0.10) == pytest.approx(0.5)


def test_breakeven_long():
    assert calc_breakeven("Buy", -30.0, 100) == pytest.approx(0.30)
    assert calc_breakeven("Sell", 30.0, 0) is None
