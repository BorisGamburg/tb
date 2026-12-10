from action_processor.action import Action, ActionCommand
from action_resolver.resolve_result import ResolveResult
from action_resolver.pyramid_2_strategy.pyr_ha_breakout_signal import (
    HAReversalSignal,
)


class MaxExtensionOpen:
    """Расширение пирамиды (лонг, шорт зеркально), два пути:
    - ask не ниже фронта: ask >= фронт + шаг
      (шаг = step_atr_mult * ATR(ТФ пирамиды));
    - ask ниже фронта: пробой HA по направлению позиции на ТФ пирамиды
      (HAReversalSignal из pyramid_2, без Боллинджера).
    В обоих случаях до любого уровня стека не меньше шага (рядом со старым
    висящим уровнем расширение не ставится).

    Уровень по пробою ниже фронта сдвигает лесенку tf_ladder на 1 (ТФ
    пирамиды, а с ним ТФ закрытия и шаг, - следующая ступень). На последней
    ступени пробой ниже фронта уровень не открывает.

    Фронт - цена последнего открытого уровня пирамиды. После открытия
    расширения любым путём фронт = его фактическая цена.
    """

    def __init__(self, state_store, app_ctx, action_service, market, get_qty):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.action_service = action_service
        self.market = market
        self.get_qty = get_qty
        self.breakout_signal = HAReversalSignal(
            proxy_driver=app_ctx.proxy_driver,
            symbol=state_store.data.symbol,
        )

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

    def is_below_front(self, active_price: float) -> bool:
        """Цена за фронтом против позиции (лонг: ниже фронта)."""
        front = self.market.get_front_price()
        if front is None:
            return False
        if self.state_store.data.side == "Buy":
            return active_price < front
        return active_price > front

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

        if self.is_below_front(active_price):
            # Ниже фронта: уровень только по пробою на ТФ пирамиды и только
            # если есть куда сдвинуть лесенку
            if self.market.is_last_stack_tf():
                return ResolveResult(
                    False, "EXT: BELOW FRONT, LADDER EXHAUSTED"
                )
            tf = self.market.get_stack_tf()
            signal = self.breakout_signal.is_entry(
                tf=tf, side=data.side, price=active_price,
            )
            if not signal.ok:
                return ResolveResult(False, "EXT: BELOW FRONT, NO BREAKOUT")
            path = f"BREAKOUT tf={tf} ha_level={signal.details.level}"
            opened = "EXT: OPENED BY BREAKOUT"
            below_front = True
        elif self.is_target_reached(active_price):
            path = "STEP FROM FRONT"
            opened = "EXT: OPENED"
            below_front = False
        else:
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
            f"[EXTENSION] {path} | price={active_price} | target={target} "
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

        # Уровень по пробою ниже фронта -> лесенка + 1: следующий пробой
        # ниже фронта, закрытие и шаг - на старшем ТФ
        if below_front:
            self.market.advance_ladder("EXTENSION BELOW FRONT")
            opened += f" | tf -> {self.market.get_stack_tf()}"

        return ResolveResult(
            True,
            f"{opened} | price={exec_result.price} | qty={exec_result.qty}",
        )
