import logging
from datetime import datetime, timezone
from typing import List, Optional
from action_processor.state.stack_schema import StackData, StackElem
from math import fsum, isfinite

class StackMng:
    """Управляет операциями стека ордеров, используя данные из StateStore."""
    def __init__(self, stack_data: StackData, logger: logging.Logger):
        self.data = stack_data # Ссылка на StateDataSchema.order_stack (StackData)
        self.logger = logger

    def clear(self):
        self.data.entries.clear()    
    
    def size(self) -> int:
        """Возвращает текущий размер стека."""
        return len(self.data.entries)
        
    def push(
        self,
        price: float,
        qty: float,
        initial_qty: float,
        fee: float = 0.0,
    ) -> StackElem:
        # Новый уровень - время открытия; объединенные (merge) собираются
        # без push и времени не получают
        entry = StackElem(
            price=price,
            qty=qty,
            fee=fee,
            initial_qty=initial_qty,
            created_at=datetime.now(timezone.utc).replace(microsecond=0),
        )

        self.data.entries.append(entry)

        self.logger.debug(
            f"Стек: Добавлен ордер по {price} (Qty: {qty}). Новый размер: {self.size()}"
        )

        return entry

    def pop(self) -> Optional[StackElem]:
        if self.data.entries:
            entry = self.data.entries.pop()
            self.logger.debug(
                f"Стек: Удален ордер по {entry.price}. Новый размер: {self.size()}"
            )
            return entry

        self.logger.warning("Стек пуст, pop невозможен.")
        return None    

    def peek(self) -> StackElem | None:
        if self.is_empty():
            return None
        return self.data.entries[-1]    

    def is_empty(self):
        """Проверка, пуст ли стек."""
        return len(self.data.entries) == 0

    def peek_second_last(self) -> StackElem | None:
        if len(self.data.entries) < 2:
            self.logger.debug(
                "Попытка просмотреть предпоследний элемент в стеке с менее чем двумя элементами."
            )
            return None
        return self.data.entries[-2]    

    def to_string(self) -> str:
        return str(self.data.entries)
    
    def remove_entry(self, entry):
        self.data.entries.remove(entry)
        return 
    
    def sort_stack(self, side: str):
        reverse = side == "Buy"
        self.data.entries.sort(key=lambda x: x.price, reverse=reverse)       

    def merge_levels(
        self,
        level1: StackElem,
        level2: StackElem,
    ):
        # Проверки
        self._validate_merge_levels(
            level1,
            level2,
        )

        # Вычисление объединенного количества   
        total_qty = level1.qty + level2.qty

        # Проверка, что объединенное количество положительное
        if total_qty <= 0:
            raise ValueError("Merged level has zero quantity")

        # Вычисление средней цены для объединенного уровня                     
        merged_price = (
            level1.price * level1.qty +
            level2.price * level2.qty
        ) / total_qty

        merged_fee = getattr(level1, 'fee', 0.0) + getattr(level2, 'fee', 0.0)

        merged_initial_qty = level1.initial_qty + level2.initial_qty

        # Создание merge-уровня
        merged = StackElem(
            price=merged_price,
            qty=total_qty,
            fee=merged_fee,
            initial_qty=merged_initial_qty
        )
        self.data.entries.append(merged)

        # Удаление исходных уровней из стека
        self.data.entries.remove(level1)
        self.data.entries.remove(level2)

        # Лог
        self.logger.info(
            f"Merged levels: "
            f"({level1.price:.6f}, {level1.qty:.4f}) + "
            f"({level2.price:.6f}, {level2.qty:.4f}) -> "
            f"({merged.price:.6f}, {merged.qty:.4f})"
        )        

        return merged      

    def _validate_merge_levels(
        self,
        level1: StackElem,
        level2: StackElem,
    ):
        # Проверка, что оба уровня присутствуют в стеке
        if level1 not in self.data.entries:
            raise ValueError("level1 is not in stack")

        if level2 not in self.data.entries:
            raise ValueError("level2 is not in stack")

        # Проверка, что уровни не совпадают
        if level1 is level2:
            raise ValueError("Cannot merge the same level")

        # Проверка, что уровни имеют положительные количества
        if level1.qty <= 0:
            raise ValueError(
                f"Invalid level1 qty: {level1.qty}"
            )

        if level2.qty <= 0:
            raise ValueError(
                f"Invalid level2 qty: {level2.qty}"
            )      

    def clone(self):
        data_copy = self.data.model_copy(deep=True)

        return StackMng(
            stack_data=data_copy,
            logger=self.logger,
        )
    def build_merged_level(self, levels: list[StackElem]) -> StackElem:
        total_qty = sum(level.qty for level in levels)

        if total_qty <= 0:
            raise ValueError("Merged level has zero quantity")

        merged_price = sum(
            level.price * level.qty
            for level in levels
        ) / total_qty

        merged_fee = sum(
            getattr(level, "fee", 0.0)
            for level in levels
        )

        merged_initial_qty = sum(
            level.initial_qty
            for level in levels
        )

        return StackElem(
            price=merged_price,
            qty=total_qty,
            fee=merged_fee,
            initial_qty=merged_initial_qty,
        )

    def merge_multiple_levels(
        self,
        levels: list[StackElem],
    ) -> StackElem:
        # Проверка данных в levels
        if len(levels) < 2:
            raise ValueError("At least two levels are required")
        for level in levels:
            if level not in self.data.entries:
                raise ValueError("Level is not in stack")

            if level.qty <= 0:
                raise ValueError(
                    f"Invalid level qty: {level.qty}"
                )
        
        # Получаем merge level
        merged = self.build_merged_level(levels)

        # Удаляем соединяемые уровни
        for level in levels:
            self.data.entries.remove(level)

        # Добаваляем merge level
        self.data.entries.append(merged)

        # Лог
        self.logger.info(
            f"Merged {len(levels)} levels -> "
            f"({merged.price:.6f}, {merged.qty:.4f})"
        )

        return merged    
    
    def calculate_break_even_price(
        self,
        side: str,
        fee_taker: float,
    ) -> float | None:
        """Calculate the break-even price for the entire stack."""

        levels = self.data.entries

        if not levels:
            return None

        if side not in ("Buy", "Sell"):
            raise ValueError(f"Unsupported position side: {side}")

        if not isfinite(fee_taker) or not 0 <= fee_taker < 1:
            raise ValueError(f"Invalid taker fee rate: {fee_taker}")

        total_qty = 0.0
        weighted_prices = []

        for level in levels:
            price = level.price
            qty = level.qty
            fee = level.fee
            initial_qty = level.initial_qty

            if not isfinite(price) or price <= 0:
                raise ValueError(f"Invalid level price: {price}")

            if not isfinite(qty) or qty <= 0:
                raise ValueError(f"Invalid level quantity: {qty}")

            if not isfinite(fee) or fee < 0:
                raise ValueError(f"Invalid entry fee: {fee}")

            if not isfinite(initial_qty):
                raise ValueError(
                    f"Invalid initial quantity: {initial_qty}"
                )

            base_qty = initial_qty if initial_qty > 0 else qty
            entry_fee_per_coin = fee / base_qty

            if side == "Buy":
                weighted_prices.append(
                    qty * (price + entry_fee_per_coin)
                )
            else:
                weighted_prices.append(
                    qty * (price - entry_fee_per_coin)
                )

            total_qty += qty

        numerator = fsum(weighted_prices)

        if side == "Buy":
            denominator = total_qty * (1.0 - fee_taker)
        else:
            denominator = total_qty * (1.0 + fee_taker)

        return numerator / denominator    