"""Один пример расчёта требуемой защиты, с печатью входа и выхода.

Запуск из корня проекта:
    python tests/demo_protect_calc.py

Числа можно менять прямо здесь, в блоке «Входные данные».
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from action_resolver.hedge_3_strategy.protect_calc import (
    calc_net_loss,
    calc_required_protect_ratio_by_limit,
)

# --- Входные данные ---------------------------------------------------------
# Строка 3 из таблицы: основная шорт, уже стоят 2 хеджа (110 и 121.11),
# цена дошла до 133.61 — сейчас должен ставиться 3-й хедж (защита 30%).
main_side = "Sell"      # сторона основной позиции: "Buy" или "Sell"
main_qty = 1.0          # объём основной позиции, монет
main_entry = 100.0      # средняя цена входа основной позиции
hedge_qty = 0.2         # объём хеджа, монет
hedge_entry = 115.5556  # средняя цена входа хеджа
bid = 133.61
ask = 133.61
balance = 1000.0        # депозит
max_loss_ratio = 0.10   # protect_max_loss_pct = 10%
# ---------------------------------------------------------------------------

net_loss = calc_net_loss(
    main_side=main_side,
    main_qty=main_qty,
    main_entry=main_entry,
    hedge_qty=hedge_qty,
    hedge_entry=hedge_entry,
    bid=bid,
    ask=ask,
)

ratio = calc_required_protect_ratio_by_limit(
    main_side=main_side,
    main_qty=main_qty,
    main_entry=main_entry,
    hedge_qty=hedge_qty,
    hedge_entry=hedge_entry,
    bid=bid,
    ask=ask,
    balance=balance,
    max_loss_ratio=max_loss_ratio,
)

loss_limit = max_loss_ratio * balance
current_ratio = hedge_qty / main_qty

print("INPUT")
print(f"  main:     side={main_side}  qty={main_qty} coin  entry={main_entry}")
print(f"  hedge:    qty={hedge_qty} coin  entry={hedge_entry}")
print(f"  price:    bid={bid}  ask={ask}")
print(f"  deposit:  {balance}  limit {max_loss_ratio:.0%} = {loss_limit}")
print()
print("OUTPUT")
print(f"  net loss:     {net_loss:.2f}  ({net_loss / loss_limit:.1%} of limit)")
print(f"  cur protect:  {current_ratio:.1%}")
print(f"  req protect:  {ratio:.1%}")
