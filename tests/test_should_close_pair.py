from dataclasses import dataclass

from action_resolver.hedge_2_strategy.optimization_mng import (
    OptimizationMng,
)

@dataclass
class Entry:
    price: float
    qty: float


def calc_zones(
    be,
    profit_tol,
    loss_tol,
    side,
):
    if side == "Buy":
        profit_low = be
        profit_high = be * (1 + profit_tol)

        loss_low = be * (1 - loss_tol)
        loss_high = be

    else:
        profit_low = be * (1 - profit_tol)
        profit_high = be

        loss_low = be
        loss_high = be * (1 + loss_tol)

    return profit_low, profit_high, loss_low, loss_high


def run_case(
    title: str,
    pair,
    prev_price: float,
    last_price: float,
    profit_tolerance: float,
    loss_tolerance: float,
    side: str
):
    print("=" * 100)
    print(title)
    print("=" * 100)

    manager = OptimizationMng(
        fee_taker=0.0005,
        hedge_side=side,
        max_hedge_ratio=0.5,
    )
    avg = manager._calc_avg_entry(*pair)
    be = manager._calc_breakeven_price(avg)

    allowed, report = manager._should_close_pair(
        pair=pair,
        prev_price=prev_price,
        last_price=last_price,
        profit_tolerance=profit_tolerance,
        loss_tolerance=loss_tolerance,
    )

    profit_low, profit_high, loss_low, loss_high = calc_zones(be, profit_tol, loss_tol, side)

    prev_entry, next_entry = pair
    print(
        f"Pair       : "
        f"{prev_entry.price:.2f} ({prev_entry.qty}) -> "
        f"{next_entry.price:.2f} ({next_entry.qty})"
    )
    print()
    print(f"Average entry : {avg:.4f}")
    print(f"Breakeven     : {be:.4f}")
    print()
    print(
        f"Profit zone: "
        f"{profit_low:.4f} .. {profit_high:.4f}"
    )
    print(
        f"Loss zone  : "
        f"{loss_low:.4f} .. {loss_high:.4f}"
    )
    print()
    print(f"Prev price : {prev_price:.4f}")
    print(f"Last price : {last_price:.4f}")

    print()

    print(f"Allowed    : {allowed}")
    print()
    print(report)

def main():

    print()
    print("#" * 100)
    print("OptimizationMng::_should_close_pair")
    print("#" * 100)
    print()


    for case in CASES_Buy:
        run_case(*case)

    for case in CASES_Sell:
        run_case(*case)


pair = (
    Entry(105, 2),
    Entry(110, 2),
)

profit_tol = 0.002      # 0.2%
loss_tol = 0.002         # 0.2%


CASES_Buy = [

    (
        "BUY #1 Profit zone",
        pair,
        110.0886,
        108.0379,
        profit_tol,
        loss_tol,
        "Buy",
    ),

    (
        "BUY #2 Exactly breakeven",
        pair,
        110.0886,
        107.9300,
        profit_tol,
        loss_tol,
        "Buy",
    ),

    (
        "BUY #3 Acceptable overshoot",
        pair,
        109.0093,
        107.8221,
        profit_tol,
        loss_tol,
        "Buy",
    ),

    (
        "BUY #4 Overshoot too large",
        pair,
        109.0093,
        107.4983,
        profit_tol,
        loss_tol,
        "Buy",
    ),

    (
        "BUY #5 No crossing",
        pair,
        106.8507,
        107.3904,
        profit_tol,
        loss_tol,
        "Buy",
    ),

    (
        "BUY #6 Wrong crossing direction",
        pair,
        106.8507,
        108.0379,
        profit_tol,
        loss_tol,
        "Buy",
    ),

    (
        "BUY #9 Above profit zone",
        pair,
        109.0093,
        108.3617,
        profit_tol,
        loss_tol,
        "Buy",
    ),
]

CASES_Sell = [

    (
        "SELL #1 Profit zone",
        pair,
        104.9286,
        106.9629,
        profit_tol,
        loss_tol,
        "Sell",
    ),

    (
        "SELL #2 Exactly breakeven",
        pair,
        104.9286,
        107.0700,
        profit_tol,
        loss_tol,
        "Sell",
    ),

    (
        "SELL #3 Acceptable overshoot",
        pair,
        105.9993,
        107.1771,
        profit_tol,
        loss_tol,
        "Sell",
    ),

    (
        "SELL #4 Overshoot too large",
        pair,
        105.9993,
        107.4983,
        profit_tol,
        loss_tol,
        "Sell",
    ),

    (
        "SELL #5 No crossing",
        pair,
        108.1407,
        107.6054,
        profit_tol,
        loss_tol,
        "Sell",
    ),

    (
        "SELL #6 Wrong crossing direction",
        pair,
        108.1407,
        106.9629,
        profit_tol,
        loss_tol,
        "Sell",
    ),

    (
        "SELL #9 Below profit zone",
        pair,
        105.9993,
        106.6417,
        profit_tol,
        loss_tol,
        "Sell",
    ),
]

if __name__ == "__main__":
    main()