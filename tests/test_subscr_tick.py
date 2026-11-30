from pybit.unified_trading import WebSocket
import time

t0 = None


def on_ticker(msg):
    global t0

    if t0 is None:
        return

    dt = (time.perf_counter() - t0) * 1000

    print(f"First ticker: {dt:.1f} ms")
    print(msg)

    exit()


ws = WebSocket(
    testnet=False,
    channel_type="linear",
)

t0 = time.perf_counter()

ws.ticker_stream(
    symbol="BTCUSDT",
    callback=on_ticker,
)

while True:
    time.sleep(1)