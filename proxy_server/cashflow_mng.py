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

Проверенный период. В таблице bybit_executions_sync для каждого символа
записано, за какой период история в bybit_executions полностью сверена
с Bybit REST (verified_from .. verified_until). Отметка сдвигается только
после успешной записи исполнений в базу.

Всё синхронно, внутри запросов ботов (фоновых потоков нет):
  * первый запрос по (символ, сторона, дата):
      - отметки нет  -> REST с даты до сейчас, запись в базу, отметка;
      - дата раньше verified_from -> догрузка только недостающего начала;
      - всегда       -> догрузка от verified_until (с запасом) до сейчас;
    суммы за проверенный период - одним SQL-запросом из базы, к ним
    прибавляется только то, что новее (догрузка и WebSocket).
    Одновременные запросы по символу ждут на блокировке символа.
  * новые исполнения из WebSocket прибавляются к суммам сразу;
  * сверка через REST - при очередном запросе, раз в 12-18 минут или
    сразу при расхождении объёма; неудачная сверка - не ошибка для бота;
  * сверка объёма с позицией на бирже: расхождение больше полшага
    дольше MISMATCH_GRACE секунд -> "mismatch" (последние правильные
    суммы) и внеочередная сверка, через 2 минуты - Telegram.

Учёт по ключу execId + side: одно исполнение считается ровно один раз,
обе стороны самосделки и funding лонга/шорта - как разные записи.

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



def ms_to_dt(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


def dt_to_ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


# --- База -------------------------------------------------------------------

class PgCashflowStore:
    """Все операции менеджера сумм с базой. Одно соединение, под блокировкой."""

    def __init__(self, dsn: str, table: str = "bybit_executions",
                 sync_table: str = "bybit_executions_sync"):
        self.writer = PgExecutionWriter(dsn, table)
        self.table = table
        self.sync_table = sync_table
        self.lock = threading.Lock()

    def _run(self, fn):
        with self.lock:
            conn = self.writer._connect()
            try:
                result = fn(conn)
                conn.commit()
                return result
            except Exception as e:
                self.writer.close()
                name = type(e).__name__
                if name == "UndefinedTable":
                    raise RuntimeError(
                        f"нет таблицы в базе ({e}). Нужны {self.table} и {self.sync_table}")
                raise

    def get_sync(self, symbol: str):
        """(verified_from_ms, verified_until_ms) или None."""
        def fn(conn):
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT verified_from, verified_until FROM {self.sync_table} "
                    f"WHERE symbol = %s", (symbol,))
                row = cur.fetchone()
            return (dt_to_ms(row[0]), dt_to_ms(row[1])) if row else None
        return self._run(fn)

    def set_sync(self, symbol: str, from_ms: int, until_ms: int):
        def fn(conn):
            with conn.cursor() as cur:
                cur.execute(
                    f"INSERT INTO {self.sync_table} "
                    f"(symbol, verified_from, verified_until, updated_at) "
                    f"VALUES (%s, %s, %s, now()) ON CONFLICT (symbol) DO UPDATE SET "
                    f"verified_from = EXCLUDED.verified_from, "
                    f"verified_until = EXCLUDED.verified_until, updated_at = now()",
                    (symbol, ms_to_dt(from_ms), ms_to_dt(until_ms)))
        self._run(fn)

    def insert(self, records) -> int:
        """Записать исполнения Bybit (dict). Возвращает число новых строк."""
        rows = [row_from_execution(rec) for rec in linear_records(records)]
        rows = list({(r[0], r[SIDE_IDX]): r for r in rows}.values())
        with self.lock:
            return len(self.writer.insert(rows))

    def side_sums(self, symbol: str, side: str, from_ms: int, until_ms: int) -> dict:
        """Суммы позиции side за [from_ms, until_ms] - те же правила, что contribution()."""
        cfg = SIDES[side]
        query = f"""
            WITH x AS (
                SELECT exec_type, side, exec_price, exec_qty,
                       COALESCE(exec_fee, 0) AS fee,
                       COALESCE(closed_size, 0) AS closed
                FROM {self.table}
                WHERE symbol = %(symbol)s
                  AND exec_time >= %(from)s AND exec_time <= %(until)s
            ), t AS (
                SELECT *, CASE
                    WHEN side = %(open)s AND closed = 0 THEN 1
                    WHEN side = %(close)s AND closed > 0 THEN -1
                END AS sign
                FROM x WHERE exec_type IN ('Trade', 'AdlTrade', 'BustTrade')
            )
            SELECT
              (SELECT COALESCE(SUM(CASE WHEN side = 'Sell' THEN exec_price * exec_qty
                                        ELSE -exec_price * exec_qty END), 0)
                 FROM t WHERE sign IS NOT NULL),
              (SELECT COALESCE(SUM(-fee), 0) FROM t WHERE sign IS NOT NULL),
              (SELECT COALESCE(SUM(-fee), 0) FROM x
                 WHERE exec_type = 'Funding' AND side = %(funding)s),
              (SELECT COALESCE(SUM(sign * exec_qty), 0) FROM t WHERE sign IS NOT NULL)
        """
        params = {"symbol": symbol, "from": ms_to_dt(from_ms), "until": ms_to_dt(until_ms),
                  "open": cfg["open_side"], "close": cfg["close_side"],
                  "funding": cfg["funding_side"]}

        def fn(conn):
            with conn.cursor() as cur:
                cur.execute(query, params)
                row = cur.fetchone()
            return {"trades_cash": D(row[0]), "fees": D(row[1]),
                    "funding": D(row[2]), "qty": D(row[3])}
        return self._run(fn)


# --- Суммы одной позиции ----------------------------------------------------

@dataclass
class SideState:
    """Суммы по одной позиции (символ, сторона, дата).

    Суммы = база (SQL за проверенный период до base_until_ms)
          + исполнения новее base_until_ms (догрузки, сверки, WebSocket).
    """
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
    error_at: float = 0.0
    base_until_ms: int = 0

    counted: set = field(default_factory=set)       # учтённые ключи execId:side (новее базы)
    pending: list = field(default_factory=list)     # исполнения WebSocket во время загрузки
    last_good: dict | None = None                   # последние согласованные суммы
    mismatch_since: float | None = None
    mismatch_alerted: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)

    def set_base(self, base: dict, until_ms: int):
        self.trades_cash = base["trades_cash"]
        self.fees = base["fees"]
        self.funding = base["funding"]
        self.qty = base["qty"]
        self.base_until_ms = until_ms
        self.counted = set()
        self.updated_at = time.time()

    def add(self, records) -> int:
        """Учесть исполнения новее базы (повторы по execId:side пропускаются).
        Вызывать под lock."""
        added = 0
        for rec in records:
            if not rec.get("execId") or rec.get("symbol") != self.symbol:
                continue
            t = int(rec.get("execTime", 0))
            if t < self.since_ms or t <= self.base_until_ms:
                continue                     # до даты или уже в базе
            key = exec_key(rec)
            if key in self.counted:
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


# --- Менеджер ---------------------------------------------------------------

class CashflowMng:
    RECONCILE_MIN = 12 * 60          # сек: плановая сверка раз в 12-18 минут
    RECONCILE_MAX = 18 * 60
    RECONCILE_RETRY = 60.0           # сек: повтор после неудачной сверки
    OVERLAP_MS = 10 * 60 * 1000      # запас догрузки назад от verified_until
    REST_LAG_MS = 60 * 1000          # последняя минута не считается проверенной
    MISMATCH_GRACE = 5.0             # сек: короткое расхождение - не ошибка
    MISMATCH_ALERT_AFTER = 120.0     # сек расхождения до сообщения в Telegram
    ERROR_RETRY_AFTER = 60.0         # сек: после ошибки загрузки следующий запрос пробует снова

    def __init__(self, shared_proxy, recorder, position_service, store=None):
        self.shared_proxy = shared_proxy
        self.logger = shared_proxy.logger
        self.driver = shared_proxy.exchange_driver
        self.recorder = recorder
        self.positions = position_service

        # Своё соединение с базой: соединение потока записи из WebSocket
        # из другого потока использовать нельзя.
        if store is None and recorder.enabled:
            store = PgCashflowStore(recorder.writer.dsn, recorder.writer.table)
        self.store = store

        self._states: dict[tuple, SideState] = {}
        self._states_lock = threading.Lock()
        self._symbol_locks: dict[str, threading.Lock] = {}
        self._qty_steps: dict[str, Decimal] = {}

        # Сверки по символу
        self._next_reconcile: dict[str, float] = {}
        self._urgent: set = set()

        recorder.add_listener(self.on_ws_executions)

    # --- Запрос бота -----------------------------------------------------

    def get(self, symbol: str, side: str, since: str) -> dict:
        symbol = symbol.upper()
        if side not in SIDES:
            return {"status": "error", "message": f"Неверная сторона: {side!r}"}
        if not self.recorder.enabled or self.store is None:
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
                                  since_ms=dt_to_ms(since_dt))
                self._states[key] = state
            sym_lock = self._symbol_locks.setdefault(symbol, threading.Lock())

        # Загрузки и сверки символа - по одной за раз; остальные запросы
        # по этому символу ждут здесь.
        with sym_lock:
            if state.status == "new":
                self._initial_load(state)
            elif state.status in ("ok", "mismatch") and self._reconcile_due(symbol):
                self._reconcile_safe(symbol)

        with state.lock:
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
            self._urgent.add(state.symbol)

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
            states = list(self._states.values())
        for state in states:
            with state.lock:
                if state.status == "new":
                    state.pending.extend(records)    # учтём после загрузки
                elif state.status in ("ok", "mismatch"):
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

    def _load_range(self, symbol: str, start_ms: int, end_ms: int) -> list:
        """REST за период -> сразу в базу. Возвращает загруженные исполнения."""
        try:
            records = self._fetch_rest(symbol, start_ms, end_ms)
        except Exception as e:
            raise RuntimeError(f"Bybit REST: {e}")
        try:
            self.store.insert(records)
        except Exception as e:
            raise RuntimeError(f"запись в базу: {e}")
        return records

    def _catch_up(self, symbol: str) -> tuple[list, int]:
        """Догрузить символ от verified_until до сейчас, сдвинуть отметку.
        Возвращает (исполнения догрузки, новый verified_until). Вызывать под
        блокировкой символа; отметка должна существовать."""
        v_from, v_until = self.store.get_sync(symbol)
        now_ms = int(time.time() * 1000)
        records = self._load_range(symbol, v_until - self.OVERLAP_MS, now_ms)
        new_until = max(v_until, now_ms - self.REST_LAG_MS)
        self.store.set_sync(symbol, v_from, new_until)
        return records, new_until

    def _initial_load(self, state: SideState):
        """Первый запрос по позиции. Вызывать под блокировкой символа."""
        start = time.time()
        symbol = state.symbol
        try:
            sync = self.store.get_sync(symbol)
            now_ms = int(time.time() * 1000)
            if sync is None:
                # Символ впервые: полная загрузка с даты
                self.logger.info(f"📒 Cashflow {symbol}: первая загрузка истории с {state.since}")
                self._load_range(symbol, state.since_ms, now_ms)
                self.store.set_sync(symbol, state.since_ms, now_ms - self.REST_LAG_MS)
            elif state.since_ms < sync[0]:
                # Дата раньше проверенного периода: догружаем только начало
                self.logger.info(
                    f"📒 Cashflow {symbol}: догружаю начало {state.since} .. "
                    f"{ms_to_dt(sync[0]):%Y-%m-%d %H:%M}")
                self._load_range(symbol, state.since_ms, sync[0])
                self.store.set_sync(symbol, state.since_ms, sync[1])

            catch_up, until_ms = self._catch_up(symbol)
            base = self.store.side_sums(symbol, state.side, state.since_ms, until_ms)

            with state.lock:
                state.set_base(base, until_ms)
                state.add(catch_up)
                state.add(state.pending)
                state.pending = []
                if state.qty < 0:
                    raise ValueError(
                        f"закрытий больше, чем открытий (объём {state.qty}): "
                        f"на дату {state.since} позиция не была нулевой")
                state.status = "ok"
            self._next_reconcile.setdefault(symbol, self._next_time())
            self.logger.info(
                f"✅ Cashflow {symbol} {state.side} с {state.since}: объём {state.qty}, "
                f"{time.time() - start:.1f} с")
        except Exception as e:
            with state.lock:
                state.status = "error"
                state.error_at = time.time()
                state.pending = []
                state.message = f"загрузка истории не удалась: {e}"
            self.logger.error(f"❌ Cashflow {symbol} {state.side}: {state.message}")

    # --- Сверки (внутри запросов) -----------------------------------------

    def _next_time(self) -> float:
        return time.time() + random.uniform(self.RECONCILE_MIN, self.RECONCILE_MAX)

    def _reconcile_due(self, symbol: str) -> bool:
        if symbol in self._urgent:
            return True
        return time.time() >= self._next_reconcile.get(symbol, float("inf"))

    def _reconcile_safe(self, symbol: str):
        """Сверка символа. Неудача - не ошибка для бота: лог и повтор позже.
        Вызывать под блокировкой символа."""
        self._urgent.discard(symbol)
        try:
            records, _ = self._catch_up(symbol)
        except Exception as e:
            self._next_reconcile[symbol] = time.time() + self.RECONCILE_RETRY
            self.logger.error(f"❌ Cashflow {symbol}: сверка не удалась: {e}")
            return
        self._next_reconcile[symbol] = self._next_time()
        added = 0
        with self._states_lock:
            states = [s for s in self._states.values() if s.symbol == symbol]
        for state in states:
            with state.lock:
                if state.status in ("ok", "mismatch"):
                    added += state.add(records)
        if added:
            self.logger.warning(
                f"⚠️ Cashflow {symbol}: сверка нашла {added} исполнений, "
                f"не пришедших из WebSocket")

    # --- Шаг объёма --------------------------------------------------------

    def _qty_step(self, symbol: str) -> Decimal:
        step = self._qty_steps.get(symbol)
        if step is None:
            info = self.driver.get_symbol_info(symbol)
            step = D(info["result"]["list"][0]["lotSizeFilter"]["qtyStep"])
            self._qty_steps[symbol] = step
        return step

    def stop(self):
        """Фоновых потоков нет - останавливать нечего."""
        pass
