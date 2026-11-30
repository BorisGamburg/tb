import logging
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "prog"))

from action_processor.state.stack_schema import StackElem
from action_resolver.hedge_2_strategy.close_processor import CloseProcessor
from action_resolver.hedge_2_strategy.partial_close_calculator import (
    PartialCloseCalculator,
)


logger = logging.getLogger(__name__)


class TestAccounting:

    def update_level_qty(self, level, qty):
        level.qty = qty

    def remove_level(self, level):
        level.qty = 0.0


def print_levels(levels):
    print("\nLevels:")
    for level in levels:
        print(
            f"  price={level.price:.4f}, "
            f"qty={level.qty:.4f}"
        )


def test_execute_partial():
    level_1 = StackElem(price=110.0, qty=2.0)
    level_2 = StackElem(price=100.0, qty=2.0)

    levels = [level_1, level_2]

    accounting = TestAccounting()

    action_service = SimpleNamespace(
        accounting=accounting,
    )

    processor = CloseProcessor(
        action_service=action_service,
        partial_close_calculator=PartialCloseCalculator(),
        trading_info=SimpleNamespace(qty_step=1.0),
    )

    action_command = SimpleNamespace(
        levels=levels,
        side="Sell",
    )

    exec_result = SimpleNamespace(
        action_command=action_command,
        price=105.0,
        qty=2.0,
        fee=0.01,
    )

    process_result = SimpleNamespace(
        status=None,
    )

    status = SimpleNamespace(
        band=SimpleNamespace(
            low=100.0,
            high=110.0,
        ),
    )

    print("\nBefore partial close:")
    print_levels(levels)
    print(f"Executed qty: {exec_result.qty}")

    result = processor._execute_partial(
        exec_result=exec_result,
        process_result=process_result,
        status_line="PARTIAL CLOSE EXECUTED",
        status=status,
    )

    print("\nAfter partial close:")
    print_levels(levels)
    print(f"Result status: {result.status}")

    print("\nExpected:")
    print("  level_1 qty = 1.0")
    print("  level_2 qty = 1.0")
    print("  status      = PARTIAL CLOSE EXECUTED")


def test_execute_partial_unequal_levels():
    level_1 = StackElem(price=110.0, qty=4.0)
    level_2 = StackElem(price=100.0, qty=2.0)

    levels = [level_1, level_2]

    accounting = TestAccounting()

    action_service = SimpleNamespace(
        accounting=accounting,
    )

    processor = CloseProcessor(
        action_service=action_service,
        partial_close_calculator=PartialCloseCalculator(),
        trading_info=SimpleNamespace(qty_step=1.0),
    )

    action_command = SimpleNamespace(
        levels=levels,
        side="Sell",
    )

    exec_result = SimpleNamespace(
        action_command=action_command,
        price=105.0,
        qty=3.0,
        fee=0.01,
    )

    process_result = SimpleNamespace(
        status=None,
    )

    status = SimpleNamespace(
        band=SimpleNamespace(
            low=100.0,
            high=110.0,
        ),
    )

    print("\nBefore partial close (unequal levels):")
    print_levels(levels)
    print(f"Executed qty: {exec_result.qty}")

    result = processor._execute_partial(
        exec_result=exec_result,
        process_result=process_result,
        status_line="PARTIAL CLOSE EXECUTED",
        status=status,
    )

    print("\nAfter partial close:")
    print_levels(levels)
    print(f"Result status: {result.status}")

    print("\nExpected:")
    print("  level_1 qty = 2.0")
    print("  level_2 qty = 1.0")
    print("  status      = PARTIAL CLOSE EXECUTED")


def test_execute_partial_remove_level():
    level_1 = StackElem(price=110.0, qty=2.0)
    level_2 = StackElem(price=100.0, qty=1.0)

    levels = [level_1, level_2]

    accounting = TestAccounting()

    action_service = SimpleNamespace(
        accounting=accounting,
    )

    processor = CloseProcessor(
        action_service=action_service,
        partial_close_calculator=PartialCloseCalculator(),
        trading_info=SimpleNamespace(qty_step=0.5),
    )

    action_command = SimpleNamespace(
        levels=levels,
        side="Sell",
    )

    exec_result = SimpleNamespace(
        action_command=action_command,
        price=105.0,
        qty=2,
        fee=0.01,
    )

    process_result = SimpleNamespace(
        status=None,
    )

    status = SimpleNamespace(
        band=SimpleNamespace(
            low=100.0,
            high=110.0,
        ),
    )

    print("\nBefore partial close (remove level):")
    print_levels(levels)
    print(f"Executed qty: {exec_result.qty}")

    result = processor._execute_partial(
        exec_result=exec_result,
        process_result=process_result,
        status_line="PARTIAL CLOSE EXECUTED",
        status=status,
    )

    print("\nAfter partial close:")
    print_levels(levels)
    print(f"Result status: {result.status}")

    print("\nExpected:")
    print("  level_1 qty = 1.0")
    print("  level_2 qty = 0.0 / removed")
    print("  status      = PARTIAL CLOSE EXECUTED")


def main():
    print("RUNNING PARTIAL CLOSE TEST")
    test_execute_partial()
    test_execute_partial_unequal_levels()
    test_execute_partial_remove_level()
    print("\nDone.")


if __name__ == "__main__":
    main()
