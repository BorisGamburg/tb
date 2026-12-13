import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from action_processor.level_welder import LevelWelder
from action_processor.state.stack_mng import StackMng
from action_processor.state.stack_schema import StackData, StackElem

logger = logging.getLogger(__name__)


class FakeData:
    def __init__(self, side):
        self.side = side


class FakeState:
    """Ровно то, что нужно Сварщику от State: стек, сторона, save()."""

    def __init__(self, side, *levels):
        self.data = FakeData(side)
        self.stack_mng = StackMng(StackData(entries=list(levels)), logger)
        self.saves = 0

    def save(self):
        self.saves += 1


def entries(state):
    return [(e.price, e.qty) for e in state.stack_mng.data.entries]


def test_merge_two_of_three_buy():
    state = FakeState(
        "Buy",
        StackElem(price=0.30, qty=1.0, fee=0.1, initial_qty=1.0),
        StackElem(price=0.20, qty=3.0, fee=0.2, initial_qty=4.0),
        StackElem(price=0.10, qty=2.0, fee=0.3, initial_qty=2.0),
    )

    reply = LevelWelder(state, logger).weld(
        [{"price": 0.30, "qty": 1.0}, {"price": 0.10, "qty": 2.0}]
    )

    assert reply["ok"] is True
    merged_price = (0.30 * 1.0 + 0.10 * 2.0) / 3.0
    assert abs(reply["merged"]["price"] - merged_price) < 1e-12
    assert reply["merged"]["qty"] == 3.0

    # Buy: по убыванию цены, объединенный встал на место по цене
    assert entries(state) == [(0.20, 3.0), (merged_price, 3.0)]

    merged = [e for e in state.stack_mng.data.entries if e.price == merged_price][0]
    assert abs(merged.fee - 0.4) < 1e-12
    assert merged.initial_qty == 3.0
    assert state.saves == 1


def test_sell_sorted_ascending():
    state = FakeState(
        "Sell",
        StackElem(price=1.0, qty=1.0),
        StackElem(price=2.0, qty=1.0),
        StackElem(price=3.0, qty=1.0),
        StackElem(price=4.0, qty=1.0),
    )

    reply = LevelWelder(state, logger).weld(
        [{"price": 3.0, "qty": 1.0}, {"price": 4.0, "qty": 1.0}]
    )

    assert reply["ok"] is True
    assert entries(state) == [(1.0, 1.0), (2.0, 1.0), (3.5, 2.0)]


def test_not_found_changes_nothing():
    state = FakeState(
        "Buy",
        StackElem(price=0.3, qty=1.0),
        StackElem(price=0.2, qty=1.0),
    )
    before = entries(state)

    reply = LevelWelder(state, logger).weld(
        [{"price": 0.3, "qty": 1.0}, {"price": 0.2, "qty": 2.0}]
    )

    assert reply["ok"] is False
    assert "не найден" in reply["error"]
    assert entries(state) == before
    assert state.saves == 0


def test_identical_entries_each_taken_once():
    state = FakeState(
        "Buy",
        StackElem(price=0.2, qty=1.0),
        StackElem(price=0.2, qty=1.0),
        StackElem(price=0.1, qty=1.0),
    )

    reply = LevelWelder(state, logger).weld(
        [{"price": 0.2, "qty": 1.0}, {"price": 0.2, "qty": 1.0}]
    )

    assert reply["ok"] is True
    assert entries(state) == [(0.2, 2.0), (0.1, 1.0)]


def test_same_entry_twice_when_only_one():
    state = FakeState(
        "Buy",
        StackElem(price=0.2, qty=1.0),
        StackElem(price=0.1, qty=1.0),
    )

    reply = LevelWelder(state, logger).weld(
        [{"price": 0.2, "qty": 1.0}, {"price": 0.2, "qty": 1.0}]
    )

    assert reply["ok"] is False
    assert len(entries(state)) == 2


def test_bad_requests():
    state = FakeState(
        "Buy",
        StackElem(price=0.2, qty=1.0),
        StackElem(price=0.1, qty=0.0),
    )
    welder = LevelWelder(state, logger)

    for bad in (
        None,
        "x",
        [],
        [{"price": 0.2, "qty": 1.0}],
        [{"price": 0.2, "qty": 1.0}, "x"],
        [{"price": 0.2, "qty": 1.0}, {"price": "0.1", "qty": 0.0}],
        [{"price": 0.2, "qty": 1.0}, {"price": True, "qty": 1.0}],
        [{"price": 0.2, "qty": 1.0}, {"price": 0.1, "qty": 0.0}],
    ):
        reply = welder.weld(bad)
        assert reply["ok"] is False, bad

    assert state.saves == 0
    assert len(entries(state)) == 2
