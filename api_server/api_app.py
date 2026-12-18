from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel, Field
from fastapi.responses import JSONResponse

from api_server.appraiser import Appraiser
from api_server.bookkeeper import Bookkeeper
from api_server.bot_roster import BotRoster
from api_server.chronicler import Chronicler
from api_server.compensator import Compensator
from api_server.courier import Courier
from api_server.dispatcher import Dispatcher
from api_server.librarian import Librarian
from api_server.registrar import Registrar
from api_server.scribe import Scribe
from api_server.spectator import Spectator

DEFAULT_LOG_LINES = 500
MAX_LOG_LINES = 5000


def not_found(what: str) -> JSONResponse:
    return JSONResponse(status_code=404, content={"error": f"{what} not found"})


class StackLevel(BaseModel):
    price: float
    qty: float


class MergeRequest(BaseModel):
    entries: list[StackLevel]


class CompensateRequest(BaseModel):
    position: Literal["Short", "Long"]  # какую позицию закрываем
    qty: float = Field(gt=0)


class ConfigEdit(BaseModel):
    original_text: str  # текст, с которого начиналась правка
    text: str  # новый текст


def refuse(status_code: int, error: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"error": error})


def busy(what: str) -> JSONResponse:
    return JSONResponse(status_code=503, content={"error": f"{what} busy"})


def create_app(
    roster: BotRoster,
    chronicler: Chronicler,
    librarian: Librarian,
    courier: Courier,
    spectator: Spectator,
    dispatcher: Dispatcher,
    scribe: Scribe,
    compensator: Compensator,
    bookkeeper: Bookkeeper,
    registrar: Registrar | None = None,
    appraiser: Appraiser | None = None,
) -> FastAPI:
    """
    Узкое API для клиента tb_client: чтение данных ботов, команда боту
    объединить уровни стека (выполняет сам бот), отметка «бот проверен»
    (у работающего ставит сам бот), запуск и остановка ботов,
    правка конфига остановленного бота, компенсационное закрытие части
    позиции рыночным ордером с меткой comp-, расчёт прибыли и незакрытых
    лотов для этого закрытия, сделки бота для отметок на графике,
    позиции сторон символа по кэшфлоу для линий на графике.
    """

    app = FastAPI(title="tb api_server")

    @app.get("/health")
    def health() -> dict:
        return {"ok": True}

    @app.get("/symbols")
    def symbols() -> list[dict]:
        return roster.symbols()

    @app.get("/symbols/{symbol}/bots")
    def bots(symbol: str):
        result = roster.bots(symbol)
        if result is None:
            return not_found("symbol")
        return result

    @app.get("/symbols/{symbol}/bots/{bot}/log")
    def bot_log(symbol: str, bot: str, lines: int = DEFAULT_LOG_LINES):
        # Проверяем по папке конфигов, что такой бот есть:
        # через API нельзя прочитать произвольный файл
        if roster.shelf.bot_configs(symbol) is None:
            return not_found("symbol")
        if not roster.shelf.has_bot(symbol, bot):
            return not_found("bot")

        max_lines = min(max(lines, 1), MAX_LOG_LINES)
        result = chronicler.tail(symbol, bot, max_lines)
        if result is None:
            return not_found("log")
        return result

    @app.get("/symbols/{symbol}/bots/{bot}/config")
    def bot_config(symbol: str, bot: str):
        if roster.shelf.bot_configs(symbol) is None:
            return not_found("symbol")
        if not roster.shelf.has_bot(symbol, bot):
            return not_found("bot")

        result = librarian.read(symbol, bot)
        if result is None:
            # Бот как раз переписывает файл - клиент повторит при следующем опросе
            return busy("config")
        return result

    @app.get("/symbols/{symbol}/bots/{bot}/status")
    def bot_status(symbol: str, bot: str):
        if roster.shelf.bot_configs(symbol) is None:
            return not_found("symbol")
        if not roster.shelf.has_bot(symbol, bot):
            return not_found("bot")

        result = spectator.look(symbol, bot)
        if result is None:
            return not_found("status")
        return result

    # Сделки бота с момента since (unix-секунды) - отметки на графике.
    # Ответ Регистратора: {"ok": true, "trades": [...]} или {"ok": false, "error": ...}
    @app.get("/symbols/{symbol}/bots/{bot}/trades")
    def bot_trades(symbol: str, bot: str, since: int = 0):
        if roster.shelf.bot_configs(symbol) is None:
            return not_found("symbol")
        if not roster.shelf.has_bot(symbol, bot):
            return not_found("bot")
        if registrar is None:
            return {"ok": False, "error": "no database"}
        return registrar.trades(symbol, bot, since)

    @app.post("/symbols/{symbol}/bots/{bot}/stack/merge")
    def merge_stack_levels(symbol: str, bot: str, request: MergeRequest):
        if roster.shelf.bot_configs(symbol) is None:
            return not_found("symbol")

        processes = roster.processes(symbol, bot)
        if processes is None:
            return not_found("bot")
        if processes == 0:
            return refuse(409, "bot not running")
        if processes >= 2:
            return refuse(409, "bot duplicated")

        command = {
            "command": "MERGE_LEVELS",
            "entries": [level.model_dump() for level in request.entries],
        }
        reply, problem = courier.deliver(bot, command)
        if problem == "no mailbox":
            # Бот работает на коде без ящика по имени конфига - нужен перезапуск
            return refuse(409, "bot has no mailbox")
        if problem == "no answer":
            return refuse(504, "bot no answer")

        # Ответ бота как есть: {"ok": true, "merged": {...}} или {"ok": false, "error": "..."}
        return reply

    # Отметка «проверено сейчас». Конфиг работающего бота пишет только сам бот,
    # поэтому ему - команда; остановленному отметку ставит Переписчик
    @app.post("/symbols/{symbol}/bots/{bot}/review")
    def review_bot(symbol: str, bot: str):
        if roster.shelf.bot_configs(symbol) is None:
            return not_found("symbol")

        processes = roster.processes(symbol, bot)
        if processes is None:
            return not_found("bot")
        if processes >= 2:
            return refuse(409, "bot duplicated")

        if processes == 0:
            # Бот мог успеть запуститься - тогда отказ "bot running"
            return dispatcher.while_stopped(
                symbol, bot,
                lambda: scribe.mark_reviewed(symbol, bot),
            )

        reply, problem = courier.deliver(bot, {"command": "MARK_REVIEWED"})
        if problem == "no mailbox":
            return refuse(409, "bot has no mailbox")
        if problem == "no answer":
            return refuse(504, "bot no answer")

        # Ответ бота как есть: {"ok": true, "reviewed_at": "..."} или {"ok": false, "error": "..."}
        return reply

    @app.post("/symbols/{symbol}/bots/{bot}/start")
    def start_bot(symbol: str, bot: str):
        if roster.shelf.bot_configs(symbol) is None:
            return not_found("symbol")
        if not roster.shelf.has_bot(symbol, bot):
            return not_found("bot")
        # Ответ {"ok": true, "pid": N} или {"ok": false, "error": ...}
        return dispatcher.start(symbol, bot)

    @app.post("/symbols/{symbol}/bots/{bot}/stop")
    def stop_bot(symbol: str, bot: str):
        if roster.shelf.bot_configs(symbol) is None:
            return not_found("symbol")
        if not roster.shelf.has_bot(symbol, bot):
            return not_found("bot")
        return dispatcher.stop(symbol, bot)

    @app.put("/symbols/{symbol}/bots/{bot}/config")
    def save_bot_config(symbol: str, bot: str, edit: ConfigEdit):
        if roster.shelf.bot_configs(symbol) is None:
            return not_found("symbol")
        if not roster.shelf.has_bot(symbol, bot):
            return not_found("bot")
        # Работающий бот перезаписал бы правку своим состоянием из памяти
        return dispatcher.while_stopped(
            symbol, bot,
            lambda: scribe.write(symbol, bot, edit.original_text, edit.text),
        )

    @app.get("/symbols/{symbol}/compensation")
    def compensation(symbol: str):
        if roster.shelf.bot_configs(symbol) is None:
            return not_found("symbol")
        # Ответ Бухгалтера как есть: {"ok": true, "profit": ..., "open": ...}
        # или {"ok": false, "error": ...}
        return bookkeeper.report(symbol)

    # Позиции сторон символа по кэшфлоу: цена безубытка и результат сейчас.
    # Ответ Оценщика как есть: {"ok": true, "positions": {"Short": ..., "Long": ...}}
    # или {"ok": false, "error": ...}
    @app.get("/symbols/{symbol}/positions")
    def positions(symbol: str):
        if roster.shelf.bot_configs(symbol) is None:
            return not_found("symbol")
        if appraiser is None:
            return {"ok": False, "error": "no appraiser"}
        return appraiser.report(symbol)

    @app.post("/symbols/{symbol}/compensate")
    def compensate(symbol: str, request: CompensateRequest):
        if roster.shelf.bot_configs(symbol) is None:
            return not_found("symbol")
        # Ответ Компенсатора как есть: {"ok": true, "qty_filled": ...}
        # или {"ok": false, "error": ...}
        return compensator.close(symbol, request.position, request.qty)

    return app
