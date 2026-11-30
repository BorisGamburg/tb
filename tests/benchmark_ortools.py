import random
import time

from ortools.sat.python import cp_model

QTY_STEP = 0.001
TIME_LIMIT = 5.0


def solve(model, workers=1):
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = TIME_LIMIT
    solver.parameters.num_search_workers = workers
    t = time.perf_counter()
    status = solver.Solve(model)
    return solver, status, time.perf_counter() - t


def run_test(levels_count, total_qty):
    rng = random.Random(levels_count * 1000 + total_qty)
    total_units = round(total_qty / QTY_STEP)

    capacities, pnl = [], []
    for i in range(levels_count):
        capacities.append(int(total_units * 3 / levels_count * rng.uniform(0.8, 1.2)))
        pnl.append(-rng.randint(10, 1000) if i % 2 == 0 else rng.randint(10, 1000))

    # --- построение модели ---
    t = time.perf_counter()
    model = cp_model.CpModel()
    x = [model.NewIntVar(0, capacities[i], f"x{i}") for i in range(levels_count)]
    model.Add(sum(x) == total_units)
    pnl_expr = sum(pnl[i] * x[i] for i in range(levels_count))
    loss_expr = sum(x[i] for i in range(levels_count) if pnl[i] < 0)
    model.Add(pnl_expr >= 0)
    model.Maximize(loss_expr)
    build_time = time.perf_counter() - t

    # --- этап 1: максимум убыточного объёма ---
    s1, st1, t1 = solve(model)
    if st1 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        print(f"Levels={levels_count:3} Qty={total_qty:9,} Status={s1.StatusName(st1)} Solve1={t1:.4f}s")
        return
    losing_units = sum(s1.Value(x[i]) for i in range(levels_count) if pnl[i] < 0)

    # --- этап 2: минимум остаточного PnL при найденном максимуме ---
    model.Add(loss_expr == losing_units)
    model.Minimize(pnl_expr)
    s2, st2, t2 = solve(model)
    final = s2 if st2 in (cp_model.OPTIMAL, cp_model.FEASIBLE) else s1
    realized = sum(pnl[i] * final.Value(x[i]) for i in range(levels_count))
    total_filled = sum(final.Value(x[i]) for i in range(levels_count))
    assert total_filled == total_units, "объём не сошёлся"
    assert realized >= 0, "PnL отрицательный"

    print(
        f"Levels={levels_count:3} Qty={total_qty:9,} "
        f"Status={s1.StatusName(st1)}/{s2.StatusName(st2)} "
        f"LossQty={losing_units * QTY_STEP:,.3f} PnL={realized:,} "
        f"Build={build_time * 1000:.2f}ms "
        f"Solve1={t1 * 1000:.1f}ms Solve2={t2 * 1000:.1f}ms "
        f"Total={(build_time + t1 + t2) * 1000:.1f}ms"
    )


def main():
    print("OR-Tools CP-SAT benchmark")
    print(f"Qty step: {QTY_STEP}, time limit per solve: {TIME_LIMIT}s")
    print("-" * 140)
    for levels_count in (10, 30, 100):
        for total_qty in (1_000, 10_000, 100_000):
            run_test(levels_count, total_qty)


if __name__ == "__main__":
    main()
