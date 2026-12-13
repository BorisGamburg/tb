import argparse
from pathlib import Path

import uvicorn

from api_server.api_app import create_app
from api_server.bot_roster import BotRoster
from api_server.chronicler import Chronicler
from api_server.config_shelf import ConfigShelf
from api_server.courier import Courier
from api_server.librarian import Librarian
from api_server.process_scout import ProcessScout
from api_server.spectator import Spectator


def parse_args() -> argparse.Namespace:
    data_dir = Path(__file__).resolve().parent.parent / "data"

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--config-dir", type=Path, default=data_dir / "config")
    parser.add_argument("--log-dir", type=Path, default=data_dir / "log")
    parser.add_argument("--status-dir", type=Path, default=data_dir / "status")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()

    roster = BotRoster(
        shelf=ConfigShelf(config_dir=args.config_dir),
        scout=ProcessScout(),
    )

    chronicler = Chronicler(log_dir=args.log_dir)
    librarian = Librarian(config_dir=args.config_dir)
    courier = Courier()
    spectator = Spectator(status_dir=args.status_dir)

    # Только 127.0.0.1: наружу API не открываем, доступ через SSH-туннель
    uvicorn.run(create_app(roster, chronicler, librarian, courier, spectator), host="127.0.0.1", port=args.port)
