from action_resolver.resolve_result import ResolveResult
from common.recovery.tf_advance import advance_entry_tf


class MaxEmptyMode:
    """Пустой стек: ждём сигнал Base (пробой + смена цвета + Боллинджер)."""

    def __init__(self, state_store, app_ctx, base_opener, get_qty):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.base_opener = base_opener
        self.get_qty = get_qty

    def resolve(self) -> ResolveResult:
        if not self.base_opener.has_signal():
            signal = self.base_opener.ha_signal.last_result
            reason = signal.reason if signal else "NO SIGNAL"
            return ResolveResult(False, f"BASE: {reason}")

        qty = self.get_qty()
        if qty <= 0:
            data = self.state_store.data
            self.app_ctx.logger.warning(
                f"{data.symbol} | {data.side} | BASE: SKIPPED (QTY = {qty})"
            )
            return ResolveResult(False, "BASE: SKIPPED (QTY = 0)")

        result = self.base_opener.open(qty, "BASE (EMPTY STACK)")

        # Открыта Base -> следующая ступень лесенки
        if result.executed:
            advance_entry_tf(
                self.state_store, self.app_ctx, self.base_opener.tf_set
            )

        return result


class MaxProfitMode:
    """Порядок за один шаг: TP -> разворот -> BE -> сворачивание ->
    расширение. Одно действие за шаг."""

    def __init__(
        self,
        state_store,
        app_ctx,
        take_profit,
        reversal,
        be_close,
        collapse,
        extension_open,
    ):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.take_profit = take_profit
        self.reversal = reversal
        self.be_close = be_close
        self.collapse = collapse
        self.extension_open = extension_open

    def resolve(self) -> ResolveResult:
        data = self.state_store.data
        close_price = float(
            self.app_ctx.price_service.get_market_close_price(
                symbol=data.symbol,
                side=data.side,
            )
        )

        result = self.take_profit.process(close_price)
        if result is not None:
            return result

        # Ожидание BE у разворота не блокирует BE и сворачивание
        reversal_result = self.reversal.process(close_price)
        if reversal_result is not None and reversal_result.executed:
            return reversal_result

        result = self.be_close.process()
        if result is not None:
            return result

        result = self.collapse.process()
        if result is not None:
            return result

        result = self.extension_open.process()
        if reversal_result is not None and not result.executed:
            return ResolveResult(
                False, f"{reversal_result.status} | {result.status}"
            )
        return result
