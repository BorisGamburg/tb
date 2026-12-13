from fastapi import FastAPI
from fastapi.responses import JSONResponse

from api_server.bot_roster import BotRoster
from api_server.chronicler import Chronicler
from api_server.librarian import Librarian

DEFAULT_LOG_LINES = 500
MAX_LOG_LINES = 5000


def not_found(what: str) -> JSONResponse:
    return JSONResponse(status_code=404, content={"error": f"{what} not found"})


def busy(what: str) -> JSONResponse:
    return JSONResponse(status_code=503, content={"error": f"{what} busy"})


def create_app(roster: BotRoster, chronicler: Chronicler, librarian: Librarian) -> FastAPI:
    """
    Узкое API для клиента tb_client: только чтение данных ботов.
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

    return app
