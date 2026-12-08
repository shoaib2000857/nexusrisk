"""Benchmark: correctness, bounds, risk numbers and scaling.   python -m nexusrisk.bench [--quick]

Writes results/bench.json. Every number in the README comes from this file.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
from scipy.stats import spearmanr

from .cascade import POLICIES, Shocks, Simulator, bullwhip, outage, simulate_reference, simulated_tts
from .lp import AggregateLP, baseline, risk_exposure, solve_dynamic, time_to_survive
from .montecarlo import (bootstrap_ci, compare_plans, convergence, plan_by_spend, plan_greedy, plan_uniform,
                         run_losses, sample_shocks, var_cvar)
from .network import compile_network, demo_network, synthetic_network

OUT = Path(__file__).resolve().parent.parent / "results" / "bench.json"


def random_disruption(A, rng, days: int) -> tuple[np.ndarray, dict]:
    """1-2 regions or 1-3 facilities, partly or fully down, for 10-80 days."""
    if rng.random() < 0.5:
        regs = list(rng.choice(A.regions, int(rng.integers(1, 3)), replace=False))
        nodes = []
    else:
        regs, nodes = [], list(rng.choice(A.ids, int(rng.integers(1, 4)), replace=False))
    start, dur, sev = int(rng.integers(0, 30)), int(rng.integers(10, 81)), float(rng.uniform(0.5, 1.0))
    m = outage(A, days, nodes=nodes, regions=regs, start=start, duration=dur, severity=sev)
    return m, {"regions": regs, "nodes": nodes, "start": start, "duration": dur, "severity": round(sev, 2)}


def check_reference(net, sim, k: int, rng) -> dict:
    """The vectorised simulator against the plain-loop reference, on random disruptions and all policies."""
    A, worst, t_ref, t_vec = sim.A, 0.0, 0.0, 0.0
    for _ in range(k):
        m, _ = random_disruption(A, rng, 90)
        for pol in POLICIES:
            t0 = time.perf_counter(); ref = simulate_reference(net, m, pol)["lost"]; t_ref += time.perf_counter() - t0
            v = float(sim.run(Shocks.fixed(A, m), policy=pol)["lost"][0])
            worst = max(worst, abs(v - ref) / max(1.0, ref))
    sh = sample_shocks(A, 2000, 90, seed=5)
    t0 = time.perf_counter(); sim.run(sh); t_vec = time.perf_counter() - t0
    per_ref = t_ref / (3 * k)
    return {"runs": 3 * k, "max_rel_diff": worst, "reference_s_per_scenario": per_ref,
            "vector_s_per_scenario": t_vec / sh.S, "speedup": per_ref / (t_vec / sh.S)}


def bound_and_ladder(sim, k: int, rng, days: int = 90) -> dict:
    """LP lower bound vs every policy on random disruptions; the agility ladder."""
    A, rows = sim.A, []
    for _ in range(k):
        m, desc = random_disruption(A, rng, days)
        t0 = time.perf_counter()
        lp = solve_dynamic(A, m, sim.base)["lost"]
        lp_s = time.perf_counter() - t0
        losses = {pol: float(sim.run(Shocks.fixed(A, m), policy=pol)["lost"][0]) for pol in POLICIES}
        rows.append(desc | losses | {"lp": lp, "lp_s": lp_s})
    tol = lambda x: 1e-6 * max(1.0, x)   # noqa: E731
    held = {pol: sum(r["lp"] <= r[pol] + tol(r[pol]) for r in rows) for pol in POLICIES}
    hurt = [r for r in rows if r["rigid"] > 0 or r["lp"] > 0]
    tot = {k: float(sum(r[k] for r in rows)) for k in (*POLICIES, "lp")}
    return {"disruptions": k, "days": days, "bound_held": held, "total_loss": tot,
            "with_loss": len(hurt),
            "reroute_better": sum(r["reroute"] < r["rigid"] - 1 for r in rows),
            "reroute_worse": sum(r["reroute"] > r["rigid"] + 1 for r in rows),
            "visibility_better": sum(r["visibility"] < r["reroute"] - 1 for r in rows),
            "visibility_worse": sum(r["visibility"] > r["reroute"] + 1 for r in rows),
            "lp_solve_s_median": float(np.median([r["lp_s"] for r in rows])), "rows": rows}


def exposure(net, sim) -> dict:
    rows = risk_exposure(net)
    lp = AggregateLP(sim.A, sim.base)
    for r in rows:
        i = sim.A.ids.index(r["node"])
        r["tts_sim_days"] = simulated_tts(sim, i)
        r["tts_days"] = time_to_survive(lp, i)
    spend = np.array([r["spend_usd"] for r in rows])
    rei = np.array([r["rei"] for r in rows])
    rho = float(spearmanr(spend, rei).statistic)
    top = [r for r in rows if r["rei"] > 0][:10]
    top_spend = {r["node"] for r in sorted(rows, key=lambda r: -r["spend_usd"])[:10]}
    med = float(np.median(spend))
    hidden = [r["node"] for r in top if r["node"] not in top_spend]      # high exposure, not a top-10 spend
    finite = [r for r in rows if np.isfinite(r["tts_days"]) and np.isfinite(r["tts_sim_days"]) and r["tts_days"] > 0]
    ratio = [r["tts_sim_days"] / r["tts_days"] for r in finite]
    return {"rows": rows, "spearman_spend_rei": rho, "top_rei": [r["node"] for r in top],
            "low_spend_high_impact": hidden, "median_spend": med,
            "tts_sim_over_lp": {"median": float(np.median(ratio)), "min": float(min(ratio)), "max": float(max(ratio)),
                                "nodes": len(ratio)}}


def monte_carlo(sim, n: int, days: int = 180) -> dict:
    sh = sample_shocks(sim.A, n, days, seed=1)
    t0 = time.perf_counter()
    L = {pol: run_losses(sim, sh, pol) for pol in POLICIES}
    wall = (time.perf_counter() - t0) / len(POLICIES)
    out = {"scenarios": n, "days": days, "seconds": wall, "scenarios_per_s": n / wall, "policies": {}}
    for pol, x in L.items():
        v, c = var_cvar(x)
        out["policies"][pol] = {"mean": float(x.mean()), "var95": v, "cvar95": c, "p_loss": float((x > 0).mean()),
                                "ci95": bootstrap_ci(x, reps=300)}
    out["convergence"] = convergence(L["reroute"])
    out["hist"] = np.histogram(L["reroute"][L["reroute"] > 0], bins=30)[1].tolist()
    # visibility: how much alert stock helps before panic buying takes over
    sh2 = sh.take(np.arange(min(n, 3000)))
    out["alert_sweep"] = []
    for a in (0, 5, 10, 15, 20, 30, 45, 60):
        x = run_losses(sim, sh2, "visibility", alert_days=a)
        out["alert_sweep"].append({"alert_days": a, "cvar95": var_cvar(x)[1], "mean": float(x.mean())})
    by = {}
    x = L["reroute"]
    for r, reg in enumerate(sim.A.regions):
        h = sh.hit[:, r]
        if h.any() and (~h).any():
            by[reg] = float(x[h].mean() - x[~h].mean())
    out["marginal_by_region"] = dict(sorted(by.items(), key=lambda kv: -kv[1]))
    return out


def mitigation(sim, n_in: int, n_out: int, budget: float) -> dict:
    sh_in = sample_shocks(sim.A, n_in, 180, seed=11)
    sh_out = sample_shocks(sim.A, n_out, 180, seed=999)
    t0 = time.perf_counter()
    g = plan_greedy(sim, sh_in, budget)
    plans = {"risk_greedy": g, "by_spend": plan_by_spend(sim, budget), "uniform": plan_uniform(sim, budget)}
    res = compare_plans(sim, sh_out, plans)
    A = sim.A
    return {"budget": budget, "in_sample": n_in, "out_of_sample": n_out, "search_s": time.perf_counter() - t0,
            "greedy_plan": g["plan"], "greedy_path": g["path"],
            "by_spend_nodes": [A.ids[i] for i in np.flatnonzero(plans["by_spend"]["extra"])],
            "results": res}


def scaling(sizes=(6, 12, 24, 48), sims: int = 200) -> list[dict]:
    out = []
    for it in sizes:
        net = synthetic_network(products=4, tiers=5, items_per_tier=it, seed=3)
        A = compile_network(net)
        base = baseline(A)
        lp = AggregateLP(A, base)
        t0 = time.perf_counter(); lp.solve(30); agg = time.perf_counter() - t0
        m = np.ones((A.N, 30)); m[np.flatnonzero(A.tier == 3)[:3], 5:25] = 0.0
        t0 = time.perf_counter(); d = solve_dynamic(A, m, base); dyn = time.perf_counter() - t0
        sim = Simulator(A, base)
        sh = sample_shocks(A, sims, 180, seed=2)
        t0 = time.perf_counter(); sim.run(sh); sw = time.perf_counter() - t0
        out.append({"nodes": A.N, "edges": A.E, "buffers": A.B, "aggregate_lp_s": agg, "dynamic_lp_s": dyn,
                    "dynamic_lp_vars": d["vars"], "sim_scenarios_per_s": sims / sw})
        print(f"  N={A.N:5d} E={A.E:5d}  agg LP {agg:.3f}s  30-day LP {dyn:.2f}s ({d['vars']:,} vars)  sim {sims / sw:.0f}/s")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args(argv)
    q = a.quick
    net = demo_network()
    sim = Simulator(net)
    rng = np.random.default_rng(0)
    res = json.loads(OUT.read_text()) if a.only and OUT.exists() else {}
    t_all = time.perf_counter()
    steps = {
        "reference": lambda: check_reference(net, sim, 4 if q else 20, rng),
        "bound": lambda: bound_and_ladder(sim, 10 if q else 150, rng),
        "exposure": lambda: exposure(net, sim),
        "montecarlo": lambda: monte_carlo(sim, 1000 if q else 10000),
        "bullwhip": lambda: bullwhip(net, sim=sim),
        "mitigation": lambda: mitigation(sim, 300 if q else 1000, 1000 if q else 10000, 2e6),
        "scaling": lambda: scaling((6, 12) if q else (6, 12, 24, 48)),
    }
    for name, fn in steps.items():
        if a.only and name not in a.only:
            continue
        t0 = time.perf_counter()
        print(name)
        res[name] = fn()
        print(f"  done in {time.perf_counter() - t0:.1f}s")
        summary(name, res[name])
    res["network"] = {"nodes": sim.A.N, "edges": sim.A.E, "buffers": sim.A.B, "regions": len(sim.A.regions),
                      "daily_revenue": float(sim.A.price[sim.A.finals] @ sim.A.demand[sim.A.finals])}
    if not a.only:
        res["seconds"] = time.perf_counter() - t_all
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(_finite(json.loads(json.dumps(res, default=_json))), indent=1))
    print(f"wrote {OUT}")


def _finite(x):
    """JSON has no Infinity: an unlimited survival time is written as null."""
    if isinstance(x, float):
        return x if np.isfinite(x) else None
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_finite(v) for v in x]
    return x


def _json(x):
    if isinstance(x, np.ndarray):
        return x.tolist()
    if isinstance(x, (np.floating, np.integer)):
        return x.item()
    raise TypeError(type(x))


def summary(name, r):
    M = 1e6
    if name == "reference":
        print(f"  {r['runs']} runs, max rel diff {r['max_rel_diff']:.1e}, speedup {r['speedup']:.0f}x")
    elif name == "bound":
        print(f"  bound held {r['bound_held']} of {r['disruptions']}; totals " +
              ", ".join(f"{k} {v / M:.1f}M" for k, v in r["total_loss"].items()))
    elif name == "exposure":
        print(f"  spearman(spend, REI) {r['spearman_spend_rei']:.2f}; low-spend high-impact {r['low_spend_high_impact']};"
              f" sim/LP TTS {r['tts_sim_over_lp']}")
    elif name == "montecarlo":
        print(f"  {r['scenarios_per_s']:.0f} scenarios/s; " +
              ", ".join(f"{p} CVaR {v['cvar95'] / M:.2f}M" for p, v in r["policies"].items()))
        print("  alert sweep " + ", ".join(f"{x['alert_days']}d:{x['cvar95'] / M:.2f}" for x in r["alert_sweep"]))
    elif name == "bullwhip":
        print(f"  {r['by_tier']}")
    elif name == "mitigation":
        for k, v in r["results"].items():
            print(f"  {k:12s} CVaR {v['cvar95'] / M:6.2f}M  spent {v['spent'] / M:.2f}M  per$ {v.get('per_dollar', 0):.2f}")


if __name__ == "__main__":
    main()
