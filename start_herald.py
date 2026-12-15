"""
Глашатай витрины: раз в interval секунд пишет снимок работающих ботов
(статус, хвост лога, конфиг) в один JSON-файл. Отдельный процесс в своем
окне screen, с api_server не связан. Только читает.
"""
import argparse
import logging
import time
from pathlib import Path

from api_server.bot_roster import BotRoster
from api_server.chronicler import Chronicler
from api_server.config_shelf import ConfigShelf
from api_server.herald import Herald
from api_server.librarian import Librarian
from api_server.process_scout import ProcessScout
from api_server.spectator import Spectator


def parse_args() -> argparse.Namespace:
    data_dir = Path(__file__).resolve().parent.parent / "data"

    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=data_dir / "showcase" / "showcase.json")
    parser.add_argument("--interval", type=float, default=10.0)
    parser.add_argument("--config-dir", type=Path, default=data_dir / "config")
    parser.add_argument("--log-dir", type=Path, default=data_dir / "log")
    parser.add_argument("--status-dir", type=Path, default=data_dir / "status")
    return parser.parse_args()


def init_logger(log_dir: Path) -> logging.Logger:
    log_dir.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    logger = logging.getLogger("herald")
    logger.setLevel(logging.INFO)
    for handler in (logging.FileHandler(log_dir / "herald.log", encoding="utf-8"), logging.StreamHandler()):
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    return logger


if __name__ == "__main__":
    args = parse_args()
    logger = init_logger(args.log_dir)

    herald = Herald(
        roster=BotRoster(shelf=ConfigShelf(config_dir=args.config_dir), scout=ProcessScout()),
        chronicler=Chronicler(log_dir=args.log_dir),
        librarian=Librarian(config_dir=args.config_dir),
        spectator=Spectator(status_dir=args.status_dir),
        logger=logger,
    )

    logger.info(f"[HERALD] старт: {args.out}, раз в {args.interval} с")
    try:
        while True:
            started = time.monotonic()
            try:
                snapshot = herald.publish(args.out)
                bots = sum(len(s["bots"]) for s in snapshot["symbols"])
                print(f"\r{snapshot['generated']} | ботов в витрине: {bots}   ", end="", flush=True)
            except Exception:
                # Сбой одного снимка (например, диск) - пробуем снова в следующий раз
                logger.exception("[HERALD] снимок не записан")
            time.sleep(max(0.0, args.interval - (time.monotonic() - started)))
    except KeyboardInterrupt:
        print()
        logger.info("[HERALD] остановлен")
