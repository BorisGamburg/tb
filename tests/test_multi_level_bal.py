from action_resolver.hedge_2_strategy.multi_level_balancer import (
    MultiLevelBalancer,
)


def run_test(
    name,
    profitable_close_qty,
    compensated_loss,
    profit_buffer,
    exec_price,
    levels,
    qty_step,
):
    print("\n" + "=" * 80)
    print(f"TEST: {name}")

    print("\nINPUT:")

    print(f"profitable_close_qty: {profitable_close_qty}")

    print(f"compensated_loss: {compensated_loss}")

    print(f"profit_buffer: {profit_buffer}")

    print(f"exec_price: {exec_price}")

    print(f"qty_step: {qty_step}")

    print("\nLEVELS:")

    for i, level in enumerate(levels):

        print(
            f"[{i}] "
            f"price={level['price']} | "
            f"available_qty={level['available_qty']}"
        )

    try:

        result = MultiLevelBalancer.solve(
            profitable_close_qty=profitable_close_qty,

            compensated_loss=compensated_loss,
            profit_buffer=profit_buffer,

            exec_price=exec_price,

            levels=levels,

            qty_step=qty_step,
        )

        if not result["success"]:

            print("\nSTATUS: FAILED")

            print("\nPAIR ERRORS:")

            for error in result["errors"]:

                print(
                    f"pair_index={error['pair_index']} | "
                    f"error={error['error']}"
                )

            return

        print("\nSTATUS: SUCCESS")

        print("\nRESULT:")

        print(
            f"near_level_index: "
            f"{result['near_level_index']}"
        )

        print(
            f"near_level_price: "
            f"{result['near_level_price']}"
        )

        print(
            f"near_consumed_qty: "
            f"{result['near_consumed_qty']}"
        )

        print(
            f"far_level_index: "
            f"{result['far_level_index']}"
        )

        print(
            f"far_level_price: "
            f"{result['far_level_price']}"
        )

        print(
            f"far_consumed_qty: "
            f"{result['far_consumed_qty']}"
        )

        print(
            f"required_profit: "
            f"{result['required_profit']}"
        )

        print(
            f"realized_profit: "
            f"{result['realized_profit']}"
        )

        print(
            f"profit_excess: "
            f"{result['profit_excess']}"
        )

    except ValueError as e:

        print("\nSTATUS: FAILED")

        print(f"REASON: {e}")


#
# SUCCESS:
# first pair fails
# second pair succeeds
#

run_test(
    name="second pair success",

    profitable_close_qty=10,

    compensated_loss=70,
    profit_buffer=0,

    exec_price=100,

    levels=[
        {
            "price": 98,
            "available_qty": 20,
        },
        {
            "price": 94,
            "available_qty": 3,
        },
        {
            "price": 85,
            "available_qty": 5,
        },
    ],

    qty_step=1,
)
