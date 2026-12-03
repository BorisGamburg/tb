"""Новая Base в RECOVERY (в плюсе нет ни одного уровня).

Копия логики общего common/recovery/base_open.py (common не меняется),
но дистанция до уровней стека - ATR-шаг, как у расширений:
step_atr_mult * ATR(ТФ новой Base), а не процент.

Порядок проверок: сигнал -> новая Base -> дистанция -> qty. Затем:
- лесенка не исчерпана: открыть Base, лесенка + 1; если Base открыта на
  последней ступени - предупреждение в лог и Telegram;
- лесенка исчерпана: Base не открывается, ladder_exhausted = True,
  сообщение в Telegram, стратегия останавливает бота.
"""
from action_resolver.resolve_result import ResolveResult


class MaxRecoveryBase:

    def __init__(self, state_store, app_ctx, market, get_qty, base_opener):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.market = market
        self.get_qty = get_qty
        self.base_opener = base_opener
        self.ladder_exhausted = False

    def get_step(self) -> float:
        """Дистанция новой Base: step_atr_mult * ATR(ТФ новой Base)."""
        data = self.state_store.data
        return data.step_atr_mult * self.market.get_atr(data.tf_ladder.tf)

    def process(self) -> ResolveResult:
        data = self.state_store.data

        # Сигнал на ступени новой Base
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

        # Все проверки пройдены, а ступеней больше нет -> остановка
        if data.tf_ladder.exhausted:
            return self._stop_ladder_exhausted(active_price)

        on_last_step = data.tf_ladder.index == len(data.tf_ladder.steps) - 1
        result = self.base_opener.open(qty, "NEW BASE")

        if result.executed:
            self.market.advance_ladder("NEW BASE (RECOVERY)")
            if on_last_step:
                self._notify_last_step()

        return result

    def _notify_last_step(self) -> None:
        data = self.state_store.data
        msg = (
            f"{data.symbol} | {data.side} | Base "
            f"{data.pyramid_front_price} открыта в RECOVERY на последней "
            f"ступени лесенки ({data.tf_ladder.pyramid_tf}). Следующий "
            f"сигнал новой Base в RECOVERY остановит бота."
        )
        self.app_ctx.logger.warning(f"[LADDER] {msg}")
        self.app_ctx.telegram.send_telegram_message(msg)

    def _stop_ladder_exhausted(self, price: float) -> ResolveResult:
        data = self.state_store.data
        msg = (
            f"{data.symbol} | {data.side} | Лесенка ТФ исчерпана: сигнал "
            f"новой Base в RECOVERY на {data.tf_ladder.tf} по {price}, "
            f"Base не открыта. Бот остановлен."
        )
        self.app_ctx.logger.warning(f"[LADDER] {msg}")
        self.app_ctx.telegram.send_telegram_message(msg)
        self.ladder_exhausted = True
        return ResolveResult(False, "BASE: LADDER EXHAUSTED -> STOP")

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
