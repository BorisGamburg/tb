"""
Подбор лотов: какое закрытие какие лоты погасило. Только расчёт, без базы
и биржи. Правила - в описании tools/calc_closed_lots.py.
"""
import heapq
from decimal import Decimal
from itertools import count

# Метка компенсационных закрытий (orderLinkId ордера Компенсатора): такое
# закрытие гасит дальние лоты, а не ближние.
COMP_LINK_PREFIX = "comp-"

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
                "seq": next(seq),
            }
            if is_buy:
                heapq.heappush(longs, (price, lot["seq"], lot))
            else:
                heapq.heappush(shorts, (-price, lot["seq"], lot))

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


def compensation_order(open_lots, direction):
    """Открытые лоты одной позиции в том порядке, в котором их гасит
    компенсационное закрытие (тот же порядок, что у pick_far_lot):
    шорт - с самой низкой цены входа, лонг - с самой высокой,
    при равной цене - сначала более поздний лот."""
    if direction == "Short":
        return sorted(open_lots, key=lambda lot: (lot["price"], -lot["seq"]))
    return sorted(open_lots, key=lambda lot: (-lot["price"], -lot["seq"]))
