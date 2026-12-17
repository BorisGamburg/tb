"""
Время открытия уровня стека (created_at): с него клиент рисует луч уровня.
Новый уровень (push) - время есть; объединенный (merge) - нет, не придумываем.
"""
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from action_processor.state.stack_mng import StackMng
from action_processor.state.stack_schema import StackData, StackElem

LOG = logging.getLogger("test")


def test_push_sets_utc_time_to_the_second():
    before = datetime.now(timezone.utc).replace(microsecond=0)
    entry = StackMng(StackData(), LOG).push(price=0.17453, qty=15.0, initial_qty=15.0, fee=0.003)
    after = datetime.now(timezone.utc)

    assert entry.created_at is not None
    assert entry.created_at.tzinfo is not None and entry.created_at.utcoffset() == timedelta(0)
    assert entry.created_at.microsecond == 0
    assert before <= entry.created_at <= after


def test_merged_levels_have_no_time():
    stack = StackMng(StackData(), LOG)
    a = stack.push(price=100.0, qty=1.0, initial_qty=1.0)
    b = stack.push(price=120.0, qty=3.0, initial_qty=3.0)
    c = stack.push(price=130.0, qty=4.0, initial_qty=4.0)

    merged = stack.merge_multiple_levels([a, b])
    assert merged.created_at is None

    merged_two = stack.merge_levels(merged, c)
    assert merged_two.created_at is None


def test_time_survives_yaml_round_trip_like_state_save():
    stack = StackMng(StackData(), LOG)
    entry = stack.push(price=0.2, qty=5.0, initial_qty=5.0)

    # Как State.save: model_dump(mode="json") -> yaml.dump -> загрузка схемой
    text = yaml.dump(stack.data.model_dump(mode="json"), sort_keys=False)
    assert "created_at: '" in text and "Z'" in text
    loaded = StackData.model_validate(yaml.safe_load(text))
    assert loaded.entries[0].created_at == entry.created_at


def test_old_configs_without_time_still_load():
    loaded = StackData.model_validate({"entries": [{"price": 0.2, "qty": 5.0, "fee": 0.0, "initial_qty": 5.0}]})
    assert loaded.entries[0].created_at is None
    assert StackElem(price=1.0, qty=1.0).created_at is None
