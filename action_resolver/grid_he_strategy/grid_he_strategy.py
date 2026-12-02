from action_resolver.base_strategy import BaseStrategy
from action_processor.state.state import State
from action_resolver.grid_he_strategy.grid_he_map_mng import GridHEMapMng
from action_processor.bootstrap import AppContext
from action_resolver.grid_he_strategy.partial_exit_cross import PartialExitCross
from action_resolver.grid_he_strategy.breakeven_checker import BreakevenChecker
from action_resolver.grid_he_strategy.ha_exit import HAExit, HAExitDetails
from common.trading_info import TradingInfo
from action_processor.action_service import ActionService
from action_processor.action import Action, ActionCommand, ActionDetails
from utils.utils import get_inverse_side
from action_resolver.grid_he_strategy.entry_manager import EntryMng
from action_resolver.grid_he_strategy.entry_checker import EntryCheckResult
from action_processor.action_guard import ActionGuard, GuardResult
from action_resolver.grid_he_strategy.status_line import StatusLine
from action_processor.execution.execution_result import ExecutionResult
from action_resolver.resolve_result import ResolveResult
from action_processor.execution.close_limit_mng import ExitType


class GridHEStrategy(BaseStrategy):
    """
    Grid HE (HA Exit).

    Отличия от grid_mtf:
    - нет автоматического merge уровней;
    - нет выхода по BBW и нет REARM;
    - вместо них выход самого прибыльного уровня по обратному
      пробою HA на TF, по которому уровень открывался,
      при прибыли уровня не меньше min_profit_pct.
    """

    def __init__(
        self,
        state_store: State,
        map_mng: GridHEMapMng,
        app_ctx: AppContext,
        trading_info: TradingInfo
    ):
        super().__init__()

        self.state_store = state_store
        self.symbol = state_store.data.symbol
        self.side = state_store.data.side
        self.proxy_driver = app_ctx.proxy_driver
        self.price_service = app_ctx.price_service
        self.logger = app_ctx.logger
        self.map_mng = map_mng
        self.trading_info = trading_info
        self.app_ctx = app_ctx

        self.action_service = ActionService(
            app_ctx=app_ctx,
            state_store=state_store,
            trading_info=trading_info,
        )

        # Модуль проверки выхода на безубыток (для cross exit)
        self.breakeven_checker = BreakevenChecker(
            fee_taker=self.trading_info.fee_taker,
            side=self.side,
        )

        self.partial_exit_cross = PartialExitCross(
            state_store=self.state_store,
            price_service=self.price_service,
            side=self.side,
            symbol=self.symbol,
            breakeven_checker=self.breakeven_checker,
        )

        self.ha_exit = HAExit(
            state_store=self.state_store,
            map_mng=self.map_mng,
            proxy_driver=self.proxy_driver,
            price_service=self.price_service,
            side=self.side,
            symbol=self.symbol,
        )

        self.entry_manager = EntryMng(
            state_store=self.state_store,
            map_mng=self.map_mng,
            app_ctx=app_ctx,
            trading_info=self.trading_info,
            action_service=self.action_service,
        )

        self.action_guard = ActionGuard(
            proxy_driver=self.proxy_driver,
            symbol=self.symbol,
            side=self.side,
            logger=self.logger,
            telegram=app_ctx.telegram,
            state_store=self.state_store,
        )

        self.status_line = StatusLine(side=self.side)

        self._log_parameters()

    def _log_parameters(self) -> None:
        data = self.state_store.data
        params = (
            f"Symbol: {data.symbol}\n"
            f"Side: {data.side}\n"
            f"Strategy: {data.strategy}\n"
            f"Min profit: {data.min_profit_pct}\n"
            f"Exit Guard Enabled: {data.exit_guard_enabled}\n"
            f"Sleep interval: {data.sleep_interval}\n"
        )
        self.app_ctx.logger.info(params)

    def resolve(
        self,
    ) -> ResolveResult:
        # Проверяем, разрешено ли закрытие
        guard_result = self.is_exit_allowed()

        # Запускаем стратегию; guard ограничивает только выход
        (
            exec_result,
            entry_check_result,
            ha_exit_details,
        ) = self._resolve_action(
            allow_exit=guard_result.allowed,
        )

        if exec_result is not None:
            executed = exec_result.executed
        else:
            executed = False

        status = self._get_status_line(
            entry_check_result=entry_check_result,
            ha_exit_details=ha_exit_details,
            guard_result=guard_result,
        )

        return ResolveResult(
            executed=executed,
            status=status,
        )

    def _execute_close(
        self,
        entry,
        reason: str,
        details: ActionDetails | None = None,
    ) -> ExecutionResult:
        action_command = ActionCommand(
                action=Action.CLOSE,
                symbol=self.symbol,
                levels=[entry],
                side=get_inverse_side(self.side),
                qty=entry.qty,
                reason=reason,
                details=details,
            )

        return self.action_service.process_action(
            action_command,
            exit_type=ExitType.ACTIVE,
        )

    def _resolve_exit_cross(
        self,
    ) -> ExecutionResult | None:
        should_exit, entry, cross_exit_details = self.partial_exit_cross.check()

        if not should_exit:
            return None

        return self._execute_close(
            entry,
            reason="cross",
            details=ActionDetails(cross_exit=cross_exit_details),
        )

    def _resolve_ha_exit(
        self,
    ) -> tuple[ExecutionResult | None, HAExitDetails | None]:
        should_exit, entry, ha_exit_details = self.ha_exit.check()

        if not should_exit:
            return None, ha_exit_details

        # Закрываем уровень. REARM не выполняется.
        exec_result = self._execute_close(
            entry,
            reason="ha_exit",
        )

        return exec_result, ha_exit_details

    def _resolve_action(
        self,
        allow_exit: bool = True,
    ) -> tuple[
        ExecutionResult | None,
        EntryCheckResult | None,
        HAExitDetails | None,
    ]:
        ha_exit_details = None

        # Проверка выхода
        if allow_exit:
            # Выход по пересечению предыдущего уровня
            cross_exec_result = self._resolve_exit_cross()
            if cross_exec_result is not None:
                return cross_exec_result, None, None

            # Выход по обратному пробою HA
            ha_exec_result, ha_exit_details = self._resolve_ha_exit()
            if ha_exec_result is not None:
                return ha_exec_result, None, ha_exit_details

        # Проверка на вход
        exec_result, entry_check_result = self.entry_manager.resolve()

        return exec_result, entry_check_result, ha_exit_details

    def _get_status_line(
        self,
        entry_check_result: EntryCheckResult | None = None,
        ha_exit_details: HAExitDetails | None = None,
        guard_result: GuardResult | None = None,
    ):
        ticker = self.proxy_driver.get_ticker(self.symbol)

        return self.status_line.build(
            bid=float(ticker["bid"]),
            ask=float(ticker["ask"]),
            entry_check_result=entry_check_result,
            ha_exit_details=ha_exit_details,
            guard_result=guard_result,
        )

    def is_exit_allowed(self) -> GuardResult:
        """
        Проверяет, можно ли закрывать уровни сейчас.
        """
        if not self.state_store.data.exit_guard_enabled:
            return GuardResult(
                allowed=True,
            )

        return self.action_guard.is_allowed()
