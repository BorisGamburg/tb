from action_processor.action import Action, ActionCommand
from action_resolver.resolve_result import ResolveResult
from common.ha_trend_checker import HATrendChecker
from action_resolver.pyramid_max_strategy.max_market import get_top_levels


class MaxExtensionOpen:
    """Расширение пирамиды (лонг, шорт зеркально):
      - по цене: ask >= верхний уровень + шаг (шаг = step_atr_mult * ATR);
      - фильтр тренда: живая HA-свеча build_trend_tf зелёная.
    Отдельного REARM после сворачивания нет: уровень откроется по этому же
    правилу, когда свеча станет зелёной.
    """

    def __init__(self, state_store, app_ctx, action_service, market, get_qty):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.action_service = action_service
        self.market = market
        self.get_qty = get_qty

        data = state_store.data
        self.ha_trend = HATrendChecker(
            proxy_driver=app_ctx.proxy_driver,
            symbol=data.symbol,
            side=data.side,
        )
        self.trend_color = "green" if data.side == "Buy" else "red"

    def get_target_price(self) -> float | None:
        """Цена, при которой откроется следующее расширение (для статуса)."""
        data = self.state_store.data
        entries = data.stack.entries
        if not entries:
            return None

        top = get_top_levels(entries, data.side, 1)[0]
        step = self.market.get_step()
        return top.price + step if data.side == "Buy" else top.price - step

    def process(self) -> ResolveResult:
        data = self.state_store.data

        # Условие по цене
        target = self.get_target_price()
        if target is None:
            return ResolveResult(False, "EXT: NO LEVELS")

        active_price = float(
            self.app_ctx.price_service.get_active_price(
                symbol=data.symbol,
                side=data.side,
            )
        )
        if data.side == "Buy":
            price_ok = active_price >= target
        else:
            price_ok = active_price <= target

        if not price_ok:
            return ResolveResult(False, f"EXT AT: {target:.6f}")

        # Фильтр тренда: цвет спрашиваем, только если уровень можно ставить
        color = self.ha_trend.get_color(data.build_trend_tf)
        if color != self.trend_color:
            return ResolveResult(
                False,
                f"EXT: WAIT HA({data.build_trend_tf}) {color.upper()}",
            )

        qty = self.get_qty()
        if qty <= 0:
            return ResolveResult(False, "EXT: SKIPPED (QTY = 0)")

        self.app_ctx.logger.info(
            f"[EXTENSION] price={active_price} | target={target} "
            f"| step={self.market.get_step()} | qty={qty} "
            f"| ha({data.build_trend_tf})={color}"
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
