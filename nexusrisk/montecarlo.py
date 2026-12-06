"""Monte Carlo risk over correlated regional shocks, and mitigation search.

Shocks hit every facility in a region at once (that correlation is what makes
geographic concentration dangerous). Loss distributions are summarised by
VaR/CVaR at 95%. Mitigations are compared with **common random numbers**:
every candidate sees the same sampled shock scenarios, so differences come from
the mitigation and not from sampling noise.
"""
from __future__ import annotations

import copy

import numpy as np

from .cascade import baseline_rates, simulate
from .network import HAZARDS, Network


def sample_scenarios(net: Network, n: int, days: int, seed: int = 0, hazards=HAZARDS) -> list[dict]:
    rng = np.random.default_rng(seed)
    regions = sorted({x.region for x in net.nodes.values()})
    out = []
    for _ in range(n):
        mult = {k: np.ones(days) for k in net.nodes}
        events = []
        for reg in regions:
            p_year, (lo, hi), (med, sig) = hazards.get(reg, (0.05, (0.2, 0.5), (15, 0.5)))
            if rng.random() < 1 - (1 - p_year) ** (days / 365):
                start = int(rng.integers(0, days))
                dur = max(1, int(rng.lognormal(np.log(med), sig)))
                sev = rng.uniform(lo, hi)
                prof = np.ones(days)
                end = min(days, start + dur)
                rec = max(1, int(0.3 * dur))                  # linear recovery over the last 30%
                for d in range(start, end):
                    frac = 1.0 if d < start + dur - rec else (start + dur - d) / rec
                    prof[d] = 1 - sev * frac
                for k, node in net.nodes.items():
                    if node.region == reg:
                        mult[k] = np.minimum(mult[k], prof)
                events.append({"region": reg, "start": start, "days": dur, "severity": round(sev, 2)})
        out.append({"mult": mult, "events": events})
    return out


def risk_profile(net: Network, scenarios: list[dict], days: int, reroute: bool = True) -> dict:
    base = baseline_rates(net)
    losses = np.array([simulate(net, s["mult"], days, reroute=reroute, base=base)["lost"] for s in scenarios])
    var = float(np.quantile(losses, 0.95))
    tail = losses[losses >= var]
    by_region = {}
    for reg in sorted({x.region for x in net.nodes.values()}):
        hit = np.array([any(e["region"] == reg for e in s["events"]) for s in scenarios])
        if hit.any() and (~hit).any():
            by_region[reg] = float(losses[hit].mean() - losses[~hit].mean())
    return {"mean": float(losses.mean()), "var95": var, "cvar95": float(tail.mean()) if len(tail) else var,
            "p_any_loss": float((losses > 0).mean()), "losses": losses.tolist(),
            "marginal_by_region": dict(sorted(by_region.items(), key=lambda kv: -kv[1]))}


def mitigation_search(net: Network, scenarios: list[dict], days: int, budget_usd: float,
                      unit_value: dict[str, float] | None = None, holding_rate: float = 0.25,
                      step_days: float = 7.0, max_steps: int = 6) -> list[dict]:
    """Greedy: repeatedly add `step_days` of inventory at the node with the best ΔCVaR per $ of holding cost."""
    unit_value = unit_value or {}
    cur = copy.deepcopy(net)
    base_cvar = risk_profile(cur, scenarios, days)["cvar95"]
    plan, spent = [], 0.0
    for _ in range(max_steps):
        best = None
        for k, n in cur.nodes.items():
            cost = n.capacity * step_days * unit_value.get(n.item, 100.0) * holding_rate
            if spent + cost > budget_usd:
                continue
            trial = copy.deepcopy(cur)
            trial.nodes[k].inv_days += step_days
            cvar = risk_profile(trial, scenarios, days)["cvar95"]
            gain = (base_cvar - cvar) / cost
            if gain > 0 and (best is None or gain > best[0]):
                best = (gain, k, cost, cvar)
        if best is None:
            break
        gain, k, cost, cvar = best
        cur.nodes[k].inv_days += step_days
        spent += cost
        plan.append({"node": k, "add_days": step_days, "annual_cost": round(cost), "cvar_after": round(cvar),
                     "cvar_reduction": round(base_cvar - cvar)})
        base_cvar = cvar
    return plan
