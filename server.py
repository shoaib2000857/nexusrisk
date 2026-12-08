"""NexusRisk API.   uvicorn server:app --port 8003   ->  http://localhost:8003"""
from __future__ import annotations

import json
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from nexusrisk.cascade import POLICIES, Simulator, bullwhip, outage, simulate, simulated_tts
from nexusrisk.lp import risk_exposure, solve_dynamic
from nexusrisk.montecarlo import HOLDING_RATE, compare_plans, convergence, risk_profile, run_losses, sample_shocks
from nexusrisk.network import HAZARDS, demo_network

app = FastAPI(title="NexusRisk")
ROOT = Path(__file__).parent
DIST = ROOT / "web" / "dist"             # React console (cd web && npm ci && npm run build)
BENCH = ROOT / "results" / "bench.json"
NET = demo_network()
SIM = Simulator(NET)
A = SIM.A
LOCK = threading.Lock()


@app.get("/api/network")
def network():
    b = SIM.base
    return NET.to_json() | {
        "hazards": {k: {"p_year": v[0], "severity": v[1], "median_days": v[2][0]} for k, v in HAZARDS.items()},
        "rate": dict(zip(A.ids, b.rate.round(2).tolist())),
        "spend": dict(zip(A.ids, (b.rate * A.cost * 365).round(0).tolist())),
        "daily_revenue": float(A.price[A.finals] @ A.demand[A.finals]),
        "policies": list(POLICIES)}


@lru_cache(maxsize=8)
def _exposure(ttr: float | None):
    rows = risk_exposure(NET, ttr)
    for r in rows:
        r["tts_sim_days"] = _sim_tts(r["node"])
    return rows


@lru_cache(maxsize=64)
def _sim_tts(node: str) -> float:
    with LOCK:
        return simulated_tts(SIM, A.ids.index(node))


def _inf(x):
    return None if x is None or not np.isfinite(x) else x


@app.get("/api/exposure")
def exposure(ttr: float | None = None):
    """Per-node TTS (LP and simulated), PI at time-to-recover, REI and spend. ttr overrides every node's TTR."""
    return [dict(r, tts_days=_inf(r["tts_days"]), tts_sim_days=_inf(r["tts_sim_days"])) for r in _exposure(ttr)]


class Shock(BaseModel):
    nodes: list[str] = []
    regions: list[str] = []
    severity: float = Field(1.0, ge=0, le=1)
    start: int = Field(5, ge=0)
    duration: int = Field(30, ge=1)
    days: int = Field(120, ge=10, le=365)
    policy: str = "reroute"


@app.post("/api/cascade")
def cascade(s: Shock):
    if s.policy not in POLICIES:
        raise HTTPException(422, f"policy must be one of {POLICIES}")
    m = outage(A, s.days, nodes=s.nodes, regions=s.regions, start=s.start, duration=s.duration, severity=s.severity)
    hit = sorted(A.ids[i] for i in np.flatnonzero((m < 1).any(axis=1)))
    with LOCK:
        runs = {p: simulate(A, m, policy=p, record=p == s.policy, sim=SIM) for p in POLICIES}
    lp = solve_dynamic(A, m, SIM.base) if s.days <= 180 else None
    r = runs[s.policy]
    return {"hit": hit, "policy": s.policy, "lost": r["lost"], "fill_rate": r["fill_rate"], "frames": r["frames"],
            "ladder": {p: {"lost": v["lost"], "daily": np.round(v["lost_daily"], 2).tolist()} for p, v in runs.items()}
            | ({"optimal": {"lost": lp["lost"], "daily": np.round(lp["lost_daily"], 2).tolist()}} if lp else {})}


@app.get("/api/montecarlo")
def montecarlo(n: int = 2000, days: int = 180, seed: int = 0, policy: str = "reroute"):
    if policy not in POLICIES or not 100 <= n <= 20000:
        raise HTTPException(422, "policy in rigid|reroute|visibility, 100 <= n <= 20000")
    sh = sample_shocks(A, n, days, seed)
    with LOCK:
        L = run_losses(SIM, sh, policy)
    out = risk_profile(NET, sh, policy, sim=SIM, losses=L)
    out["convergence"] = convergence(L)
    out["policy"] = policy
    return out


@lru_cache(maxsize=1)
def _bullwhip():
    with LOCK:
        return bullwhip(NET, sim=SIM)


@app.get("/api/bullwhip")
def bw():
    r = _bullwhip()
    return {"by_tier": {str(k): v for k, v in r["by_tier"].items()}, "by_node": r["by_node"], "demand_cv": r["demand_cv"]}


class Buffers(BaseModel):
    extra_days: dict[str, float] = {}           # node -> extra days of baseline output
    n: int = Field(2000, ge=100, le=10000)
    seed: int = 7


@app.post("/api/mitigation/evaluate")
def evaluate(b: Buffers):
    """CVaR95 with and without extra buffers, on the same scenarios (common random numbers)."""
    extra = np.zeros(A.N)
    for k, d in b.extra_days.items():
        if k not in A.ids:
            raise HTTPException(422, f"unknown node {k}")
        extra[A.ids.index(k)] = SIM.base.rate[A.ids.index(k)] * max(0.0, d)
    sh = sample_shocks(A, b.n, 180, b.seed)
    cost = float((extra * A.cost).sum() * HOLDING_RATE)
    with LOCK:
        res = compare_plans(SIM, sh, {"plan": {"extra": extra, "spent": cost}}, reps=200)
    return {"annual_cost": cost, "none": res["none"], "plan": res["plan"]}


def _finite(x):
    """JSON has no Infinity: an unlimited survival time goes out as null."""
    if isinstance(x, float):
        return x if np.isfinite(x) else None
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_finite(v) for v in x]
    return x


@app.get("/api/bench")
def bench():
    if not BENCH.exists():
        raise HTTPException(404, "run python -m nexusrisk.bench")
    return _finite(json.loads(BENCH.read_text()))


# ------------------------------------------------------------------ console
if (DIST / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        f = (DIST / path).resolve()
        if path and f.is_file() and DIST.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
else:
    @app.get("/", include_in_schema=False, response_class=HTMLResponse)
    def index():
        return ("<p style='font:15px system-ui;margin:3rem'>The console is not built. Run "
                "<code>cd web &amp;&amp; npm ci &amp;&amp; npm run build</code>, then reload. The API is at "
                "<a href='/docs'>/docs</a>.</p>")
