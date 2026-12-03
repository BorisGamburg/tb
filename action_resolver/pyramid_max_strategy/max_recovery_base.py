"""Новая Base в RECOVERY (в плюсе нет ни одного уровня).

Копия логики общего common/recovery/base_open.py (common не меняется),
но дистанция до уровней стека - ATR-шаг, как у расширений:
step_atr_mult * ATR(ТФ текущей ступени recovery_tf), а не процент.

Порядок проверок: сигнал -> новая Base -> дистанция -> qty, затем
открытие уровня как Base и сдвиг лесенки.
"""
from action_resolver.resolve_result import ResolveResult
from common.recovery.tf_advance import advance_entry_tf


class MaxRecoveryBase:

    def __init__(self, state_store, app_ctx, market, get_qty, base_opener):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.market = market
        self.get_qty = get_qty
        self.base_opener = base_opener

    def get_step(self) -> float:
        """Дистанция новой Base: step_atr_mult * ATR(ТФ ступени лесенки)."""
        data = self.state_store.data
        tf = self.base_opener.tf_set.tf
        return data.step_atr_mult * self.market.get_atr(tf)

    def process(self) -> ResolveResult:
        # Сигнал на текущей ступени лесенки
        if not self.base_opener.has_signal():
            signal = self.base_opener.ha_signal.last_result
            reason = signal.reason if signal else "NO SIGNAL"
            return ResolveResult(False, f"BASE: {reason}")

        active_price = self.base_opener.get_active_price()

        # Новый уровень должен стать Base
        if not self._is_new_base_level(active_price):
            return ResolveResult(False, "BASE: SKIPPED (NOT BASE)")

        # Дистанция до каждого уровня стека
        step = self.get_step()
        close_level = self._find_too_close(active_price, step)
        if close_level is not None:
            return ResolveResult(
                False,
                f"BASE: TOO CLOSE TO LEVEL {close_level.price} "
                f"(step {step:.6g})",
            )

        qty = self.get_qty()
        if qty <= 0:
            return ResolveResult(False, "BASE: SKIPPED (QTY = 0)")

        result = self.base_opener.open(qty, "NEW BASE")

        # Открыта Base -> следующая ступень лесенки
        if result.executed:
            advance_entry_tf(
                self.state_store, self.app_ctx, self.base_opener.tf_set
            )

        return result

    def _find_too_close(self, price: float, step: float):
        for level in self.state_store.data.stack.entries:
            if abs(level.price - price) < step:
                return level
        return None

    def _is_new_base_level(self, price: float) -> bool:
        """Buy: ниже всех уровней стека. Sell: выше всех уровней стека."""
        data = self.state_store.data
        entries = data.stack.entries
        if not entries:
            return True
        if data.side == "Buy":
            return price < min(level.price for level in entries)
        return price > max(level.price for level in entries)
