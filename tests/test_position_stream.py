import time
from datetime import datetime

from pybit.unified_trading import WebSocket


from ks.keys import API_KEY, DB_PASSWORD as API_SECRET


def on_position(msg):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    print(f"\n[{now}] POSITION STREAM:")
    print(msg, flush=True)


ws = WebSocket(
    testnet=False,
    api_key=API_KEY,
    api_secret=API_SECRET,
    channel_type="private",
)

ws.position_stream(callback=on_position)

print("Position stream started. Waiting for messages...", flush=True)

try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    print("\nStopping...")
    ws.exit()
