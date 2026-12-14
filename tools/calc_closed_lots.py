"""
Расчёт закрытых лотов (closed lots) по исполнениям (executions) из Postgres.

Терминология:
  execution   - одно исполнение на бирже (запись в bybit_executions);
  lot         - открывающее исполнение (или его остаток), ожидающее закрытия;
  closed lot  - часть лота, погашенная закрывающим исполнением
                (одна строка в closed_lots);
  open lot    - лот, который ещё не закрыт полностью (строка в open_lots).

Алгоритм (one-way режим, linear/USDT контракты):
  * исполнения идут по возрастанию времени (exec_time, exec_id);
  * исполнение в сторону текущей позиции (или при пустом буфере) - открытие,
    из него получается лот, он кладётся в буфер;
  * исполнение в противоположную сторону - закрытие. Оно гасит лоты из буфера:
      - шорт-лоты: сначала с самой ВЫСОКОЙ ценой входа;
      - лонг-лоты: сначала с самой НИЗКОЙ ценой входа (зеркально);
    это ближние к цене лоты - так закрывают свои уровни боты;
  * компенсационное закрытие (ордер с orderLinkId, начинающимся с
    COMP_LINK_PREFIX, его выставляет Компенсатор) гасит наоборот ДАЛЬНИЕ лоты:
      - шорт-лоты: сначала с самой НИЗКОЙ ценой входа;
      - лонг-лоты: сначала с самой ВЫСОКОЙ ценой входа;
    лот закрыт полностью - убираем, частично - уменьшаем остаток,
    если закрытие больше лота - переходим к следующему лоту;
  * если после гашения всех лотов у закрытия остался остаток (разворот
    позиции), выбрасывается PositionReversalError;
  * комиссия делится пропорционально объёму.

Нереализованный PnL открытых лотов считается по текущей цене с Bybit
(публичный API, ключи не нужны). По умолчанию - lastPrice.

Использование:
    python calc_closed_lots.py SYMBOL --since YYYY-MM-DD [--dsn DSN] [--table TABLE]
                               [--csv FILE] [--price PRICE] [--price-type TYPE]
    python calc_closed_lots.py --selftest

--since (обязательно) - дата начала расчёта, начало дня по UTC. Берутся
исполнения и funding с этой даты. На эту дату позиция должна быть нулевой.

Свежесть базы. Перед расчётом скрипт запрашивает у proxy кэшфлоу
(get_side_cashflow) с этой даты по каждой стороне: proxy сам догружает в
bybit_executions недостающие исполнения (быстро, только недостающее).
Если proxy недоступен или ответил не "ok" - предупреждение, расчёт по тому,
что есть в базе. В конце отчёта по стороне - сверка итога скрипта с
результатом proxy (cash -/+ qty * цена).

--open-lots - полный список открытых лотов (без ключа - только сводка:
число лотов, объём, чистая позиция, нереализованный PnL, комиссии).

--daily - таблица по дням (UTC) для каждой стороны: число закрытых лотов
и net PnL (с комиссиями, без funding) по дню закрытия лота. Дни идут
подряд от --since до сегодня, дни без закрытий - нулевой строкой. В режиме
--bot не выводится.

Скрипт считает только исполнения грида (фильтр зашит в load_execs).
Результат пишется в таблицы closed_lots и open_lots (создаются заранее).

Режим одного бота (--bot NAME, можно несколько раз): берутся только
исполнения ордеров этих ботов (таблица bot_orders, bot = имя конфига).
Закрытия пишутся в таблицу bot_closed_lots (создаётся заранее): строки
символа, направления и этих ботов (по close_bot) удаляются и пишутся
заново. Funding, сверка с proxy и таблицы closed_lots/open_lots в этом
режиме не используются. Закрытие без открытого лота этих ботов - ошибка.

DSN: --dsn или переменная окружения PG_DSN.
Адрес API: переменная окружения BYBIT_API_URL (по умолчанию https://api.bybit.com).
"""
import argparse
import csv
import heapq
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from itertools import count
from pathlib import Path

DEFAULT_TABLE = "bybit_executions"
CLOSED_TABLE = "closed_lots"
BOT_CLOSED_TABLE = "bot_closed_lots"
BOT_ORDERS_TABLE = "bot_orders"
OPEN_TABLE = "open_lots"
TRADE_TYPES = ("Trade", "AdlTrade", "BustTrade")
# Метка компенсационных закрытий (orderLinkId ордера Компенсатора): такое
# закрытие гасит дальние лоты, а не ближние.
COMP_LINK_PREFIX = "comp-"
BYBIT_API = os.environ.get("BYBIT_API_URL", "https://api.bybit.com")

# Hedge-режим: шорт и лонг - две независимые позиции, считаются раздельно.
#   Short: открытие Sell (closed_size = 0), закрытие Buy (closed_size > 0)
#   Long:  открытие Buy  (closed_size = 0), закрытие Sell (closed_size > 0)
# funding_side - значение side у записей Funding для этой позиции.
# book_field - поле тикера, по которому реально закрывается позиция
#   (шорт закрывается покупкой по ask, лонг - продажей по bid).
DIRECTIONS = {
    "Short": {"open_side": "Sell", "close_side": "Buy", "funding_side": "Sell",
              "book_field": "ask1Price"},
    "Long": {"open_side": "Buy", "close_side": "Sell", "funding_side": "Buy",
             "book_field": "bid1Price"},
}


class PositionReversalError(Exception):
    """Исполнение закрытия больше всей открытой противоположной позиции."""


class OrphanCloseError(Exception):
    """Закрытие, для которого нет открытого лота (режим --bot)."""


def D(x):
    return Decimal(str(x))


PROXY_CHECK_TOLERANCE = D("0.01")   # USDT: расхождение итога со proxy


def parse_since(value: str) -> datetime:
    """'YYYY-MM-DD' -> начало дня по UTC."""
    try:
        day = datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"--since: ожидается дата YYYY-MM-DD, получено {value!r}")
    return day.replace(tzinfo=timezone.utc)


def match_lots(execs, direction=None):
    """execs: итерируемое dict-ов-исполнений (по возрастанию времени) с ключами
    exec_id, exec_time, side ('Buy'/'Sell'), price, qty, fee (Decimal),
    необязательный link (orderLinkId ордера).

    Закрытие гасит ближние лоты (наверху кучи). Компенсационное закрытие
    (link начинается с COMP_LINK_PREFIX) гасит дальние лоты.

    direction ("Short"/"Long") - строгий режим одной позиции (--bot):
    закрытие (сторона close_side) без открытого лота -> OrphanCloseError.

    Возвращает (closed_lots, open_lots):
      closed_lots - список закрытых лотов (dict),
      open_lots   - список открытых лотов в буфере.
    """
    seq = count()
    shorts = []  # куча: (-price, seq, lot)  -> наверху самая высокая цена
    longs = []   # куча: (price, seq, lot)   -> наверху самая низкая цена
    closed_lots = []

    for e in execs:
        qty, price, fee = e["qty"], e["price"], e["fee"]
        if qty <= 0:
            continue
        is_buy = e["side"] == "Buy"
        opposite = shorts if is_buy else longs   # Buy закрывает шорты, Sell - лонги
        is_comp = is_comp_close(e)
        remaining = qty
        had_opposite = bool(opposite)

        if (direction is not None and not had_opposite
                and e["side"] == DIRECTIONS[direction]["close_side"]):
            raise OrphanCloseError(
                f"закрытие без открытого лота: exec_id={e['exec_id']}, "
                f"время={e['exec_time']:%Y-%m-%d %H:%M:%S}, бот={e.get('bot')}, "
                f"сторона={e['side']}, объём={qty}")

        while remaining > 0 and opposite:
            item = pick_far_lot(opposite) if is_comp else opposite[0]
            lot = item[2]
            m = min(remaining, lot["qty"])

            open_fee = lot["fee"] * m / lot["qty"]
            close_fee = fee * m / qty
            lot["fee"] -= open_fee
            lot["qty"] -= m
            remaining -= m

            if is_buy:   # закрываем шорт-лот
                direction = "Short"
                gross = (lot["price"] - price) * m
            else:        # закрываем лонг-лот
                direction = "Long"
                gross = (price - lot["price"]) * m

            closed_lots.append({
                "direction": direction,
                "open_bot": lot.get("bot"),
                "close_bot": e.get("bot"),
                "open_time": lot["time"],
                "close_time": e["exec_time"],
                "open_exec_id": lot["exec_id"],
                "close_exec_id": e["exec_id"],
                "qty": m,
                "open_price": lot["price"],
                "close_price": price,
                "gross_pnl": gross,
                "fees": -(open_fee + close_fee),   # комиссии - расход, знак минус
                "net_pnl": gross - (open_fee + close_fee),
            })

            if lot["qty"] == 0:
                if is_comp:
                    opposite.remove(item)
                    heapq.heapify(opposite)
                else:
                    heapq.heappop(opposite)

        if remaining > 0 and had_opposite:
            # закрытие больше всей противоположной позиции - разворот
            raise PositionReversalError(
                f"Исполнение закрытия больше открытой позиции: exec_id={e['exec_id']}, "
                f"время={e['exec_time']:%Y-%m-%d %H:%M:%S}, сторона={e['side']}, "
                f"объём={qty}, лишний остаток={remaining}"
            )

        if remaining > 0:  # нет противоположных лотов - это открытие, создаём лот
            lot = {
                "time": e["exec_time"], "exec_id": e["exec_id"],
                "price": price, "qty": remaining, "open_qty": remaining,
                "fee": fee * remaining / qty,
                "side": "Long" if is_buy else "Short",
                "bot": e.get("bot"),
            }
            if is_buy:
                heapq.heappush(longs, (price, next(seq), lot))
            else:
                heapq.heappush(shorts, (-price, next(seq), lot))

    open_lots = [x[2] for x in shorts] + [x[2] for x in longs]
    return closed_lots, open_lots


def is_comp_close(e) -> bool:
    """Исполнение ордера Компенсатора (по метке orderLinkId)."""
    return (e.get("link") or "").startswith(COMP_LINK_PREFIX)


def pick_far_lot(heap):
    """Дальний лот кучи - с наибольшим ключом.

    Куча шортов: ключ (-price, seq) -> наибольший у самой низкой цены.
    Куча лонгов: ключ (price, seq)  -> наибольший у самой высокой цены.
    При равной цене - более поздний лот (seq больше).
    """
    return max(heap, key=lambda x: (x[0], x[1]))


def unrealized_pnl(lot, price):
    """Нереализованный PnL открытого лота по цене price (без учёта комиссии)."""
    if lot["side"] == "Short":
        return (lot["price"] - price) * lot["qty"]
    return (price - lot["price"]) * lot["qty"]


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


def load_last_price(dsn, table, symbol):
    """Цена последнего сделочного исполнения по символу (запасной вариант,
    если биржа недоступна)."""
    import psycopg2
    from psycopg2 import sql

    query = sql.SQL(
        "SELECT exec_price FROM {} "
        "WHERE symbol = %s AND exec_type IN %s "
        "ORDER BY exec_time DESC, exec_id DESC LIMIT 1"
    ).format(sql.Identifier(table))

    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute(query, (symbol, TRADE_TYPES))
            row = cur.fetchone()
    finally:
        conn.close()
    return D(row[0]) if row else None


def fetch_ticker(symbol):
    """Тикер с Bybit (публичный API, ключи не нужны).

    Возвращает dict цен (Decimal): lastPrice, markPrice, bid1Price, ask1Price.
    При ошибке возвращает None.
    """
    url = f"{BYBIT_API}/v5/market/tickers?" + urllib.parse.urlencode(
        {"category": "linear", "symbol": symbol})
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            data = json.load(resp)
        if data.get("retCode") != 0:
            raise ValueError(data.get("retMsg"))
        item = data["result"]["list"][0]
        return {k: D(item[k]) for k in
                ("lastPrice", "markPrice", "bid1Price", "ask1Price")}
    except Exception as err:
        print(f"Не удалось получить цену с биржи: {err}", file=sys.stderr)
        return None


def pick_price(ticker, direction, price_type):
    """Выбирает цену из тикера: lastPrice, markPrice или book
    (ask1 для шорта, bid1 для лонга - цена, по которой реально закроется)."""
    if price_type == "book":
        price = ticker[DIRECTIONS[direction]["book_field"]]
        if price > 0:           # пустой стакан - Bybit отдаёт 0
            return price
        return ticker["lastPrice"]
    return ticker[price_type]


def request_proxy_cashflow(symbol, sides, since_str):
    """Кэшфлоу сторон из proxy: заодно proxy догружает в базу недостающие
    исполнения с since. Возвращает {side: ответ} (только для полученных)
    или {} если proxy недоступен."""
    try:
        # tools/ лежит в каталоге проекта prog: добавляем его родителя в путь
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        import logging
        from prog.proxy_server.proxy_driver import ProxyDriver
    except Exception as err:
        print(f"⚠️ proxy недоступен ({err}): считаю по тому, что есть в базе",
              file=sys.stderr)
        return {}

    driver = ProxyDriver(logging.getLogger("calc_closed_lots"))
    result = {}
    for side in sides:
        print(f"Синхронизация базы через proxy: {symbol} {side} с {since_str}...")
        try:
            cf = driver.get_side_cashflow(symbol, side, since_str)
        except Exception as err:
            print(f"⚠️ proxy не ответил ({err}): считаю по тому, что есть в базе",
                  file=sys.stderr)
            return result
        status = cf.get("status")
        if status != "ok":
            print(f"⚠️ proxy {symbol} {side}: status={status}: {cf.get('message')} "
                  f"- база может быть неполной", file=sys.stderr)
        result[side] = cf
    return result


def request_proxy_balance():
    """Баланс депозита из proxy (USDT) или None, если proxy недоступен."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        import logging
        from prog.proxy_server.proxy_driver import ProxyDriver
        driver = ProxyDriver(logging.getLogger("calc_closed_lots"))
        return D(driver.get_balance())
    except Exception as err:
        print(f"⚠️ баланс из proxy не получен ({err})", file=sys.stderr)
        return None


def print_deposit(symbol, balance, sides):
    """Блок ДЕПОЗИТ: баланс и по каждой стороне открытый объём и полный
    итог (закрытые + funding + открытые) в USDT и в % от баланса.
    sides: {direction: (open_qty, price, full_total)}."""
    def pct(value, sign=True):
        if balance is None or balance <= 0:
            return ""
        fmt = "+.2f" if sign else ".2f"
        return f"  ({value / balance * 100:{fmt}}% депозита)"

    print(f"\n{'=' * 60}\nДЕПОЗИТ\n{'=' * 60}")
    if balance is None:
        print("Баланс: нет данных (proxy недоступен)")
    else:
        print(f"Баланс: {balance:.2f} USDT")
    grand = Decimal(0)
    for direction, (open_qty, price, full_total) in sides.items():
        volume = open_qty * price if price is not None else None
        vol_text = (f"{volume:.2f} USDT{pct(volume, sign=False)}"
                    if volume is not None else "нет цены")
        print(f"{direction}: открыто {open_qty} {symbol} = {vol_text}")
        print(f"{direction}: полный итог {full_total:+.4f} USDT{pct(full_total)}")
        grand += full_total
    if len(sides) > 1:
        print(f"Полный итог по {symbol} (с открытыми): {grand:+.4f} USDT{pct(grand)}")


def print_proxy_check(direction, script_total, open_qty, cf, price):
    """Сверка итога стороны со proxy. Цена та же, что в расчёте скрипта."""
    print(f"\nСверка с proxy (status={cf.get('status')}):")
    if price is None:
        print("  нет цены - сверка пропущена")
        return
    cash, qty = D(cf["cash"]), D(cf["qty"])
    if direction == "Short":
        proxy_total = cash - qty * price
    else:
        proxy_total = cash + qty * price
    diff = script_total - proxy_total
    print(f"  итог скрипта: {script_total:+.6f}  (закрытые + funding + открытые - комиссии открытых)")
    print(f"  итог proxy:   {proxy_total:+.6f}  (cash {cash:+.6f}, qty {qty})")
    print(f"  объём: скрипт {open_qty}, proxy {qty}, биржа {cf.get('exchange_qty')}")
    if abs(diff) > PROXY_CHECK_TOLERANCE or abs(D(open_qty) - qty) > 0:
        print(f"  ⚠️ РАСХОЖДЕНИЕ: {diff:+.6f} USDT")
    else:
        print(f"  совпадает (разница {diff:+.6f})")


def print_report(direction, closed_lots, open_lots, funding_pnl, current_price=None,
                 show_open_lots=False):
    side = DIRECTIONS[direction]["funding_side"]
    print(f"\n{'=' * 60}\n{direction.upper()}\n{'=' * 60}")
    print(f"Закрытых лотов: {len(closed_lots)}")
    print(f"Gross PnL: {sum(c['gross_pnl'] for c in closed_lots):.8f}")
    print(f"Комиссии (по закрытым лотам): {sum(c['fees'] for c in closed_lots):.8f}")

    net_pnl = sum(c["net_pnl"] for c in closed_lots)
    print(f"Net PnL закрытых лотов: {net_pnl:.8f}")
    print(f"Funding {side}:{' ' * (15 - len(side))}{funding_pnl:+.8f}"
          f"  (+ получено, - заплачено)")
    print(f"Итого с Funding:         {net_pnl + funding_pnl:.8f}")

    open_qty = sum((l["qty"] for l in open_lots), Decimal(0))
    if not open_lots:
        print("\nОткрытые лоты: нет (позиция нулевая)")
    else:
        line = f"\nОткрытые лоты: {len(open_lots)}, объём {open_qty}"
        if current_price is not None:
            line += f" (цена для PnL: {current_price})"
        print(line)

    unrealized_total = Decimal(0)
    for lot in sorted(open_lots, key=lambda x: x["time"]):
        upnl = None
        if current_price is not None:
            upnl = unrealized_pnl(lot, current_price)
            unrealized_total += upnl
        if not show_open_lots:
            continue
        line = (f"  {lot['side']:<6}{lot['qty']:>14.4f} @ {lot['price']:.6f}  "
                f"({lot['time']:%Y-%m-%d %H:%M:%S})")
        if upnl is not None:
            line += f"  PnL: {upnl:+.6f}"
        print(line)

    net = sum(l["qty"] if l["side"] == "Long" else -l["qty"] for l in open_lots)
    print(f"Чистая позиция по буферу: {net:+.4f}  <- сверьте с позицией на Bybit")
    open_fees = sum((l["fee"] for l in open_lots), Decimal(0))
    if current_price is not None and open_lots:
        print(f"Нереализованный PnL по буферу: {unrealized_total:+.6f}")
        print(f"Комиссии открытых лотов:       {-open_fees:+.6f}")

    # Полный итог стороны (как у proxy): закрытые + funding + открытые
    # по текущей цене - комиссии открытия открытых лотов
    full_total = net_pnl + funding_pnl + unrealized_total - open_fees
    return net_pnl + funding_pnl, full_total


def _num(x):
    """Decimal -> float с 12 значащими цифрами (без хвостов от деления)."""
    return float(f"{float(x):.12g}")


def format_stack_yaml(direction, open_lots):
    """Открытые лоты -> блок `stack:` в формате конфига бота.

    fee - полная комиссия входа на initial_qty (бот считает комиссию на монету
    как fee / initial_qty), поэтому остаток комиссии лота пересчитывается на
    open_qty. Порядок: Short - по возрастанию цены, Long - по убыванию.
    """
    lots = sorted(open_lots, key=lambda l: l["price"],
                  reverse=(direction == "Long"))
    lines = ["stack:", "    entries:"]
    for l in lots:
        fee_full = l["fee"] * l["open_qty"] / l["qty"]
        lines += [
            f"    -   price: {_num(l['price'])}",
            f"        qty: {_num(l['qty'])}",
            f"        fee: {_num(fee_full)}",
            f"        initial_qty: {_num(l['open_qty'])}",
        ]
    return "\n".join(lines)


def save_to_db(dsn, symbol, direction, closed_lots, open_lots):
    """Пишет результат расчёта в таблицы closed_lots и open_lots.

    Таблицы должны существовать заранее: скрипт их не создаёт и не меняет.
    Строки этого символа и этого направления (Short/Long) удаляются и
    записываются заново в одной транзакции, строки других символов и
    другого направления не затрагиваются.
    """
    import psycopg2
    import psycopg2.errors
    from psycopg2 import sql
    from psycopg2.extras import execute_values

    closed_rows = [
        (symbol, c["direction"], c["open_exec_id"], c["close_exec_id"],
         c["open_time"], c["close_time"], c["open_price"], c["close_price"],
         c["qty"], c["gross_pnl"], c["fees"], c["net_pnl"])
        for c in closed_lots
    ]
    open_rows = [
        (symbol, l["side"], l["exec_id"], l["time"], l["price"],
         l["open_qty"], l["qty"], -l["fee"])   # остаток комиссии тоже со знаком минус
        for l in open_lots
    ]

    closed_cols = ("symbol, direction, open_exec_id, close_exec_id, open_time, "
                   "close_time, open_price, close_price, qty, gross_pnl, fees, net_pnl")
    open_cols = ("symbol, side, open_exec_id, open_time, open_price, "
                 "open_qty, remaining_qty, remaining_fee")

    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            for table, cols, rows, dir_col in (
                (CLOSED_TABLE, closed_cols, closed_rows, "direction"),
                (OPEN_TABLE, open_cols, open_rows, "side"),
            ):
                cur.execute(
                    sql.SQL("DELETE FROM {} WHERE symbol = %s AND {} = %s")
                    .format(sql.Identifier(table), sql.Identifier(dir_col)),
                    (symbol, direction))
                if rows:
                    execute_values(
                        cur,
                        sql.SQL("INSERT INTO {} ({}) VALUES %s").format(
                            sql.Identifier(table), sql.SQL(cols)),
                        rows, page_size=1000)
        conn.commit()
    except psycopg2.errors.UndefinedTable as err:
        conn.rollback()
        sys.exit(f"ОШИБКА: таблица не найдена ({err.diag.message_primary}). "
                 f"Создайте {CLOSED_TABLE} и {OPEN_TABLE} заранее.")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    print(f"Записано в базу ({symbol}, {direction}): {CLOSED_TABLE} - {len(closed_rows)} строк, "
          f"{OPEN_TABLE} - {len(open_rows)} строк")


def save_bot_closes(dsn, symbol, direction, bots, closed_lots):
    """Пишет закрытия в bot_closed_lots: строки символа, направления и
    этих ботов (по close_bot) удаляются и записываются заново."""
    import psycopg2
    import psycopg2.errors
    from psycopg2 import sql
    from psycopg2.extras import execute_values

    rows = [
        (symbol, c["direction"], c["open_bot"], c["close_bot"],
         c["open_exec_id"], c["close_exec_id"], c["open_time"], c["close_time"],
         c["open_price"], c["close_price"], c["qty"],
         c["gross_pnl"], c["fees"], c["net_pnl"])
        for c in closed_lots
    ]
    cols = ("symbol, direction, open_bot, close_bot, open_exec_id, close_exec_id, "
            "open_time, close_time, open_price, close_price, qty, "
            "gross_pnl, fees, net_pnl")

    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute(
                sql.SQL("DELETE FROM {} WHERE symbol = %s AND direction = %s "
                        "AND close_bot = ANY(%s)")
                .format(sql.Identifier(BOT_CLOSED_TABLE)),
                (symbol, direction, list(bots)))
            if rows:
                execute_values(
                    cur,
                    sql.SQL("INSERT INTO {} ({}) VALUES %s").format(
                        sql.Identifier(BOT_CLOSED_TABLE), sql.SQL(cols)),
                    rows, page_size=1000)
        conn.commit()
    except psycopg2.errors.UndefinedTable as err:
        conn.rollback()
        sys.exit(f"ОШИБКА: таблица не найдена ({err.diag.message_primary}). "
                 f"Создайте {BOT_CLOSED_TABLE} заранее.")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    print(f"Записано в {BOT_CLOSED_TABLE} ({symbol}, {direction}): {len(rows)} строк")


def print_bot_report(direction, bots, closed_lots, open_lots, current_price=None):
    """Сводка по закрытиям бота: сколько в плюс/минус и список убыточных."""
    print(f"\n{'=' * 60}\n{direction.upper()} | боты: {', '.join(bots)}\n{'=' * 60}")

    plus = [c for c in closed_lots if c["net_pnl"] > 0]
    minus = [c for c in closed_lots if c["net_pnl"] < 0]
    zero = len(closed_lots) - len(plus) - len(minus)
    total = sum((c["net_pnl"] for c in closed_lots), Decimal(0))

    print(f"Закрытий всего: {len(closed_lots)}")
    print(f"  в плюс:  {len(plus):>5}  сумма {sum((c['net_pnl'] for c in plus), Decimal(0)):+.6f}")
    print(f"  в минус: {len(minus):>5}  сумма {sum((c['net_pnl'] for c in minus), Decimal(0)):+.6f}")
    if zero:
        print(f"  в ноль:  {zero:>5}")
    print(f"Net PnL закрытий (с комиссиями): {total:+.6f}")
    print("Funding в режиме --bot не учитывается (он общий на всю сторону)")

    if minus:
        print("\nЗакрытия в минус:")
        print(f"  {'закрыто':<19}  {'открыто':<19}  {'open':>11}  {'close':>11}  "
              f"{'qty':>10}  {'net_pnl':>11}")
        for c in sorted(minus, key=lambda x: x["close_time"]):
            print(f"  {c['close_time']:%Y-%m-%d %H:%M:%S}  "
                  f"{c['open_time']:%Y-%m-%d %H:%M:%S}  "
                  f"{c['open_price']:>11.6f}  {c['close_price']:>11.6f}  "
                  f"{c['qty']:>10.4f}  {c['net_pnl']:>+11.6f}")

    open_qty = sum((l["qty"] for l in open_lots), Decimal(0))
    line = f"\nОткрытых лотов: {len(open_lots)}, объём {open_qty}"
    if current_price is not None and open_lots:
        upnl = sum((unrealized_pnl(l, current_price) for l in open_lots), Decimal(0))
        line += f", нереализованный PnL {upnl:+.6f} (цена {current_price})"
    print(line)


def utc_day(moment: datetime) -> date:
    """День по UTC (время без зоны считается UTC)."""
    if moment.tzinfo is None:
        return moment.date()
    return moment.astimezone(timezone.utc).date()


def daily_closes(closed_lots, first_day: date, last_day: date):
    """Закрытые лоты по дням закрытия (UTC): список (день, число лотов,
    net PnL) подряд от first_day до last_day, пустые дни - нули."""
    by_day = {}
    for c in closed_lots:
        day = utc_day(c["close_time"])
        cnt, pnl = by_day.get(day, (0, Decimal(0)))
        by_day[day] = (cnt + 1, pnl + c["net_pnl"])

    # Закрытия после last_day (часы машины) тоже не теряем
    if by_day:
        last_day = max(last_day, max(by_day))

    rows = []
    day = first_day
    while day <= last_day:
        cnt, pnl = by_day.get(day, (0, Decimal(0)))
        rows.append((day, cnt, pnl))
        day += timedelta(days=1)
    return rows


def print_daily(direction, closed_lots, since: datetime):
    """Таблица по дням (UTC): число закрытых лотов и net PnL."""
    today = datetime.now(timezone.utc).date()
    rows = daily_closes(closed_lots, since.date(), today)
    print(f"\nПо дням (UTC), {direction.upper()}:")
    print(f"  {'дата':<10}  {'закрытий':>8}  {'net PnL':>13}")
    for day, cnt, pnl in rows:
        print(f"  {day:%Y-%m-%d}  {cnt:>8}  {pnl:>+13.6f}")


def write_csv(path, closed_lots):
    cols = ["direction", "open_time", "close_time", "open_exec_id", "close_exec_id",
            "qty", "open_price", "close_price", "gross_pnl", "fees", "net_pnl"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(closed_lots)
    print(f"\nCSV записан: {path}")


def selftest():
    from datetime import datetime, timedelta, timezone
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def ex(i, side, price, qty):
        return {"exec_id": str(i), "exec_time": t0 + timedelta(minutes=i),
                "side": side, "price": D(price), "qty": D(qty), "fee": D(0)}

    # шорты: 1@100, 2@110, 1@105; потом Buy 2.5@100
    closed_lots, left = match_lots([
        ex(1, "Sell", 100, 1), ex(2, "Sell", 110, 2), ex(3, "Sell", 105, 1),
        ex(4, "Buy", 100, "2.5"),
    ])
    assert [(c["qty"], c["open_price"]) for c in closed_lots] == [
        (D(2), D(110)), (D("0.5"), D(105))]
    assert sum(c["gross_pnl"] for c in closed_lots) == D(20) + D("2.5")
    assert sorted((l["qty"], l["price"]) for l in left) == [
        (D("0.5"), D(105)), (D(1), D(100))]

    # компенсация шорта: лоты 1@100, 2@110, 1@105; Buy 2.5@120 с меткой comp-
    # гасит дальние: 1@100, 1@105, 0.5@110
    comp = ex(4, "Buy", 120, "2.5")
    comp["link"] = COMP_LINK_PREFIX + "1"
    closed_lots, left = match_lots([
        ex(1, "Sell", 100, 1), ex(2, "Sell", 110, 2), ex(3, "Sell", 105, 1),
        comp,
    ])
    assert [(c["qty"], c["open_price"]) for c in closed_lots] == [
        (D(1), D(100)), (D(1), D(105)), (D("0.5"), D(110))]
    assert [(l["qty"], l["price"]) for l in left] == [(D("1.5"), D(110))]

    # после компенсации обычное закрытие снова гасит ближний лот
    closed_lots, left = match_lots([
        ex(1, "Sell", 100, 1), ex(2, "Sell", 110, 1), ex(3, "Sell", 120, 1),
        comp, ex(5, "Sell", 125, 1), ex(6, "Buy", 115, 1),
    ])
    # comp гасит 1@100, 1@110, 0.5@120; обычный Buy - ближний 1@125
    assert [(c["qty"], c["open_price"]) for c in closed_lots] == [
        (D(1), D(100)), (D(1), D(110)), (D("0.5"), D(120)), (D(1), D(125))]
    assert [(l["qty"], l["price"]) for l in left] == [(D("0.5"), D(120))]

    # компенсация лонга: лоты 1@100, 1@120, 1@110; Sell 1.5@90 comp- гасит
    # дальние: 1@120, 0.5@110; обычная метка (не comp-) - ближние
    comp = ex(4, "Sell", 90, "1.5")
    comp["link"] = COMP_LINK_PREFIX + "2"
    closed_lots, left = match_lots([
        ex(1, "Buy", 100, 1), ex(2, "Buy", 120, 1), ex(3, "Buy", 110, 1), comp,
    ])
    assert [(c["qty"], c["open_price"]) for c in closed_lots] == [
        (D(1), D(120)), (D("0.5"), D(110))]
    assert sorted((l["qty"], l["price"]) for l in left) == [
        (D("0.5"), D(110)), (D(1), D(100))]
    plain = ex(4, "Sell", 90, 1)
    plain["link"] = "grid-123"
    closed_lots, _ = match_lots([ex(1, "Buy", 100, 1), ex(2, "Buy", 120, 1), plain])
    assert closed_lots[0]["open_price"] == D(100)

    # разворот: лонг-лот 1@100, Sell 3@110 -> исключение
    try:
        match_lots([ex(1, "Buy", 100, 1), ex(2, "Sell", 110, 3)])
    except PositionReversalError:
        pass
    else:
        raise AssertionError("ожидалось PositionReversalError")

    # закрытие ровно в ноль - не разворот
    closed_lots, left = match_lots([ex(1, "Buy", 100, 1), ex(2, "Sell", 110, 1)])
    assert len(closed_lots) == 1 and closed_lots[0]["gross_pnl"] == D(10) and not left

    # нереализованный PnL: шорт 2@100 при цене 110 -> -20, лонг 2@100 -> +20
    short_lot = {"side": "Short", "price": D(100), "qty": D(2)}
    long_lot = {"side": "Long", "price": D(100), "qty": D(2)}
    assert unrealized_pnl(short_lot, D(110)) == D(-20)
    assert unrealized_pnl(long_lot, D(110)) == D(20)

    # выбор цены из тикера
    ticker = {"lastPrice": D("1.0"), "markPrice": D("1.1"),
              "bid1Price": D("0.9"), "ask1Price": D("1.2")}
    assert pick_price(ticker, "Short", "lastPrice") == D("1.0")
    assert pick_price(ticker, "Short", "markPrice") == D("1.1")
    assert pick_price(ticker, "Short", "book") == D("1.2")
    assert pick_price(ticker, "Long", "book") == D("0.9")

    # блок stack: шорт по возрастанию цены, комиссия пересчитывается на open_qty
    lots = [
        {"price": D("0.0027314"), "qty": D(100), "open_qty": D(200), "fee": D("0.00015023")},
        {"price": D("0.0023983"), "qty": D(400), "open_qty": D(400), "fee": D("0.00052763")},
    ]
    out = format_stack_yaml("Short", lots)
    assert out.index("0.0023983") < out.index("0.0027314")
    assert "fee: 0.00030046" in out and "initial_qty: 200.0" in out
    assert out.index("0.0027314") < out.index("qty: 100.0")
    # строгий режим: закрытие шорта без открытого лота -> OrphanCloseError
    try:
        match_lots([ex(1, "Buy", 100, 1)], direction="Short")
    except OrphanCloseError:
        pass
    else:
        raise AssertionError("ожидалось OrphanCloseError")
    # строгий режим: обычный грид проходит, боты переносятся в закрытия
    e1, e2 = ex(1, "Sell", 110, 1), ex(2, "Buy", 100, 1)
    e1["bot"], e2["bot"] = "g1", "g2"
    closed_lots, left = match_lots([e1, e2], direction="Short")
    assert closed_lots[0]["open_bot"] == "g1" and closed_lots[0]["close_bot"] == "g2"

    # --daily: день закрытия по UTC, пустые дни - нули
    tz_plus2 = timezone(timedelta(hours=2))
    lots = [
        # 2026-01-02 01:30 по UTC+2 = 2026-01-01 23:30 UTC
        {"close_time": datetime(2026, 1, 2, 1, 30, tzinfo=tz_plus2),
         "net_pnl": D("1.5")},
        {"close_time": datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc),
         "net_pnl": D("-0.5")},
        {"close_time": datetime(2026, 1, 3, 0, 0, tzinfo=timezone.utc),
         "net_pnl": D("2")},
    ]
    rows = daily_closes(lots, date(2026, 1, 1), date(2026, 1, 4))
    assert rows == [
        (date(2026, 1, 1), 2, D("1.0")),
        (date(2026, 1, 2), 0, D(0)),
        (date(2026, 1, 3), 1, D("2")),
        (date(2026, 1, 4), 0, D(0)),
    ], rows
    print("selftest OK")


def main():
    parser = argparse.ArgumentParser(description="Расчёт закрытых лотов")
    parser.add_argument("symbol", nargs="?")
    parser.add_argument("--since", type=parse_since, default=None,
                        help="дата начала расчёта YYYY-MM-DD (UTC), обязательно")
    parser.add_argument("--dsn", default=os.environ.get("PG_DSN"))
    parser.add_argument("--table", default=DEFAULT_TABLE)
    parser.add_argument("--side", choices=("short", "long", "both"), default="both",
                        help="какую позицию считать (по умолчанию обе)")
    parser.add_argument("--csv", default=None, help="сохранить закрытые лоты в CSV")
    parser.add_argument("--stack", action="store_true",
                        help="напечатать открытые лоты как блок stack для конфига бота")
    parser.add_argument("--price", default=None,
                        help="текущая цена вручную (по умолчанию берётся с биржи)")
    parser.add_argument("--price-type", choices=("lastPrice", "markPrice", "book"),
                        default="lastPrice",
                        help="какую цену брать с биржи: lastPrice (по умолчанию), "
                             "markPrice или book (ask1 для шорта, bid1 для лонга)")
    parser.add_argument("--bot", action="append", default=None,
                        help="только исполнения ордеров этого бота (имя конфига "
                             "из bot_orders), можно несколько раз")
    parser.add_argument("--open-lots", action="store_true",
                        help="напечатать полный список открытых лотов "
                             "(без ключа - только сводка)")
    parser.add_argument("--daily", action="store_true",
                        help="таблица по дням (UTC): закрытые лоты и net PnL "
                             "по дню закрытия, для каждой стороны")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()

    if args.selftest:
        selftest()
        return
    if not args.symbol:
        sys.exit("Укажите SYMBOL")
    if args.since is None:
        sys.exit("Укажите --since YYYY-MM-DD (дата, с которой считать; "
                 "на эту дату позиция должна быть нулевой)")
    since_str = args.since.strftime("%Y-%m-%d")
    if not args.dsn:
        sys.exit("Не задан DSN: укажите --dsn или переменную окружения PG_DSN")

    directions = {"short": ["Short"], "long": ["Long"],
                  "both": ["Short", "Long"]}[args.side]

    # Свежесть базы: proxy догружает недостающие исполнения с since
    proxy_cf = request_proxy_cashflow(
        args.symbol.upper(),
        [DIRECTIONS[d]["open_side"] for d in directions],
        since_str,
    )

    # Источник цены: --price, затем биржа, затем последняя сделка из БД.
    manual_price = D(args.price) if args.price else None
    ticker = None
    db_price = None
    if manual_price is None:
        ticker = fetch_ticker(args.symbol)
        if ticker is None:
            db_price = load_last_price(args.dsn, args.table, args.symbol)
            print("Используется цена последнего исполнения из БД "
                  "(биржа недоступна)", file=sys.stderr)

    all_closed = []
    totals = {}
    stacks = {}
    deposit_sides = {}
    for direction in directions:
        execs = load_execs(args.dsn, args.table, args.symbol, direction,
                           args.since, bots=args.bot)
        print(f"\nЗагружено исполнений {args.symbol} ({direction}) "
              f"с {since_str}: {len(execs)}")
        if not execs:
            continue

        try:
            closed_lots, open_lots = match_lots(
                execs, direction=direction if args.bot else None)
        except OrphanCloseError as err:
            sys.exit(f"ОШИБКА ({direction}): {err}\n"
                     f"Уровень открыл другой бот (добавьте его через --bot) "
                     f"или он открыт до --since.")
        except PositionReversalError as err:
            sys.exit(f"ОШИБКА ({direction}): {err}\n"
                     "Возможные причины: пропущены исполнения открытия, история "
                     "начата не с нулевой позиции, либо одно исполнение развернуло "
                     "позицию.")

        if manual_price is not None:
            current_price = manual_price
        elif ticker is not None:
            current_price = pick_price(ticker, direction, args.price_type)
        else:
            current_price = db_price

        if args.bot:
            print_bot_report(direction, args.bot, closed_lots, open_lots,
                             current_price)
            save_bot_closes(args.dsn, args.symbol, direction, args.bot, closed_lots)
            all_closed.extend(closed_lots)
            stacks[direction] = open_lots
            continue

        funding_pnl = load_funding(args.dsn, args.table, args.symbol, direction,
                                   args.since)
        totals[direction], full_total = print_report(
            direction, closed_lots, open_lots, funding_pnl, current_price,
            show_open_lots=args.open_lots)
        open_qty = sum((l["qty"] for l in open_lots), Decimal(0))
        deposit_sides[direction] = (open_qty, current_price, full_total)
        cf = proxy_cf.get(DIRECTIONS[direction]["open_side"])
        if cf is not None and cf.get("status") in ("ok", "mismatch"):
            print_proxy_check(direction, full_total, open_qty, cf, current_price)
        if args.daily:
            print_daily(direction, closed_lots, args.since)
        all_closed.extend(closed_lots)
        stacks[direction] = open_lots
        save_to_db(args.dsn, args.symbol, direction, closed_lots, open_lots)

    if len(totals) > 1:
        print(f"\n{'=' * 60}\nВСЕГО по {args.symbol} (Short + Long, с Funding): "
              f"{sum(totals.values()):.8f}")
    if deposit_sides:
        print_deposit(args.symbol.upper(), request_proxy_balance(), deposit_sides)
    if args.stack:
        for direction, open_lots in stacks.items():
            side = DIRECTIONS[direction]["open_side"]
            print(f"\n# {direction} (side: {side}), вставить в конфиг бота:")
            print(format_stack_yaml(direction, open_lots))
    if args.csv and all_closed:
        write_csv(args.csv, all_closed)


if __name__ == "__main__":
    main()