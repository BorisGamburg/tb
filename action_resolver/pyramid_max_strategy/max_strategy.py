"""pyramid_max: пирамида на импульсе. Спецификация: «pyramid_max
спецификация стратегии.md» в корне репозитория.

Один запуск = одна пирамида: после полного закрытия стека (TP, разворот,
BE) стратегия ставит finished, и бот штатно завершается.
"""
from action_resolver.base_strategy import BaseStrategy
from action_processor.action_service import ActionService
from action_resolver.resolve_result import ResolveResult
from action_resolver.pyramid_2_strategy.pyramid_mode_resolver import (
    PyramidModeResolver,
)
from action_resolver.pyramid_2_strategy.pyr_be_close import PyrBeClose
from action_resolver.pyramid_2_strategy.pyr_qty_calculator import (
    PyrQtyCalculator,
)
from action_resolver.pyramid_2_strategy.pyramid_strategy import (
    StackLimitExceededError,
)
from common.recovery.recovery_mode import RecoveryMode
from common.unwind.unwinder import Unwinder
from action_resolver.pyramid_max_strategy.max_market import (
    MaxMarket,
    get_base_level,
)
from action_resolver.pyramid_max_strategy.max_base_signal import MaxBaseSignal
from action_resolver.pyramid_max_strategy.max_base_opener import MaxBaseOpener
from action_resolver.pyramid_max_strategy.max_extension_open import (
    MaxExtensionOpen,
)
from action_resolver.pyramid_max_strategy.max_collapse import MaxCollapse
from action_resolver.pyramid_max_strategy.max_exits import (
    MaxReversal,
    MaxStackCloser,
    MaxTakeProfit,
    MaxTwoLevelDistance,
)
from action_resolver.pyramid_max_strategy.max_modes import (
    MaxEmptyMode,
    MaxProfitMode,
)


# Минут: на старших ТФ HA-свеча может долго оставаться «не того» цвета
TREND_TF_WARN_ABOVE = 15


class PyramidMaxStrategy(BaseStrategy):

    def __init__(self, state_store, app_ctx, trading_info):
        super().__init__()

        self.state_store = state_store
        self.app_ctx = app_ctx
        self.trading_info = trading_info
        data = state_store.data

        self.action_service = ActionService(
            app_ctx=app_ctx,
            state_store=state_store,
            trading_info=trading_info,
        )
        self.unwinder = Unwinder(
            action_service=self.action_service,
            trading_info=trading_info,
            logger=app_ctx.logger,
        )
        self.qty_calculator = PyrQtyCalculator(
            proxy_driver=app_ctx.proxy_driver,
            symbol=data.symbol,
            qty_pct=float(data.open_qty_pct),
            trading_info=trading_info,
        )
        self.market = MaxMarket(state_store, app_ctx)

        # Base: один opener на EMPTY и RECOVERY (лесенка recovery_tf)
        self.base_signal = MaxBaseSignal(
            proxy_driver=app_ctx.proxy_driver,
            symbol=data.symbol,
            tf_set=data.recovery_tf,
        )
        self.base_opener = MaxBaseOpener(
            state_store=state_store,
            app_ctx=app_ctx,
            action_service=self.action_service,
            ha_signal=self.base_signal,
            tf_set=data.recovery_tf,
        )

        self.empty_mode = MaxEmptyMode(
            state_store=state_store,
            app_ctx=app_ctx,
            base_opener=self.base_opener,
            get_qty=self.get_qty,
        )

        closer = MaxStackCloser(state_store, app_ctx, self.unwinder)
        self.distance = MaxTwoLevelDistance(state_store, self.market)
        self.extension_open = MaxExtensionOpen(
            state_store=state_store,
            app_ctx=app_ctx,
            action_service=self.action_service,
            market=self.market,
            get_qty=self.get_qty,
        )
        self.collapse = MaxCollapse(
            state_store=state_store,
            app_ctx=app_ctx,
            trading_info=trading_info,
            action_service=self.action_service,
            unwinder=self.unwinder,
        )
        self.take_profit = MaxTakeProfit(
            state_store, app_ctx, self.market, closer
        )
        self.profit_mode = MaxProfitMode(
            state_store=state_store,
            app_ctx=app_ctx,
            take_profit=self.take_profit,
            reversal=MaxReversal(
                state_store, app_ctx, trading_info, self.market, closer
            ),
            be_close=PyrBeClose(
                state_store=state_store,
                app_ctx=app_ctx,
                trading_info=trading_info,
                unwinder=self.unwinder,
                be_close_buffer_pct=data.be_close_buffer_pct,
                check_distance=self.distance.check,
            ),
            collapse=self.collapse,
            extension_open=self.extension_open,
        )

        # RECOVERY из pyramid_2 без изменений; дистанция - open_step_pct
        self.recovery_mode = RecoveryMode(
            state_store=state_store,
            app_ctx=app_ctx,
            trading_info=trading_info,
            action_service=self.action_service,
            unwinder=self.unwinder,
            ha_opener=self.base_opener,
            get_qty=self.get_qty,
            step_ratio=float(data.open_step_pct) / 100,
        )

        self._log_parameters()
        self._warn_parameters()

    def get_qty(self) -> float:
        _, qty = self.qty_calculator.calculate()
        return qty

    # ------------------------------------------------------------------

    def resolve(self) -> ResolveResult:
        data = self.state_store.data
        self.market.begin_tick()

        current_price = float(
            self.app_ctx.price_service.get_market_close_price(
                symbol=data.symbol,
                side=data.side,
            )
        )

        # Аварийная защита от ликвидации: до любой другой логики.
        self._check_stack_limit(current_price)

        had_levels = bool(data.stack.entries)

        mode = PyramidModeResolver.resolve(
            side=data.side,
            current_price=current_price,
            stack_mng=self.state_store.stack_mng,
            fee_taker=self.trading_info.fee_taker,
        )

        if mode == PyramidModeResolver.EMPTY_MODE:
            result = self.empty_mode.resolve()
        elif mode == PyramidModeResolver.PROFIT_MODE:
            result = self.profit_mode.resolve()
        elif mode == PyramidModeResolver.RECOVERY_MODE:
            wait = self._recovery_wait(current_price)
            result = wait if wait is not None else self.recovery_mode.resolve()
        else:
            raise ValueError(f"Unsupported Pyramid mode: {mode}")

        # Стек был и полностью закрыт -> пирамида завершена, бот штатно
        # останавливается (ActionProcessor.run проверяет finished).
        if had_levels and not data.stack.entries:
            self.finished = True
            data.stack_tf = None
            data.tp_anchor = None
            self.state_store.save()
            self.app_ctx.logger.info(
                f"[FINISHED] стек закрыт полностью | {result.status}"
            )

        return ResolveResult(
            executed=result.executed,
            status=self._build_status_line(mode, current_price, result.status),
        )

    def _check_stack_limit(self, current_price: float) -> None:
        """Стоимость стека больше max_stack_pct от баланса -> исключение
        (как в pyramid_2): лог, Telegram, остановка бота."""
        data = self.state_store.data
        entries = data.stack.entries
        if not entries:
            return

        stack_qty = sum(lv.qty for lv in entries)
        stack_value = stack_qty * current_price
        balance = self.app_ctx.proxy_driver.get_balance()
        stack_pct = stack_value / balance * 100 if balance > 0 else float("inf")

        if stack_pct > data.max_stack_pct:
            raise StackLimitExceededError(
                f"АВАРИЯ: стек превысил лимит. "
                f"{data.symbol} {data.side} | "
                f"стек {stack_pct:.1f}% > лимит {data.max_stack_pct}% "
                f"от баланса | уровней: {len(entries)}, qty: {stack_qty}, "
                f"стоимость: {stack_value:.2f} USDT, баланс: {balance:.2f} "
                f"USDT, цена: {current_price}. Бот остановлен. Лимитные "
                f"ордера на бирже не отменены - проверьте вручную."
            )

    def _recovery_wait(self, current_price: float) -> ResolveResult | None:
        """Как в pyramid_2: цена выше Base и ровно два слишком близких
        уровня -> Recovery не запускаем. Дистанция - в текущих шагах."""
        data = self.state_store.data
        base_price = get_base_level(data.stack.entries, data.side).price

        if data.side == "Buy":
            above_base = current_price > base_price
        else:
            above_base = current_price < base_price

        if not above_base:
            return None

        return self.distance.check()

    # ------------------------------------------------------------------

    def _build_status_line(
        self,
        mode: str,
        current_price: float,
        mode_status: str,
    ) -> str:
        data = self.state_store.data
        ticker = self.app_ctx.proxy_driver.get_ticker(data.symbol)
        status = f"BID/ASK: {ticker['bid']:.6f} — {ticker['ask']:.6f} | "

        if mode == PyramidModeResolver.EMPTY_MODE:
            status += "MODE: ⚪ EMPTY | "
            status += f"HA({data.recovery_tf.tf}) "
            status += f"BB({data.recovery_tf.bb:g}) | "
            return (status + mode_status).rstrip(" |")

        if mode == PyramidModeResolver.PROFIT_MODE:
            status += "MODE: 🟢 PROFIT | "
        else:
            status += "MODE: 🔴 RECOVERY | "

        stack_be = self.state_store.stack_mng.calculate_break_even_price(
            data.side,
            self.trading_info.fee_taker,
        )
        if stack_be is not None:
            if data.side == "Buy":
                buffer_pct = (current_price - stack_be) / current_price * 100
            else:
                buffer_pct = (stack_be - current_price) / current_price * 100
            status += f"BE: {stack_be:.6f} ({buffer_pct:+.2f}%) | "

        status += f"LEVELS: {len(data.stack.entries)} | "

        if data.stack.entries:
            status += f"TF: {self.market.get_stack_tf()} | "
            if mode == PyramidModeResolver.PROFIT_MODE:
                tp_price = self.market.get_tp_price()
                if tp_price is not None:
                    status += f"TP: {tp_price:.6f} | "
                collapse_at = self.collapse.get_trigger_price()
                if collapse_at is not None:
                    status += f"COLLAPSE AT: {collapse_at:.6f} | "

        return (status + mode_status).rstrip(" |")

    def _log_parameters(self) -> None:
        data = self.state_store.data
        steps = ", ".join(
            f"{step.tf}(bb={step.bb:g})" for step in data.recovery_tf.steps
        )
        self.app_ctx.logger.info(
            f"ЗАГРУЖЕННЫЕ ПАРАМЕТРЫ\n"
            f"Symbol: {data.symbol}\n"
            f"Side: {data.side}\n"
            f"Strategy: {data.strategy}\n"
            f"Recovery TF: {steps} | текущая: {data.recovery_tf.tf}\n"
            f"Open qty: {data.open_qty_pct}% of balance\n"
            f"Recovery step: {data.open_step_pct}%\n"
            f"ATR period: {data.atr_period}\n"
            f"Step: {data.step_atr_mult} ATR\n"
            f"TP: {data.tp_atr_mult} ATR от якоря\n"
            f"Build trend TF: {data.build_trend_tf}\n"
            f"Collapse buffer: {data.collapse_buffer_pct}%\n"
            f"BE close buffer: {data.be_close_buffer_pct}%\n"
            f"Min close steps: {data.min_close_steps}\n"
            f"Min pnl: {data.min_pnl}\n"
            f"Max stack: {data.max_stack_pct}% of balance\n"
            f"Stack TF: {data.stack_tf} | TP anchor: {data.tp_anchor}\n"
            f"Sleep interval: {data.sleep_interval}\n"
        )

    def _warn_parameters(self) -> None:
        data = self.state_store.data
        logger = self.app_ctx.logger

        if data.min_close_steps <= 1:
            logger.warning(
                f"⚠️ min_close_steps={data.min_close_steps} <= 1: два "
                f"уровня на обычном шаге будут закрываться по BE, и стек "
                f"может закрыться сразу после открытия второго уровня"
            )

        if int(data.build_trend_tf) > TREND_TF_WARN_ABOVE:
            logger.warning(
                f"⚠️ build_trend_tf={data.build_trend_tf}: на таймфреймах "
                f"больше {TREND_TF_WARN_ABOVE} минут HA-свеча может долго "
                f"оставаться «не того» цвета, и расширения будут сильно "
                f"задерживаться"
            )

        if data.be_close_buffer_pct <= data.collapse_buffer_pct:
            logger.warning(
                f"⚠️ be_close_buffer_pct={data.be_close_buffer_pct}% не "
                f"больше collapse_buffer_pct={data.collapse_buffer_pct}%: "
                f"по спецификации полоса стека шире полосы пары"
            )
