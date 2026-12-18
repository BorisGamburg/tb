import argparse
import logging
import os
import sys
from pathlib import Path

import uvicorn

from api_server.api_app import create_app
from api_server.appraiser import Appraiser
from api_server.auditor import Auditor
from api_server.bookkeeper import Bookkeeper
from api_server.registrar import Registrar
from api_server.bot_roster import BotRoster
from api_server.chronicler import Chronicler
from api_server.compensator import Compensator
from api_server.config_shelf import ConfigShelf
from api_server.courier import Courier
from api_server.dispatcher import Dispatcher
from api_server.librarian import Librarian
from api_server.process_scout import ProcessScout
from api_server.scribe import Scribe
from api_server.screen_keeper import ScreenKeeper
from api_server.spectator import Spectator
from api_server.timekeeper import Timekeeper
from proxy_server.proxy_driver import ProxyDriver

CASHFLOW_TIMEOUT_MS = 30_000  # ожидание ответа proxy при расчёте для компенсации


def parse_args() -> argparse.Namespace:
    data_dir = Path(__file__).resolve().parent.parent / "data"

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--config-dir", type=Path, default=data_dir / "config")
    parser.add_argument("--log-dir", type=Path, default=data_dir / "log")
    parser.add_argument("--status-dir", type=Path, default=data_dir / "status")
    parser.add_argument("--backup-dir", type=Path, default=data_dir / "config_backup")
    return parser.parse_args()


# Журнал действий api_server: кто когда запускал, останавливал, правил конфиг
def init_action_logger(log_dir: Path) -> logging.Logger:
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(log_dir / "api_server.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
    logger = logging.getLogger("api_server.actions")
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    logger.addHandler(logging.StreamHandler())
    return logger


if __name__ == "__main__":
    args = parse_args()
    action_logger = init_action_logger(args.log_dir)

    scout = ProcessScout()
    shelf = ConfigShelf(config_dir=args.config_dir)
    chronicler = Chronicler(log_dir=args.log_dir)
    librarian = Librarian(config_dir=args.config_dir)
    roster = BotRoster(shelf=shelf, scout=scout, auditor=Auditor(librarian=librarian))
    courier = Courier()
    spectator = Spectator(status_dir=args.status_dir)

    # Ботов запускаем в screen тем же Python (venv), что и api_server, из каталога prog
    dispatcher = Dispatcher(
        scout=scout,
        keeper=ScreenKeeper(scout=scout),
        prog_dir=Path(__file__).resolve().parent,
        python=sys.executable,
        log_dir=args.log_dir,
        logger=action_logger,
    )
    scribe = Scribe(config_dir=args.config_dir, backup_dir=args.backup_dir, logger=action_logger)
    # Компенсационные ордера - через прокси, как у ботов
    compensator = Compensator(proxy_driver=ProxyDriver(logger=action_logger), logger=action_logger)

    # Расчёт для компенсации: база та же, что у proxy и calc_closed_lots.
    # Свой драйвер: клиент не должен ждать молчащий proxy 10 минут, как боты
    cashflow_driver = ProxyDriver(logger=action_logger)
    cashflow_driver.CASHFLOW_TIMEOUT_MS = CASHFLOW_TIMEOUT_MS
    timekeeper = Timekeeper(shelf=shelf, librarian=librarian)
    bookkeeper = Bookkeeper(
        timekeeper=timekeeper,
        proxy_driver=cashflow_driver,
        dsn=os.environ.get("PG_DSN"),
        logger=action_logger,
    )

    # Позиции сторон символа по кэшфлоу для линий на графике - тот же драйвер
    appraiser = Appraiser(timekeeper=timekeeper, proxy_driver=cashflow_driver, logger=action_logger)

    # Сделки ботов для отметок на графике - из той же базы
    registrar = Registrar(dsn=os.environ.get("PG_DSN"), logger=action_logger)

    # Только 127.0.0.1: наружу API не открываем, доступ через SSH-туннель
    uvicorn.run(create_app(roster, chronicler, librarian, courier, spectator, dispatcher, scribe, compensator, bookkeeper, registrar, appraiser), host="127.0.0.1", port=args.port)
