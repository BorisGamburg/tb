from action_processor.state.state import State
from action_processor.action_service import ActionService
from action_processor.action import Action, ActionCommand, ActionDetails
from common.trading_info import TradingInfo
from action_resolver.grid_he_strategy.entry_checker import EntryChecker, EntryCheckResult
from action_resolver.grid_he_strategy.grid_he_map_mng import GridHEMapMng
from action_processor.bootstrap import AppContext
from action_processor.execution.execution_result import ExecutionResult


class EntryMng:

    def __init__(
        self,
        state_store: State,
        map_mng: GridHEMapMng,
        app_ctx: AppContext,
        trading_info: TradingInfo,
        action_service: ActionService,
    ):
        self.state_store = state_store
        self.map_mng = map_mng
        self.app_ctx = app_ctx
        self.trading_info = trading_info
        self.action_service = action_service

        self.entry_checker = EntryChecker(
            state_store=self.state_store,
            map_mng=self.map_mng,
            proxy_driver=self.app_ctx.proxy_driver,
            price_service=self.app_ctx.price_service,
            symbol=self.state_store.data.symbol,
            side=self.state_store.data.side,
        )

    def _get_entry_qty(self) -> float:
        level = len(self.state_store.stack_mng.data.entries)

        cur_map_elem = self.map_mng.get_template_by_level(level)
        qty_factor = cur_map_elem.qty_pct / 100

        balance = self.app_ctx.proxy_driver.get_balance()
        qty_in_usd = qty_factor * balance

        price = self.app_ctx.proxy_driver.get_last_price(self.state_store.data.symbol)

        qty = qty_in_usd / price

        qty = self.trading_info.get_valid_order_qty(qty)

        if qty <= 0:
            raise RuntimeError(
                f"Invalid OPEN qty: {qty} "
                f"(qty_factor={qty_factor})"
            )

        return qty

    def _execute_open(
        self,
        result: EntryCheckResult,
    ) -> ExecutionResult:
        action_command = ActionCommand(
            action=Action.OPEN,
            symbol=self.state_store.data.symbol,
            side=self.state_store.data.side,
            qty=self._get_entry_qty(),
            reason="ha_reversal",
            details=ActionDetails(
                entry_check=result,
            ),
        )

        return self.action_service.process_action(action_command)

    def resolve(
        self,
    ) -> tuple[
        ExecutionResult | None,
        EntryCheckResult,
    ]:
        entry_check_result = self.entry_checker.check()

        entry_allowed = entry_check_result.entry_allowed
        ha_ok = entry_check_result.ha_revers_result.ok
        bb_ok = entry_check_result.bb_check_result.ok
        distance_ok = entry_check_result.distance_check_result.ok

        if self.app_ctx.notifier is None:
            raise RuntimeError("Notifier is not initialized")

        self.app_ctx.notifier.log_distance_blocked(
            ha_ok,
            bb_ok,
            distance_ok,
        )

        if entry_allowed:
            level = len(self.state_store.stack_mng.data.entries)
            exec_result = self._execute_open(entry_check_result)
            if exec_result is not None and exec_result.executed:
                self._reset_tf_after_entry(level)
        else:
            exec_result = None

        return exec_result, entry_check_result

    def _reset_tf_after_entry(self, level: int) -> None:
        """После входа на уровне level переписывает tf его шаблона на
        tf_after_entry и сохраняет конфиг."""
        tpl = self.map_mng.get_template_by_level(level)
        old_tf = tpl.tf
        new_tf = tpl.tf_after_entry
        if old_tf == new_tf:
            return

        tpl.tf = new_tf
        self.state_store.save()
        self.app_ctx.logger.info(
            f"[TF RESET] level={level} tf {old_tf} -> {new_tf}"
        )