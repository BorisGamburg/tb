"""Расчёт требуемой защиты Hedge 3 по лимиту чистого убытка.

Обе стороны символа - по реальному денежному потоку (кэшфлоу) из proxy
(get_side_cashflow), а не по средней цене Bybit:
    cash - деньги по сделкам стороны с даты начала счёта
           (продажи +, покупки -, комиссии -, funding +/-);
    qty  - объём позиции стороны по этим сделкам.

Хеджевая сторона учитывается целиком (все боты на этой стороне), а не
только собственный стек Hedge 3. Чистый убыток = -(результат основной
стороны + результат хеджевой стороны), то есть итог по символу.

calc_hedge_result / calc_net_loss (хедж по стеку) оставлены для тестов
и сравнения; Hedge 3 считает по calc_side_result + calc_ratio_from_net_loss.

Все функции чистые: без биржи и proxy, только числа.
"""


def calc_side_result(
    side: str,
    cash: float,
    qty: float,
    bid: float,
    ask: float,
) -> float:
    """
    Реальный результат стороны символа при закрытии сейчас
    (прибыль > 0, убыток < 0), по кэшфлоу:
        шорт (Sell): cash - qty * ask    (откуп по ask)
        лонг (Buy):  cash + qty * bid    (продажа по bid)
    """
    if side == "Sell":
        return cash - qty * ask
    if side == "Buy":
        return cash + qty * bid
    raise ValueError(f"Некорректная сторона позиции: {side}")


def calc_ratio_from_net_loss(
    net_loss: float,
    balance: float,
    max_loss_ratio: float,
) -> float:
    """
    Требуемая доля защиты (0..1) по чистому убытку (убыток > 0):

        защита = чистый убыток / (max_loss_ratio * balance)
    """
    if balance <= 0 or max_loss_ratio <= 0:
        raise ValueError(
            f"Ошибка расчета защиты: некорректный баланс или лимит "
            f"(balance={balance}, max_loss_ratio={max_loss_ratio})"
        )
    loss_limit = max_loss_ratio * balance
    return min(max(0.0, net_loss / loss_limit), 1.0)


def calc_main_result(
    main_side: str,
    main_cash: float,
    main_qty: float,
    bid: float,
    ask: float,
) -> float:
    """
    Реальный результат основной позиции при закрытии сейчас
    (прибыль > 0, убыток < 0):
        шорт (Sell): cash - qty * ask    (откуп по ask)
        лонг (Buy):  cash + qty * bid    (продажа по bid)
    """
    if main_side == "Sell":
        return main_cash - main_qty * ask
    if main_side == "Buy":
        return main_cash + main_qty * bid
    raise ValueError(f"Некорректная сторона основной позиции: {main_side}")


def calc_breakeven(main_side: str, main_cash: float, main_qty: float) -> float | None:
    """Реальная цена безубытка основной позиции (результат = 0)."""
    if main_qty <= 0:
        return None
    if main_side == "Sell":
        return main_cash / main_qty
    return -main_cash / main_qty


def calc_hedge_result(
    main_side: str,
    hedge_qty: float,
    hedge_entry: float,
    hedge_fee: float,
    bid: float,
    ask: float,
) -> float:
    """
    Результат хеджа при закрытии сейчас, минус комиссии открытия.
    Хедж противоположен основной позиции:
        основная Sell -> хедж лонг, закрывается по bid;
        основная Buy  -> хедж шорт, закрывается по ask.
    """
    if main_side == "Sell":
        profit = hedge_qty * (bid - hedge_entry)
    elif main_side == "Buy":
        profit = hedge_qty * (hedge_entry - ask)
    else:
        raise ValueError(f"Некорректная сторона основной позиции: {main_side}")
    return profit - hedge_fee


def calc_net_loss(
    main_side: str,
    main_cash: float,
    main_qty: float,
    hedge_qty: float,
    hedge_entry: float,
    bid: float,
    ask: float,
    hedge_fee: float = 0.0,
) -> float:
    """
    Чистый убыток: основная позиция (по кэшфлоу) + хедж (по стеку).
    Убыток > 0, прибыль < 0.
    """
    main_result = calc_main_result(main_side, main_cash, main_qty, bid, ask)
    hedge_result = calc_hedge_result(
        main_side, hedge_qty, hedge_entry, hedge_fee, bid, ask)
    return -(main_result + hedge_result)


def calc_required_protect_ratio(
    main_side: str,
    main_cash: float,
    main_qty: float,
    hedge_qty: float,
    hedge_entry: float,
    bid: float,
    ask: float,
    balance: float,
    max_loss_ratio: float,
    hedge_fee: float = 0.0,
) -> float:
    """
    Требуемая доля защиты (0..1):

        защита = чистый убыток / (max_loss_ratio * balance)

    max_loss_ratio - лимит чистого убытка в долях депозита (10% -> 0.10).
    """
    if balance <= 0 or max_loss_ratio <= 0:
        raise ValueError(
            f"Ошибка расчета защиты: некорректный баланс или лимит "
            f"(balance={balance}, max_loss_ratio={max_loss_ratio})"
        )

    net_loss = calc_net_loss(
        main_side=main_side,
        main_cash=main_cash,
        main_qty=main_qty,
        hedge_qty=hedge_qty,
        hedge_entry=hedge_entry,
        bid=bid,
        ask=ask,
        hedge_fee=hedge_fee,
    )
    loss_limit = max_loss_ratio * balance

    return min(max(0.0, net_loss / loss_limit), 1.0)
