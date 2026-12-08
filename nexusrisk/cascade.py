"""Day-by-day disruption cascade, vectorised over scenarios.

The LPs give the best possible response. This simulates what actually propagates when every facility
follows simple local rules:

* **Forecast:** each facility smooths the demand it sees (orders received; sales demand for finals)
  exponentially.
* **Production:** forecast plus 20% of the gap to its normal output stock (negative if it holds
  too much). It is limited by capacity and by the input stock on hand.
* **Ordering:** order-up-to on inventory position (on hand + in transit). The target is the forecast
  times (safety days + mean lead time), so it moves with the forecast; that is the classic source of
  the bullwhip effect. Orders are split across qualified suppliers in baseline proportions. A supplier short of stock fills every order pro rata,
  and unfilled orders are lost, not backlogged. Tomorrow's order sees the gap.
* **Shipping:** a shipment arrives after the edge's lead time.
* **Re-routing (`reroute=True`):** an unfilled order is re-requested from the other qualified
  suppliers, in proportion to their headroom: spare stock above a reserve of half their normal
  stock, plus unused capacity today. They ship what they can from spare stock. The request still
  counts as demand they saw, so their forecasts rise and they ramp production toward capacity.
  This is the agility the LP assumes is free.
* **Visibility (`policy="visibility"`):** customers can see their suppliers' capacity today. The
  day a supplier loses capacity, they raise the safety stock of that input by `ALERT_DAYS` of use,
  scaled by the share of their supply at risk. That pulls the disrupted supplier's remaining stock
  downstream before it is needed. It also sends bigger orders to the healthy suppliers while there
  is still time to ramp up. Re-routing stays on.

Three policies, from least to most agile: `rigid` (no re-routing), `reroute` (the default), and
`visibility`.
* **Sales:** finals sell up to demand; unmet demand is lost revenue.

Each rule only restricts what the network can do. So a simulated run is a feasible plan of
`lp.solve_dynamic`, whose loss therefore bounds it from below. The gap between them prices agility.

State is held as (S, ·) arrays, so thousands of Monte Carlo scenarios advance in one step.
`simulate_reference` is the same policy written as a plain loop over one scenario; the tests check
that the two agree.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp

from .lp import Baseline, baseline
from .network import Arrays, Network, compile_network

POLICIES = ("rigid", "reroute", "visibility")
ALERT_DAYS = 15        # extra safety stock, in days of use, on an input whose supply is fully at risk

CATCH_UP = 0.2         # share of the output-stock gap closed per day
SMOOTH = 0.2           # exponential smoothing weight of each facility's demand forecast
RESERVE = 0.5          # share of normal output stock a supplier keeps when others re-route to it


# --------------------------------------------------------------------------- shocks
@dataclass
class Shocks:
    """Capacity multipliers for S scenarios over D days.

    Two parts, combined with min():
    * region events: arrays (S, R) of hit, start, duration and severity. Every facility in the region
      loses `severity` of its capacity, recovering linearly over the last 30% of the event;
    * an optional fixed node profile (N, D) shared by all scenarios, for user-defined cascades.
    """
    S: int
    D: int
    region_of: np.ndarray                      # (N,)
    hit: np.ndarray | None = None              # (S, R) bool
    start: np.ndarray | None = None            # (S, R) int
    dur: np.ndarray | None = None              # (S, R) int
    sev: np.ndarray | None = None              # (S, R) float
    node_mult: np.ndarray | None = None        # (N, D) shared, or (S, N, D) per scenario

    def at(self, t: int) -> np.ndarray:
        N = len(self.region_of)
        m = np.ones((self.S, N))
        if self.hit is not None:
            rec = np.maximum(1, (0.3 * self.dur).astype(int))
            end = self.start + self.dur
            frac = np.where((t >= self.start) & (t < end - rec), 1.0,
                            np.where((t >= end - rec) & (t < end), (end - t) / rec, 0.0))
            reg = 1.0 - self.sev * frac * self.hit                  # (S, R)
            m = reg[:, self.region_of]
        if self.node_mult is not None:
            nm = self.node_mult[..., t]
            m = np.minimum(m, nm if nm.ndim == 2 else nm[None, :])
        return m

    def matrix(self, s: int = 0) -> np.ndarray:
        """(N, D) profile of scenario s, for the time-indexed LP."""
        return np.stack([self.at(t)[s] for t in range(self.D)], axis=1)

    def take(self, idx) -> "Shocks":
        idx = np.asarray(idx)
        g = lambda a: None if a is None else a[idx]   # noqa: E731
        nm = self.node_mult if self.node_mult is None or self.node_mult.ndim == 2 else self.node_mult[idx]
        return Shocks(len(idx), self.D, self.region_of, g(self.hit), g(self.start), g(self.dur), g(self.sev), nm)

    @staticmethod
    def fixed(A: Arrays, mult: np.ndarray) -> "Shocks":
        """One scenario from an (N, D) profile, or S scenarios from an (S, N, D) stack."""
        mult = np.asarray(mult, float)
        return Shocks(1 if mult.ndim == 2 else mult.shape[0], mult.shape[-1], A.region, node_mult=mult)


def outage(A: Arrays, days: int, nodes=(), regions=(), start: int = 5, duration: int = 30,
           severity: float = 1.0) -> np.ndarray:
    """(N, days) capacity profile for a simple shutdown of some nodes and regions."""
    m = np.ones((A.N, days))
    ids = {k: i for i, k in enumerate(A.ids)}
    hit = {ids[k] for k in nodes} | {i for i in range(A.N) if A.regions[A.region[i]] in set(regions)}
    for i in hit:
        m[i, start:start + duration] = 1 - severity
    return m


# --------------------------------------------------------------------------- vectorised simulator
class Simulator:
    """Holds the compiled network, its baseline and the sparse incidence matrices."""

    def __init__(self, net: Network | Arrays, base: Baseline | None = None):
        A = net if isinstance(net, Arrays) else compile_network(net)
        self.A, self.base = A, base or baseline(A)
        E, N, B = A.E, A.N, A.B
        one = np.ones(E)
        self.Msup = sp.csr_matrix((one, (np.arange(E), A.e_sup)), shape=(E, N))
        self.Mbuf = sp.csr_matrix((one, (np.arange(E), A.e_buf)), shape=(E, B))
        self.Lmax = int(A.e_lead.max()) if E else 1
        self.by_lead = [(int(L), np.flatnonzero(A.e_lead == L)) for L in np.unique(A.e_lead)]
        self.Mlead = {L: sp.csr_matrix((np.ones(len(ix)), (np.arange(len(ix)), A.e_buf[ix])), shape=(len(ix), B))
                      for L, ix in self.by_lead}
        self.q_ext = np.append(A.b_q, 1.0)

    def run(self, shocks: Shocks, policy: str = "reroute", record: bool = False, demand: np.ndarray | None = None,
            track_orders: bool = False, extra_inv: np.ndarray | None = None, alert_days: float | None = None) -> dict:
        """Advance S scenarios for D days.

        demand:     optional (S, P, D) path of final demand (default: constant baseline)
        extra_inv:  optional (N,) or (S, N) extra output stock in units, e.g. a mitigation plan.
                    Normal stock levels (catch-up and reserve targets) rise with it.
        """
        if policy not in POLICIES:
            raise ValueError(f"policy must be one of {POLICIES}")
        reroute, visible = policy != "rigid", policy == "visibility"
        alert = ALERT_DAYS if alert_days is None else alert_days
        A, base = self.A, self.base
        S, D = shocks.S, shocks.D
        N, B, P = A.N, A.B, len(A.finals)
        inv0 = np.broadcast_to(A.inv0 + (0 if extra_inv is None else extra_inv), (S, N)).astype(float)
        out = inv0.copy()
        inp = np.broadcast_to(base.I0, (S, B)).astype(float).copy()
        W = self.Lmax + 1
        ring = np.zeros((W, S, B))
        pipe = np.zeros((S, B))
        for L, ix in self.by_lead:                  # baseline shipments already in transit
            per_day = base.flow[ix] @ self.Mlead[L].toarray() if len(ix) else np.zeros(B)
            for t in range(L):
                ring[t % W] += per_day
            pipe += per_day * L
        rate, share = base.rate, base.share
        cover = A.b_q * (A.buffer_days + base.lbar)                    # (B,) target per unit of forecast
        dhat = np.broadcast_to(rate, (S, N)).astype(float).copy()       # demand forecast per facility
        dem_const = A.demand[A.finals]
        price = A.price[A.finals]
        lost_daily = np.zeros((S, D))
        frames, orders_rx = [], (np.zeros((D, S, N)) if track_orders else None)
        for t in range(D):
            # 1) arrivals
            arr = ring[t % W]
            inp += arr
            pipe -= arr
            ring[t % W] = 0.0
            # 2) production
            mult = shocks.at(t)
            cap = A.cap * mult
            want = np.maximum(0.0, dhat + CATCH_UP * (inv0 - out))
            ratio = np.concatenate([inp, np.full((S, 1), np.inf)], axis=1) / self.q_ext
            by_inputs = ratio[:, A.node_bufs].min(axis=2)
            prod = np.maximum(0.0, np.minimum(np.minimum(cap, want), by_inputs))
            inp -= prod[:, A.b_node] * A.b_q
            np.maximum(inp, 0.0, out=inp)
            out += prod
            # 3) ordering and shipping
            level = dhat[:, A.b_node] * cover
            if visible:
                risk = (share * (1.0 - mult[:, A.e_sup])) @ self.Mbuf          # (S, B) share of supply lost
                level = level + dhat[:, A.b_node] * A.b_q * alert * risk
            need = np.maximum(0.0, level - inp - pipe)                  # (S, B)
            order = need[:, A.e_buf] * share                            # (S, E)
            tot = order @ self.Msup                                     # (S, N) orders received
            if track_orders:
                orders_rx[t] = tot
            frac = np.where(tot > 0, np.minimum(1.0, out / np.where(tot > 0, tot, 1.0)), 0.0)
            ship = order * frac[:, A.e_sup]
            out -= tot * frac
            if reroute:
                unfilled = (order - ship) @ self.Mbuf                   # (S, B)
                spare = np.maximum(0.0, out - RESERVE * inv0)           # (S, N)
                w = (spare + np.maximum(0.0, cap - prod))[:, A.e_sup]   # (S, E) headroom
                wsum = w @ self.Mbuf
                req = np.where(wsum[:, A.e_buf] > 0, unfilled[:, A.e_buf] * w / np.where(wsum > 0, wsum, 1.0)[:, A.e_buf], 0.0)
                rtot = req @ self.Msup
                f2 = np.where(rtot > 0, np.minimum(1.0, spare / np.where(rtot > 0, rtot, 1.0)), 0.0)
                give = req * f2[:, A.e_sup]
                out -= rtot * f2
                ship = ship + give
                tot = tot + rtot                                        # re-routed requests are demand too
            np.maximum(out, 0.0, out=out)
            for L, ix in self.by_lead:
                ring[(t + L) % W] += ship[:, ix] @ self.Mlead[L]
            pipe += ship @ self.Mbuf
            # 4) sales, then update forecasts with what each facility saw today
            dem = dem_const if demand is None else demand[:, :, t]
            seen = tot.copy()
            seen[:, A.finals] += dem
            dhat += SMOOTH * (seen - dhat)
            sold = np.minimum(out[:, A.finals], dem)
            out[:, A.finals] -= sold
            lost_daily[:, t] = ((dem - sold) * price).sum(axis=1)
            if record:
                frames.append({"day": t, "stock": np.round(out[0] / np.where(inv0[0] > 0, inv0[0], 1), 3),
                               "util": np.round(prod[0] / np.where(rate > 1e-9, rate, 1), 3),
                               "lost": round(float(lost_daily[0, t]), 2)})
        full = float(price @ dem_const) * D if demand is None else (demand * price[None, :, None]).sum(axis=(1, 2))
        lost = lost_daily.sum(axis=1)
        res = {"lost": lost, "lost_daily": lost_daily, "fill_rate": 1 - lost / full}
        if record:
            res["frames"] = frames
        if track_orders:
            res["orders"] = orders_rx
        return res


def simulate(net: Network | Arrays, mult: np.ndarray, policy: str = "reroute", record: bool = False,
             sim: Simulator | None = None) -> dict:
    """One scenario with a fixed (N, D) capacity profile. Scalars out, like the API needs."""
    sim = sim or Simulator(net)
    r = sim.run(Shocks.fixed(sim.A, mult), policy=policy, record=record)
    out = {"lost": float(r["lost"][0]), "fill_rate": float(r["fill_rate"][0]), "lost_daily": r["lost_daily"][0]}
    if record:
        ids = sim.A.ids
        out["frames"] = [{"day": f["day"], "stock": dict(zip(ids, f["stock"].tolist())),
                          "util": dict(zip(ids, f["util"].tolist())), "lost": f["lost"]} for f in r["frames"]]
    return out


def simulated_tts(sim: Simulator, node: int, policy: str = "reroute", start: int = 5, max_days: int = 365,
                  step: int = 2, tail: int = 90) -> float:
    """Longest full outage of `node` the simulated network absorbs with no lost sales (inf if > max_days).

    Every candidate duration runs as its own scenario in one vectorised pass. Each run continues
    `tail` days past the end of the longest outage, so late stock-outs are caught.
    """
    A = sim.A
    durs = np.arange(0, max_days + 1, step)
    D = start + max_days + tail
    m = np.ones((len(durs), A.N, D))
    for k, d in enumerate(durs):
        m[k, node, start:start + d] = 0.0
    lost = sim.run(Shocks.fixed(A, m), policy=policy)["lost"]
    tol = 1e-6 * float(A.price[A.finals] @ A.demand[A.finals])
    bad = np.flatnonzero(lost > tol)
    if not len(bad):
        return float("inf")
    if bad[0] == 0:
        return 0.0
    # refine to the whole day between the last good and first bad grid points
    lo, hi = int(durs[bad[0] - 1]), int(durs[bad[0]])
    for d in range(lo + 1, hi):
        m1 = np.ones((A.N, D))
        m1[node, start:start + d] = 0.0
        if sim.run(Shocks.fixed(A, m1), policy=policy)["lost"][0] > tol:
            return float(d - 1)
    return float(hi - 1)


# --------------------------------------------------------------------------- plain reference
def simulate_reference(net: Network, mult: np.ndarray, policy: str = "reroute") -> dict:
    """The same policy as Simulator.run, as a readable loop over dicts. Used to test the vector code."""
    A = compile_network(net)
    base = baseline(A)
    reroute, visible = policy != "rigid", policy == "visibility"
    ids = A.ids
    D = mult.shape[1]
    nodes = [net.nodes[k] for k in ids]
    inv0 = {i: nodes[i].inventory for i in range(A.N)}
    out = dict(inv0)
    bufs = {b: (int(A.b_node[b]), A.b_item[b], float(A.b_q[b])) for b in range(A.B)}
    inp = {b: float(base.I0[b]) for b in range(A.B)}
    pipe = defaultdict(float)
    arrivals = defaultdict(float)                                # (day, buffer) -> qty
    for e in range(A.E):
        for t in range(int(A.e_lead[e])):
            arrivals[(t, int(A.e_buf[e]))] += base.flow[e]
        pipe[int(A.e_buf[e])] += base.flow[e] * int(A.e_lead[e])
    node_bufs = defaultdict(list)
    for b, (n, _, _) in bufs.items():
        node_bufs[n].append(b)
    edges_into = defaultdict(list)
    for e in range(A.E):
        edges_into[int(A.e_buf[e])].append(e)
    dhat = {n: float(base.rate[n]) for n in range(A.N)}
    lost = 0.0
    for t in range(D):
        for b in range(A.B):
            q = arrivals.pop((t, b), 0.0)
            inp[b] += q
            pipe[b] -= q
        prod = {}
        for n in range(A.N):
            cap = nodes[n].capacity * mult[n, t]
            want = max(0.0, dhat[n] + 0.2 * (inv0[n] - out[n]))
            p = min(cap, want, *[inp[b] / bufs[b][2] for b in node_bufs[n]])
            p = max(0.0, p)
            for b in node_bufs[n]:
                inp[b] = max(0.0, inp[b] - p * bufs[b][2])
            out[n] += p
            prod[n] = p
        order = {}
        for e in range(A.E):
            b = int(A.e_buf[e])
            n = bufs[b][0]
            level = dhat[n] * bufs[b][2] * (A.buffer_days + base.lbar[b])
            if visible:
                risk = sum(base.share[x] * (1 - mult[int(A.e_sup[x]), t]) for x in edges_into[b])
                level += dhat[n] * bufs[b][2] * ALERT_DAYS * risk
            order[e] = max(0.0, level - inp[b] - pipe[b]) * base.share[e]
        tot = defaultdict(float)
        for e, o in order.items():
            tot[int(A.e_sup[e])] += o
        frac = {n: (min(1.0, out[n] / tot[n]) if tot[n] > 0 else 0.0) for n in range(A.N)}
        ship = {e: order[e] * frac[int(A.e_sup[e])] for e in range(A.E)}
        for n in range(A.N):
            out[n] -= tot[n] * frac[n]
        if reroute:
            spare = {n: max(0.0, out[n] - 0.5 * inv0[n]) for n in range(A.N)}
            head = {n: spare[n] + max(0.0, nodes[n].capacity * mult[n, t] - prod[n]) for n in range(A.N)}
            req = {}
            for b, es in edges_into.items():
                unf = sum(order[e] - ship[e] for e in es)
                wsum = sum(head[int(A.e_sup[e])] for e in es)
                for e in es:
                    req[e] = unf * head[int(A.e_sup[e])] / wsum if wsum > 0 else 0.0
            rtot = defaultdict(float)
            for e, r in req.items():
                rtot[int(A.e_sup[e])] += r
            f2 = {n: (min(1.0, spare[n] / rtot[n]) if rtot[n] > 0 else 0.0) for n in range(A.N)}
            for e in range(A.E):
                ship[e] += req.get(e, 0.0) * f2[int(A.e_sup[e])]
            for n in range(A.N):
                out[n] -= rtot[n] * f2[n]
                tot[n] += rtot[n]
        for n in range(A.N):
            out[n] = max(0.0, out[n])
        for e in range(A.E):
            arrivals[(t + int(A.e_lead[e]), int(A.e_buf[e]))] += ship[e]
            pipe[int(A.e_buf[e])] += ship[e]
        for p in A.finals:
            sold = min(out[p], nodes[p].demand)
            out[p] -= sold
            lost += (nodes[p].demand - sold) * nodes[p].price
        for n in range(A.N):
            seen = tot[n] + (nodes[n].demand if nodes[n].demand > 0 else 0.0)
            dhat[n] += 0.2 * (seen - dhat[n])
    return {"lost": lost}


# --------------------------------------------------------------------------- bullwhip
def bullwhip(net: Network | Arrays, days: int = 400, cv: float = 0.15, seed: int = 0, warmup: int = 60,
             sim: Simulator | None = None) -> dict:
    """Order-variance amplification by tier under noisy final demand, with no disruption.

    For each facility, amplification = CV²(orders it receives) / CV²(total final demand). A value
    above 1 means its orders swing more than consumer demand did. Returns the median per tier, and
    each facility's value.
    """
    sim = sim or Simulator(net)
    A = sim.A
    rng = np.random.default_rng(seed)
    P = len(A.finals)
    dem = A.demand[A.finals][None, :, None] * np.maximum(0.0, 1 + cv * rng.standard_normal((1, P, days)))
    r = sim.run(Shocks.fixed(A, np.ones((A.N, days))), demand=dem, track_orders=True)
    orders = r["orders"][warmup:, 0, :]                          # (D, N)
    d = dem[0, :, warmup:].sum(axis=0)
    cv2 = lambda x: float(np.var(x) / np.mean(x) ** 2) if np.mean(x) > 0 else float("nan")  # noqa: E731
    base = cv2(d)
    per_node = {A.ids[n]: cv2(orders[:, n]) / base for n in range(A.N) if n not in set(A.finals.tolist())}
    by_tier = {}
    for tier in sorted(set(A.tier.tolist()) - {1}):
        vals = [per_node[A.ids[n]] for n in np.flatnonzero(A.tier == tier) if A.ids[n] in per_node]
        by_tier[int(tier)] = float(np.median(vals))
    return {"by_tier": by_tier, "by_node": per_node, "demand_cv": cv}
