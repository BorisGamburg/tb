from action_processor.rebalancer import plan_rebalance, apply_filled_qty, calc_pl
from state_store.state_data_schema import StackEntry

def test_planning():
    stack = make_stack()

    current_price = 111.3
    side = "Sell"
    min_qty = 1
    step_size = 1
    hedge_ratio = 0.5

    print("\n=== PLANNING TEST ===")

    print_stack("INITIAL STACK", stack, current_price, side)
    print("")
    print(f"min_qty={min_qty}")
    print(f"step_size={step_size}")
    print(f"last price={current_price}")
    print(f"hedge_ratio={hedge_ratio}")

    result = plan_rebalance(stack, current_price, side, min_qty=min_qty, step_size=step_size, hedge_ratio=hedge_ratio)

    if not result:
        print("Nothing to do")
        return

    print("\n--- TP ---")
    for e, pl in result["tp_levels"]:
        print(f"{e.price} | qty={e.qty} | pl={pl:.2f}")

    print("\n--- HEDGE ---")
    for h in result["hedge_actions"]:
        print(f"{h['entry'].price} | close_qty={h['close_qty']}")

    print(f"\nProfit used: {result['profit_used']:.2f}")
    print(f"Profit left: {result['profit_left']:.2f}")
    print(f"Rebalance order size: {result['order_qty']:.2f}")

def test_apply_execution():
    stack = make_stack()

    current_price = 111
    side = "Sell"
    filled_qty = 23

    print("\n=== APPLY TEST ===")

    print_stack("BEFORE", stack, current_price, side)
    print("")
    print(f"filled_qty={filled_qty}")
    print(f"cur_price={current_price}")

    apply_filled_qty(stack, filled_qty, current_price, side)

    print_stack("AFTER", stack, current_price, side)

def test_full_flow():
    stack = make_stack()

    current_price = 111
    side = "Sell"
    min_qty = 1
    step_size = 1
    hedge_ratio = 0.7

    print("\n=== FULL FLOW ===")

    print_stack("INITIAL", stack, current_price, side)
    print("")
    print(f"min_qty={min_qty}")
    print(f"step_size={step_size}")
    print(f"last price={current_price}")
    print(f"hedge_ratio={hedge_ratio}")

    # 1. planning
    plan = plan_rebalance(
        stack_entries=stack, 
        current_price=current_price, 
        side=side,
        min_qty=min_qty,
        step_size=step_size,
        hedge_ratio=hedge_ratio
    )

    if not plan:
        print("Nothing to do")
        return

    print(f"\nPlanned profit: {plan['profit_used']}")

    # 2. execution (симуляция)
    filled_qty = 20
    exec_price = 111.2

    print(f"\nExecuted: qty={filled_qty} @ {exec_price}")

    # 3. apply
    apply_filled_qty(stack, filled_qty, exec_price, side)

    print_stack("AFTER EXECUTION", stack, exec_price, side)

def print_stack(title, stack, current_price, side):
    print(f"\n--- {title} ---")
    total = 0
    for e in stack:
        pl = calc_pl(e, current_price, side)
        print(f"{e.price} | qty={e.qty} | pl={pl:.2f}")
        total += e.qty
    print(f"TOTAL QTY: {total}")     

def make_stack():
    return [
        StackEntry(price=100.4, qty=9),
        StackEntry(price=105.3, qty=5),
        StackEntry(price=110.7, qty=3),
        StackEntry(price=115.2, qty=6),
        StackEntry(price=120.9, qty=7),
    ]       


if __name__ == "__main__":
    test_planning()
    #test_apply_execution()
    #test_full_flow()