from action_processor.state.stack_schema import StackElem
from action_processor.state.state import State

MIN_LEVELS = 2


class LevelWelder:
    """
    Сварщик: объединяет записи стека по внешней команде MERGE_LEVELS.

    Записи ищутся по точному совпадению цены и размера, как их видит клиент
    в конфиге. Если хоть одной нет (стек успел измениться) - отказ, стек
    не трогаем. Объединение - StackMng.merge_multiple_levels (цена средняя,
    взвешенная по размеру; qty, fee, initial_qty суммируются), потом стек
    сортируется так же, как при старте бота, и сохраняется.

    Ожидаемые отказы возвращаются ответом {"ok": False, "error": ...}.
    """

    def __init__(self, state_store: State, logger):
        self.state_store = state_store
        self.logger = logger

    def weld(self, requested: object) -> dict:
        levels, error = self._find_levels(requested)
        if error:
            self.logger.warning(f"MERGE_LEVELS отклонена: {error}")
            return {"ok": False, "error": error}

        stack_mng = self.state_store.stack_mng
        merged = stack_mng.merge_multiple_levels(levels)
        stack_mng.sort_stack(self.state_store.data.side)
        self.state_store.save()

        self.logger.info(
            f"MERGE_LEVELS: объединено {len(levels)} уровней -> "
            f"{merged.price:.8g} x {merged.qty:g}"
        )

        return {
            "ok": True,
            "merged": {"price": merged.price, "qty": merged.qty},
        }

    # Находит записи стека для запроса [{price, qty}, ...].
    # Одинаковые записи можно выбрать несколько раз - каждая берется один раз.
    def _find_levels(self, requested: object) -> tuple[list[StackElem], str | None]:
        if not isinstance(requested, list) or len(requested) < MIN_LEVELS:
            return [], f"нужно не меньше {MIN_LEVELS} уровней"

        entries = self.state_store.stack_mng.data.entries
        used: set[int] = set()
        levels: list[StackElem] = []

        for item in requested:
            if not isinstance(item, dict):
                return [], "неверный формат уровня"

            price = item.get("price")
            qty = item.get("qty")
            if not self._is_number(price) or not self._is_number(qty):
                return [], "неверный формат уровня"

            if qty <= 0:
                return [], f"уровень {price} x {qty}: размер должен быть больше нуля"

            index = self._find_unused(entries, price, qty, used)
            if index is None:
                return [], f"уровень {price} x {qty} не найден в стеке"

            used.add(index)
            levels.append(entries[index])

        return levels, None

    @staticmethod
    def _find_unused(entries: list[StackElem], price: float, qty: float, used: set[int]) -> int | None:
        for i, entry in enumerate(entries):
            if i not in used and entry.price == price and entry.qty == qty:
                return i
        return None

    @staticmethod
    def _is_number(value: object) -> bool:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
