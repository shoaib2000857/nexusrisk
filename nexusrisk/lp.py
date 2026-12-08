"""Optimisation lenses: baseline sourcing, Time-to-Survive, and a time-indexed bound.

**Baseline.** Each customer splits its need for an input across its qualified suppliers in proportion
to their capacity. That is the dual-sourcing allocation the simulator starts from. Rates follow
top-down from final demand through the bills of materials.

**Time-to-Survive (aggregate LP, Simchi-Levi, Schmidt & Wei 2014).** Node n is lost for T days and
the whole network responds optimally over the window. Every facility may re-route through any
qualified supplier and draw down all of its stock:

    max  Σ_p price_p · s_p
    s.t. z_n ≤ cap_n · T · (1 − loss_n)                      production
         Σ_{n→m} f_nm + s_n ≤ z_n + inv_n                     output stock
         q_b · z_n ≤ Σ_{e→b} f_e + I0_b + pipeline_b(T)       each input buffer b of n
         s_p ≤ demand_p · T

PI(n, T) is the lost revenue. TTS(n) is the largest T with PI = 0 (bisection). The Risk Exposure
Index is PI at the node's own time-to-recover, normalised to the worst node.

**Time-indexed bound (`solve_dynamic`).** This is the same network, day by day, with lead times,
in-transit stock and any capacity profile. Its constraints are exactly the physical ones the
simulator obeys:
- output stock is never negative;
- input stock is never negative;
- a shipment on day t arrives on day t + L;
- sales never exceed demand.

So every simulated policy is a feasible point of this LP, and the LP's loss is a lower bound on any
simulated loss for the same disruption. The bench checks that on hundreds of random disruptions.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
from scipy.optimize import linprog

from .network import Arrays, Network, compile_network


# --------------------------------------------------------------------------- baseline
def downstream_first(A: Arrays) -> list[int]:
    """Topological order with every customer before its suppliers (Kahn's algorithm)."""
    pending = np.bincount(A.e_sup, minlength=A.N)          # customers not yet processed
    order, ready = [], [n for n in range(A.N) if pending[n] == 0]
    sup_of = [A.e_sup[A.e_cus == n] for n in range(A.N)]
    while ready:
        n = ready.pop()
        order.append(n)
        for s in sup_of[n]:
            pending[s] -= 1
            if pending[s] == 0:
                ready.append(int(s))
    if len(order) != A.N:
        raise ValueError("the supply network has a cycle")
    return order


@dataclass
class Baseline:
    rate: np.ndarray       # (N,) units/day produced
    flow: np.ndarray       # (E,) units/day shipped
    share: np.ndarray      # (E,) fraction of its buffer's need supplied by this edge
    I0: np.ndarray         # (B,) initial input stock (buffer_days of use)
    target: np.ndarray     # (B,) order-up-to level on inventory position
    lbar: np.ndarray       # (B,) share-weighted lead time


def baseline(A: Arrays) -> Baseline:
    rate = np.zeros(A.N)
    rate[A.finals] = A.demand[A.finals]
    flow = np.zeros(A.E)
    share = np.zeros(A.E)
    by_buf = [np.flatnonzero(A.e_buf == b) for b in range(A.B)]
    for n in downstream_first(A):                       # a node's rate is final once all customers are done
        for b in A.node_bufs[n]:
            if b == A.B:
                continue
            es = by_buf[b]
            w = A.cap[A.e_sup[es]]
            share[es] = w / w.sum()
            flow[es] = A.b_q[b] * rate[n] * share[es]
            np.add.at(rate, A.e_sup[es], flow[es])
    lbar = np.zeros(A.B)
    np.add.at(lbar, A.e_buf, share * A.e_lead)
    use = A.b_q * rate[A.b_node]
    I0 = use * A.buffer_days
    return Baseline(rate, flow, share, I0, use * (A.buffer_days + lbar), lbar)


# --------------------------------------------------------------------------- aggregate LP
class AggregateLP:
    """The window LP, built once per network. Only the bounds and right-hand side change with (T, loss)."""

    def __init__(self, net: Network | Arrays, base: Baseline | None = None):
        A = net if isinstance(net, Arrays) else compile_network(net)
        self.A, self.base = A, base or baseline(A)
        N, E, P, B = A.N, A.E, len(A.finals), A.B
        self.Z, self.F, self.S = 0, N, N + E
        nv = N + E + P
        c = np.zeros(nv)
        c[self.S:] = -A.price[A.finals]
        c[:N + E] = 1e-7                     # lean plan among equal-revenue optima
        self.c = c
        fpos = {int(n): j for j, n in enumerate(A.finals)}
        r, col, v = [], [], []
        # output stock rows 0..N-1:  Σ f_out + s − z ≤ inv
        r += A.e_sup.tolist(); col += (self.F + np.arange(E)).tolist(); v += [1.0] * E
        r += A.finals.tolist(); col += [self.S + fpos[int(n)] for n in A.finals]; v += [1.0] * P
        r += list(range(N)); col += list(range(N)); v += [-1.0] * N
        # buffer rows N..N+B-1:  q z − Σ f_in ≤ I0 + pipeline
        r += (N + np.arange(B)).tolist(); col += A.b_node.tolist(); v += A.b_q.tolist()
        r += (N + A.e_buf).tolist(); col += (self.F + np.arange(E)).tolist(); v += [-1.0] * E
        self.Aub = sp.csr_matrix((v, (r, col)), shape=(N + B, nv))

    def solve(self, T: float, loss: dict[int, float] | np.ndarray | None = None) -> dict:
        A, base = self.A, self.base
        lossv = np.zeros(A.N)
        if isinstance(loss, dict):
            for k, x in loss.items():
                lossv[k] = x
        elif loss is not None:
            lossv = np.asarray(loss, float)
        pipe = np.zeros(A.B)
        np.add.at(pipe, A.e_buf, base.flow * np.minimum(A.e_lead, T))
        b = np.concatenate([A.inv0, base.I0 + pipe])
        ub = np.concatenate([A.cap * T * (1 - lossv), np.full(A.E, np.inf), A.demand[A.finals] * T])
        res = linprog(self.c, A_ub=self.Aub, b_ub=b, bounds=np.c_[np.zeros_like(ub), ub], method="highs")
        if res.status != 0:
            raise RuntimeError(res.message)
        x = res.x
        sales = x[self.S:]
        full = float(A.price[A.finals] @ A.demand[A.finals]) * T
        revenue = float(A.price[A.finals] @ sales)
        return {"revenue": revenue, "full_revenue": full, "lost": max(0.0, full - revenue),
                "production": x[:A.N], "flows": x[self.F:self.S], "sales": sales}


def solve(net: Network, T: float, loss: dict[str, float] | None = None) -> dict:
    lp = AggregateLP(net)
    ix = {k: i for i, k in enumerate(lp.A.ids)}
    return lp.solve(T, {ix[k]: v for k, v in (loss or {}).items()})


def _lp(net) -> AggregateLP:
    return net if isinstance(net, AggregateLP) else AggregateLP(net)


def _idx(lp: AggregateLP, node: str | int) -> int:
    return node if isinstance(node, (int, np.integer)) else lp.A.ids.index(node)


def performance_impact(net, node: str | int, T: float) -> float:
    lp = _lp(net)
    return lp.solve(T, {_idx(lp, node): 1.0})["lost"]


def time_to_survive(net, node: str | int, t_max: float = 365.0, tol: float = 0.05) -> float:
    """Largest outage, in days, that the network can absorb with no lost sales (inf if > t_max)."""
    lp = _lp(net)
    i = _idx(lp, node)
    daily = float(lp.A.price[lp.A.finals] @ lp.A.demand[lp.A.finals])
    ok = lambda T: lp.solve(T, {i: 1.0})["lost"] <= 1e-6 * daily * max(T, 1.0)   # noqa: E731
    if ok(t_max):
        return float("inf")
    lo, hi = 0.0, t_max
    while hi - lo > tol:
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if ok(mid) else (lo, mid)
    return lo


def risk_exposure(net: Network, ttr: dict[str, float] | float | None = None) -> list[dict]:
    """Per node: TTS, PI at its time-to-recover, REI, and annual spend, sorted by REI.

    `ttr` defaults to the network's per-item recovery times. A number applies one TTR to every node.
    """
    lp = AggregateLP(net)
    A, base = lp.A, lp.base
    out = []
    for i, k in enumerate(A.ids):
        n = net.nodes[k]
        t = float(ttr) if isinstance(ttr, (int, float)) else (ttr or net.ttr).get(n.item, 30.0) \
            if not isinstance(ttr, dict) else ttr.get(k, net.ttr.get(n.item, 30.0))
        pi = lp.solve(t, {i: 1.0})["lost"]
        out.append({"node": k, "item": n.item, "region": n.region, "tier": n.tier, "ttr_days": t,
                    "tts_days": time_to_survive(lp, i), "pi_usd": pi,
                    "spend_usd": float(base.rate[i] * A.cost[i] * 365)})
    worst = max((o["pi_usd"] for o in out), default=0) or 1.0
    for o in out:
        o["rei"] = o["pi_usd"] / worst
    return sorted(out, key=lambda o: -o["rei"])


# --------------------------------------------------------------------------- time-indexed LP
def solve_dynamic(net: Network | Arrays, mult: np.ndarray, base: Baseline | None = None,
                  demand: np.ndarray | None = None, return_plan: bool = False) -> dict:
    """Best achievable response to a capacity profile `mult` (N, D), with lead times and in-transit stock.

    `demand` is an optional (P, D) path of final demand; it defaults to the constant rate.
    Returns lost revenue per day and in total. That loss is a lower bound on the simulator's loss.
    """
    A = net if isinstance(net, Arrays) else compile_network(net)
    base = base or baseline(A)
    N, E, P, B = A.N, A.E, len(A.finals), A.B
    D = mult.shape[1]
    dem = np.broadcast_to(A.demand[A.finals][:, None], (P, D)) if demand is None else np.asarray(demand)
    # per-day variable block: z(N) f(E) s(P) O(N) I(B)
    oz, of, os_, oO, oI = 0, N, N + E, N + E + P, N + E + P + N
    W = N + E + P + N + B
    nv = W * D
    t_ = np.arange(D)
    var = lambda off, k, t: t * W + off + k            # noqa: E731
    fpos = np.full(N, -1)
    fpos[A.finals] = np.arange(P)

    rows, cols, vals = [], [], []

    def add(r, c, v):
        rows.append(np.asarray(r).ravel()); cols.append(np.asarray(c).ravel())
        vals.append(np.broadcast_to(np.asarray(v, float), np.asarray(r).shape).ravel())

    # output stock rows (t, n):  O[n,t] − O[n,t−1] − z[n,t] + Σ_out f[e,t] + s[n,t] = 0  (O[n,−1] = inv0)
    R_O = lambda n, t: t * (N + B) + n                 # noqa: E731
    R_I = lambda b, t: t * (N + B) + N + b              # noqa: E731
    T2, N2 = np.meshgrid(t_, np.arange(N), indexing="ij")
    add(R_O(N2, T2), var(oO, N2, T2), 1.0)
    add(R_O(N2[1:], T2[1:]), var(oO, N2[1:], T2[1:] - 1), -1.0)
    add(R_O(N2, T2), var(oz, N2, T2), -1.0)
    TE, EE = np.meshgrid(t_, np.arange(E), indexing="ij")
    add(R_O(A.e_sup[EE], TE), var(of, EE, TE), 1.0)
    TP, PP = np.meshgrid(t_, np.arange(P), indexing="ij")
    add(R_O(A.finals[PP], TP), var(os_, PP, TP), 1.0)
    # input stock rows (t, b):  I[b,t] − I[b,t−1] + q z[n,t] − Σ_{e→b} f[e, t−L] = pipeline arrivals
    TB, BB = np.meshgrid(t_, np.arange(B), indexing="ij")
    add(R_I(BB, TB), var(oI, BB, TB), 1.0)
    add(R_I(BB[1:], TB[1:]), var(oI, BB[1:], TB[1:] - 1), -1.0)
    add(R_I(BB, TB), var(oz, A.b_node[BB], TB), A.b_q[BB])
    arr_t = TE + A.e_lead[EE]                          # shipped at TE, arrives at arr_t
    ok = arr_t < D
    add(R_I(A.e_buf[EE[ok]], arr_t[ok]), var(of, EE[ok], TE[ok]), -1.0)

    nr = D * (N + B)
    Aeq = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(nr, nv))
    beq = np.zeros(nr)
    beq[R_O(np.arange(N), 0)] = A.inv0
    beq[R_I(np.arange(B), 0)] = base.I0
    for e in range(E):                                   # in transit at t = 0, one baseline shipment per day
        for t in range(min(int(A.e_lead[e]), D)):
            beq[R_I(A.e_buf[e], t)] += base.flow[e]

    lb = np.zeros(nv)
    ub = np.full(nv, np.inf)
    ub[var(oz, N2, T2)] = (A.cap[:, None] * mult).T
    ub[var(os_, PP, TP)] = dem.T
    c = np.zeros(nv)
    c[var(os_, PP, TP)] = -A.price[A.finals][None, :]
    c[var(oz, N2, T2)] = 1e-7
    c[var(of, EE, TE)] = 1e-7
    res = linprog(c, A_eq=Aeq, b_eq=beq, bounds=np.c_[lb, ub], method="highs")
    if res.status != 0:
        raise RuntimeError(res.message)
    x = res.x
    sales = x[var(os_, PP, TP)].T                         # (P, D)
    lost_daily = (A.price[A.finals][:, None] * (dem - sales)).sum(0)
    out = {"lost": float(max(0.0, lost_daily.sum())), "lost_daily": np.maximum(lost_daily, 0.0),
           "vars": nv, "rows": nr}
    if return_plan:
        out |= {"production": x[var(oz, N2, T2)].T, "flows": x[var(of, EE, TE)].T, "sales": sales}
    return out
