from dataclasses import dataclass

from action_resolver.hedge_2_strategy.optimization_mng import (
    OptimizationMng,
    PositionInfo,
)


@dataclass
class Entry:
    price: float
    qty: float


def run_case(
    title: str,
    side: str,
    last_price: float,
    main_position: PositionInfo,
    entries,
):
    print("=" * 100)
    print(title)
    print("=" * 100)

    manager = OptimizationMng(
        fee_taker=0.0005,
        hedge_side=side,
        trade_logger=None,
        state_logger=None,
        max_hedge_ratio=0.5,
    )

    print(f"Side       : {side}")
    print(f"Last price : {last_price}")
    print(f"Main pos   : {main_position}")
    print("Entries:")

    for e in entries:
        print(
            f"    price={e.price:8.2f}   qty={e.qty}"
        )

    try:
        result, report = manager.check(
            work_price=last_price,
            main_position=main_position,
            entries=entries,
        )

        print(f"RESULT: {result}")        
        print(report)

    except Exception as ex:
        print()
        print(f"EXCEPTION: {type(ex).__name__}")
        print(ex)

    print()


CASES = [

    # (
    #     "BUY #1  Empty stack",
    #     "Buy",
    #     100,
    #     MainPosition(
    #         side="Sell",
    #         qty=0,
    #         entry_price=120,
    #     ),
    #     [],
    # ),

    # (
    #     "BUY #2  Single level",
    #     "Buy",
    #     100,
    #     MainPosition(
    #         side="Sell",
    #         qty=0,
    #         entry_price=120,
    #     ),
    #     [
    #         Entry(100, 2),
    #     ],
    # ),

    # (
    #     "BUY #3  Price below stack",
    #     "Buy",
    #     95,
    #     MainPosition(
    #         side="Sell",
    #         qty=0,
    #         entry_price=120,
    #     ),
    #     [
    #         Entry(100, 2),
    #         Entry(105, 2),
    #         Entry(110, 2),
    #     ],
    # ),

    # (
    #     "BUY #4  Price above stack",
    #     "Buy",
    #     120,
    #     MainPosition(
    #         side="Sell",
    #         qty=0,
    #         entry_price=120,
    #     ),
    #     [
    #         Entry(100, 2),
    #         Entry(105, 2),
    #         Entry(110, 2),
    #     ],
    # ),

    # (
    #     "BUY #5  Breakeven not reached",
    #     "Buy",
    #     101,
    #     MainPosition(
    #         side="Sell",
    #         qty=0,
    #         entry_price=120,
    #     ),
    #     [
    #         Entry(100, 2),
    #         Entry(105, 2),
    #         Entry(110, 2),
    #     ],
    # ),

    # (
    #     "BUY #6  Breakeven reached",
    #     "Buy",
    #     106,
    #     MainPosition(
    #         side="Sell",
    #         qty=0,
    #         entry_price=120,
    #     ),
    #     [
    #         Entry(100, 2),
    #         Entry(105, 2),
    #         Entry(110, 2),
    #     ],
    # ),

    # (
    #     "BUY #7  Small main position",
    #     "Buy",
    #     108,
    #     MainPosition(
    #         side="Sell",
    #         qty=2,
    #         entry_price=120,
    #     ),
    #     [
    #         Entry(100, 2),
    #         Entry(105, 2),
    #         Entry(110, 2),
    #         Entry(115, 2),
    #     ],
    # ),

    # (
    #     "BUY #8  Large main position",
    #     "Buy",
    #     108,
    #     MainPosition(
    #         side="Sell",
    #         qty=15,
    #         entry_price=130,
    #     ),
    #     [
    #         Entry(100, 5),
    #         Entry(105, 5),
    #         Entry(110, 5),
    #         Entry(115, 5),
    #         Entry(120, 5),
    #     ],
    # ),

    # (
    #     "BUY #9  Uneven quantities",
    #     "Buy",
    #     111,
    #     MainPosition(
    #         side="Sell",
    #         qty=6,
    #         entry_price=123,
    #     ),
    #     [
    #         Entry(100, 1),
    #         Entry(105, 4),
    #         Entry(110, 7),
    #         Entry(115, 3),
    #     ],
    # ),

    # (
    #     "BUY #10  Zero qty pair",
    #     "Buy",
    #     101,
    #     MainPosition(
    #         side="Sell",
    #         qty=0,
    #         entry_price=120,
    #     ),
    #     [
    #         Entry(100, 0),
    #         Entry(102, 0),
    #     ],
    # ),

    # (
    #     "SELL #1  Empty stack",
    #     "Sell",
    #     100,
    #     MainPosition(
    #         side="Buy",
    #         qty=0,
    #         entry_price=90,
    #     ),
    #     [],
    # ),

    # (
    #     "SELL #2  Breakeven not reached",
    #     "Sell",
    #     104,
    #     MainPosition(
    #         side="Buy",
    #         qty=0,
    #         entry_price=90,
    #     ),
    #     [
    #         Entry(100, 2),
    #         Entry(105, 2),
    #         Entry(110, 2),
    #     ],
    # ),

    # (
    #     "SELL #3  Breakeven reached",
    #     "Sell",
    #     99,
    #     MainPosition(
    #         side="Buy",
    #         qty=0,
    #         entry_price=90,
    #     ),
    #     [
    #         Entry(100, 2),
    #         Entry(105, 2),
    #         Entry(110, 2),
    #     ],
    # ),

    # (
    #     "SELL #4  Small position",
    #     "Sell",
    #     99,
    #     MainPosition(
    #         side="Buy",
    #         qty=3,
    #         entry_price=90,
    #     ),
    #     [
    #         Entry(100, 2),
    #         Entry(105, 2),
    #         Entry(110, 2),
    #         Entry(115, 2),
    #     ],
    # ),

    # (
    #     "SELL #5  Large position",
    #     "Sell",
    #     108,
    #     MainPosition(
    #         side="Buy",
    #         qty=20,
    #         entry_price=90,
    #     ),
    #     [
    #         Entry(100, 10),
    #         Entry(105, 10),
    #         Entry(110, 10),
    #         Entry(115, 10),
    #         Entry(120, 10),
    #     ],
    # ),

    # (
    #     "SELL #6  Uneven quantities",
    #     "Sell",
    #     112,
    #     MainPosition(
    #         side="Buy",
    #         qty=8,
    #         entry_price=95,
    #     ),
    #     [
    #         Entry(100, 1),
    #         Entry(105, 8),
    #         Entry(110, 3),
    #         Entry(115, 7),
    #     ],
    # ),

    (
        "BUY #11  Breakeven reached, protection insufficient",
        "Buy",
        108,
        PositionInfo(
            side="Sell",
            qty=30,
            entry_price=90,
        ),
        [
            Entry(100, 2),
            Entry(105, 2),
            Entry(110, 2),
            Entry(115, 2),
        ],
    ),    

]


def main():
    print()
    print("#" * 100)
    print("OptimizationMng test bench")
    print("#" * 100)
    print()

    for case in CASES:
        run_case(*case)


if __name__ == "__main__":
    main()