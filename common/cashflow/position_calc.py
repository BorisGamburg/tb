"""Позиция стороны символа по реальному денежному потоку (кэшфлоу), а не по
средней цене Bybit. Суммы - из proxy (get_side_cashflow):
    cash - деньги по сделкам стороны с даты начала счёта
           (продажи +, покупки -, комиссии -, funding +/-);
    qty  - объём позиции стороны по этим сделкам.
side - сторона позиции Bybit: "Sell" (шорт) или "Buy" (лонг).

Общие для всех, кому нужна позиция по кэшфлоу: Hedge 3 (защита) и
api_server (линии позиций на графике клиента). Чистые функции: только числа.
"""


def calc_side_result(
    side: str,
    cash: float,
    qty: float,
    bid: float,
    ask: float,
) -> float:
    """
    Реальный результат стороны при закрытии сейчас
    (прибыль > 0, убыток < 0):
        шорт (Sell): cash - qty * ask    (откуп по ask)
        лонг (Buy):  cash + qty * bid    (продажа по bid)
    """
    if side == "Sell":
        return cash - qty * ask
    if side == "Buy":
        return cash + qty * bid
    raise ValueError(f"Некорректная сторона позиции: {side}")


def calc_breakeven(side: str, cash: float, qty: float) -> float | None:
    """
    Реальная цена безубытка стороны - цена, при закрытии по которой
    результат = 0:
        шорт (Sell): cash / qty        лонг (Buy): -cash / qty
    None, если позиции нет (qty <= 0). Может быть <= 0: тогда сторона
    в плюсе (лонг) или в минусе (шорт) при любой цене.
    """
    if qty <= 0:
        return None
    if side == "Sell":
        return cash / qty
    if side == "Buy":
        return -cash / qty
    raise ValueError(f"Некорректная сторона позиции: {side}")
