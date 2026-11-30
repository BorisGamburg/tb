from action_processor.state.stack_schema import StackElem
from action_processor.optimal_writeoff import apply_optimal_writeoff


class FakeLogger:
    def info(self, msg):
        print(msg)

    def warning(self, msg):
        print(msg)

    def error(self, msg):
        print(msg)


entries = [
    StackElem(price=90.0, qty=5.0),
    StackElem(price=95.0, qty=5.0),
    StackElem(price=100.0, qty=5.0),
]

side = "Buy"
fill_price = 97.0
profit_qty = 5.0
required_compensation = 15.0
qty_quantum = 1.0

logger = FakeLogger()

print("\n=== INPUT ===")
print(f"side={side}")
print(f"fill_price={fill_price}")
print(f"profit_qty={profit_qty}")
print(f"required_compensation={required_compensation}")
print(f"qty_quantum={qty_quantum}")

print("\n=== STACK BEFORE ===")
for x in reversed(entries):
    print(f"price={x.price} qty={x.qty}")

before = sum(x.qty for x in entries)

success = apply_optimal_writeoff(
    entries=entries,
    side=side,
    fill_price=fill_price,
    profit_qty=profit_qty,
    required_compensation=required_compensation,
    qty_quantum=qty_quantum,
    logger=logger,
)

after = sum(x.qty for x in entries)

print("\n=== RESULT ===")
print(f"SUCCESS: {success}")
print(f"BEFORE: {before}")
print(f"AFTER : {after}")
print(f"REMOVED: {before - after}")

print("\n=== STACK AFTER ===")
for x in reversed(entries):
    print(f"price={x.price} qty={x.qty}")