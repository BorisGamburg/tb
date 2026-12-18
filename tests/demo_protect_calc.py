"""Один пример расчёта требуемой защиты, с печатью входа и выхода.

Запуск из корня проекта:
    python tests/demo_protect_calc.py

Числа можно менять прямо здесь, в блоке «Входные данные».
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.cashflow.position_calc import calc_breakeven, calc_side_result
from action_resolver.hedge_3_strategy.protect_calc import (
    calc_net_loss,
    calc_required_protect_ratio,
)

# --- Входные данные ---------------------------------------------------------
# Строка 3 из таблицы: основная шорт, уже стоят 2 хеджа (110 и 121.11),
# цена дошла до 133.61 — сейчас должен ставиться 3-й хедж (защита 30%).
main_side = "Sell"      # сторона основной позиции: "Buy" или "Sell"
main_qty = 1.0          # объём основной позиции по исполнениям, монет (qty из proxy)
main_cash = 100.0       # кэшфлоу основной (cash из proxy): продали 1 монету по 100 -> +100
hedge_qty = 0.2         # объём хеджа, монет
hedge_entry = 115.5556  # средняя цена входа хеджа
bid = 130
ask = 130
balance = 1000.0        # депозит
max_loss_ratio = 0.10   # protect_max_loss_pct = 10%
# ---------------------------------------------------------------------------

net_loss = calc_net_loss(
    main_side=main_side,
    main_cash=main_cash,
    main_qty=main_qty,
    hedge_qty=hedge_qty,
    hedge_entry=hedge_entry,
    bid=bid,
    ask=ask,
)

ratio = calc_required_protect_ratio(
    main_side=main_side,
    main_cash=main_cash,
    main_qty=main_qty,
    hedge_qty=hedge_qty,
    hedge_entry=hedge_entry,
    bid=bid,
    ask=ask,
    balance=balance,
    max_loss_ratio=max_loss_ratio,
)

loss_limit = max_loss_ratio * balance
main_result = calc_side_result(main_side, main_cash, main_qty, bid, ask)
breakeven = calc_breakeven(main_side, main_cash, main_qty)
current_ratio = hedge_qty / main_qty

print("INPUT")
print(f"  main_pos: side={main_side}  qty={main_qty} coin  cash={main_cash}")
print(f"  hedge:    qty={hedge_qty} coin  entry={hedge_entry}")
print(f"  price:    bid={bid}  ask={ask}")
print(f"  deposit:  {balance}  limit {max_loss_ratio:.0%} = {loss_limit}")
print()
print("OUTPUT")
print(f"  main result:  {main_result:+.2f}  (breakeven {breakeven})")
print(f"  net loss:     {net_loss:.2f}  ({net_loss / loss_limit:.1%} of limit)")
print(f"  cur protect:  {current_ratio:.1%}")
print(f"  req protect:  {ratio:.1%}")
