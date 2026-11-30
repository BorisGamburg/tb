"""Запись исполнений (executions) из приватного WebSocket Bybit в Postgres.

Шаг 1 из плана «убыток основной позиции по кэшфлоу»:
  * proxy подписывается на поток исполнений аккаунта (все символы);
  * каждое исполнение linear-контрактов пишется в таблицу bybit_executions
    (те же колонки, что у tools/load_executions_to_pg.py);
  * дубли база отбрасывает (ON CONFLICT DO NOTHING) по уникальному
    ключу (exec_id, side): у сторон самосделки и у funding лонга/шорта
    exec_id общий;
  * запросов к REST API нет.

Колбэк WebSocket ничего не пишет сам: он только кладёт строки в очередь.
Запись в базу идёт в отдельном потоке, чтобы медленная или недоступная
база не тормозила WebSocket. При ошибке базы пачка не теряется: поток
переподключается и повторяет запись.

Адрес базы: переменная окружения PG_DSN. Если она не задана, запись
отключена (proxy работает как раньше, в лог пишется предупреждение).
"""
import json
import os
import queue
import threading
import time
from datetime import datetime, timezone

from pybit.unified_trading import WebSocket

DEFAULT_TABLE = "bybit_executions"

COLUMNS = (
    "exec_id", "symbol", "exec_time", "exec_type", "side",
    "exec_price", "exec_qty", "exec_value", "exec_fee", "fee_rate",
    "fee_currency", "is_maker", "order_id", "order_link_id",
    "order_type", "closed_size", "raw",
)
SIDE_IDX = COLUMNS.index("side")


# --- Преобразование записи Bybit в строку таблицы ---------------------------
# Те же правила, что в tools/load_executions_to_pg.py.

def _num(value):
    """Bybit отдаёт числа строками, пустую строку превращаем в NULL."""
    if value is None or value == "":
        return None
    return str(value)


def _text(value):
    if value is None or value == "":
        return None
    return str(value)


def _bool(value):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    return str(value).lower() == "true"


def row_from_execution(rec: dict) -> tuple:
    """Одна запись исполнения Bybit (WebSocket или REST) -> кортеж по COLUMNS."""
    exec_time = datetime.fromtimestamp(int(rec["execTime"]) / 1000, tz=timezone.utc)
    return (
        rec["execId"],
        rec["symbol"],
        exec_time,
        rec.get("execType") or "",
        _text(rec.get("side")),
        _num(rec.get("execPrice")),
        _num(rec.get("execQty")),
        _num(rec.get("execValue")),
        _num(rec.get("execFee")),
        _num(rec.get("feeRate")),
        _text(rec.get("feeCurrency")),
        _bool(rec.get("isMaker")),
        _text(rec.get("orderId")),
        _text(rec.get("orderLinkId")),
        _text(rec.get("orderType")),
        _num(rec.get("closedSize")),
        json.dumps(rec),
    )


def linear_records(recs) -> list:
    """Только исполнения linear-контрактов с execId и execTime."""
    return [
        rec for rec in recs or []
        if rec.get("category", "linear") == "linear"
        and rec.get("execId") and rec.get("execTime")
    ]


def rows_from_ws_message(msg: dict) -> list:
    """Сообщение потока execution -> строки таблицы (только linear)."""
    return [row_from_execution(rec) for rec in linear_records(msg.get("data"))]


# --- Запись в базу ----------------------------------------------------------

class PgExecutionWriter:
    """Пишет строки в Postgres. Возвращает exec_id реально добавленных строк."""

    def __init__(self, dsn: str, table: str = DEFAULT_TABLE):
        self.dsn = dsn
        self.table = table
        self._conn = None

    def _connect(self):
        import psycopg2
        if self._conn is None or self._conn.closed:
            self._conn = psycopg2.connect(self.dsn)
        return self._conn

    def insert(self, rows: list) -> list:
        from psycopg2 import sql
        from psycopg2.extras import execute_values

        if not rows:
            return []
        conn = self._connect()
        query = sql.SQL(
            "INSERT INTO {} ({}) VALUES %s ON CONFLICT DO NOTHING RETURNING exec_id"
        ).format(
            sql.Identifier(self.table),
            sql.SQL(", ").join(sql.Identifier(c) for c in COLUMNS),
        )
        try:
            with conn.cursor() as cur:
                inserted = execute_values(
                    cur, query, rows,
                    template="(" + ", ".join(["%s"] * (len(COLUMNS) - 1)) + ", %s::jsonb)",
                    page_size=1000,
                    fetch=True,
                )
            conn.commit()
        except Exception:
            self.close()   # следующая попытка - с новым соединением
            raise
        return [r[0] for r in inserted]

    def close(self):
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None


# --- Менеджер ---------------------------------------------------------------

class ExecutionRecorder:
    RETRY_DELAY = 5.0         # сек между попытками записи при ошибке базы
    STATS_INTERVAL = 600      # сек: раз в 10 минут пишем статистику в лог
    ALERT_AFTER = 120         # сек ошибок базы подряд до сообщения в Telegram
    ERROR_LOG_INTERVAL = 60   # сек: ошибку базы пишем в лог не чаще раза в минуту

    def __init__(self, shared_proxy, writer=None, start_ws: bool = True):
        self.shared_proxy = shared_proxy
        self.logger = shared_proxy.logger
        self.writer = writer
        self.enabled = writer is not None

        self._queue = queue.Queue()
        self._stop_event = threading.Event()

        # Статистика (для лога и для теста)
        self._stats_lock = threading.Lock()
        self.received = 0         # исполнений пришло из WebSocket
        self.inserted = 0         # реально добавлено в базу
        self.duplicates = 0       # уже были в базе
        self.last_received_at = None
        self.last_error = None

        # Подписчики на новые исполнения из WebSocket (например, CashflowMng).
        # Получают список записей Bybit (dict) сразу, до записи в базу.
        self._listeners = []

        self.ws = None
        self._thread = None
        if not self.enabled:
            return

        self._thread = threading.Thread(
            target=self._writer_loop, name="ExecutionRecorder", daemon=True)
        self._thread.start()

        if start_ws:
            api_key = shared_proxy.exchange_driver.api_key
            api_secret = shared_proxy.exchange_driver.api_secret
            self.ws = WebSocket(
                testnet=False,
                api_key=api_key,
                api_secret=api_secret,
                channel_type="private",
            )
            self.ws.execution_stream(callback=self.on_ws_message)
        self.logger.info("✅ ExecutionRecorder: запись исполнений в Postgres включена")

    @classmethod
    def from_env(cls, shared_proxy):
        """Создаёт менеджер по переменной окружения PG_DSN."""
        dsn = os.environ.get("PG_DSN")
        if not dsn:
            shared_proxy.logger.warning(
                "⚠️ PG_DSN не задана. Запись исполнений в PostgreSQL отключена.")
            return cls(shared_proxy, writer=None)
        return cls(shared_proxy, writer=PgExecutionWriter(dsn))

    def add_listener(self, callback):
        """callback(records): records - список исполнений Bybit (dict)."""
        self._listeners.append(callback)

    def enqueue_records(self, records):
        """Записать в базу исполнения, полученные не из WebSocket (REST)."""
        if not self.enabled:
            return
        rows = [row_from_execution(rec) for rec in linear_records(records)]
        if rows:
            self._queue.put(rows)

    # Колбэк WebSocket: разбор, подписчики и очередь, без базы.
    def on_ws_message(self, msg):
        try:
            records = linear_records(msg.get("data"))
            rows = [row_from_execution(rec) for rec in records]
        except Exception as e:
            self.logger.error(f"❌ ExecutionRecorder: не разобрано сообщение: {e} | {msg}")
            return
        if not rows:
            return
        for callback in self._listeners:
            try:
                callback(records)
            except Exception as e:
                self.logger.error(f"❌ ExecutionRecorder: ошибка подписчика: {e}")
        with self._stats_lock:
            self.received += len(rows)
            self.last_received_at = time.time()
        self._queue.put(rows)

    def _writer_loop(self):
        last_stats = time.time()
        error_since = None
        last_error_log = 0.0
        pending = None

        while not self._stop_event.is_set():
            if pending is None:
                try:
                    pending = self._queue.get(timeout=1.0)
                except queue.Empty:
                    pending = None
                # Забираем всё накопленное одной пачкой
                while pending is not None:
                    try:
                        pending += self._queue.get_nowait()
                    except queue.Empty:
                        break

            if pending:
                # Одно исполнение может попасть в пачку дважды - оставляем одно.
                # Ключ - exec_id + side: у сторон самосделки и у funding
                # лонга/шорта exec_id общий.
                unique = list({(row[0], row[SIDE_IDX]): row
                               for row in pending}.values())
                try:
                    ids = self.writer.insert(unique)
                    with self._stats_lock:
                        self.inserted += len(ids)
                        self.duplicates += len(pending) - len(ids)
                    pending = None
                    if error_since is not None:
                        self.logger.info("✅ ExecutionRecorder: запись в базу восстановлена")
                    error_since = None
                    self.last_error = None
                except Exception as e:
                    self.last_error = str(e)
                    now = time.time()
                    if error_since is None:
                        error_since = now
                        last_error_log = 0.0
                    if now - last_error_log >= self.ERROR_LOG_INTERVAL:
                        last_error_log = now
                        self.logger.error(
                            f"❌ ExecutionRecorder: ошибка записи в базу "
                            f"({len(pending)} строк ждут): {e}")
                    if now - error_since > self.ALERT_AFTER:
                        self.shared_proxy.telegram_alert(
                            "exec_recorder_db",
                            f"⚠️ Proxy: исполнения не пишутся в базу уже "
                            f"{int(now - error_since)} с: {e}")
                    self._stop_event.wait(self.RETRY_DELAY)
                    continue

            if time.time() - last_stats > self.STATS_INTERVAL:
                last_stats = time.time()
                self.logger.info(f"📒 ExecutionRecorder: {self.stats_line()}")

    def stats_line(self) -> str:
        with self._stats_lock:
            return (f"получено {self.received}, записано {self.inserted}, "
                    f"дублей {self.duplicates}, в очереди {self._queue.qsize()}")

    def stop(self):
        self._stop_event.set()
        if self.ws is not None:
            try:
                self.ws.exit()
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=5)
        if self.writer is not None:
            self.writer.close()
