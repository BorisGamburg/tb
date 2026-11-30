from dataclasses import dataclass

from action_resolver.hedge_2_strategy.hedge_mode_mng import (
    HedgeModeMng,
    HedgeContext,
)
from action_resolver.hedge_2_strategy.optimization_mng import (
    OptimizationMng,
)
from action_resolver.hedge_2_strategy.hedge_mode_selector import (
    HedgeModeSelector,
)
from action_resolver.hedge_2_strategy.position_info import (
    PositionInfo,
)


@dataclass
class Entry:
    price: float
    qty: float


def run_case(
    title: str,
    hedge_side: str,
    ctx: HedgeContext,
):
    print("=" * 100)
    print(title)
    print("=" * 100)

    manager = HedgeModeMng.__new__(HedgeModeMng)

    manager.mode_selector = HedgeModeSelector(
        hedge_side=hedge_side,
        max_hedge_ratio=0.5,
    )

    manager.optimization_mng = OptimizationMng(
        fee_taker=0.0005,
        hedge_side=hedge_side,
    )

    result = manager._check_with_context(ctx)

    print(f"Hedge side : {hedge_side}")
    print(f"Last price : {ctx.work_price}")
    print(f"Trend      : {ctx.trend_active}")
    print(f"Main pos   : {ctx.main_position}")
    print(f"Hedge qty  : {ctx.hedge_position}")

    print("Entries:")

    for e in ctx.entries:
        print(
            f"    price={e.price:8.2f}   qty={e.qty}"
        )

    print()

    print(f"RESULT: {result}")
    print(result.report)
    print()


CASES = [

    (
        "BUILD #2  Trend inactive",
        "Buy",
        HedgeContext(
            work_price=130,
            prev_work_price=None,
            hedge_position=0,
            main_position=PositionInfo(
                side="Sell",
                qty=10,
                entry_price=120,
                unrealised_pnl=-100,
            ),
            entries=[],
            trend_active=False,
            hedge_qty_ratio=0.05,
            hedge_step_ratio=0.02,
            profit_tolerance_ratio=0.002,
            loss_tolerance_ratio=0.001,
        ), 
    ),   

    (
        "BUILD #2  Trend active",
        "Buy",
        HedgeContext(
            work_price=130,
            prev_work_price=None,
            hedge_position=0,
            main_position=PositionInfo(
                side="Sell",
                qty=10,
                entry_price=120,
                unrealised_pnl=-100,
            ),
            entries=[],
            trend_active=True,
            hedge_qty_ratio=0.05,
            hedge_step_ratio=0.02,
            profit_tolerance_ratio=0.002,
            loss_tolerance_ratio=0.001,
        ),
    ),

    (
        "BUILD #3  Step not reached",
        "Buy",
        HedgeContext(
            work_price=130,
            prev_work_price=None,
            hedge_position=0,
            main_position=PositionInfo(
                side="Sell",
                qty=10,
                entry_price=120,
                unrealised_pnl=-100,
            ),
            entries=[
                Entry(
                    price=128.5,
                    qty=2,
                ),
            ],
            trend_active=True,
            hedge_qty_ratio=0.05,
            hedge_step_ratio=0.02,
            profit_tolerance_ratio=0.002,
            loss_tolerance_ratio=0.001,
        ),
    ),

    (
        "BUILD #4  Build allowed",
        "Buy",
        HedgeContext(
            work_price=130,
            prev_work_price=None,
            hedge_position=0,
            main_position=PositionInfo(
                side="Sell",
                qty=10,
                entry_price=120,
                unrealised_pnl=-100,
            ),
            entries=[
                Entry(
                    price=120,
                    qty=2,
                ),
            ],
            trend_active=True,
            hedge_qty_ratio=0.05,
            hedge_step_ratio=0.02,
            profit_tolerance_ratio=0.002,
            loss_tolerance_ratio=0.001,
        ),
    ),

    (
        "OPTIMIZATION #1  No levels",
        "Buy",
        HedgeContext(
            work_price=100,
            prev_work_price=100,
            hedge_position=2,
            main_position=PositionInfo(
                side="Sell",
                qty=10,
                entry_price=120,
                unrealised_pnl=-100,
            ),
            entries=[],
            trend_active=True,
            hedge_qty_ratio=0.05,
            hedge_step_ratio=0.02,
            profit_tolerance_ratio=0.002,
            loss_tolerance_ratio=0.001,
        ),
    ),

    (
        "OPTIMIZATION #2  One level",
        "Buy",
        HedgeContext(
            work_price=100,
            prev_work_price=100,
            hedge_position=2,
            main_position=PositionInfo(
                side="Sell",
                qty=10,
                entry_price=120,
                unrealised_pnl=-100,
            ),
            entries=[
                Entry(
                    price=95,
                    qty=2,
                ),
            ],
            trend_active=True,
            hedge_qty_ratio=0.05,
            hedge_step_ratio=0.02,
            profit_tolerance_ratio=0.002,
            loss_tolerance_ratio=0.001,
        ),
    ),

    (
        "OPTIMIZATION #3  Price below stack",
        "Buy",
        HedgeContext(
            work_price=90,
            prev_work_price=90,
            hedge_position=2,
            main_position=PositionInfo(
                side="Sell",
                qty=10,
                entry_price=120,
                unrealised_pnl=-100,
            ),
            entries=[
                Entry(price=95, qty=1),
                Entry(price=100, qty=1),
            ],
            trend_active=True,
            hedge_qty_ratio=0.05,
            hedge_step_ratio=0.02,
            profit_tolerance_ratio=0.002,
            loss_tolerance_ratio=0.001,
        ),
    ),

    (
        "OPTIMIZATION #4  Price above stack",
        "Buy",
        HedgeContext(
            work_price=110,
            prev_work_price=110,
            hedge_position=2,
            main_position=PositionInfo(
                side="Sell",
                qty=10,
                entry_price=120,
                unrealised_pnl=-100,
            ),
            entries=[
                Entry(price=95, qty=1),
                Entry(price=100, qty=1),
            ],
            trend_active=True,
            hedge_qty_ratio=0.05,
            hedge_step_ratio=0.02,
            profit_tolerance_ratio=0.002,
            loss_tolerance_ratio=0.001,
        ),
    ),

    (
        "OPTIMIZATION #5  Breakeven not reached",
        "Buy",
        HedgeContext(
            work_price=97,
            prev_work_price=97,
            hedge_position=2,
            main_position=PositionInfo(
                side="Sell",
                qty=10,
                entry_price=120,
                unrealised_pnl=-100,
            ),
            entries=[
                Entry(price=95, qty=1),
                Entry(price=100, qty=1),
            ],
            trend_active=True,
            hedge_qty_ratio=0.05,
            hedge_step_ratio=0.02,
            profit_tolerance_ratio=0.002,
            loss_tolerance_ratio=0.001,
        ),
    ),

    (
        "OPTIMIZATION #7  Profit zone",
        "Buy",
        HedgeContext(
            work_price=100.5,
            prev_work_price=99.0,
            hedge_position=5,
            main_position=PositionInfo(
                side="Sell",
                qty=10,
                entry_price=120,
                unrealised_pnl=-100,
            ),
            entries=[
                Entry(
                    price=95,
                    qty=2.5,
                ),
                Entry(
                    price=105,
                    qty=2.5,
                ),
            ],
            trend_active=True,
            hedge_qty_ratio=0.05,
            hedge_step_ratio=0.02,
            profit_tolerance_ratio=0.002,
            loss_tolerance_ratio=0.001,
        ),
    ),

    (
        "OPTIMIZATION #8  Acceptable overshoot",
        "Buy",
        HedgeContext(
            work_price=100.35,
            prev_work_price=100.70,
            hedge_position=5,
            main_position=PositionInfo(
                side="Sell",
                qty=10,
                entry_price=120,
                unrealised_pnl=-100,
            ),
            entries=[
                Entry(
                    price=95,
                    qty=2.5,
                ),
                Entry(
                    price=105,
                    qty=2.5,
                ),
            ],
            trend_active=True,
            hedge_qty_ratio=0.05,
            hedge_step_ratio=0.02,
            profit_tolerance_ratio=0.002,
            loss_tolerance_ratio=0.001,
        ),
    ),

    (
        "OPTIMIZATION #9  Overshoot too large",
        "Buy",
        HedgeContext(
            work_price=100.20,
            prev_work_price=100.60,
            hedge_position=5,
            main_position=PositionInfo(
                side="Sell",
                qty=10,
                entry_price=120,
                unrealised_pnl=-100,
            ),
            entries=[
                Entry(price=95, qty=2.5),
                Entry(price=105, qty=2.5),
            ],
            trend_active=True,
            hedge_qty_ratio=0.05,
            hedge_step_ratio=0.02,
            profit_tolerance_ratio=0.002,
            loss_tolerance_ratio=0.001,
        ),
    ),    

]


def main():
    print()
    print("#" * 100)
    print("HedgeMng test bench")
    print("#" * 100)
    print()

    for case in CASES:
        run_case(*case)


if __name__ == "__main__":
    main()
