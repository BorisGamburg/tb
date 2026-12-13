from fastapi import FastAPI
from pydantic import BaseModel
from fastapi.responses import JSONResponse

from api_server.bot_roster import BotRoster
from api_server.chronicler import Chronicler
from api_server.courier import Courier
from api_server.librarian import Librarian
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
) -> FastAPI:
    """
    Узкое API для клиента tb_client: чтение данных ботов и одна команда
    боту - объединить уровни стека (выполняет сам бот).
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

    return app
