from action_resolver.resolve_result import ResolveResult


class MaxEmptyMode:
    """Пустой стек: ждём сигнал Base (пробой с откатом + Боллинджер)."""

    def __init__(self, state_store, app_ctx, market, base_opener, get_qty):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.market = market
        self.base_opener = base_opener
        self.get_qty = get_qty

    def resolve(self) -> ResolveResult:
        # Пустой стек при исчерпанной лесенке отсекается при старте;
        # здесь - только защита.
        if self.state_store.data.tf_ladder.exhausted:
            return ResolveResult(False, "BASE: LADDER EXHAUSTED")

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

        # Открыта Base -> новая Base ищется на следующей ступени
        if result.executed:
            self.market.advance_base_ladder("BASE (EMPTY STACK)")

        return result


class MaxProfitMode:
    """Есть уровни в плюсе. Порядок за один шаг: разворот вниз на ТФ
    расширений (вердикт) -> финальная свёртка -> якорь -> расширение.
    Одно действие за шаг."""

    def __init__(
        self,
        state_store,
        app_ctx,
        ext_reversal,
        final_exit,
        anchor_open,
        extension_open,
    ):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.ext_reversal = ext_reversal
        self.final_exit = final_exit
        self.anchor_open = anchor_open
        self.extension_open = extension_open

    def resolve(self) -> ResolveResult:
        data = self.state_store.data
        close_price = float(
            self.app_ctx.price_service.get_market_close_price(
                symbol=data.symbol,
                side=data.side,
            )
        )

        for step in (self.ext_reversal, self.final_exit):
            result = step.process(close_price)
            if result is not None:
                return result

        result = self.anchor_open.process()
        if result is not None:
            return result

        return self.extension_open.process()
