"""Чтение исполнений и funding одной позиции из Postgres. Только читает."""
from .lot_matcher import DIRECTIONS, D

DEFAULT_TABLE = "bybit_executions"
BOT_ORDERS_TABLE = "bot_orders"
TRADE_TYPES = ("Trade", "AdlTrade", "BustTrade")


def load_execs(dsn, table, symbol, direction, since, bots=None):
    """Загружает исполнения одной позиции (Short или Long) по символу.

    Временный фильтр (пока боты не ставят order_link_id):
      открытие  - сторона open_side с closed_size = 0,
      закрытие  - сторона close_side с closed_size > 0.
    """
    import psycopg2
    from psycopg2 import sql

    cfg = DIRECTIONS[direction]
    if bots:
        # Только исполнения ордеров этих ботов; bot - кто выставил ордер
        query = sql.SQL(
            "SELECT e.exec_id, e.exec_time, e.side, e.exec_price, e.exec_qty, "
            "e.exec_fee, o.bot, e.order_link_id "
            "FROM {} e JOIN {} o ON o.order_id = e.order_id "
            "WHERE e.symbol = %s AND e.exec_type IN %s AND e.exec_time >= %s "
            "AND o.bot = ANY(%s) "
            "AND ((e.side = %s AND coalesce(e.closed_size, 0) = 0) "
            "  OR (e.side = %s AND coalesce(e.closed_size, 0) > 0)) "
            "ORDER BY e.exec_time, e.exec_id"
        ).format(sql.Identifier(table), sql.Identifier(BOT_ORDERS_TABLE))
        params = (symbol, TRADE_TYPES, since, list(bots),
                  cfg["open_side"], cfg["close_side"])
    else:
        query = sql.SQL(
            "SELECT exec_id, exec_time, side, exec_price, exec_qty, exec_fee, "
            "NULL, order_link_id "
            "FROM {} WHERE symbol = %s AND exec_type IN %s AND exec_time >= %s "
            "AND ((side = %s AND coalesce(closed_size, 0) = 0) "
            "  OR (side = %s AND coalesce(closed_size, 0) > 0)) "
            "ORDER BY exec_time, exec_id"
        ).format(sql.Identifier(table))
        params = (symbol, TRADE_TYPES, since, cfg["open_side"], cfg["close_side"])

    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()
    finally:
        conn.close()

    return [
        {"exec_id": r[0], "exec_time": r[1], "side": r[2],
         "price": D(r[3]), "qty": D(r[4]), "fee": D(r[5] or 0), "bot": r[6],
         "link": r[7]}
        for r in rows
    ]


def load_funding(dsn, table, symbol, direction, since):
    """Сумма Funding по позиции (Short -> side Sell, Long -> side Buy).

    Знак: плюс - получили, минус - заплатили (execFee у Funding
    положительный, если заплатили, поэтому знак меняется).
    """
    import psycopg2
    from psycopg2 import sql

    query = sql.SQL(
        "SELECT -COALESCE(SUM(exec_fee), 0) "
        "FROM {} "
        "WHERE symbol = %s "
        "AND exec_type = 'Funding' "
        "AND exec_time >= %s "
        "AND side = %s"
    ).format(sql.Identifier(table))

    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute(query, (symbol, since, DIRECTIONS[direction]["funding_side"]))
            row = cur.fetchone()
    finally:
        conn.close()

    return D(row[0])


def load_bot_trades(dsn, table, symbol, bot, since, limit):
    """Исполнения ордеров одного бота (bot_orders.bot = имя конфига)
    с момента since (datetime, UTC), старые первыми, не больше limit.
    Обе стороны, без деления на открытия и закрытия - для отметок на графике."""
    import psycopg2
    from psycopg2 import sql

    query = sql.SQL(
        "SELECT * FROM ("
        "  SELECT e.exec_id, e.exec_time, e.side, e.exec_price, e.exec_qty "
        "  FROM {} e JOIN {} o ON o.order_id = e.order_id "
        "  WHERE e.symbol = %s AND o.bot = %s AND e.exec_type IN %s "
        "  AND e.exec_time >= %s "
        "  ORDER BY e.exec_time DESC, e.exec_id DESC LIMIT %s"
        ") t ORDER BY exec_time, exec_id"
    ).format(sql.Identifier(table), sql.Identifier(BOT_ORDERS_TABLE))

    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute(query, (symbol, bot, TRADE_TYPES, since, limit))
            rows = cur.fetchall()
    finally:
        conn.close()

    return [
        {"exec_id": r[0], "exec_time": r[1], "side": r[2],
         "price": D(r[3]), "qty": D(r[4])}
        for r in rows
    ]
