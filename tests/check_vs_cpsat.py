import random
import time

from ortools.sat.python import cp_model

from writeoff_optimizer import optimize_reductions


def cpsat(levels, q, min_pnl=0):
    n = len(levels)
    m = cp_model.CpModel()
    x = [m.NewIntVar(0, u, f"x{i}") for i, (_, u) in enumerate(levels)]
    m.Add(sum(x) == q)
    pnl = sum(c * x[i] for i, (c, _) in enumerate(levels))
    loss = sum(x[i] for i, (c, _) in enumerate(levels) if c < 0)
    m1 = m.Clone()
    m1.Add(pnl >= min_pnl)
    m1.Maximize(loss)
    s = cp_model.CpSolver()
    s.parameters.num_search_workers = 1
    st = s.Solve(m1)
    if st == cp_model.OPTIMAL:
        v = [s.Value(a) for a in x]
        return True, sum(vi for vi, (c, _) in zip(v, levels) if c < 0), \
            sum(c * vi for vi, (c, _) in zip(v, levels))
    m3 = m.Clone()
    m3.Maximize(pnl)
    st = s.Solve(m3)
    assert st == cp_model.OPTIMAL
    v = [s.Value(a) for a in x]
    return False, sum(vi for vi, (c, _) in zip(v, levels) if c < 0), \
        sum(c * vi for vi, (c, _) in zip(v, levels))


def main():
    rng = random.Random(1)
    bad = 0
    n_ok = n_fb = 0
    t_mine = 0.0
    N = 5000
    for _ in range(N):
        n = rng.randint(1, 30)
        scale = rng.choice([1, 10, 1000])
        levels = []
        for _ in range(n):
            c = rng.randint(-1000, 1000)
            if rng.random() < 0.1:
                c = 0
            levels.append((c, rng.randint(1, 20 * scale)))
        tot = sum(u for _, u in levels)
        q = rng.randint(0, tot)
        min_pnl = rng.choice([0, 0, 0, rng.randint(0, 5000)])
        t = time.perf_counter()
        r = optimize_reductions(levels, q, min_pnl)
        t_mine += time.perf_counter() - t
        ok, loss, pnl = cpsat(levels, q, min_pnl)
        assert sum(r.reductions) == q
        assert all(0 <= a <= u for a, (_, u) in zip(r.reductions, levels))
        if r.breakeven:
            n_ok += 1
            same = (r.breakeven == ok and r.loss_units == loss and r.pnl >= min_pnl)
        else:
            n_fb += 1
            same = (r.breakeven == ok and r.pnl == pnl)
        if not same:
            bad += 1
            if bad <= 5:
                print("MISMATCH", levels, q, min_pnl, r, ok, loss, pnl)
    print(f"tests={N} breakeven={n_ok} fallback={n_fb} mismatches={bad}")
    print(f"avg time (mine) = {t_mine / N * 1e6:.1f} us")

    # реальный случай пользователя: шорт, цена 0.16, Q=12
    exit_p, ef = 0.16, 0.00055
    ent = [(0.15945, 6, 0.00105237), (0.15558, 6, 0.00102683),
           (0.12652, 10, 0.00139172), (0.16738, 6, 0.00110471),
           (0.16321, 6, 0.00107719)]
    S = 10**10
    lv = []
    for p, q, fee in ent:
        unit = (p - exit_p) - fee / q - exit_p * ef
        import math
        lv.append((math.floor(unit * S), q))
    r = optimize_reductions(lv, 12)
    print("real case:", r.reductions, "loss_units", r.loss_units,
          "pnl", r.pnl / S, "breakeven", r.breakeven)
    print("entries:", [e[0] for e in ent])


if __name__ == "__main__":
    main()