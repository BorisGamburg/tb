def calc_net_loss(
    main_side: str,
    main_qty: float,
    main_entry: float,
    hedge_qty: float,
    hedge_entry: float,
    bid: float,
    ask: float,
    hedge_fee: float = 0.0,
) -> float:
    """
    Чистый (нереализованный) убыток: основная позиция + хедж.
    Убыток > 0, прибыль < 0.

    s = +1 для основной в лонге, -1 для основной в шорте:
        Loss = s * [Qm * (Em - P_main) - Qh * (Eh - P_hedge)]

    Лонг закрывается по bid, шорт по ask:
        основная Buy  -> P_main = bid, хедж (Sell) -> P_hedge = ask
        основная Sell -> P_main = ask, хедж (Buy)  -> P_hedge = bid

    hedge_fee — комиссии открытия текущих уровней хеджа (>= 0),
    увеличивают убыток.
    """
    if main_side == "Buy":
        s, p_main, p_hedge = 1.0, bid, ask
    elif main_side == "Sell":
        s, p_main, p_hedge = -1.0, ask, bid
    else:
        raise ValueError(f"Некорректная сторона основной позиции: {main_side}")

    main_loss = main_qty * (main_entry - p_main)
    hedge_profit = hedge_qty * (hedge_entry - p_hedge)
    return s * (main_loss - hedge_profit) + hedge_fee


def calc_required_protect_ratio_by_limit(
    main_side: str,
    main_qty: float,
    main_entry: float,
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

    max_loss_ratio — лимит чистого убытка в долях депозита (10% -> 0.10).
    Учитывается только текущее состояние (реальный хедж и цена),
    история набора/сворачивания хеджа не нужна.
    """
    if balance <= 0 or max_loss_ratio <= 0:
        raise ValueError(
            f"Ошибка расчета защиты: некорректный баланс или лимит "
            f"(balance={balance}, max_loss_ratio={max_loss_ratio})"
        )

    net_loss = calc_net_loss(
        main_side=main_side,
        main_qty=main_qty,
        main_entry=main_entry,
        hedge_qty=hedge_qty,
        hedge_entry=hedge_entry,
        bid=bid,
        ask=ask,
        hedge_fee=hedge_fee,
    )
    loss_limit = max_loss_ratio * balance

    return min(max(0.0, net_loss / loss_limit), 1.0)
