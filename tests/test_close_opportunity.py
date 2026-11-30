import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "prog"))

from action_processor.state.stack_schema import (
    StackData,
    StackElem,
)
from action_processor.state.stack_mng import StackMng
from action_resolver.hedge_2_strategy.close_opportunity import (
    CloseOpportunity,
)


logger = logging.getLogger(__name__)


def create_stack(*levels):
    return StackMng(
        StackData(entries=list(levels)),
        logger,
    )


def print_stack(stack):
    print("Stack:")
    for level in sorted(
        stack.data.entries,
        key=lambda entry: entry.price,
        reverse=True,
    ):
        print(
            f"  price={level.price:.4f}, "
            f"qty={level.qty:.4f}"
        )


def print_result(result):
    print("\nResult:")
    print(f"  found           = {result.found}")
    print(f"  continue_search = {result.continue_search}")
    print(f"  losing_level    = {result.losing_level}")
    print(f"  profitable_level = {result.profitable_level}")
    print(f"  qty             = {result.qty:.4f}")


def run_case(
    title,
    levels,
    current_price,
):
    print("\n" + "=" * 80)
    print(title)
    print("=" * 80)

    stack = create_stack(*levels)

    print(f"Current price: {current_price:.4f}")
    print_stack(stack)

    opportunity = CloseOpportunity(
        stack=stack,
        current_price=current_price,
        side="Sell",
        fee_taker=0.0005,
        profit_tolerance=0.002,
    )

    result = opportunity.find()

    print_result(result)

    return result


def test_no_next_level():
    run_case(
        "BUY #1 No next level",
        [
            StackElem(price=105.0, qty=2.0),
        ],
        107.0,
    )


def test_profit_zone():
    run_case(
        "BUY #2 Price in PROFIT zone",
        [
            StackElem(price=105.0, qty=2.0),
            StackElem(price=110.0, qty=2.0),
        ],
        108.00,
    )


def test_in_band():
    run_case(
        "BUY #3 Price IN_BAND",
        [
            StackElem(price=105.0, qty=2.0),
            StackElem(price=110.0, qty=2.0),
        ],
        107.10,
    )


def test_loss_no_acceptable_alternative():
    run_case(
        "BUY #4 LOSS, no acceptable alternative",
        [
            StackElem(price=105.0, qty=2.0),
            StackElem(price=110.0, qty=2.0),
            StackElem(price=120.0, qty=2.0),
        ],
        108.0,
    )


def test_loss_searches_alternative():
    run_case(
        "BUY #5 LOSS, alternative levels are checked",
        [
            StackElem(price=100.0, qty=2.0),
            StackElem(price=110.0, qty=2.0),
            StackElem(price=120.0, qty=2.0),
        ],
        111.0,
    )

def test_seven_levels():
    levels = [
        StackElem(price=140.0, qty=2.0),
        StackElem(price=130.0, qty=2.0),
        StackElem(price=120.0, qty=2.0),
        StackElem(price=110.0, qty=2.0),
        StackElem(price=100.0, qty=2.0),
        StackElem(price=90.0, qty=2.0),
        StackElem(price=80.0, qty=2.0),
    ]

    for current_price in [145.0, 135.4, 105.0, 85.0, 75.0]:
        run_case(
            "SELL / LONG, 7 levels",
            levels,
            current_price,
        )    


def main():
    # test_no_next_level()
    # test_profit_zone()
    # test_in_band()
    # test_loss_no_acceptable_alternative()
    # test_loss_searches_alternative()
    print("RUNNING THIS TEST FILE")
    test_seven_levels()

    print("\nDone.")


if __name__ == "__main__":
    main()

