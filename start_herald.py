"""
Глашатай витрины: раз в interval секунд пишет снимок работающих ботов
(статус, хвост лога, конфиг) в один JSON-файл. Отдельный процесс в своем
окне screen, с api_server не связан. Только читает.

С --r2-credentials каждый снимок еще и уходит в Cloudflare R2 (оттуда его
читает витрина). Файл ключа - JSON с полями account_id, bucket,
access_key_id, secret_access_key; ключ R2 - только запись в этот bucket.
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
from api_server.postman import Postman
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
    # Без него снимок только пишется на диск
    parser.add_argument("--r2-credentials", type=Path, default=None)
    parser.add_argument("--r2-key", default="showcase.json")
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

    postman = None
    if args.r2_credentials is not None:
        postman, problem = Postman.from_file(args.r2_credentials)
        if problem:
            logger.error(f"[HERALD] R2: {problem}")
            raise SystemExit(1)

    target = f"{args.out}" + (f" и R2 {postman.bucket}/{args.r2_key}" if postman else "")
    logger.info(f"[HERALD] старт: {target}, раз в {args.interval} с")
    # Ошибку доставки пишем в лог при ее появлении и смене, а не каждые 10 с
    last_problem = None
    delivered_once = False
    try:
        while True:
            started = time.monotonic()
            try:
                snapshot = herald.publish(args.out)
                bots = sum(len(s["bots"]) for s in snapshot["symbols"])
                sent = ""
                if postman:
                    problem = postman.deliver(args.r2_key, args.out.read_bytes())
                    if problem != last_problem:
                        if problem:
                            logger.warning(f"[HERALD] R2: не доставлено: {problem}")
                        elif last_problem:
                            logger.info("[HERALD] R2: доставка снова идет")
                        last_problem = problem
                    if problem is None and not delivered_once:
                        delivered_once = True
                        logger.info("[HERALD] R2: первый снимок доставлен")
                    sent = " | R2: ok" if problem is None else " | R2: ОШИБКА"
                print(f"\r{snapshot['generated']} | ботов в витрине: {bots}{sent}   ", end="", flush=True)
            except Exception:
                # Сбой одного снимка (например, диск) - пробуем снова в следующий раз
                logger.exception("[HERALD] снимок не записан")
            time.sleep(max(0.0, args.interval - (time.monotonic() - started)))
    except KeyboardInterrupt:
        print()
        logger.info("[HERALD] остановлен")
