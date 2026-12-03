from action_processor.action import Action, ActionCommand
from action_resolver.resolve_result import ResolveResult


class MaxExtensionOpen:
    """Расширение пирамиды (лонг, шорт зеркально) только по цене:
    - ask >= фронт пирамиды + шаг (шаг = step_atr_mult * ATR(ТФ пирамиды));
    - до любого уровня стека не меньше шага (рядом со старым висящим
      уровнем расширение не ставится, но цель от фронта остаётся, и
      расширение откроется, когда цена отойдёт от старого уровня на шаг).

    Фронт - цена последнего открытого уровня пирамиды. Старые висящие
    уровни на цель не влияют, а при движении цены против позиции разрыв
    между уровнями не заполняется.
    """

    def __init__(self, state_store, app_ctx, action_service, market, get_qty):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.action_service = action_service
        self.market = market
        self.get_qty = get_qty

    def get_target_price(self) -> float | None:
        """Цена следующего расширения от фронта. None - фронта нет."""
        data = self.state_store.data
        front = self.market.get_front_price()
        if front is None:
            return None

        step = self.market.get_step()
        if data.side == "Buy":
            return front + step
        return front - step

    def get_active_price(self) -> float:
        data = self.state_store.data
        return float(
            self.app_ctx.price_service.get_active_price(
                symbol=data.symbol,
                side=data.side,
            )
        )

    def is_target_reached(self, active_price: float) -> bool:
        """Цена дошла до цели следующего расширения (по ней же срабатывает
        TP)."""
        target = self.get_target_price()
        if target is None:
            return False
        if self.state_store.data.side == "Buy":
            return active_price >= target
        return active_price <= target

    def _find_too_close(self, price: float):
        """Уровень стека ближе шага к price или None."""
        step = self.market.get_step()
        for level in self.state_store.data.stack.entries:
            if abs(level.price - price) < step:
                return level
        return None

    def process(self) -> ResolveResult:
        data = self.state_store.data
        active_price = self.get_active_price()

        # Условие по цене
        target = self.get_target_price()
        if target is None:
            return ResolveResult(False, "EXT: NO FRONT")

        if not self.is_target_reached(active_price):
            return ResolveResult(False, f"EXT AT: {target:.6f}")

        # Дистанция до всех уровней стека
        close_level = self._find_too_close(active_price)
        if close_level is not None:
            return ResolveResult(
                False, f"EXT: TOO CLOSE TO LEVEL {close_level.price}"
            )

        qty = self.get_qty()
        if qty <= 0:
            return ResolveResult(False, "EXT: SKIPPED (QTY = 0)")

        self.app_ctx.logger.info(
            f"[EXTENSION] price={active_price} | target={target} "
            f"| front={self.market.get_front_price()} "
            f"| step={self.market.get_step()} | qty={qty}"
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

        # Новый фронт пирамиды - фактическая цена исполнения
        data.pyramid_front_price = exec_result.price
        self.state_store.save()

        return ResolveResult(
            True,
            f"EXT: OPENED | price={exec_result.price} | qty={exec_result.qty}",
        )
