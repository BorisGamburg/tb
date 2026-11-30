import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(
    0,
    str(Path.home() / "tob/V22/prog/common/compensation"),
)

from compensation_planner import CompensationPlanner


@dataclass
class Level:
    price: float
    qty: float
    fee: float = 0.0
    initial_qty: float = 0.0


def print_stack(levels):
    print("Original stack:")

    for i, level in enumerate(
        sorted(levels, key=lambda item: item.price, reverse=True),
        1,
    ):
        print(
            f"  {i}: Entry={level.price:.4f} | "
            f"Qty={level.qty:.4f} | "
            f"Fee={level.fee:.6f} | "
            f"Initial qty={level.initial_qty:.4f}"
        )


def print_plan(plan):
    if plan is None:
        print("\nCompensation plan: None")
        return

    print("\nCompensation plan:")
    print(f"  Base price:       {plan.base_level.price:.4f}")
    print(f"  Base qty:         {plan.base_qty:.4f}")
    print(f"  Budget:           {plan.budget:.4f}")
    print(f"  Budget used:      {plan.budget_used:.4f}")

    print("\n  Reductions:")

    for reduction in plan.reductions:
        print(
            f"    Entry={reduction.level.price:.4f} | "
            f"Qty={reduction.qty:.4f} | "
            f"PnL={reduction.expected_pnl:.4f}"
        )

    print(f"\n  Total order qty:  {plan.total_qty:.4f}")
    print(f"  Expected PnL:     {plan.expected_pnl:.4f}")


def main():
    levels = [
        Level(price=115.0, qty=10),
        Level(price=112.0, qty=10.0),
        Level(price=105.0, qty=10.0),
        Level(price=100.0, qty=10.0),
    ]

    side = "Buy"
    close_price = 108.0
    min_pnl = 15.0

    qty_step = 1
    min_qty = 1
    fee_taker = 0.0

    print("Input parameters:")
    print(f"  Side:        {side}")
    print(f"  Close price: {close_price:.4f}")
    print(f"  Min PnL:     {min_pnl:.4f}")
    print(f"  Qty step:    {qty_step}")
    print(f"  Min qty:     {min_qty}")
    print(f"  Taker fee:   {fee_taker}")
    print()

    print_stack(levels)

    planner = CompensationPlanner(
        qty_step=qty_step,
        min_qty=min_qty,
        fee_taker=fee_taker,
    )

    plan = planner.plan(
        levels=levels,
        side=side,
        price=close_price,
        min_pnl=min_pnl,
    )

    print_plan(plan)


if __name__ == "__main__":
    main()