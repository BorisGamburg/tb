from datetime import datetime, timezone

from action_processor.state.state import State


class ReviewMarker:
    """
    Отметчик: по внешней команде MARK_REVIEWED записывает в конфиг время,
    когда человек проверил бота (reviewed_at, UTC, с точностью до секунды).
    Торговлю не трогает. Пишет сам бот: работающий бот - единственный, кто
    сохраняет свой конфиг. У остановленного бота то же поле пишет api_server.

    Ответ {"ok": True, "reviewed_at": "..."} или {"ok": False, "error": ...}.
    """

    def __init__(self, state_store: State, logger):
        self.state_store = state_store
        self.logger = logger

    def mark(self) -> dict:
        now = datetime.now(timezone.utc).replace(microsecond=0)

        data = self.state_store.data
        if "reviewed_at" not in type(data).model_fields:
            # Схема стратегии без поля - стратегия не из config_schemas
            self.logger.warning("MARK_REVIEWED отклонена: у стратегии нет поля reviewed_at")
            return {"ok": False, "error": "у стратегии нет поля reviewed_at"}

        data.reviewed_at = now
        self.state_store.save()

        self.logger.info(f"MARK_REVIEWED: проверено {now.isoformat()}")
        return {"ok": True, "reviewed_at": now.isoformat()}
