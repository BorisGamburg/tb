"""Простой запуск одного варианта.

Правь значения ниже и запускай:  python try_it.py
Или без правки файла:            python try_it.py 0.16 12
(цена закрытия, исполненное количество)
"""
import math
import sys

from writeoff_optimizer import optimize_reductions

# ===================== ЗДЕСЬ МЕНЯЙ ДАННЫЕ =====================
SIDE = "Buy"            # Sell (шорт) или Buy (лонг)
EXIT_PRICE = 0.162        # цена исполнения закрытия
FILLED_QTY = 12          # сколько монет исполнилось
EXIT_FEE_RATE = 0.00055  # комиссия выхода (0.00055 = 0.055%)
QTY_STEP = 1.0           # шаг количества инструмента
MIN_PNL = 0.0            # минимально допустимый PnL
# Порядок списания прибыльных уровней:
#   "least_first" - с наименее прибыльных (самые прибыльные остаются в стеке)
#   "most_first"  - с самых прибыльных (списывается максимум убыточных монет)
PROFIT_ORDER = "least_first"

# уровни стека: (цена входа, qty, комиссия входа за весь уровень)
ENTRIES = [
    (0.15945, 6.0, 0.00105237),
    (0.15558, 6.0, 0.00102683),
    (0.12652, 10.0, 0.00139172),
    (0.16738, 6.0, 0.00110471),
    (0.16321, 6.0, 0.00107719),
]
# ==============================================================

SCALE = 10 ** 10  # PnL переводим в целые числа, округляя вниз (в безопасную сторону)

if len(sys.argv) >= 3:
    EXIT_PRICE = float(sys.argv[1])
    FILLED_QTY = float(sys.argv[2])

levels, pnl_per_coin = [], []
for price, qty, fee in ENTRIES:
    gross = (price - EXIT_PRICE) if SIDE == "Sell" else (EXIT_PRICE - price)
    per_coin = gross - fee / qty - EXIT_PRICE * EXIT_FEE_RATE
    pnl_per_coin.append(per_coin)
    levels.append((math.floor(per_coin * QTY_STEP * SCALE), int(round(qty / QTY_STEP))))

q_units = int(round(FILLED_QTY / QTY_STEP))
min_pnl_int = math.floor(MIN_PNL * SCALE)
res = optimize_reductions(levels, q_units, min_pnl_int, PROFIT_ORDER)
other = "most_first" if PROFIT_ORDER == "least_first" else "least_first"
res_other = optimize_reductions(levels, q_units, min_pnl_int, other)

print(f"Сторона: {SIDE}, цена закрытия: {EXIT_PRICE}, исполнено: {FILLED_QTY}, "
      f"комиссия выхода: {EXIT_FEE_RATE:.3%}")
print()
if res is None:
    print(f"ОШИБКА: исполнено {FILLED_QTY}, а в стеке всего "
          f"{sum(q for _, q, _ in ENTRIES)}")
    sys.exit(1)

print(f"{'Цена входа':>11} {'Доступно':>9} {'PnL/монета':>12} {'Тип':>10} {'Списать':>8}")
rows = sorted(zip(ENTRIES, pnl_per_coin, res.reductions),
              key=lambda r: r[0][0], reverse=True)  # по убыванию цены входа
for (price, qty, _), pc, red in rows:
    kind = "убыточный" if pc < 0 else "прибыльный"
    mark = "  <--" if red else ""
    print(f"{price:>11} {qty:>9} {pc:>+12.6f} {kind:>10} {red * QTY_STEP:>8}{mark}")

print()
print(f"Списано всего:        {sum(res.reductions) * QTY_STEP}")
print(f"Из них убыточных:     {res.loss_units * QTY_STEP}")
print(f"Итоговый PnL:         {res.pnl / SCALE:+.6f}")
print(f"Безубыточно:          {'да' if res.breakeven else 'НЕТ (убыток минимален)'}")
print(f"Порядок прибыльных:   {res.profit_order}"
      + ("" if res.profit_order == PROFIT_ORDER
         else f"  (запрошен {PROFIT_ORDER}, но безубыточность требует более прибыльных)"))
print()
print(f"Для сравнения, порядок {res_other.profit_order}: убыточных списано "
      f"{res_other.loss_units * QTY_STEP}, PnL {res_other.pnl / SCALE:+.6f}")