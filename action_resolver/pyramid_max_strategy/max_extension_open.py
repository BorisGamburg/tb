from action_processor.action import Action, ActionCommand
from action_resolver.resolve_result import ResolveResult


class MaxExtensionOpen:
    """Расширение пирамиды (лонг, шорт зеркально): ask >= фронт + шаг
    (шаг = step_atr_mult * ATR(ТФ расширений)). До любого уровня стека не
    меньше шага (рядом со старым висящим уровнем расширение не ставится).

    После открытия фронт = фактическая цена расширения. Ниже фронта
    расширения не открываются: там работает якорь (выше Base) или лесенка
    Base (ниже Base).
    """

    def __init__(self, state_store, app_ctx, action_service, market, get_qty):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.action_service = action_service
        self.market = market
        self.get_qty = get_qty

    def get_target_price(self) -> float | None:
        """Цель следующего расширения: фронт + шаг (Buy), фронт - шаг
        (Sell). None - фронта нет."""
        data = self.state_store.data
        front = self.market.get_front_price()
        if front is None:
            return None
        step = self.market.get_step()
        if data.side == "Buy":
            return front + step
        return front - step

    def get_active_price(self) -> float:
        """Цена открытия: ask для Buy, bid для Sell."""
        data = self.state_store.data
        return float(
            self.app_ctx.price_service.get_active_price(
                symbol=data.symbol,
                side=data.side,
            )
        )

    def is_target_reached(self, active_price: float) -> bool:
        target = self.get_target_price()
        if target is None:
            return False
        if self.state_store.data.side == "Buy":
            return active_price >= target
        return active_price <= target

    def process(self) -> ResolveResult:
        data = self.state_store.data
        active_price = self.get_active_price()

        target = self.get_target_price()
        if target is None:
            return ResolveResult(False, "EXT: NO FRONT")
        if not self.is_target_reached(active_price):
            return ResolveResult(False, f"EXT AT: {target:.6f}")

        step = self.market.get_step()
        close_level = self.market.find_too_close(active_price, step)
        if close_level is not None:
            return ResolveResult(
                False, f"EXT: TOO CLOSE TO LEVEL {close_level.price}"
            )

        qty = self.get_qty()
        if qty <= 0:
            return ResolveResult(False, "EXT: SKIPPED (QTY = 0)")

        self.app_ctx.logger.info(
            f"[EXTENSION] price={active_price} | target={target} "
            f"| front={self.market.get_front_price()} | step={step} "
            f"| tf={self.market.get_extension_tf()} | qty={qty}"
        )

        command = ActionCommand(
            action=Action.OPEN,
            symbol=data.symbol,
            side=data.side,
            qty=qty,
            reason="PYRAMID_MAX_EXTENSION",
        )
        exec_result = self.action_service.process_action(command)
        if not exec_result.executed:
            return ResolveResult(False, "EXT: NOT FILLED")

        data.pyramid_front_price = exec_result.price
        self.state_store.save()

        return ResolveResult(
            True,
            f"EXT: OPENED | price={exec_result.price} | qty={exec_result.qty}",
        )
