"""Один тестовый сценарий. Меняйте параметры в блоке ниже и запускайте:
    python try_fold_planner.py
"""
from pyr_loss_fold_planner import Level, Params, plan

# ---------- ПАРАМЕТРЫ (меняйте) ----------
SIDE = "Buy"            # "Buy" лонг, "Sell" шорт
BID, ASK = 0.162, 0.16205  # ПОДСТАВЬТЕ реальные bid/ask (лонг закрывается по bid, шорт по ask)
LEVELS = [              # (цена входа, объём)
    (0.167380, 6.0),
    (0.163210, 6.0),
    (0.159090, 6.0),
    (0.126520, 10.0),
]
PRM = Params(
    trigger=0.10,       # запуск при L/P выше
    target=0.05,        # цель возврата
    l_min=0.0,          # минимальный L в USDT
    min_pnl=0.0,        # итог ордера не ниже
    fee_taker=0.00055,
    qty_step=1,
    min_qty=1.0,
)
# -----------------------------------------

price = BID if SIDE == "Buy" else ASK
levels = [Level(pr, q, pr * q * PRM.fee_taker) for pr, q in LEVELS]   # входная комиссия по taker

r = plan(levels, price, SIDE, PRM)
print(f"сторона={SIDE} цена плана={price:.6f}")
print(f"L={r.L:.4f}  P={r.P:.4f}  L/P={r.ratio:.3f}  бюджет убытка={r.budget:.4f}")
print(f"запуск: {'да' if r.triggered else 'нет'}  ({r.reason})")
if r.pieces:
    by_level = {pc.level_idx: pc for pc in r.pieces}
    print("\nуровень  цена        роль    было    списано  осталось      pnl")
    for i, lv in enumerate(levels):
        pc = by_level.get(i)
        role = pc.role if pc else "-"
        qty = pc.qty if pc else 0.0
        pnl = pc.pnl if pc else 0.0
        print(f"{i:>5}  {lv.price:>10.6f}  {role:<6}  {lv.qty:>6.3f}  {qty:>7.3f}  {lv.qty - qty:>8.3f}  {pnl:>9.5f}")
    print(f"\nордер: объём={r.total_qty:.3f}  pnl={r.pnl:.4f}")
    print(f"L/P после: {r.ratio_after:.3f}")