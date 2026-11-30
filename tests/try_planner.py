"""Один вариант запуска планировщика. Меняй параметры ниже и запускай:

    python try_planner.py
    python try_planner.py 0.105          (только цена закрытия)

Модуль pyr_close_planner.py лежит в prog/action_resolver/pyramid_2_strategy/
(или в этом же каталоге).
"""
import os
import sys
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "prog"))
sys.path.insert(0, HERE)
try:
    from action_resolver.pyramid_2_strategy.pyr_close_planner import (
        plan_close, level_infos,
    )
except ImportError:
    from pyr_close_planner import plan_close, level_infos

# ===================== ЗДЕСЬ МЕНЯЙ ПАРАМЕТРЫ =====================
SIDE = "Sell"          # "Buy" (лонг) или "Sell" (шорт) - сторона позиции
CLOSE_PRICE = 0.112    # цена исполнения закрытия (лонг: bid, шорт: ask)
QTY_STEP = 1.0
MIN_QTY = 1.0
FEE_TAKER = 0.00055    # 0.055%
MIN_PNL = 0.0          # минимальный итог закрытия, USDT

# Стек: (цена входа, qty, комиссия входа за весь уровень). Реальный ARIAUSDT.
STACK = [
    (0.05963077, 13, 0.00085273), (0.0606, 14, 0.00033936),
    (0.0622, 13, 0.00088946), (0.06387, 16, 0.0004864),
    (0.0775, 11, 0.00093775), (0.08075, 13, 0.00115473),
    (0.08117, 10, 0.00089287), (0.08146, 14, 0.00125449),
    (0.08203, 17, 0.00153397), (0.10347, 9, 0.00102436),
    (0.11399, 9, 0.00112851), (0.12102, 2, 0.00026625),
    (0.12999, 2, 0.00028598), (0.13538, 2, 0.00029784),
    (0.13673, 2, 0.00010939), (0.1374, 2, 0.00030228),
    (0.13872, 2, 0.00030519), (0.1393, 1, 0.00015323),
    (0.14428, 1, 0.00015871), (0.14485, 1, 0.00015934),
    (0.14621, 1, 0.00016084), (0.15059, 1, 0.00016565),
    (0.15225, 1, 0.00016748), (0.15311, 1, 0.00016843),
    (0.15367, 1, 0.00016904), (0.1573, 1, 0.00017303),
]
# =================================================================

if len(sys.argv) >= 2:
    CLOSE_PRICE = float(sys.argv[1])

entries = [
    SimpleNamespace(price=p, qty=float(q), fee=f, initial_qty=float(q))
    for p, q, f in STACK
]

plan = plan_close(entries, SIDE, CLOSE_PRICE, QTY_STEP, MIN_QTY,
                  FEE_TAKER, MIN_PNL)
infos = level_infos(entries, SIDE, CLOSE_PRICE, QTY_STEP, FEE_TAKER)

take = {}
if plan.found:
    take[plan.target_index] = plan.target_qty
    for d in plan.donors:
        take[d.index] = d.qty
skipped = dict(plan.skipped)

print(f"Сторона: {SIDE}, цена закрытия: {CLOSE_PRICE}, "
      f"комиссия: {FEE_TAKER:.3%}, min_pnl: {MIN_PNL}\n")
print(f"{'Цена входа':>11} {'Qty':>6} {'PnL/монета':>12} {'Роль':>8} "
      f"{'Граница':>9} {'Взять':>7}")
for info in sorted(infos, key=lambda i: i.price, reverse=True):
    role = {"target": "убыток", "donor": "прибыль", "skip": "-"}[info.role]
    border = (f"{skipped[info.index]:.5f}" if info.index in skipped
              else (f"{plan.boundary:.5f}" if plan.found
                    and info.index == plan.target_index else ""))
    got = take.get(info.index)
    mark = ""
    if got:
        mark = "  <-- цель" if info.index == plan.target_index else "  <--"
    print(f"{float(info.price):>11} {float(info.qty):>6g} "
          f"{float(info.net_per_coin):>+12.6f} {role:>8} {border:>9} "
          f"{(f'{got:g}' if got else ''):>7}{mark}")

print()
if not plan.found:
    print(f"ПЛАНА НЕТ, причина: {plan.reason}")
    if plan.skipped:
        print(f"Неготовых целей: {len(plan.skipped)} (цена не дошла до их границы)")
else:
    kind = "целиком" if plan.full else "ЧАСТИЧНО (прибыли не хватает на весь уровень)"
    print(f"Цель: {plan.target_price}, закрываем {plan.target_qty:g} {kind}")
    print("Доноры: " + ", ".join(
        f"{d.price} x {d.qty:g}{' (целиком)' if d.whole else ''}"
        for d in plan.donors))
    print(f"Объём ордера: {plan.total_qty:g}")
    print(f"Ожидаемый итог: {plan.expected_pnl:+.6f} USDT")