import time
from dataclasses import dataclass
from math import ceil

from action_resolver.hedge_3_strategy.hedge_mode_selector import (
    HedgeProtectCheck,
    HedgeMode,
)
from action_resolver.hedge_3_strategy.build_mng import (
    calc_hedge_qty,
    check_build,
    BuildResult,
)
from action_resolver.hedge_3_strategy.hedge_regulator import (
    RegAction,
    decide,
)
from action_resolver.hedge_3_strategy.hedge_unwind import (
    HoldResult,
    UnwindResult,
    find_unwind_qty,
    SCHEME_B_MIN_PNL,
    SCHEME_B_MIN_STACK_PCT,
    SCHEME_B_PROFIT_ORDER,
    SCHEME_B_TARGET_PCT,
    SCHEME_B_TRIGGER_PCT,
)
from action_resolver.hedge_3_strategy.hedge_status import HedgeStatus
from action_resolver.hedge_3_strategy.protect_calc import (
    calc_breakeven,
    calc_side_result,
)
from action_resolver.hedge_3_strategy.position_info import (
    PositionInfo,
)
from action_processor.bootstrap import AppContext
from common.ha_trend_checker import HATrendChecker
from common.unwind.unwind_advisor import UnwindAdvisor, UnwindConfig



@dataclass
class HedgeContext:
    work_price: float
    bid: float
    ask: float
    prev_work_price: float | None
    hedge_position: PositionInfo
    main_position: PositionInfo
    main_unrealised_pnl: float      # по средней цене Bybit - только для сравнения
    main_cash: float                # кэшфлоу основной стороны (proxy)
    main_cf_qty: float              # объём основной по исполнениям (proxy)
    main_result: float              # реальный результат основной: прибыль > 0
    main_breakeven: float | None    # реальная цена безубытка основной
    hedge_cash: float               # кэшфлоу всей хеджевой стороны (proxy)
    hedge_cf_qty: float             # объём всей хеджевой стороны (все боты)
    hedge_result: float             # результат хеджевой стороны: прибыль > 0
    symbol_result: float            # итог по символу: основная + хеджевая
    cashflow_wait: bool             # кэшфлоу ещё не учёл своё исполнение
    entries: list
    hedge_qty_ratio: float
    hedge_step_ratio: float
    profit_tolerance_ratio: float
    loss_tolerance_ratio: float

class HedgeModeMng:
    def __init__(
        self,
        app_ctx: AppContext,
        state_store,
        trading_info,
        unwinder,
    ):
        self.unwinder = unwinder
        self.state_store = state_store
        self.proxy_driver = app_ctx.proxy_driver
        self.trading_info = trading_info
        self.symbol = state_store.data.symbol
        self.hedge_side = state_store.data.side
        self.main_side = "Sell" if self.hedge_side == "Buy" else "Buy"
        self.hedge_step_ratio = state_store.data.hedge_step_pct / 100
        self.profit_tolerance_ratio = state_store.data.profit_tolerance_pct / 100
        self.loss_tolerance_ratio = state_store.data.loss_tolerance_pct / 100
        self.hedge_qty_ratio = state_store.data.hedge_qty_pct / 100
        self.protect_max_loss_ratio = state_store.data.protect_max_loss_pct / 100
        self.cashflow_since = state_store.data.cashflow_since.isoformat()
        self.logger = app_ctx.logger
        self.prev_work_price: float | None = None
        # Последние суммы со status ok по сторонам
        self._last_cashflow: dict[str, dict] = {}

        # Ожидание, пока кэшфлоу хеджевой стороны учтёт своё исполнение
        self._own_qty_prev: float | None = None      # свой стек на прошлом цикле
        self._hedge_cf_qty_prev: float | None = None  # кэшфлоу хеджа на прошлом цикле
        self._cf_wait_baseline: float | None = None  # qty кэшфлоу до исполнения
        self._cf_wait_started: float | None = None

        # Фильтр тренда на достройку: цвет текущей HA-свечи
        self.build_trend_tf = state_store.data.build_trend_tf
        self.build_trend_color = "green" if self.hedge_side == "Buy" else "red"
        self.ha_trend = HATrendChecker(
            proxy_driver=self.proxy_driver,
            symbol=self.symbol,
            side=self.hedge_side,
        )
        if int(self.build_trend_tf) > self.TREND_TF_WARN_ABOVE:
            self.logger.warning(
                f"⚠️ build_trend_tf={self.build_trend_tf}: на таймфреймах больше "
                f"{self.TREND_TF_WARN_ABOVE} минут HA-свеча может долго оставаться "
                f"«не того» цвета, и достройка хеджа будет сильно задерживаться")

        self.unwind_advisor = UnwindAdvisor(
            proxy_driver=self.proxy_driver,
            trading_info=trading_info,
        )

        self.protect_check = HedgeProtectCheck(
            hedge_side=self.hedge_side,
            max_loss_ratio=self.protect_max_loss_ratio,
            get_balance=self.proxy_driver.get_balance,
        )

        # Кэшфлоу обеих сторон: при первом вызове proxy загружает историю.
        # Делаем это здесь, при инициализации, чтобы в рабочем цикле
        # загрузки уже не было.
        self._init_cashflow(self.main_side, "основной")
        self._init_cashflow(self.hedge_side, "хеджевой")

    # --- Кэшфлоу сторон символа (proxy.get_side_cashflow) --------------------

    MISMATCH_STOP_RATIO = 0.05     # расхождение * цена >= 5% лимита -> остановка
    TREND_TF_WARN_ABOVE = 15       # минут: старше - предупреждение при запуске
    CF_WAIT_WARN_AFTER = 60.0      # сек: кэшфлоу так и не учёл своё исполнение
    QTY_EPS = 1e-9

    def _request_cashflow(self, side: str) -> dict:
        return self.proxy_driver.get_side_cashflow(
            self.symbol, side, self.cashflow_since)

    def _init_cashflow(self, side: str, name: str):
        self.logger.info(
            f"Загружаю историю {name} стороны {self.symbol} {side} "
            f"с {self.cashflow_since} (proxy)...")
        start = time.time()
        cf = self._request_cashflow(side)
        status = cf.get("status")
        if status != "ok":
            raise RuntimeError(
                f"Кэшфлоу {name} стороны {self.symbol} {side} "
                f"с {self.cashflow_since}: status={status}: {cf.get('message')}")
        self._last_cashflow[side] = cf
        self.logger.info(
            f"История {name} стороны загружена за {time.time() - start:.1f} с: "
            f"объём {cf['qty']} (на бирже {cf['exchange_qty']}), "
            f"cash {cf['cash']:+.4f} (сделки {cf['trades_cash']:+.4f}, "
            f"комиссии {cf['fees']:+.4f}, funding {cf['funding']:+.4f})")

    def _get_cashflow(
        self,
        side: str,
        price: float,
        tolerate_mismatch: bool = False,
    ) -> dict:
        """Суммы стороны для этого цикла.

        ok       - свежие суммы;
        mismatch - объём по исполнениям не совпал с биржей. При
                   tolerate_mismatch (ждём своё исполнение) - суммы proxy
                   без проверки. Иначе: если ошибка (|qty_diff| * цена) >= 5%
                   лимита - исключение, иначе предупреждение и суммы, которые
                   отдал proxy (последние правильные);
        error    - исключение.
        """
        cf = self._request_cashflow(side)
        status = cf.get("status")
        if status == "ok":
            self._last_cashflow[side] = cf
            return cf
        if status == "mismatch":
            if tolerate_mismatch:
                return cf
            error_usd = abs(cf.get("qty_diff", 0.0)) * price
            limit = self.protect_check.loss_limit()
            if error_usd >= self.MISMATCH_STOP_RATIO * limit:
                raise RuntimeError(
                    f"Кэшфлоу {self.symbol} {side}: большое расхождение "
                    f"объёма ({cf.get('message')}), ошибка ~{error_usd:.2f}$ "
                    f">= {self.MISMATCH_STOP_RATIO:.0%} лимита {limit:.2f}$")
            self.logger.warning(
                f"⚠️ Кэшфлоу {self.symbol} {side}: {cf.get('message')} "
                f"(ошибка ~{error_usd:.2f}$ < {self.MISMATCH_STOP_RATIO:.0%} лимита), "
                f"работаю на последних правильных суммах")
            return cf
        raise RuntimeError(
            f"Кэшфлоу {self.symbol} {side}: status={status}: "
            f"{cf.get('message')}")

    def _update_cf_wait(self, own_qty: float) -> None:
        """Своё исполнение (свой стек изменился с прошлого цикла) -> ждём,
        пока кэшфлоу хеджевой стороны его учтёт. Иначе регулятор увидит
        старый объём стороны и откроет/свернёт лишний уровень."""
        if (
            self._own_qty_prev is not None
            and abs(own_qty - self._own_qty_prev) > self.QTY_EPS
            and self._cf_wait_baseline is None
        ):
            self._cf_wait_baseline = self._hedge_cf_qty_prev
            self._cf_wait_started = time.time()
        self._own_qty_prev = own_qty

    def _cf_wait_done(self, cf: dict) -> bool:
        """Ожидание закончено: кэшфлоу совпадает с биржей и объём стороны
        изменился относительно объёма до исполнения. Через
        CF_WAIT_WARN_AFTER секунд - предупреждение и работаем дальше."""
        if self._cf_wait_baseline is None:
            return True

        in_sync = (
            cf.get("status") == "ok"
            and abs(cf["qty"] - cf["exchange_qty"]) <= self.QTY_EPS
        )
        changed = abs(cf["qty"] - self._cf_wait_baseline) > self.QTY_EPS
        if in_sync and changed:
            self._cf_wait_baseline = None
            self._cf_wait_started = None
            return True

        waited = time.time() - self._cf_wait_started
        if waited >= self.CF_WAIT_WARN_AFTER:
            self.logger.warning(
                f"⚠️ Кэшфлоу {self.symbol} {self.hedge_side}: за {waited:.0f} с "
                f"своё исполнение не учтено (объём {cf['qty']}, на бирже "
                f"{cf['exchange_qty']}, до исполнения {self._cf_wait_baseline}), "
                f"работаю дальше")
            self._cf_wait_baseline = None
            self._cf_wait_started = None
            return True

        return False

    def _load_context(self) -> HedgeContext:
        # Получаем рабочую цену:
        # Buy-хедж -> bid
        # Sell-хедж -> ask
        ticker = self.proxy_driver.get_ticker(self.symbol)

        if self.hedge_side == "Buy":
            work_price = float(ticker["bid"])
        else:
            work_price = float(ticker["ask"])        

        # Получаем данные по позициям
        hedge_position, main_position = self._get_positions_data()

        main_unrealised_pnl = self._calc_main_unrealised_pnl(
            ticker,
            main_position,
        )

        # Реальный результат обеих сторон по кэшфлоу из proxy
        bid, ask = float(ticker["bid"]), float(ticker["ask"])
        main_close = ask if self.main_side == "Sell" else bid
        hedge_close = bid if self.hedge_side == "Buy" else ask

        cf = self._get_cashflow(self.main_side, main_close)
        main_result = calc_side_result(
            self.main_side, cf["cash"], cf["qty"], bid, ask)
        main_breakeven = calc_breakeven(self.main_side, cf["cash"], cf["qty"])

        # Основная позиция по кэшфлоу (объём), средняя цена - с биржи
        # (только для сравнения с картинкой Bybit)
        main_position = PositionInfo(
            side=self.main_side,
            qty=cf["qty"],
            entry_price=main_position.entry_price,
        )

        self._update_cf_wait(hedge_position.qty)
        hcf = self._get_cashflow(
            self.hedge_side,
            hedge_close,
            tolerate_mismatch=self._cf_wait_baseline is not None,
        )
        cashflow_wait = not self._cf_wait_done(hcf)
        self._hedge_cf_qty_prev = hcf["qty"]
        hedge_result = calc_side_result(
            self.hedge_side, hcf["cash"], hcf["qty"], bid, ask)

        # Формируем HedgeContext
        ctx = HedgeContext(
            work_price=work_price,
            bid=float(ticker["bid"]),
            ask=float(ticker["ask"]),
            prev_work_price=self.prev_work_price,
            hedge_position=hedge_position,
            main_position=main_position,
            main_unrealised_pnl=main_unrealised_pnl,
            main_cash=cf["cash"],
            main_cf_qty=cf["qty"],
            main_result=main_result,
            main_breakeven=main_breakeven,
            hedge_cash=hcf["cash"],
            hedge_cf_qty=hcf["qty"],
            hedge_result=hedge_result,
            symbol_result=main_result + hedge_result,
            cashflow_wait=cashflow_wait,
            entries=self.state_store.stack_mng.data.entries,
            hedge_qty_ratio=self.hedge_qty_ratio,
            hedge_step_ratio=self.hedge_step_ratio,
            profit_tolerance_ratio=self.profit_tolerance_ratio,
            loss_tolerance_ratio=self.loss_tolerance_ratio,
        ) 

        # Запоминаем предыдущую цену
        self.prev_work_price = work_price

        # Возвращаем контекст
        return ctx

    def check(self):
        # Собираем данные для бизнес-логики
        ctx = self._load_context()

        # Выполняем бизнес-логику
        return self._check_with_context(ctx)
    
    def _check_with_context(
        self,
        ctx: HedgeContext,
    ):
        # Схема A: основная позиция есть и в реальном убытке (по кэшфлоу,
        # а не по картинке Bybit).
        # Иначе (основная в плюсе или её нет) - схема B (хвосты, как в
        # пирамиде 2).
        if ctx.main_position.qty > 0 and ctx.main_result < 0:
            return self._check_scheme_a(ctx)
        return self._check_scheme_b(ctx)

    def _check_scheme_a(self, ctx: HedgeContext):
        # Защита - по всей хеджевой стороне (все боты), действуем - своим стеком
        main_qty = ctx.main_position.qty
        hedge_qty = ctx.hedge_cf_qty
        own_qty = ctx.hedge_position.qty

        cur_ratio, req_ratio = self.protect_check.get_ratios(
            main_qty=main_qty,
            hedge_qty=hedge_qty,
            net_loss=-ctx.symbol_result,
        )

        # Шаг регулятора: один хедж-уровень (hedge_qty_pct от основной)
        step_qty = calc_hedge_qty(
            main_qty=main_qty,
            hedge_qty_ratio=ctx.hedge_qty_ratio,
            trading_info=self.trading_info,
        )
        decision = decide(main_qty, hedge_qty, req_ratio, step_qty)

        unwind_wait = False
        unwind_no_own = False
        trend_blocked = False
        trend_color = None
        if ctx.cashflow_wait:
            # Кэшфлоу ещё не учёл своё исполнение: решение не принимаем
            mode = HedgeMode.HOLD
            result = HoldResult()
        elif decision.action == RegAction.UNWIND and own_qty <= self.QTY_EPS:
            # Перезащита, но своих уровней нет: сворачивать нечего
            mode = HedgeMode.HOLD
            result = HoldResult()
            unwind_no_own = True
        elif decision.action == RegAction.BUILD:
            mode = HedgeMode.BUILD
            result = check_build(
                work_price=ctx.work_price,
                entries=ctx.entries,
                hedge_step_ratio=ctx.hedge_step_ratio,
                main_pos_size=main_qty,
                hedge_pos_size=hedge_qty,
                hedge_qty_ratio=ctx.hedge_qty_ratio,
                hedge_side=self.hedge_side,
                trading_info=self.trading_info,
            )
            # Фильтр тренда: цвет свечи спрашиваем, только если уровень
            # действительно можно поставить (дистанция и объём в порядке).
            if result.allowed:
                trend_color = self.ha_trend.get_color(self.build_trend_tf)
                if trend_color != self.build_trend_color:
                    trend_blocked = True
                    result = BuildResult(
                        allowed=False,
                        side=result.side,
                        qty=result.qty,
                        distance_allowed=result.distance_allowed,
                    )
        elif decision.action == RegAction.UNWIND:
            mode = HedgeMode.UNWIND
            # Сворачиваем только свои уровни: не больше своего стека
            own_steps = ceil(own_qty / decision.step_qty - 1e-9)
            result = find_unwind_qty(
                unwinder=self.unwinder,
                levels=ctx.entries,
                side=self.hedge_side,
                steps=min(decision.steps, own_steps),
                step_qty=decision.step_qty,
                price=ctx.work_price,
            )
            unwind_wait = result.wait
        else:
            mode = HedgeMode.HOLD
            result = HoldResult()

        status = HedgeStatus(
            bid=ctx.bid,
            ask=ctx.ask,
            protection_current=cur_ratio,
            protection_required=req_ratio,
            pnl=ctx.main_result,
            bybit_pnl=ctx.main_unrealised_pnl,
            breakeven=ctx.main_breakeven,
            mode=mode,
            zone_low=decision.zone_low,
            zone_high=decision.zone_high,
            unwind_wait=unwind_wait,
            trend_blocked=trend_blocked,
            trend_color=trend_color,
            scheme="A",
            hedge_side_qty=hedge_qty,
            own_hedge_qty=own_qty,
            hedge_pnl=ctx.hedge_result,
            symbol_pnl=ctx.symbol_result,
            cashflow_wait=ctx.cashflow_wait,
            unwind_no_own=unwind_no_own,
        )
        return result, status

    def _check_scheme_b(self, ctx: HedgeContext):
        """Схема B: основная позиция в плюсе или её нет. Хвосты хеджа
        сворачиваем по L/P тем же советчиком, что и в пирамиде 2."""
        main_qty = ctx.main_position.qty
        cur_ratio = ctx.hedge_cf_qty / main_qty if main_qty > 0 else 0.0

        config = UnwindConfig(
            symbol=self.symbol,
            side=self.hedge_side,
            trigger_pct=SCHEME_B_TRIGGER_PCT,
            target_pct=SCHEME_B_TARGET_PCT,
            min_pnl=SCHEME_B_MIN_PNL,
            min_stack_pct=SCHEME_B_MIN_STACK_PCT,
        )
        report = self.unwind_advisor.check(config, ctx.entries)

        if report is not None and report.qty_to_close > 0:
            mode = HedgeMode.UNWIND
            result = UnwindResult(
                found=True,
                qty=report.qty_to_close,
                price=report.price,
                steps=0,
                wait=False,
                min_pnl=SCHEME_B_MIN_PNL,
                profit_order=SCHEME_B_PROFIT_ORDER,
            )
        else:
            mode = HedgeMode.HOLD
            result = HoldResult()

        status = HedgeStatus(
            bid=ctx.bid,
            ask=ctx.ask,
            protection_current=cur_ratio,
            protection_required=0.0,
            pnl=ctx.main_result,
            bybit_pnl=ctx.main_unrealised_pnl,
            breakeven=ctx.main_breakeven,
            mode=mode,
            scheme="B",
            scheme_info=self._format_scheme_b(report),
            hedge_side_qty=ctx.hedge_cf_qty,
            own_hedge_qty=ctx.hedge_position.qty,
            hedge_pnl=ctx.hedge_result,
            symbol_pnl=ctx.symbol_result,
        )
        return result, status

    @staticmethod
    def _format_scheme_b(report) -> str:
        if report is None:
            return "STACK: empty"
        plan = report.plan
        ratio = "∞" if plan.ratio == float("inf") else f"{plan.ratio * 100:.1f}%"
        trigger = f"{SCHEME_B_TRIGGER_PCT:g}%"
        if report.stack_pct < SCHEME_B_MIN_STACK_PCT:
            return (
                f"STACK {report.stack_pct:.1f}% < "
                f"{SCHEME_B_MIN_STACK_PCT:g}% | L/P {ratio}"
            )
        if not plan.triggered:
            return f"L/P {ratio} ≤ {trigger} | L {plan.L:.4f} P {plan.P:.4f}"
        if not plan.pieces:
            return f"L/P {ratio} > {trigger} | donors don't cover"
        return f"L/P {ratio} > {trigger} | CLOSE {plan.total_qty:g}"

    def _get_positions_data(self):
        main_pos = self.proxy_driver.get_position(
            self.symbol,
            self.main_side,
        )

        main_qty = float(main_pos["size"])

        if main_qty < 0:
            raise Exception(
                f"Invalid main position qty: {main_qty}"
            )

        # Собственный стек Hedge 3: им хедж действует (открывает/сворачивает
        # свои уровни). Защита же измеряется по всей хеджевой стороне из
        # кэшфлоу (_load_context), включая позиции других ботов.
        hedge_position = self._get_hedge_position_from_stack()

        main_position = PositionInfo(
            side=self.main_side,
            qty=main_qty,
            entry_price=float(main_pos["entry_price"]),
        )

        return hedge_position, main_position

    def _get_hedge_position_from_stack(self) -> PositionInfo:
        """Хедж по собственному стеку:
          qty         - сумма qty уровней;
          entry_price - средневзвешенная цена уровней;
          fee         - комиссии открытия оставшихся объёмов уровней
                        (fee записан на initial_qty, при initial_qty = 0
                        - на qty, как в StackMng).
        """
        entries = self.state_store.stack_mng.data.entries
        qty = sum(e.qty for e in entries)
        entry_price = (
            sum(e.qty * e.price for e in entries) / qty
            if qty > 0 else 0.0
        )
        fee = sum(
            e.fee * e.qty / (e.initial_qty if e.initial_qty > 0 else e.qty)
            for e in entries
            if e.qty > 0
        )
        return PositionInfo(
            side=self.hedge_side,
            qty=qty,
            entry_price=entry_price,
            fee=fee,
        )

    def _calc_main_unrealised_pnl(
        self,
        ticker,
        main_position: PositionInfo,
    ) -> float:
        if self.main_side == "Buy":
            market_price = float(ticker["bid"])
            return (
                market_price - main_position.entry_price
            ) * main_position.qty

        market_price = float(ticker["ask"])
        return (
            main_position.entry_price - market_price
        ) * main_position.qty
