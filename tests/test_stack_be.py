import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "prog"))

from action_processor.state.stack_schema import StackData, StackElem
from action_processor.state.stack_mng import StackMng


stack_data = StackData(entries=[
    StackElem(
        price=100.0,
        qty=10.0,
        initial_qty=10.0,
        fee=0.11,
    ),
    StackElem(
        price=110.0,
        qty=10.0,
        initial_qty=10.0,
        fee=0.0605,
    ),
])

stack_mng = StackMng(
    stack_data=stack_data,
    logger=logging.getLogger("test"),
)

be = stack_mng.calculate_break_even_price(
    side="Buy",
    fee_taker=0.00055,
)

print(f"Buy stack BE: {be:.8f}")