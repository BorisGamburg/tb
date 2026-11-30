"""Планировщик закрытия Pyramid2 (чистая функция, без биржи и без состояния).

Принцип: убыточный уровень закрывается целиком за счёт прибыли прибыльных
уровней, итог не ниже min_pnl. Прибыль берётся с наименее прибыльных уровней
(ближайших к цене), и только нужная доля каждого. Если прибыли не хватает на
весь убыточный уровень, он закрывается частично, насколько хватает.

Роли уровней при close_price (чистый результат на монету, с комиссиями):
  > 0  донор (даёт прибыль),  < 0  цель (убыточный),  = 0 или пустой - пропуск.

Цели перебираются от ближайшей к цене к более убыточным. Цель готова, если
цена пересекла границу (по умолчанию средневзвешенная цена цели и ближайшего
донора с комиссиями): для лонга (Buy) цена ниже границы, для шорта (Sell) выше.
Побеждает первая готовая цель, по которой получился план.

Арифметика в Decimal. Количества кратны qty_step.
"""
from dataclasses import dataclass
from decimal import (
    Decimal,
    ROUND_CEILING,
    ROUND_FLOOR,
    ROUND_HALF_UP,
)

BUY = "Buy"
SELL = "Sell"


def _d(value) -> Decimal:
    return Decimal(str(value))


@dataclass(frozen=True)
class LevelInfo:
    index: int
    price: Decimal
    qty: Decimal
    units: int               # количество в шагах qty_step
    net_per_coin: Decimal    # чистый результат закрытия одной монеты
    role: str                # "target" | "donor" | "skip"
    distance: Decimal        # |цена входа - цена закрытия|


@dataclass(frozen=True)
class DonorPart:
    index: int
    price: float
    qty: float               # сколько берём с донора
    whole: bool              # донор берётся целиком


@dataclass(frozen=True)
class ClosePlan:
    found: bool
    reason: str = ""         # причина, если плана нет
    target_index: int | None = None
    target_price: float = 0.0
    target_qty: float = 0.0  # сколько закрываем у цели
    full: bool = False       # цель закрыта целиком
    donors: tuple = ()       # tuple[DonorPart]
    total_qty: float = 0.0   # объём ордера
    expected_pnl: float = 0.0
    plan_price: float = 0.0
    boundary: float | None = None   # граница выбранной цели
    skipped: tuple = ()      # ((index, граница), ...) неготовые цели


def _check_inputs(hedge_side, close_price, qty_step, fee_taker):
    if hedge_side not in (BUY, SELL):
        raise ValueError(f"Unsupported side: {hedge_side}")
    if _d(close_price) <= 0:
        raise ValueError(f"Invalid close price: {close_price}")
    if _d(qty_step) <= 0:
        raise ValueError(f"Invalid qty_step: {qty_step}")
    if not (0 <= _d(fee_taker) < 1):
        raise ValueError(f"Invalid fee_taker: {fee_taker}")


def _to_units(qty: Decimal, step: Decimal) -> int:
    if qty <= 0:
        return 0
    units = (qty / step).to_integral_value(ROUND_HALF_UP)
    # терпимость к шуму float, но никогда не больше реального qty
    if units * step > qty + step * Decimal("1e-6"):
        units -= 1
    return int(units)


def level_infos(entries, hedge_side, close_price, qty_step, fee_taker):
    """Роли и чистый результат на монету для каждого уровня стека."""
    _check_inputs(hedge_side, close_price, qty_step, fee_taker)
    p, step, fee = _d(close_price), _d(qty_step), _d(fee_taker)

    infos = []
    for i, e in enumerate(entries):
        qty = _d(e.qty)
        price = _d(e.price)
        units = _to_units(qty, step)

        initial_raw = getattr(e, "initial_qty", 0) or 0
        initial = _d(initial_raw) if initial_raw > 0 else qty
        entry_fee = _d(e.fee) / initial if initial > 0 else Decimal(0)

        gross = (p - price) if hedge_side == BUY else (price - p)
        net = gross - entry_fee - p * fee

        if units <= 0 or net == 0:
            role = "skip"
        elif net > 0:
            role = "donor"
        else:
            role = "target"
        infos.append(
            LevelInfo(i, price, qty, units, net, role, abs(price - p))
        )
    return infos


def weighted_average_boundary(hedge_side, fee_taker):
    """Граница по умолчанию: средневзвешенная цена цели и партнёра с
    комиссиями (без запаса и допуска). Можно подставить свою функцию
    boundary_fn(target: LevelInfo, partner: LevelInfo) -> цена."""
    fee = _d(fee_taker)

    def boundary(target: LevelInfo, partner: LevelInfo) -> Decimal:
        total_qty = target.qty + partner.qty
        value = target.price * target.qty + partner.price * partner.qty
        if hedge_side == BUY:
            return value * (1 + fee) / (total_qty * (1 - fee))
        return value * (1 - fee) / (total_qty * (1 + fee))

    return boundary


def _plan_for_target(t, donors, step, minq, minp, plan_price, boundary):
    loss_unit = -t.net_per_coin * step          # убыток на шаг, > 0

    def profit_unit(d):
        return d.net_per_coin * step

    def take_from_donors(required):
        remaining = required
        taken = []                              # [донор, шагов]
        for d in donors:
            if remaining <= 0:
                break
            pu = profit_unit(d)
            need = int((remaining / pu).to_integral_value(ROUND_CEILING))
            units = min(d.units, need)
            taken.append([d, units])
            remaining -= units * pu
        return taken, remaining

    # 1) пробуем закрыть цель целиком (точный qty уровня)
    required = -t.net_per_coin * t.qty + minp
    taken, remaining = take_from_donors(required)
    if remaining <= 0:
        full = True
        target_qty = t.qty
        loss = -t.net_per_coin * t.qty
    else:
        # 2) частично: столько, сколько покрывает вся прибыль пула
        pool = sum(d.units * profit_unit(d) for d in donors)
        covered = int(((pool - minp) / loss_unit).to_integral_value(ROUND_FLOOR))
        covered = min(covered, t.units - 1)
        left = t.units - covered
        if covered > 0 and left * step < minq:
            # остаток цели должен остаться не меньше min_qty
            covered = t.units - int((minq / step).to_integral_value(ROUND_CEILING))
        if covered <= 0:
            return None
        taken, remaining = take_from_donors(loss_unit * covered + minp)
        if remaining > 0:
            return None
        full = False
        target_qty = covered * step
        loss = covered * loss_unit

    # остаток донора меньше min_qty -> берём донора целиком
    for item in taken:
        d, units = item
        rest = d.units - units
        if rest > 0 and rest * step < minq:
            item[1] = d.units

    parts = []
    donors_qty = Decimal(0)
    profit = Decimal(0)
    for d, units in taken:
        whole = units == d.units
        qty = d.qty if whole else units * step
        parts.append(DonorPart(d.index, float(d.price), float(qty), whole))
        donors_qty += qty
        profit += units * profit_unit(d)

    total = target_qty + donors_qty
    expected = profit - loss
    if total < minq or expected < minp:
        return None

    return ClosePlan(
        found=True,
        reason="full" if full else "partial",
        target_index=t.index,
        target_price=float(t.price),
        target_qty=float(target_qty),
        full=full,
        donors=tuple(parts),
        total_qty=float(total),
        expected_pnl=float(expected),
        plan_price=plan_price,
        boundary=float(boundary),
    )


def plan_close(
    entries,
    hedge_side,
    close_price,
    qty_step,
    min_qty,
    fee_taker,
    min_pnl=0.0,
    boundary_fn=None,
) -> ClosePlan:
    """Строит план закрытия одного убыточного уровня за счёт прибыльных.

    close_price: цена, по которой ордер реально исполнится
    (для лонга bid, для шорта ask).
    """
    infos = level_infos(entries, hedge_side, close_price, qty_step, fee_taker)
    plan_price = float(close_price)
    p, step = _d(close_price), _d(qty_step)
    minq, minp = _d(min_qty), _d(min_pnl)

    def by_distance(info):
        return (info.distance, info.index)

    targets = sorted((i for i in infos if i.role == "target"), key=by_distance)
    donors = sorted((i for i in infos if i.role == "donor"), key=by_distance)

    if not targets:
        return ClosePlan(False, "no_targets", plan_price=plan_price)
    if not donors:
        return ClosePlan(False, "no_donors", plan_price=plan_price)

    if boundary_fn is None:
        boundary_fn = weighted_average_boundary(hedge_side, fee_taker)

    partner = donors[0]                 # ближайший к цене донор
    skipped = []
    reason = "not_ready"
    for t in targets:
        boundary = _d(boundary_fn(t, partner))
        ready = p < boundary if hedge_side == BUY else p > boundary
        if not ready:
            skipped.append((t.index, float(boundary)))
            continue
        plan = _plan_for_target(
            t, donors, step, minq, minp, plan_price, boundary
        )
        if plan is not None:
            return ClosePlan(
                **{**plan.__dict__, "skipped": tuple(skipped)}
            )
        reason = "zero_coverage"

    return ClosePlan(False, reason, plan_price=plan_price,
                     skipped=tuple(skipped))