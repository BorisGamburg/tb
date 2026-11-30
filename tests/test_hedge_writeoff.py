import logging

from action_processor.hedge_writeoff import (
    apply_hedge_writeoff,
)
from action_processor.execution import (
    ExecutionResult,
)
from action_processor.action import (
    Action,
)
from action_processor.state.stack_schema import (
    StackElem,
)


class DummyTelegram:
    def send_telegram_message(self, msg):
        pass


def print_entries(title, entries):
    print(f"\n=== {title} ===")

    for idx, level in enumerate(entries):
        print(
            f"[{idx}] "
            f"price={level.price:.8f} "
            f"qty={level.qty:.8f}"
        )


def test_apply_hedge_writeoff():
    logging.basicConfig(level=logging.INFO)

    logger = logging.getLogger("test")

    entries = [
        StackElem(price=0.15635, qty=1.5),
        StackElem(price=0.15795, qty=1.4),
        StackElem(price=0.15959, qty=1.4),
    ]    

    result = ExecutionResult(
        action_command=Action.UNWIND_HEDGE,
        price=0.15927,
        qty=2.8,
        payload={
            "loss_consumes": [
                {
                    "level": entries[2],
                    "price": 0.15959,
                    "qty": 1.4,
                }
            ]
        }
    )

    print_entries(
        "STACK BEFORE",
        entries,
    )

    print("\n=== EXECUTION RESULT ===")
    print(
        f"fill_price={result.price} "
        f"fill_qty={result.qty}"
    )

    print("\n=== LOSS CONSUMES ===")
    for x in result.payload["loss_consumes"]:
        print(
            f"price={x['price']:.8f} "
            f"qty={x['qty']:.8f}"
        )

    apply_hedge_writeoff(
        result=result,
        entries=entries,
        side="Buy",
        qty_quantum=0.1,
        logger=logger,
        telegram=DummyTelegram(),
        symbol="BTCUSDT",
    )

    print_entries(
        "STACK AFTER",
        entries,
    )

if __name__ == "__main__":
    test_apply_hedge_writeoff()    