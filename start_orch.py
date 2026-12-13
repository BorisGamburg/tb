from orchestrator.orchestrator import Orchestrator


if __name__ == "__main__":
    orchestrator = Orchestrator(
        "ipc:///tmp/chill_hedge_2.sock"
    )

    result = orchestrator.send_command(
        {"command": "TEST_TIMEOUT"},
        timeout=5.0,
    )

    print(result)

    orchestrator.close()
