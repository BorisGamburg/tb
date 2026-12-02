from action_processor.action import Action, ActionCommand
from action_resolver.resolve_result import ResolveResult
from action_resolver.pyramid_max_strategy.max_market import (
    get_nearest_level_behind,
)


class MaxExtensionOpen:
    """Расширение пирамиды (лонг, шорт зеркально) только по цене:
    - ask >= ближайший уровень ниже цены + шаг (шаг = step_atr_mult * ATR);
    - до любого уровня стека не меньше шага (рядом со старым висящим
      уровнем расширение не ставится).
    """

    def __init__(self, state_store, app_ctx, action_service, market, get_qty):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.action_service = action_service
        self.market = market
        self.get_qty = get_qty

    def get_target_price(self, price: float) -> float | None:
        """Цена следующего расширения от ближайшего уровня ниже price."""
        data = self.state_store.data
        nearest = get_nearest_level_behind(data.stack.entries, data.side, price)
        if nearest is None:
            return None

        step = self.market.get_step()
        if data.side == "Buy":
            return nearest.price + step
        return nearest.price - step

    def _find_too_close(self, price: float):
        """Уровень стека ближе шага к price или None."""
        step = self.market.get_step()
        for level in self.state_store.data.stack.entries:
            if abs(level.price - price) < step:
                return level
        return None

    def process(self) -> ResolveResult:
        data = self.state_store.data

        active_price = float(
            self.app_ctx.price_service.get_active_price(
                symbol=data.symbol,
                side=data.side,
            )
        )

        # Условие по цене
        target = self.get_target_price(active_price)
        if target is None:
            return ResolveResult(False, "EXT: NO LEVEL BEHIND")

        if data.side == "Buy":
            price_ok = active_price >= target
        else:
            price_ok = active_price <= target

        if not price_ok:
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

        return ResolveResult(
            True,
            f"EXT: OPENED | price={exec_result.price} | qty={exec_result.qty}",
        )
