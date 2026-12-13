import argparse
from pathlib import Path

import uvicorn

from api_server.api_app import create_app
from api_server.bot_roster import BotRoster
from api_server.config_shelf import ConfigShelf
from api_server.process_scout import ProcessScout


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--config-dir",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "data" / "config",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()

    roster = BotRoster(
        shelf=ConfigShelf(config_dir=args.config_dir),
        scout=ProcessScout(),
    )

    # Только 127.0.0.1: наружу API не открываем, доступ через SSH-туннель
    uvicorn.run(create_app(roster), host="127.0.0.1", port=args.port)
