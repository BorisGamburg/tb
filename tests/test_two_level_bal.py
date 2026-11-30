from action_resolver.hedge_2_strategy.two_level_balancer import (
    TwoLevelBalancer,
)


def run_test(
    name,
    profitable_close_qty,
    compensated_loss,
    profit_buffer,

    exec_price,

    near_level_price,
    near_level_available_qty,

    far_level_price,
    far_level_available_qty,

    qty_step,
):
    print("\n" + "=" * 80)
    print(f"TEST: {name}")

    print("\nINPUT:")

    print(f"profitable_close_qty: {profitable_close_qty}")

    print(f"compensated_loss: {compensated_loss}")

    print(f"profit_buffer: {profit_buffer}")

    print(f"exec_price: {exec_price}")

    print(
        f"near_level_price: {near_level_price} | "
        f"near_level_available_qty: {near_level_available_qty}"
    )

    print(
        f"far_level_price: {far_level_price} | "
        f"far_level_available_qty: {far_level_available_qty}"
    )

    print(f"qty_step: {qty_step}")

    try:
        result = TwoLevelBalancer.solve(
            profitable_close_qty=profitable_close_qty,
            compensated_loss=compensated_loss,
            profit_buffer=profit_buffer,

            exec_price=exec_price,

            near_level_price=near_level_price,
            near_level_available_qty=near_level_available_qty,

            far_level_price=far_level_price,
            far_level_available_qty=far_level_available_qty,

            qty_step=qty_step,
        )

        print("\nSTATUS: SUCCESS")

        print("\nRESULT:")

        print(f"near_level_size: {result['near_level_size']}")

        print(f"far_level_size: {result['far_level_size']}")

        print(f"required_profit: {result['required_profit']}")

        print(f"realized_profit: {result['realized_profit']}")

        print(f"profit_excess: {result['profit_excess']}")

    except ValueError as e:
        print("\nSTATUS: FAILED")
        print(f"REASON: {e}")

#
# SUCCESS CASE
#

run_test(
    name="negative near level",

    profitable_close_qty=10,

    compensated_loss=100,
    profit_buffer=0,

    exec_price=100,

    near_level_price=98,
    near_level_available_qty=20,

    far_level_price=94,
    far_level_available_qty=20,

    qty_step=1,
)