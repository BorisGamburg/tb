from action_resolver.hedge_2_strategy.hedge_server import HedgeServer


SOCKET_PATH = "/tmp/tradeoverbot_test_hedge.sock"


import time


def handle_command(command):
    print(f"Hedge: received: {command}")

def main():
    server = HedgeServer(SOCKET_PATH)

    print(f"Hedge: listening on {SOCKET_PATH}")

    server.serve(handle_command)


if __name__ == "__main__":
    main()