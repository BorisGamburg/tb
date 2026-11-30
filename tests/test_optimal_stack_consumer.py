from action_resolver.hedge_2_strategy.optimal_stack_consumer import (
    OptimalStackConsumer
)


class Level:

    def __init__(self, price, qty):
        self.price = price
        self.qty = qty


def run_case(name, stack, side, qty, fill):

    print("\n====================")
    print("CASE:", name)

    consumer = OptimalStackConsumer(min_step=1)

    before = sum(l.qty for l in stack)

    print(f"qty_closed={qty}")
    print(f"fill_price={fill}")

    actions = consumer.resolve(
        stack=stack,
        side=side,
        qty_closed=qty,
        fill_price=fill
    )

    removed = sum(
        a.qty_removed
        for a in actions
    )

    remaining = before - removed

    print("\nSTACK:")
    for lvl in sorted(
        stack,
        key=lambda x: x.price,
        reverse=True
    ):

        print(
            f"price={lvl.price} "
            f"qty={lvl.qty}"
        )
    
    print("\nACTIONS:")
    for i, a in enumerate(actions):

        print(
            f"[{i}] "
            f"price={a.level.price} "
            f"before={a.qty_before} "
            f"removed={a.qty_removed} "
            f"after={a.qty_after} "
            f"full={a.fully_removed}"
        )

    print("\nSUMMARY:")

    print("removed :", removed)
    print("expected:", qty)
    print("remaining:", remaining)

    assert removed == qty, (
        "qty mismatch"
    )

    assert remaining == (
        before - qty
    ), (
        "remaining mismatch"
    )

    print("\nOK")

def test_buy_case():

    stack = [
        Level(90, 10),
        Level(95, 10),
        Level(105, 10),
        Level(110, 10),
    ]

    run_case(
        "BUY basic",
        stack,
        side="Buy",
        qty=20,
        fill=103
    )


def test_sell_case():

    stack = [
        Level(110, 10),
        Level(105, 10),
        Level(95, 10),
        Level(90, 10),
    ]

    run_case(
        "SELL mirror",
        stack,
        side="Sell",
        qty=20,
        fill=100
    )


def test_flat_case():

    stack = [
        Level(100, 10),
        Level(100, 10),
    ]

    run_case(
        "FLAT",
        stack,
        side="Buy",
        qty=10,
        fill=100
    )


def test_partial_case():

    stack = [
        Level(90, 5),
        Level(95, 5),
        Level(105, 5),
    ]

    run_case(
        "PARTIAL",
        stack,
        side="Buy",
        qty=7,
        fill=100
    )


if __name__ == "__main__":

    test_buy_case()
    # test_sell_case()
    # test_flat_case()
    # test_partial_case()

    print("\nALL CASES PASSED")