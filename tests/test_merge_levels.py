import sys
from pathlib import Path
import logging

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from action_processor.state.stack_schema import (
    StackData,
    StackElem,
)
from action_processor.state.stack_mng import StackMng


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


def test_simple_merge():
    print("\n=== test_simple_merge ===")

    stack = create_stack(
        StackElem(price=100.0, qty=1.0),
        StackElem(price=120.0, qty=3.0),
        StackElem(price=130.0, qty=4.0),
    )

    print_stack("Before:", stack)

    merged = stack.merge_levels(
        stack.data.entries[0],
        stack.data.entries[1],
    )

    print("\nMerged:")
    print(
        f"  price={merged.price:.2f}, "
        f"qty={merged.qty:.4f}"
    )

    print()
    print_stack("After:", stack)


def test_equal_qty():
    print("\n=== test_equal_qty ===")

    stack = create_stack(
        StackElem(price=100.0, qty=1.0),
        StackElem(price=200.0, qty=1.0),
    )

    print_stack("Before:", stack)

    merged = stack.merge_levels(
        stack.data.entries[0],
        stack.data.entries[1],
    )

    print("\nMerged:")
    print(
        f"  price={merged.price:.2f}, "
        f"qty={merged.qty:.4f}"
    )

    print()
    print_stack("After:", stack)


def test_weighted_merge():
    print("\n=== test_weighted_merge ===")

    stack = create_stack(
        StackElem(price=100.0, qty=0.1),
        StackElem(price=200.0, qty=0.9),
    )

    print_stack("Before:", stack)

    merged = stack.merge_levels(
        stack.data.entries[0],
        stack.data.entries[1],
    )

    print("\nMerged:")
    print(
        f"  price={merged.price:.2f}, "
        f"qty={merged.qty:.4f}"
    )

    print()
    print_stack("After:", stack)

def run_exception_test(name, func):
    print(f"\n=== {name} ===")

    try:
        func()
        print("ERROR: exception was not raised")

    except Exception as e:
        print(f"Caught : {type(e).__name__}")
        print(f"Message: {e}")

def test_same_level():
    stack = create_stack(
        StackElem(price=100.0, qty=1.0),
    )

    stack.merge_levels(
        stack.data.entries[0],
        stack.data.entries[0],
    )

def test_level1_not_in_stack():
    stack = create_stack(
        StackElem(price=100.0, qty=1.0),
    )

    foreign = StackElem(
        price=200.0,
        qty=1.0,
    )

    stack.merge_levels(
        foreign,
        stack.data.entries[0],
    )

def test_level2_not_in_stack():
    stack = create_stack(
        StackElem(price=100.0, qty=1.0),
    )

    foreign = StackElem(
        price=200.0,
        qty=1.0,
    )

    stack.merge_levels(
        stack.data.entries[0],
        foreign,
    )

def test_invalid_level1_qty():
    stack = create_stack(
        StackElem(price=100.0, qty=0.0),
        StackElem(price=120.0, qty=1.0),
    )

    stack.merge_levels(
        stack.data.entries[0],
        stack.data.entries[1],
    )

def test_invalid_level2_qty():
    stack = create_stack(
        StackElem(price=100.0, qty=1.0),
        StackElem(price=120.0, qty=0.0),
    )

    stack.merge_levels(
        stack.data.entries[0],
        stack.data.entries[1],
    )




if __name__ == "__main__":
    test_simple_merge()
    test_equal_qty()
    test_weighted_merge()

    run_exception_test(
        "test_same_level",
        test_same_level,
    )

    run_exception_test(
        "test_level1_not_in_stack",
        test_level1_not_in_stack,
    )

    run_exception_test(
        "test_level2_not_in_stack",
        test_level2_not_in_stack,
    )

    run_exception_test(
        "test_invalid_level1_qty",
        test_invalid_level1_qty,
    )

    run_exception_test(
        "test_invalid_level2_qty",
        test_invalid_level2_qty,
    )

    print("\nDone.")