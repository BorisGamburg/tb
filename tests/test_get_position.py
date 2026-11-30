import sys
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parent.parent / "prog"),
)

from action_processor.bootstrap import init_infrastruct


CONFIG = "CHILLGUYUSDT/chill_hedge_2.yaml"
SYMBOL = "CHILLGUYUSDT"
SIDE = "Sell"


app_ctx = init_infrastruct(
    config_file_rel_path=CONFIG,
)

position = app_ctx.proxy_driver.get_position(
    SYMBOL,
    SIDE,
)

print("POSITION:")
print(position)

print()
print("PNL:")
print(position.get("unrealisedPnl"))
