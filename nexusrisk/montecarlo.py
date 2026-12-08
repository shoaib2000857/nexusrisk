"""Monte Carlo risk over correlated regional shocks, and mitigation search.

A shock hits every facility in a region at once. That correlation is what makes geographic
concentration dangerous. Each region draws at most one event per horizon:
- the probability comes from its annual hazard rate;
- start is uniform;
- duration is log-normal;
- severity is uniform in the region's range;
- capacity recovers linearly over the last 30% of the event.

Losses are summarised by mean, VaR95 and CVaR95, with bootstrap confidence intervals, and by the
marginal loss of each region. Mitigations are compared with **common random numbers**: every
candidate sees the same scenarios, so differences come from the mitigation, not sampling noise.
"""
from __future__ import annotations

import numpy as np

from .cascade import Shocks, Simulator
from .network import HAZARDS, Arrays, Network, compile_network


def sample_shocks(net: Network | Arrays, n: int, days: int, seed: int = 0, hazards=HAZARDS) -> Shocks:
    A = net if isinstance(net, Arrays) else compile_network(net)
    rng = np.random.default_rng(seed)
    R = len(A.regions)
    p = np.array([1 - (1 - hazards.get(r, (0.05,))[0]) ** (days / 365) for r in A.regions])
    lo = np.array([hazards.get(r, (0, (0.2, 0.5)))[1][0] for r in A.regions])
    hi = np.array([hazards.get(r, (0, (0.2, 0.5)))[1][1] for r in A.regions])
    med = np.array([hazards.get(r, (0, 0, (15, 0.5)))[2][0] for r in A.regions])
    sig = np.array([hazards.get(r, (0, 0, (15, 0.5)))[2][1] for r in A.regions])
    hit = rng.random((n, R)) < p
    start = rng.integers(0, days, (n, R))
    dur = np.maximum(1, rng.lognormal(np.log(med), sig, (n, R)).astype(int))
    sev = rng.uniform(lo, hi, (n, R))
    return Shocks(n, days, A.region, hit, start, dur, sev)


def events(sh: Shocks, regions: list[str], s: int) -> list[dict]:
    return [{"region": regions[r], "start": int(sh.start[s, r]), "days": int(sh.dur[s, r]),
             "severity": round(float(sh.sev[s, r]), 2)} for r in np.flatnonzero(sh.hit[s])]


def run_losses(sim: Simulator, sh: Shocks, policy: str = "reroute", chunk: int = 2000, extra_inv=None,
               alert_days: float | None = None) -> np.ndarray:
    out = []
    for i in range(0, sh.S, chunk):
        out.append(sim.run(sh.take(np.arange(i, min(sh.S, i + chunk))), policy=policy, extra_inv=extra_inv,
                           alert_days=alert_days)["lost"])
    return np.concatenate(out) if out else np.zeros(0)


def var_cvar(losses: np.ndarray, alpha: float = 0.95) -> tuple[float, float]:
    """VaR and CVaR (Rockafellar-Uryasev): the alpha-quantile, and the mean of the worst (1 − alpha) share."""
    x = np.sort(losses)
    n = len(x)
    k = int(np.ceil(alpha * n))                    # x[k-1] is the alpha-quantile
    var = float(x[k - 1])
    tail = (1 - alpha) * n
    # exact CVaR of the empirical distribution: the worst tail mass, with a fractional atom at VaR
    cvar = (x[k:].sum() + (k - alpha * n) * var) / tail if tail > 0 else var
    return var, float(cvar)


def bootstrap_ci(losses: np.ndarray, reps: int = 500, seed: int = 0) -> dict:
    rng = np.random.default_rng(seed)
    n = len(losses)
    stats = np.array([(losses[i].mean(), *var_cvar(losses[i])) for i in rng.integers(0, n, (reps, n))])
    lo, hi = np.quantile(stats, [0.025, 0.975], axis=0)
    return {"mean": [lo[0], hi[0]], "var95": [lo[1], hi[1]], "cvar95": [lo[2], hi[2]]}


def risk_profile(net: Network | Arrays, sh: Shocks, policy: str = "reroute", sim: Simulator | None = None,
                 ci: bool = True, losses: np.ndarray | None = None) -> dict:
    sim = sim or Simulator(net)
    A = sim.A
    losses = run_losses(sim, sh, policy) if losses is None else losses
    var, cvar = var_cvar(losses)
    by_region = {}
    for r, reg in enumerate(A.regions):
        h = sh.hit[:, r]
        if h.any() and (~h).any():
            by_region[reg] = float(losses[h].mean() - losses[~h].mean())
    order = np.argsort(-losses)
    out = {"n": int(sh.S), "days": int(sh.D), "mean": float(losses.mean()), "var95": var, "cvar95": cvar,
           "p_any_loss": float((losses > 0).mean()), "losses": losses.tolist(),
           "marginal_by_region": dict(sorted(by_region.items(), key=lambda kv: -kv[1])),
           "worst": [{"loss": float(losses[s]), "events": events(sh, A.regions, int(s))} for s in order[:5]]}
    if ci:
        out["ci95"] = bootstrap_ci(losses)
    return out


def convergence(losses: np.ndarray, points: int = 12) -> list[dict]:
    """CVaR95 estimate and its bootstrap interval as the scenario count grows."""
    ns = np.unique(np.geomspace(100, len(losses), points).astype(int))
    out = []
    for n in ns:
        c = bootstrap_ci(losses[:n], reps=200)
        out.append({"n": int(n), "cvar95": var_cvar(losses[:n])[1], "lo": c["cvar95"][0], "hi": c["cvar95"][1]})
    return out


# --------------------------------------------------------------------------- mitigation
HOLDING_RATE = 0.25      # annual holding cost as a share of unit value


def holding_cost(sim: Simulator, extra: np.ndarray) -> float:
    """Annual cost of holding `extra` (N,) units of each node's output."""
    return float((extra * sim.A.cost).sum() * HOLDING_RATE)


def step_units(sim: Simulator, step_days: float) -> np.ndarray:
    """Units in `step_days` of each node's baseline output."""
    return sim.base.rate * step_days


def plan_greedy(sim: Simulator, sh: Shocks, budget: float, step_days: float = 7.0, shortlist: int = 8,
                policy: str = "reroute", max_steps: int = 30) -> dict:
    """Greedy buffer placement with common random numbers.

    Each step adds `step_days` of stock at the node with the largest CVaR95 reduction per $ of annual
    holding cost, while the budget allows. Round one scores every node; later rounds re-score only
    the `shortlist` best, which keeps the search to a few dozen simulator passes.
    """
    A = sim.A
    unit = step_units(sim, step_days)
    cost = unit * A.cost * HOLDING_RATE
    extra = np.zeros(A.N)
    cur = var_cvar(run_losses(sim, sh, policy))[1]
    cands = [n for n in range(A.N) if cost[n] > 0]
    path = [{"step": 0, "cvar95": cur, "spent": 0.0}]
    plan, spent = [], 0.0
    for step in range(max_steps):
        scored = []
        for n in cands:
            if spent + cost[n] > budget:
                continue
            trial = extra.copy()
            trial[n] += unit[n]
            cv = var_cvar(run_losses(sim, sh, policy, extra_inv=trial))[1]
            scored.append(((cur - cv) / cost[n], n, cv))
        scored.sort(reverse=True)
        if not scored or scored[0][0] <= 0:
            break
        gain, n, cv = scored[0]
        extra[n] += unit[n]
        spent += cost[n]
        plan.append({"node": A.ids[n], "add_days": step_days, "annual_cost": float(cost[n]),
                     "cvar_before": cur, "cvar_after": cv})
        cur = cv
        path.append({"step": step + 1, "cvar95": cur, "spent": spent})
        if step == 0:
            cands = [m for _, m, _ in scored[:shortlist]]
    return {"extra": extra, "spent": spent, "plan": plan, "path": path}


def plan_by_spend(sim: Simulator, budget: float, step_days: float = 7.0) -> dict:
    """The conventional rule: add stock where annual spend is largest, until the budget runs out."""
    A = sim.A
    unit = step_units(sim, step_days)
    cost = unit * A.cost * HOLDING_RATE
    spend = sim.base.rate * A.cost
    extra, spent = np.zeros(A.N), 0.0
    for n in np.argsort(-spend):
        if cost[n] > 0 and spent + cost[n] <= budget:
            extra[n] += unit[n]
            spent += cost[n]
    return {"extra": extra, "spent": spent}


def plan_uniform(sim: Simulator, budget: float) -> dict:
    """The same number of extra days of output at every node, scaled to spend the whole budget."""
    per_day = float((sim.base.rate * sim.A.cost).sum() * HOLDING_RATE)
    days = budget / per_day
    return {"extra": sim.base.rate * days, "spent": budget, "days": days}


def compare_plans(sim: Simulator, sh: Shocks, plans: dict[str, dict], policy: str = "reroute",
                  reps: int = 500, seed: int = 0) -> dict:
    """Out-of-sample CVaR95 of each plan on the same scenarios, with a paired bootstrap of the reduction."""
    base = run_losses(sim, sh, policy)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, sh.S, (reps, sh.S))
    b_cv = np.array([var_cvar(base[i])[1] for i in idx])
    out = {"none": {"cvar95": var_cvar(base)[1], "mean": float(base.mean()), "spent": 0.0}}
    for name, p in plans.items():
        L = run_losses(sim, sh, policy, extra_inv=p["extra"])
        red = b_cv - np.array([var_cvar(L[i])[1] for i in idx])
        cv = var_cvar(L)[1]
        out[name] = {"cvar95": cv, "mean": float(L.mean()), "spent": p["spent"],
                     "reduction": out["none"]["cvar95"] - cv,
                     "reduction_ci": np.quantile(red, [0.025, 0.975]).tolist(),
                     "per_dollar": (out["none"]["cvar95"] - cv) / p["spent"] if p["spent"] else 0.0}
    return out
