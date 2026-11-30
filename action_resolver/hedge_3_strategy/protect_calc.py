def calc_required_protect_ratio(
    unrealised_pnl: float,
    entry_price: float,
    main_qty: float,
    protect_ratio_factor: float,
    max_hedge_ratio: float,
    protect_ratio_offset: float = 0.0,
) -> float:
    """
    Требуемая доля защиты: прямая y = k * x + b, ограниченная [0, max].

    x — знаковый убыток (доля от стоимости позиции на входе,
        при прибыли отрицательный),
    k — protect_ratio_factor (наклон),
    b — protect_ratio_offset (смещение, в долях основной позиции).
    """
    signed_loss_ratio = calc_signed_loss_ratio(
        unrealised_pnl=unrealised_pnl,
        entry_price=entry_price,
        main_qty=main_qty,
    )

    raw_ratio = (
        signed_loss_ratio * protect_ratio_factor
        + protect_ratio_offset
    )

    return min(
        max(0.0, raw_ratio),
        max_hedge_ratio,
    )

def calc_required_hedge_qty(
    unrealised_pnl: float,
    entry_price: float,
    main_qty: float,
    protect_ratio_factor: float,
    max_hedge_ratio: float,
    protect_ratio_offset: float = 0.0,
) -> float:
    protect_ratio = calc_required_protect_ratio(
        unrealised_pnl=unrealised_pnl,
        entry_price=entry_price,
        main_qty=main_qty,
        protect_ratio_factor=protect_ratio_factor,
        max_hedge_ratio=max_hedge_ratio,
        protect_ratio_offset=protect_ratio_offset,
    )
    return (
        protect_ratio *
        main_qty
    )

def calc_signed_loss_ratio(
    unrealised_pnl: float,
    entry_price: float,
    main_qty: float,
) -> float:
    """
    Возвращает знаковую долю убытка относительно стоимости позиции
    на момент входа: убыток > 0, прибыль < 0.
    """

    entry_value = entry_price * main_qty

    if entry_value <= 0:
        raise ValueError(
            f"Ошибка расчета защиты: "
            f"некорректная стоимость позиции "
            f"(entry_price={entry_price}, "
            f"main_qty={main_qty})"
        )

    return -unrealised_pnl / entry_value

def calc_loss_ratio(
    unrealised_pnl: float,
    entry_price: float,
    main_qty: float,
) -> float:
    """
    Возвращает долю текущего убытка относительно стоимости позиции
    на момент входа.

    Прибыль считается как отсутствие убытка (0.0).
    """

    return max(
        0.0,
        calc_signed_loss_ratio(
            unrealised_pnl=unrealised_pnl,
            entry_price=entry_price,
            main_qty=main_qty,
        ),
    )


# ---------------------------------------------------------------------------
# Защита по лимиту чистого убытка от депозита (новая схема, пока не подключена)
# ---------------------------------------------------------------------------

def calc_net_loss(
    main_side: str,
    main_qty: float,
    main_entry: float,
    hedge_qty: float,
    hedge_entry: float,
    bid: float,
    ask: float,
) -> float:
    """
    Чистый (нереализованный) убыток: основная позиция + хедж.
    Убыток > 0, прибыль < 0.

    s = +1 для основной в лонге, -1 для основной в шорте:
        Loss = s * [Qm * (Em - P_main) - Qh * (Eh - P_hedge)]

    Лонг закрывается по bid, шорт по ask:
        основная Buy  -> P_main = bid, хедж (Sell) -> P_hedge = ask
        основная Sell -> P_main = ask, хедж (Buy)  -> P_hedge = bid
    """
    if main_side == "Buy":
        s, p_main, p_hedge = 1.0, bid, ask
    elif main_side == "Sell":
        s, p_main, p_hedge = -1.0, ask, bid
    else:
        raise ValueError(f"Некорректная сторона основной позиции: {main_side}")

    main_loss = main_qty * (main_entry - p_main)
    hedge_profit = hedge_qty * (hedge_entry - p_hedge)
    return s * (main_loss - hedge_profit)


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
    )
    loss_limit = max_loss_ratio * balance

    return min(max(0.0, net_loss / loss_limit), 1.0)
