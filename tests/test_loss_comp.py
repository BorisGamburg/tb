from dataclasses import dataclass
from pprint import pprint

from action_resolver.hedge_2_strategy.loss_compensation import calc_loss_compensation


@dataclass
class Level:
    price: float
    qty: float


# LONG stack
#
# 80  qty=1  -> profitable
# 90  qty=2  -> profitable
# 100 qty=10 -> losing target
#
# Current price = 95
#
# Profit:
# 80  -> +15 * 1 = 15
# 90  -> +5  * 2 = 10
# total profit = 25
#
# Loss:
# 100 -> -5 * 10 = -50
#
# Closable qty:
# 25 / 5 = 5
#
# Expected:
# losing_close_qty ~= 5


stack = [
    Level(price=70, qty=10),
    Level(price=90, qty=10),
    Level(price=100, qty=10),
]

losing_level = stack[2]

current_price = 95

fee_rate = 0.0
slippage_rate = 0.0
min_profit = 0.0
qty_step = 1.0

print()
print("=== INPUT ===")
print()

print("hedge_side = Buy")
print(f"current_price = {current_price}")
print(f"fee_rate = {fee_rate}")
print(f"slippage_rate = {slippage_rate}")
print(f"min_profit = {min_profit}")
print(f"qty_step = {qty_step}")

print("Stack:")

for level in stack:
    print(
        f"price={level.price} "
        f"qty={level.qty}"
    )

print()
print(f"losing_level = price={losing_level.price} qty={losing_level.qty}")

result = calc_loss_compensation(
    hedge_side="Buy",
    stack=stack,
    losing_level=losing_level,
    current_price=current_price,
    fee_rate=fee_rate,
    slippage_rate=slippage_rate,
    min_profit=min_profit,
    qty_step=qty_step,
)


print()
print("=== RESULT ===")
pprint(result)
print()

if result:
    print(f"losing_close_qty = {result.losing_close_qty}")
    print(f"total_realized_pnl = {result.total_realized_pnl}")
    print()

    print("Consumes:")

    for consume in result.consumes:
        print(
            f"price={consume.level.price} "
            f"qty={consume.qty} "
            f"realized_pnl={consume.realized_pnl}"
        )
