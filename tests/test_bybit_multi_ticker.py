#!/usr/bin/env python3

import asyncio
import json
import time

import websockets

WS_URL = "wss://stream.bybit.com/v5/public/linear"

SYMBOLS = [
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "XRPUSDT",
    "DOGEUSDT",
    "ADAUSDT",
    "LINKUSDT",
    "AVAXUSDT",
    "SUIUSDT",
    "DOTUSDT",
    "LTCUSDT",
    "BCHUSDT",
    "ATOMUSDT",
    "APTUSDT",
    "ARBUSDT",
    "OPUSDT",
    "NEARUSDT",
    "INJUSDT",
    "FILUSDT",
    "AAVEUSDT",
]

SUBSCRIBE_INTERVAL = 5
MONITOR_INTERVAL = 1


class SymbolState:

    def __init__(self):

        self.state = "UNSUBSCRIBED"

        self.messages = 0

        self.last_price = "-"
        self.last_update = None

        self.subscribe_started = None
        self.ack_delay = None
        self.first_message_delay = None


symbols = {symbol: SymbolState() for symbol in SYMBOLS}


def now():
    return time.strftime("%H:%M:%S")


# ------------------------------------------------------------


async def receiver(ws):

    while True:

        try:

            message = await ws.recv()
            data = json.loads(message)

            #
            # Ответ на subscribe/unsubscribe
            #

            if "op" in data:

                success = data.get("success", False)
                args = data.get("data", {}).get("successTopics", [])

                if data["op"] == "subscribe":

                    for topic in args:

                        if not topic.startswith("tickers."):
                            continue

                        symbol = topic.split(".", 1)[1]

                        st = symbols.get(symbol)

                        if (
                            st is not None
                            and st.subscribe_started is not None
                            and st.ack_delay is None
                        ):

                            st.ack_delay = (
                                time.perf_counter()
                                - st.subscribe_started
                            ) * 1000

                            print(
                                f"\n[{now()}] "
                                f"ACK {symbol} "
                                f"{st.ack_delay:.1f} ms"
                            )

                print(f"[{now()}] <- {data}")
                continue

            topic = data.get("topic")

            if topic is None:
                continue

            if not topic.startswith("tickers."):
                continue

            symbol = topic.split(".", 1)[1]

            st = symbols.get(symbol)

            if st is None:
                continue

            ticker = data.get("data", {})

            st.messages += 1
            st.last_update = time.time()

            if "lastPrice" in ticker:
                st.last_price = ticker["lastPrice"]

            #
            # Первый тикер
            #

            if (
                st.first_message_delay is None
                and st.subscribe_started is not None
            ):

                st.first_message_delay = (
                    time.perf_counter()
                    - st.subscribe_started
                ) * 1000

                print(
                    f"\n[{now()}] "
                    f"FIRST {symbol} "
                    f"{st.first_message_delay:.1f} ms"
                )

        except websockets.ConnectionClosed:
            break

        except Exception as e:
            print("Receiver error:", e)
            break


# ------------------------------------------------------------


async def subscribe_flow(ws):

    print("\n===== SUBSCRIBE =====\n")

    for symbol in SYMBOLS:

        print(f"[{now()}] -> SUBSCRIBE {symbol}")

        st = symbols[symbol]

        st.subscribe_started = time.perf_counter()
        st.ack_delay = None
        st.first_message_delay = None

        await ws.send(json.dumps({
            "op": "subscribe",
            "args": [f"tickers.{symbol}"]
        }))

        st.state = "ACTIVE"

        await asyncio.sleep(SUBSCRIBE_INTERVAL)

    print("\n===== ALL SUBSCRIBED =====\n")

    await asyncio.sleep(10)

    print("\n===== UNSUBSCRIBE =====\n")

    for symbol in SYMBOLS:

        print(f"[{now()}] -> UNSUBSCRIBE {symbol}")

        await ws.send(json.dumps({
            "op": "unsubscribe",
            "args": [f"tickers.{symbol}"]
        }))

        symbols[symbol].state = "UNSUBSCRIBED"

        await asyncio.sleep(SUBSCRIBE_INTERVAL)

    print("\n===== ALL UNSUBSCRIBED =====\n")

    await asyncio.sleep(5)

    await ws.close()


# ------------------------------------------------------------


async def monitor():

    while True:

        print("\033[2J\033[H", end="")

        print("=" * 110)
        print(f"Time: {now()}")
        print("=" * 110)

        print(
            f"{'Symbol':10}"
            f"{'State':15}"
            f"{'Price':>14}"
            f"{'Age':>10}"
            f"{'Msgs':>8}"
            f"{'ACK':>12}"
            f"{'First':>12}"
        )

        print("-" * 110)

        current = time.time()

        for symbol in SYMBOLS:

            st = symbols[symbol]

            if st.last_update is None:
                age = "-"
            else:
                age = f"{current - st.last_update:6.1f}s"

            ack = "-"
            if st.ack_delay is not None:
                ack = f"{st.ack_delay:.1f}ms"

            first = "-"
            if st.first_message_delay is not None:
                first = f"{st.first_message_delay:.1f}ms"

            print(
                f"{symbol:10}"
                f"{st.state:15}"
                f"{str(st.last_price):>14}"
                f"{age:>10}"
                f"{st.messages:8}"
                f"{ack:>12}"
                f"{first:>12}"
            )

        print("=" * 110)

        await asyncio.sleep(MONITOR_INTERVAL)


# ------------------------------------------------------------


async def main():

    print("Connecting to Bybit...")

    async with websockets.connect(
        WS_URL,
        ping_interval=20,
        ping_timeout=20,
    ) as ws:

        print("Connected.\n")

        await asyncio.gather(
            receiver(ws),
            subscribe_flow(ws),
            monitor(),
        )


# ------------------------------------------------------------

if __name__ == "__main__":
    asyncio.run(main())