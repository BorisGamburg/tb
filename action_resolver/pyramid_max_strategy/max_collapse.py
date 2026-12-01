"""Сворачивание верхней пары на откатах (лонг, шорт зеркально).

- Пара: два самых верхних уровня. Base не участвует (нужно >= 3 уровней).
- Запуск: bid <= BE пары (с комиссиями) * (1 + pair_close_band_pct).
  Выше порога пара не трогается: это колебание у вершины, а не откат.
- Расчёт: прибыль нижнего уровня пары (донор, закрывается целиком) гасит
  убыток верхнего: целиком, если хватает, иначе частично (с учётом
  комиссий, qty_step, min_qty, min_pnl). Это CompensationPlanner.plan()
  из общего кода без изменений: ему передаются только два уровня пары, и
  его «Base» (Buy: нижний, Sell: верхний из двух) и есть донор.
- Один лимитный ордер на всю пару, списание по факту (FillApplier).
"""
from action_processor.action import Action, ActionCommand
from action_processor.execution.close_limit_mng import ExitType
from action_resolver.resolve_result import ResolveResult
from common.compensation.compensation_planner import CompensationPlanner
from utils.utils import get_inverse_side
from action_resolver.pyramid_max_strategy.max_market import (
    calc_break_even,
    get_top_levels,
)


class MaxCollapse:

    def __init__(
        self,
        state_store,
        app_ctx,
        trading_info,
        action_service,
        unwinder,
    ):
        self.state_store = state_store
        self.app_ctx = app_ctx
        self.trading_info = trading_info
        self.action_service = action_service
        self.unwinder = unwinder

        self.planner = CompensationPlanner(
            qty_step=trading_info.qty_step,
            min_qty=trading_info.min_qty,
            fee_taker=trading_info.fee_taker,
        )

    def get_pair(self):
        """(донор, верхний уровень) или None, если уровней меньше трёх."""
        data = self.state_store.data
        if len(data.stack.entries) < 3:
            return None
        top, donor = get_top_levels(data.stack.entries, data.side, 2)
        return donor, top

    def get_trigger_price(self) -> float | None:
        """Цена запуска сворачивания (для статуса и проверки)."""
        pair = self.get_pair()
        if pair is None:
            return None

        data = self.state_store.data
        pair_be = calc_break_even(
            list(pair), data.side, self.trading_info.fee_taker
        )
        buffer = data.pair_close_band_pct / 100
        if data.side == "Buy":
            return pair_be * (1 + buffer)
        return pair_be * (1 - buffer)

    def process(self) -> ResolveResult | None:
        """None - сворачивать нечего (цена выше порога или пары нет)."""
        data = self.state_store.data

        trigger = self.get_trigger_price()
        if trigger is None:
            return None

        close_price = float(
            self.app_ctx.price_service.get_market_close_price(
                symbol=data.symbol,
                side=data.side,
            )
        )
        if data.side == "Buy":
            triggered = close_price <= trigger
        else:
            triggered = close_price >= trigger

        if not triggered:
            return None

        donor, top = self.get_pair()
        plan = self.planner.plan(
            levels=[donor, top],
            side=data.side,
            price=close_price,
            min_pnl=float(data.min_pnl),
        )
        if plan is not None and plan.base_level is not donor:
            raise RuntimeError(
                f"COLLAPSE: planner chose wrong donor "
                f"{plan.base_level.price} instead of {donor.price}"
            )
        if plan is None:
            return ResolveResult(
                False,
                f"COLLAPSE: WAIT (NO PLAN) | pair={donor.price}/{top.price}",
            )

        self._log(plan, close_price, trigger)
        kind = "FULL" if plan.reductions[0].qty >= top.qty else "PARTIAL"
        pair_text = f"{donor.price}/{top.price}"

        command = ActionCommand(
            action=Action.CLOSE,
            symbol=data.symbol,
            side=get_inverse_side(data.side),
            qty=plan.total_qty,
            levels=[donor, top],
            reason="PYRAMID_MAX_COLLAPSE",
            limit_price=close_price,
        )
        exec_result = self.action_service.execution.execute(
            command,
            exit_type=ExitType.ACTIVE,
        )
        if not exec_result.executed:
            return ResolveResult(False, "COLLAPSE: NOT FILLED")

        # Списание по факту исполнения: только уровни пары
        self.unwinder.fill_applier.apply(
            side=data.side,
            entries=[donor, top],
            exec_result=exec_result,
            min_pnl=float(data.min_pnl),
        )

        return ResolveResult(
            True,
            f"COLLAPSE: {kind} | pair={pair_text} "
            f"| qty={exec_result.qty} | price={exec_result.price}",
        )

    def _log(self, plan, close_price: float, trigger: float) -> None:
        reductions = ", ".join(
            f"{item.level.price}:{item.qty:g}" for item in plan.reductions
        )
        self.app_ctx.logger.info(
            f"[COLLAPSE] price={close_price} | trigger={trigger} "
            f"| donor={plan.base_level.price}:{plan.base_qty:g} "
            f"| reductions=[{reductions}] | total_qty={plan.total_qty:g} "
            f"| expected_pnl={plan.expected_pnl:.8f}"
        )
