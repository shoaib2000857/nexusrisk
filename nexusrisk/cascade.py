"""Day-by-day disruption cascade simulator.

Where the LP gives the *best possible* network response, this simulates what
actually propagates when facilities follow simple local policies:

* plan to produce at the baseline (LP-optimal) rate, plus catch-up to rebuild inventory
* order inputs to refill a buffer of `buffer_days`, split across suppliers in
  baseline proportions
* when `reroute=True`, unfilled orders are re-requested from alternate qualified
  suppliers with spare stock (the dual-sourcing agility the LP assumes is free)

The gap between the LP bound and the simulated loss is the value of agility.
Shipping lead times are folded into buffers for the MVP; they are on the roadmap.
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np

from .lp import solve
from .network import Network


def baseline_rates(net: Network) -> tuple[dict, dict]:
    H = 365.0                    # long horizon: inventory is negligible, so rates reflect steady state
    sol = solve(net, H)
    rate = {k: v / H for k, v in sol["production"].items()}
    share: dict[tuple[str, str], float] = {}
    for key, f in sol["flows"].items():
        s, m = key.split(">")
        share[(s, m)] = f
    # normalise per (customer, item)
    tot = defaultdict(float)
    for (s, m), f in share.items():
        tot[(m, net.nodes[s].item)] += f
    for (s, m) in share:
        t = tot[(m, net.nodes[s].item)]
        share[(s, m)] = share[(s, m)] / t if t > 0 else 0.0
    return rate, share


def simulate(net: Network, capacity_mult: dict[str, np.ndarray], days: int, buffer_days: float = 3.0,
             reroute: bool = True, base: tuple[dict, dict] | None = None, record: bool = False) -> dict:
    rate, share = base or baseline_rates(net)
    ids = net.topo()
    out = {k: net.nodes[k].inventory for k in ids}
    inv0 = dict(out)
    need = {k: net.bom.get(net.nodes[k].item, {}) for k in ids}
    inp = {k: {item: q * rate[k] * buffer_days for item, q in need[k].items()} for k in ids}
    sups = {k: defaultdict(list) for k in ids}
    for s, m in net.edges:
        sups[m][net.nodes[s].item].append(s)
    finals = net.finals()
    lost = 0.0
    lost_daily = np.zeros(days)
    frames = []
    for d in range(days):
        # 1) production
        prod = {}
        for k in ids:
            cap = net.nodes[k].capacity * float(capacity_mult.get(k, np.ones(days))[d])
            target = rate[k] + 0.2 * max(0.0, inv0[k] - out[k])
            feas = min([cap, target] + [inp[k][it] / q for it, q in need[k].items() if q > 0])
            feas = max(0.0, feas)
            for it, q in need[k].items():
                inp[k][it] -= q * feas
            out[k] += feas
            prod[k] = feas
        # 2) ordering + shipping
        orders = defaultdict(dict)                     # supplier -> {customer: qty}
        for m in ids:
            for it, q in need[m].items():
                want = max(0.0, q * rate[m] * (buffer_days + 1) - inp[m][it])
                for s in sups[m][it]:
                    orders[s][m] = orders[s].get(m, 0.0) + want * share.get((s, m), 0.0)
        unfilled = defaultdict(float)
        for s, req in orders.items():
            total = sum(req.values())
            frac = min(1.0, out[s] / total) if total > 0 else 0.0
            for m, qty in req.items():
                inp[m][net.nodes[s].item] += qty * frac
                unfilled[(m, net.nodes[s].item)] += qty * (1 - frac)
            out[s] -= total * frac
        if reroute:
            for (m, it), qty in unfilled.items():
                for s in sorted(sups[m][it], key=lambda s: -out[s]):
                    if qty <= 1e-9:
                        break
                    spare = max(0.0, out[s] - 0.5 * inv0[s])  # keep half of own safety stock
                    give = min(spare, qty)
                    out[s] -= give; inp[m][it] += give; qty -= give
        # 3) sales
        for p in finals:
            n = net.nodes[p]
            sold = min(out[p], n.demand)
            out[p] -= sold
            lost_daily[d] += (n.demand - sold) * n.price
        lost += lost_daily[d]
        if record:
            frames.append({"day": d, "stock": {k: round(out[k] / inv0[k], 3) if inv0[k] else 0 for k in ids},
                           "util": {k: round(prod[k] / rate[k], 3) if rate[k] > 1e-9 else 1.0 for k in ids},
                           "lost": round(float(lost_daily[d]), 2)})
    full = sum(net.nodes[p].demand * net.nodes[p].price for p in finals) * days
    return {"lost": lost, "fill_rate": 1 - lost / full if full else 1.0, "lost_daily": lost_daily.tolist(), "frames": frames}
