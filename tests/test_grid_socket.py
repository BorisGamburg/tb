from action_resolver.grid_mtf_strategy.hedge_client import HedgeClient


SOCKET_PATH = "/tmp/tradeoverbot_test_hedge.sock"


def main():
    client = HedgeClient(SOCKET_PATH)

    print("Grid: sending CLOSE_HEDGE")

    result = client.send(
        "CLOSE_HEDGE",
        timeout=5.0,
    )
    result = client.send("TEST", timeout=5.0)    

    print(f"Grid: success={result.success}")
    print(f"Grid: message={result.message}")


if __name__ == "__main__":
    main()