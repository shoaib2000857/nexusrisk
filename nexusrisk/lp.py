"""Time-to-Survive / Performance-Impact LPs (Simchi-Levi, Schmidt & Wei, 2014).

For a disruption that removes a facility for T days, the best response of the
*whole* network (re-routing through alternate qualified suppliers, drawing down
inventory everywhere) is found with a linear programme:

    max  Σ_p price_p · s_p
    s.t. z_n ≤ cap_n · T · (1 − loss_n)                  production capacity
         Σ_{n→m} f_nm + s_n ≤ z_n + inv_n                 output balance (s_n only for finals)
         q_nk · z_n ≤ Σ_{s→n, item(s)=k} f_sn             bill of materials
         s_p ≤ demand_p · T
         z, f, s ≥ 0

Performance impact PI(n, T) = lost revenue vs. full demand.
Time-to-Survive TTS(n) = the largest T with PI(n, T) = 0, found by bisection.
Risk Exposure Index = PI at the node's expected time-to-recover, normalised.
It finds the "low-spend, high-impact" suppliers that spend-based risk ranking misses.
"""
from __future__ import annotations

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import lil_matrix

from .network import Network


def solve(net: Network, T: float, loss: dict[str, float] | None = None) -> dict:
    loss = loss or {}
    ids = list(net.nodes)
    ix = {k: i for i, k in enumerate(ids)}
    finals = net.finals()
    nz, ne, ns = len(ids), len(net.edges), len(finals)
    Z, F, S = 0, nz, nz + ne                         # variable offsets
    nv = nz + ne + ns
    c = np.zeros(nv)
    for j, p in enumerate(finals):
        c[S + j] = -net.nodes[p].price
    c[Z:Z + nz] = 1e-6          # tiny production cost: pick the leanest optimal plan
    c[F:F + ne] = 1e-6

    rows, b = [], []
    A = lil_matrix((nz + sum(len(net.bom.get(net.nodes[k].item, {})) for k in ids), nv))
    r = 0
    # output balance
    for k in ids:
        A[r, Z + ix[k]] = -1
        for e, (s, m) in enumerate(net.edges):
            if s == k:
                A[r, F + e] = 1
        if k in finals:
            A[r, S + finals.index(k)] = 1
        b.append(net.nodes[k].inventory); r += 1
    # bill of materials
    for k in ids:
        for item, q in net.bom.get(net.nodes[k].item, {}).items():
            A[r, Z + ix[k]] = q
            for e, (s, m) in enumerate(net.edges):
                if m == k and net.nodes[s].item == item:
                    A[r, F + e] = -1
            b.append(0.0); r += 1
    bounds = [(0, net.nodes[k].capacity * T * (1 - loss.get(k, 0.0))) for k in ids]
    bounds += [(0, None)] * ne
    bounds += [(0, net.nodes[p].demand * T) for p in finals]
    res = linprog(c, A_ub=A.tocsr(), b_ub=np.array(b), bounds=bounds, method="highs")
    if res.status != 0:
        raise RuntimeError(res.message)
    full = sum(net.nodes[p].price * net.nodes[p].demand * T for p in finals)
    x = res.x
    revenue = sum(net.nodes[p].price * x[S + j] for j, p in enumerate(finals))
    return {
        "revenue": revenue, "full_revenue": full, "lost": max(0.0, full - revenue),
        "production": {k: float(x[Z + ix[k]]) for k in ids},
        "flows": {f"{s}>{m}": float(x[F + e]) for e, (s, m) in enumerate(net.edges)},
        "sales": {p: float(x[S + j]) for j, p in enumerate(finals)},
    }


def performance_impact(net: Network, node: str, T: float) -> float:
    return solve(net, T, {node: 1.0})["lost"]


def time_to_survive(net: Network, node: str, t_max: float = 180.0, tol: float = 0.25) -> float:
    if performance_impact(net, node, t_max) <= 1e-6 * t_max:
        return float("inf")
    lo, hi = 0.0, t_max
    while hi - lo > tol:
        mid = (lo + hi) / 2
        if performance_impact(net, node, mid) <= 1e-6 * mid:
            lo = mid
        else:
            hi = mid
    return lo


def risk_exposure(net: Network, ttr: dict[str, float] | float = 30.0) -> list[dict]:
    """Per-node TTS, PI at TTR, and normalised Risk Exposure Index, sorted by REI."""
    out = []
    for k, n in net.nodes.items():
        t = ttr.get(k, 30.0) if isinstance(ttr, dict) else ttr
        pi = performance_impact(net, k, t)
        out.append({"node": k, "item": n.item, "region": n.region, "tier": n.tier,
                    "ttr_days": t, "tts_days": time_to_survive(net, k), "pi_usd": pi})
    worst = max((o["pi_usd"] for o in out), default=0) or 1.0
    for o in out:
        o["rei"] = o["pi_usd"] / worst
    return sorted(out, key=lambda o: -o["rei"])
