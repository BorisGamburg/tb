import sys
from pathlib import Path
import logging

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from action_processor.state.stack_schema import (
    StackData,
    StackElem,
)
from action_processor.state.stack_mng import StackMng

from action_resolver.hedge_2_strategy.level_completion_checker import (
    check_level_completion,
)

logger = logging.getLogger(__name__)


def create_stack(*levels):
    return StackMng(
        StackData(entries=list(levels)),
        logger,
    )


def print_stack(title, stack):
    print(title)

    for level in stack.data.entries:
        print(
            f"  price={level.price:.2f}, "
            f"qty={level.qty:.4f}"
        )


def run_case(
    name,
    side,
    last_price,
    full_level_qty,
    min_order_qty,
    step_ratio,
    stack,
):
    print(f"\n=== {name} ===\n")

    print("Parameters:")
    print(f"  side          : {side}")
    print(f"  last_price    : {last_price:.2f}")
    print(f"  full_level_qty: {full_level_qty:.4f}")
    print(f"  min_order_qty : {min_order_qty:.4f}")
    print(f"  step_ratio    : {step_ratio:.4f}")

    print()

    print_stack("Stack:", stack)

    result = check_level_completion(
        stack_mng=stack,
        side=side,
        last_price=last_price,
        full_level_qty=full_level_qty,
        min_order_qty=min_order_qty,
        step_ratio=step_ratio,
    )

    print("\nResult:")
    print(f"  status : {result.status.name}")
    print(f"  add_qty: {result.add_qty:.4f}")

    if result.level is not None:
        print(
            f"  level  : "
            f"price={result.level.price:.2f}, "
            f"qty={result.level.qty:.4f}"
        )

def test_not_found():
    stack = create_stack(
        StackElem(price=100.0, qty=10.0),
        StackElem(price=110.0, qty=10.0),
        StackElem(price=120.0, qty=10.0),
    )

    run_case(
        name="NOT_FOUND",
        side="Buy",
        last_price=90.0,
        full_level_qty=10.0,
        min_order_qty=0.01,
        step_ratio=0.02,
        stack=stack,
    )

def test_already_full():
    stack = create_stack(
        StackElem(price=100.0, qty=10.0),
        StackElem(price=110.0, qty=9.99),
        StackElem(price=120.0, qty=10.0),
    )

    run_case(
        name="ALREADY_FULL",
        side="Sell",
        last_price=105.0,
        full_level_qty=10.0,
        min_order_qty=0.01,
        step_ratio=0.02,
        stack=stack,
    )

def test_completion_ok():
    stack = create_stack(
        StackElem(price=100.0, qty=10.0),
        StackElem(price=110.0, qty=9.5),
        StackElem(price=120.0, qty=10.0),
    )

    run_case(
        name="COMPLETION_OK",
        side="Sell",
        last_price=105.0,
        full_level_qty=10.0,
        min_order_qty=0.01,
        step_ratio=0.02,
        stack=stack,
    )    

def test_level_spacing_failed():
    stack = create_stack(
        StackElem(price=102.0, qty=10.0),
        StackElem(price=100.0, qty=6.0),
        StackElem(price=98.0, qty=10.0),
    )

    run_case(
        name="LEVEL_SPACING_FAILED",
        side="Buy",
        last_price=101.0,
        full_level_qty=10.0,
        min_order_qty=0.01,
        step_ratio=0.02,
        stack=stack,
    )

def test_ok():
    stack = create_stack(
        StackElem(price=104.0, qty=10.0),
        StackElem(price=100.0, qty=6.0),
        StackElem(price=96.0, qty=10.0),
    )

    run_case(
        name="COMPLETION_OK",
        side="Buy",
        last_price=101.0,
        full_level_qty=10.0,
        min_order_qty=0.01,
        step_ratio=0.02,
        stack=stack,
    )

if __name__ == "__main__":

    test_not_found()
    test_already_full()
    test_completion_ok()
    test_level_spacing_failed()
    test_ok()

    print("\nDone.")