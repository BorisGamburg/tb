from fastapi import FastAPI
from fastapi.responses import JSONResponse

from api_server.bot_roster import BotRoster


def create_app(roster: BotRoster) -> FastAPI:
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
            return JSONResponse(status_code=404, content={"error": "symbol not found"})
        return result

    return app
