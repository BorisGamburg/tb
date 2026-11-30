import logging

from action_processor.accounting import Accounting
from action_processor.state.stack_schema import StackElem


class DummyData:
    def __init__(self):
        self.entries = []


class DummyStackMng:
    def __init__(self, entries):
        self.data = DummyData()
        self.data.entries = entries


class DummyStateData:
    def __init__(self):
        self.side = "Buy"
        self.step_size = 1.0


class DummyStateStore:
    def __init__(self, entries):
        self.data = DummyStateData()
        self.stack_mng = DummyStackMng(entries)


class DummyLogger:
    def info(self, msg):
        print(msg)

    def warning(self, msg):
        print(msg)

    def error(self, msg):
        print(msg)


def build_accounting(entries):
    state_store = DummyStateStore(entries)

    acc = Accounting.__new__(Accounting)

    acc.state_store = state_store
    acc.stack_mng = state_store.stack_mng
    acc.side = state_store.data.side
    acc.logger = DummyLogger()

    return acc


def print_stack(title, entries):
    print(f"\n=== {title} ===")

    for x in entries:
        print(
            f"price={x.price} "
            f"qty={x.qty}"
        )


entries = [
    StackElem(price=100.0, qty=5.0),
    StackElem(price=95.0, qty=5.0),
    StackElem(price=90.0, qty=5.0),
]

fill_price = 97.0

acc = build_accounting(entries)

print(f"\nfill_price={fill_price}")

print_stack("STACK BEFORE", entries)

success = acc.apply_stack_writeoff(
    fill_price=fill_price,
    profit_qty=5.0,
    required_compensation=100.0,
)

print(f"\nSUCCESS: {success}")

print_stack("STACK AFTER", entries)