"""Денежный поток (кэшфлоу) позиции по исполнениям - для расчёта реального
убытка позиции, а не того, что показывает Bybit.

Запрос бота: get_side_cashflow(symbol, side, since)
  side  - "Sell" (шорт) или "Buy" (лонг), позиция в режиме двух позиций;
  since - дата начала счёта "YYYY-MM-DD", начало дня по UTC.

Ответ (числа - float):
  status        "ok" | "mismatch" | "error"
  message       текст при "error" / "mismatch"
  cash          = trades_cash + fees + funding
  trades_cash   продажи +, покупки -  (цена * объём)
  fees          комиссии (минус - заплачено)
  funding       funding (+ получено, - заплачено)
  qty           объём позиции по исполнениям, монет
  exchange_qty  объём позиции на бирже, монет
  qty_diff      qty - exchange_qty (0, если совпадает с точностью до полшага)
  updated_at    время последнего изменения сумм (unix, сек)

Результат позиции считает бот:
  шорт: cash - qty * ask        лонг: cash + qty * bid

Как работает:
  * при первом запросе по (символ, сторона, дата) proxy прямо в этом
    запросе загружает всю историю символа с даты через REST, сразу пишет
    её в базу (своим соединением, не через очередь) и только потом
    отвечает; одновременный второй запрос ждёт окончания этой загрузки
    (блокировка), повторной загрузки нет. Бот вызывает это с тайм-аутом
    10 минут и одной попыткой (см. ProxyDriver.get_side_cashflow);
  * новые исполнения из WebSocket прибавляются к суммам сразу;
  * учёт по паре execId + side: одно исполнение из REST, WebSocket и
    сверки считается ровно один раз, а обе стороны самосделки и funding
    лонга/шорта (один execId, разные side) - как разные записи;
  * плановая сверка через REST раз в ~15 минут (случайное отклонение),
    по каждому символу свой таймер;
  * сверка объёма с позицией на бирже: расхождение больше полшага
    дольше MISMATCH_GRACE секунд -> статус "mismatch" (отдаются последние
    правильные суммы), внеочередная сверка, через 2 минуты - Telegram;
  * символ, который никто не спрашивал 30 минут, убирается.

Отнесение исполнения к позиции (как в tools/calc_closed_lots.py):
  шорт: открытие Sell с closed_size = 0, закрытие Buy с closed_size > 0,
        funding с side = Sell;
  лонг: открытие Buy  с closed_size = 0, закрытие Sell с closed_size > 0,
        funding с side = Buy.
"""
import random
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

from prog.proxy_server.execution_recorder import (
    SIDE_IDX,
    PgExecutionWriter,
    linear_records,
    row_from_execution,
)

TRADE_TYPES = ("Trade", "AdlTrade", "BustTrade")

SIDES = {
    "Sell": {"open_side": "Sell", "close_side": "Buy", "funding_side": "Sell"},
    "Buy": {"open_side": "Buy", "close_side": "Sell", "funding_side": "Buy"},
}

MS_IN_DAY = 24 * 60 * 60 * 1000
REST_WINDOW_MS = 7 * MS_IN_DAY       # Bybit отдаёт исполнения окнами до 7 дней


def exec_key(rec: dict) -> str:
    """Уникальный ключ исполнения: execId + side (как в таблице bybit_executions).

    Один execId бывает у двух записей:
      * самосделка - наши ордера исполнились друг против друга (Buy и Sell);
      * funding лонга (Buy) и шорта (Sell).
    """
    return f"{rec.get('execId')}:{rec.get('side') or ''}"


def D(value) -> Decimal:
    if value is None or value == "":
        return Decimal(0)
    return Decimal(str(value))


def parse_since(since: str) -> datetime:
    """'YYYY-MM-DD' -> начало дня UTC."""
    try:
        day = datetime.strptime(since, "%Y-%m-%d")
    except (TypeError, ValueError):
        raise ValueError(f"Неверная дата начала счёта: {since!r}, нужен формат YYYY-MM-DD")
    day = day.replace(tzinfo=timezone.utc)
    if day > datetime.now(timezone.utc):
        raise ValueError(f"Дата начала счёта {since} в будущем")
    return day


@dataclass
class Contribution:
    """Вклад одного исполнения в позицию."""
    trades_cash: Decimal = Decimal(0)
    fees: Decimal = Decimal(0)
    funding: Decimal = Decimal(0)
    qty: Decimal = Decimal(0)


def contribution(rec: dict, side: str) -> Contribution | None:
    """Вклад исполнения Bybit (dict) в позицию side или None, если не её."""
    cfg = SIDES[side]
    exec_type = rec.get("execType") or ""
    exec_side = rec.get("side")
    fee = D(rec.get("execFee"))

    if exec_type == "Funding":
        if exec_side != cfg["funding_side"]:
            return None
        # execFee у Funding положительный, если заплатили
        return Contribution(funding=-fee)

    if exec_type not in TRADE_TYPES:
        return None

    closed = D(rec.get("closedSize"))
    if exec_side == cfg["open_side"] and closed == 0:
        qty_sign = 1
    elif exec_side == cfg["close_side"] and closed > 0:
        qty_sign = -1
    else:
        return None

    qty = D(rec.get("execQty"))
    value = D(rec.get("execPrice")) * qty
    cash = value if exec_side == "Sell" else -value
    return Contribution(trades_cash=cash, fees=-fee, qty=qty * qty_sign)


@dataclass
class SideState:
    """Суммы по одной позиции (символ, сторона, дата)."""
    symbol: str
    side: str
    since: str
    since_ms: int

    status: str = "new"           # new -> ok | error; ok <-> mismatch
    message: str = ""
    trades_cash: Decimal = Decimal(0)
    fees: Decimal = Decimal(0)
    funding: Decimal = Decimal(0)
    qty: Decimal = Decimal(0)
    updated_at: float = 0.0
    last_access: float = field(default_factory=time.time)
    error_at: float = 0.0

    counted: set = field(default_factory=set)       # учтённые ключи execId:side
    last_good: dict | None = None                   # последние согласованные суммы
    mismatch_since: float | None = None
    mismatch_alerted: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)
    # Загрузка истории: держится всё время загрузки, чтобы одновременный
    # запрос подождал её окончания, а не начал вторую. Отдельно от lock,
    # чтобы исполнения из WebSocket не ждали загрузку.
    load_lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, records) -> int:
        """Учесть исполнения (повторы по exec_id пропускаются). Вызывать под lock."""
        added = 0
        for rec in records:
            if not rec.get("execId"):
                continue
            key = exec_key(rec)
            if key in self.counted:
                continue
            if rec.get("symbol") != self.symbol:
                continue
            if int(rec.get("execTime", 0)) < self.since_ms:
                continue
            self.counted.add(key)
            c = contribution(rec, self.side)
            if c is None:
                continue
            self.trades_cash += c.trades_cash
            self.fees += c.fees
            self.funding += c.funding
            self.qty += c.qty
            added += 1
        if added:
            self.updated_at = time.time()
        return added

    def sums(self) -> dict:
        return {
            "cash": float(self.trades_cash + self.fees + self.funding),
            "trades_cash": float(self.trades_cash),
            "fees": float(self.fees),
            "funding": float(self.funding),
            "qty": float(self.qty),
            "updated_at": self.updated_at,
        }


class CashflowMng:
    RECONCILE_MIN = 12 * 60          # сек: плановая сверка раз в 12-18 минут
    RECONCILE_MAX = 18 * 60
    RECONCILE_OVERLAP_MS = 10 * 60 * 1000   # запас сверки назад, 10 минут
    MISMATCH_GRACE = 5.0             # сек: короткое расхождение - не ошибка
    MISMATCH_ALERT_AFTER = 120.0     # сек расхождения до сообщения в Telegram
    IDLE_TIMEOUT = 30 * 60           # сек без запросов - символ убирается
    ERROR_RETRY_AFTER = 60.0         # сек: после ошибки загрузки следующий запрос пробует снова
    LOOP_INTERVAL = 1.0

    def __init__(self, shared_proxy, recorder, position_service,
                 start_thread=True, writer=None):
        self.shared_proxy = shared_proxy
        self.logger = shared_proxy.logger
        self.driver = shared_proxy.exchange_driver
        self.recorder = recorder
        self.positions = position_service

        # Своё соединение с базой для синхронной записи истории: соединение
        # потока записи из WebSocket из другого потока использовать нельзя.
        if writer is None and recorder.enabled:
            writer = PgExecutionWriter(recorder.writer.dsn, recorder.writer.table)
        self.writer = writer
        self._db_lock = threading.Lock()   # одно соединение - одна запись за раз

        self._states: dict[tuple, SideState] = {}
        self._states_lock = threading.Lock()
        self._qty_steps: dict[str, Decimal] = {}

        # Сверки по символу: время следующей и с какого момента сверять
        self._next_reconcile: dict[str, float] = {}
        self._reconciled_until: dict[str, int] = {}
        self._urgent: set = set()
        self._sched_lock = threading.Lock()

        self._stop_event = threading.Event()
        recorder.add_listener(self.on_ws_executions)

        self._thread = None
        if start_thread:
            self._thread = threading.Thread(
                target=self._loop, name="CashflowMng", daemon=True)
            self._thread.start()

    # --- Запрос бота -----------------------------------------------------

    def get(self, symbol: str, side: str, since: str) -> dict:
        symbol = symbol.upper()
        if side not in SIDES:
            return {"status": "error", "message": f"Неверная сторона: {side!r}"}
        if not self.recorder.enabled:
            return {"status": "error",
                    "message": "PG_DSN не задана: запись исполнений в proxy отключена"}
        try:
            since_dt = parse_since(since)
        except ValueError as e:
            return {"status": "error", "message": str(e)}

        key = (symbol, side, since)
        with self._states_lock:
            state = self._states.get(key)
            if (state is not None and state.status == "error"
                    and time.time() - state.error_at > self.ERROR_RETRY_AFTER):
                state = None                 # повторная попытка загрузки
            if state is None:
                state = SideState(symbol=symbol, side=side, since=since,
                                  since_ms=int(since_dt.timestamp() * 1000))
                self._states[key] = state

        # Синхронная загрузка истории прямо в этом запросе. Второй запрос
        # по тому же ключу ждёт здесь окончания первой загрузки.
        with state.load_lock:
            if state.status == "new":
                self._initial_load(state)

        with state.lock:
            state.last_access = time.time()
            if state.status == "error":
                return {"status": "error", "message": state.message}
            return self._check_and_answer(state)

    def _check_and_answer(self, state: SideState) -> dict:
        """Сверка объёма с биржей и ответ. Вызывать под state.lock."""
        exchange_qty = D(self.positions.get_pos(state.symbol, state.side).get("size", 0))
        diff = state.qty - exchange_qty
        step = self._qty_step(state.symbol)
        now = time.time()

        if abs(diff) * 2 < step:             # меньше полшага - совпадает
            if state.mismatch_since is not None:
                self.logger.info(
                    f"✅ Cashflow {state.symbol} {state.side}: объём снова совпадает")
            state.mismatch_since = None
            state.mismatch_alerted = False
            state.status = "ok"
            state.message = ""
            state.last_good = state.sums()
            return {"status": "ok", "message": "", **state.last_good,
                    "exchange_qty": float(exchange_qty), "qty_diff": 0.0}

        if state.mismatch_since is None:
            state.mismatch_since = now
            self.logger.warning(
                f"⚠️ Cashflow {state.symbol} {state.side}: объём по исполнениям "
                f"{state.qty} != на бирже {exchange_qty} (разница {diff}), сверяю")
            self._request_reconcile(state.symbol)

        duration = now - state.mismatch_since
        if duration >= self.MISMATCH_ALERT_AFTER and not state.mismatch_alerted:
            state.mismatch_alerted = True
            self.shared_proxy.telegram_alert(
                f"cashflow_mismatch:{state.symbol}:{state.side}",
                f"⚠️ Proxy: {state.symbol} {state.side} объём по исполнениям "
                f"{state.qty} не совпадает с биржей {exchange_qty} уже "
                f"{int(duration)} с")

        sums = state.last_good or state.sums()
        if duration < self.MISMATCH_GRACE and state.last_good is not None:
            # Короткое расхождение (сделка ещё не дошла) - отдаём последние суммы
            return {"status": "ok", "message": "", **sums,
                    "exchange_qty": float(exchange_qty), "qty_diff": 0.0}

        state.status = "mismatch"
        state.message = (f"объём по исполнениям {state.qty} != на бирже "
                         f"{exchange_qty} ({int(duration)} с)")
        return {"status": "mismatch", "message": state.message, **sums,
                "exchange_qty": float(exchange_qty), "qty_diff": float(diff)}

    # --- Исполнения из WebSocket ----------------------------------------

    def on_ws_executions(self, records):
        with self._states_lock:
            states = [s for s in self._states.values()]
        for state in states:
            with state.lock:
                state.add(records)

    # --- REST --------------------------------------------------------------

    def _fetch_rest(self, symbol: str, start_ms: int, end_ms: int) -> list:
        """Все исполнения символа за [start_ms, end_ms]. Ошибка API - исключение."""
        result = []
        window_start = start_ms
        while window_start < end_ms:
            window_end = min(window_start + REST_WINDOW_MS, end_ms)
            cursor = None
            while True:
                def call(cursor=cursor, ws=window_start, we=window_end):
                    resp = self.driver.http_client.get_executions(
                        category="linear", symbol=symbol,
                        startTime=ws, endTime=we, limit=100, cursor=cursor)
                    if resp.get("retCode") != 0:
                        raise RuntimeError(f"get_executions: {resp.get('retMsg')}")
                    return resp
                resp = self.driver.retry_api_call(call)
                result += resp["result"]["list"]
                cursor = resp["result"].get("nextPageCursor")
                if not cursor:
                    break
            window_start = window_end + 1
        return result

    def _write_db(self, records) -> int:
        """Синхронная запись исполнений в базу. Ошибка - исключение."""
        rows = [row_from_execution(rec) for rec in linear_records(records)]
        # одно исполнение может прийти дважды - ключ (exec_id, side)
        rows = list({(r[0], r[SIDE_IDX]): r for r in rows}.values())
        with self._db_lock:
            return len(self.writer.insert(rows))

    def _initial_load(self, state: SideState):
        """Загрузка истории с даты. Вызывать под state.load_lock."""
        start = time.time()
        self.logger.info(
            f"📒 Cashflow: {state.symbol} {state.side} с {state.since} - загружаю историю")
        try:
            now_ms = int(time.time() * 1000)
            try:
                records = self._fetch_rest(state.symbol, state.since_ms, now_ms)
            except Exception as e:
                raise RuntimeError(f"Bybit REST: {e}")
            try:
                inserted = self._write_db(records)
            except Exception as e:
                raise RuntimeError(f"запись в базу: {e}")
            with state.lock:
                state.add(records)
                if state.qty < 0:
                    raise ValueError(
                        f"закрытий больше, чем открытий (объём {state.qty}): "
                        f"на дату {state.since} позиция не была нулевой")
                state.status = "ok"
                state.updated_at = time.time()
            with self._sched_lock:
                self._reconciled_until.setdefault(state.symbol, now_ms)
                self._next_reconcile.setdefault(state.symbol, self._next_time())
            self.logger.info(
                f"✅ Cashflow {state.symbol} {state.side} с {state.since}: "
                f"загружено {len(records)} исполнений (новых в базе {inserted}), "
                f"объём {state.qty}, {time.time() - start:.1f} с")
        except Exception as e:
            with state.lock:
                state.status = "error"
                state.error_at = time.time()
                state.message = f"загрузка истории не удалась: {e}"
            self.logger.error(f"❌ Cashflow {state.symbol} {state.side}: {state.message}")

    def _next_time(self) -> float:
        return time.time() + random.uniform(self.RECONCILE_MIN, self.RECONCILE_MAX)

    def _request_reconcile(self, symbol: str):
        with self._sched_lock:
            self._urgent.add(symbol)

    def _reconcile(self, symbol: str):
        with self._sched_lock:
            start_ms = self._reconciled_until.get(symbol)
        if start_ms is None:
            return
        now_ms = int(time.time() * 1000)
        records = self._fetch_rest(
            symbol, start_ms - self.RECONCILE_OVERLAP_MS, now_ms)
        self.recorder.enqueue_records(records)
        added = 0
        with self._states_lock:
            states = [s for s in self._states.values() if s.symbol == symbol]
        for state in states:
            with state.lock:
                if state.status in ("ok", "mismatch"):
                    added += state.add(records)
        with self._sched_lock:
            self._reconciled_until[symbol] = now_ms
        if added:
            self.logger.warning(
                f"⚠️ Cashflow {symbol}: сверка нашла {added} исполнений, "
                f"не пришедших из WebSocket")

    # --- Фоновый цикл: сверки, расхождения, дворник ------------------------

    def _loop(self):
        while not self._stop_event.wait(self.LOOP_INTERVAL):
            try:
                self._tick()
            except Exception as e:
                self.logger.error(f"❌ Cashflow: ошибка фонового цикла: {e}")

    def _tick(self):
        now = time.time()

        # Дворник
        with self._states_lock:
            for key, state in list(self._states.items()):
                if now - state.last_access > self.IDLE_TIMEOUT:
                    del self._states[key]
                    self.logger.info(
                        f"🧹 Cashflow: {state.symbol} {state.side} не запрашивался "
                        f"{self.IDLE_TIMEOUT // 60} мин, убран")
            symbols = {s.symbol for s in self._states.values()}

        # Сверки: внеочередные и плановые
        with self._sched_lock:
            for symbol in list(self._next_reconcile):
                if symbol not in symbols:
                    self._next_reconcile.pop(symbol, None)
                    self._reconciled_until.pop(symbol, None)
                    self._urgent.discard(symbol)
            due = [s for s in self._next_reconcile
                   if s in self._urgent or now >= self._next_reconcile[s]]
            for symbol in due:
                self._urgent.discard(symbol)
                self._next_reconcile[symbol] = self._next_time()

        for symbol in due:
            try:
                self._reconcile(symbol)
            except Exception as e:
                self.logger.error(f"❌ Cashflow {symbol}: сверка не удалась: {e}")

        # Расхождения проверяем и без запросов ботов (для Telegram и сверки)
        with self._states_lock:
            states = list(self._states.values())
        for state in states:
            with state.lock:
                if state.status in ("ok", "mismatch"):
                    self._check_and_answer(state)

    # --- Шаг объёма --------------------------------------------------------

    def _qty_step(self, symbol: str) -> Decimal:
        step = self._qty_steps.get(symbol)
        if step is None:
            info = self.driver.get_symbol_info(symbol)
            step = D(info["result"]["list"][0]["lotSizeFilter"]["qtyStep"])
            self._qty_steps[symbol] = step
        return step

    def stop(self):
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
