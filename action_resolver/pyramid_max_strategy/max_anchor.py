"""Якорь pyramid_max: первое расширение стеночки.

Якоря нет и пришёл пробой HA по направлению позиции (HAReversalSignal из
pyramid_2) на ТФ расширений -> открыть уровень размером extension_qty_pct,
anchor_price = фронт = его цена. До любого уровня стека не меньше шага.

Работает только в PROFIT (Base в плюсе): ниже Base входы делает лесенка
Base. Снимает якорь вердикт на развороте вниз (MaxExtensionReversal).
"""
from action_processor.action import Action, ActionCommand
from action_resolver.resolve_result import ResolveResult
from action_resolver.pyramid_2_strategy.pyr_ha_breakout_signal import (
    HAReversalSignal,
)


class MaxAnchorOpen:

    def __init__(
        self, state_store, app_ctx, action_service, market, extension_open,
        get_qty,
    ):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.action_service = action_service
        self.market = market
        self.extension_open = extension_open
        self.get_qty = get_qty
        self.signal = HAReversalSignal(
            proxy_driver=app_ctx.proxy_driver,
            symbol=state_store.data.symbol,
        )

    def process(self) -> ResolveResult | None:
        """None - якорь уже есть или сигнала нет (дальше - расширение)."""
        data = self.state_store.data
        if data.anchor_price is not None:
            return None

        active_price = self.extension_open.get_active_price()
        tf = self.market.get_extension_tf()
        signal = self.signal.is_entry(tf=tf, side=data.side, price=active_price)
        if not signal.ok:
            return None

        step = self.market.get_step()
        close_level = self.market.find_too_close(active_price, step)
        if close_level is not None:
            return ResolveResult(
                False, f"ANCHOR: TOO CLOSE TO LEVEL {close_level.price}"
            )

        qty = self.get_qty()
        if qty <= 0:
            return ResolveResult(False, "ANCHOR: SKIPPED (QTY = 0)")

        self.app_ctx.logger.info(
            f"[ANCHOR] price={active_price} | tf={tf} "
            f"| ha_level={signal.details.level} | step={step} | qty={qty}"
        )

        command = ActionCommand(
            action=Action.OPEN,
            symbol=data.symbol,
            side=data.side,
            qty=qty,
            reason="PYRAMID_MAX_ANCHOR",
        )
        exec_result = self.action_service.process_action(command)
        if not exec_result.executed:
            return ResolveResult(False, "ANCHOR: NOT FILLED")

        # Учёт добавляет открытый уровень в конец стека: это и есть якорь
        # с фактической ценой исполнения.
        price = data.stack.entries[-1].price
        data.anchor_price = price
        data.pyramid_front_price = price
        self.state_store.save()

        return ResolveResult(
            True,
            f"ANCHOR: OPENED | tf={tf} | price={price} "
            f"| qty={exec_result.qty}",
        )
