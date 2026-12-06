"""NexusRisk API.   uvicorn server:app --port 8003   ->  http://localhost:8003"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from nexusrisk.cascade import baseline_rates, simulate
from nexusrisk.lp import risk_exposure
from nexusrisk.montecarlo import risk_profile, sample_scenarios
from nexusrisk.network import HAZARDS, demo_network

app = FastAPI(title="NexusRisk")
ROOT = Path(__file__).parent
UI = ROOT / "ui" / "index.html"          # single-file fallback UI
DIST = ROOT / "web" / "dist"             # React console (cd web && npm ci && npm run build)
NET = demo_network()
BASE = baseline_rates(NET)


@app.get("/api/network")
def network():
    return NET.to_json() | {"hazards": {k: {"p_year": v[0]} for k, v in HAZARDS.items()}}


@lru_cache(maxsize=4)
def _rei(ttr: float):
    return risk_exposure(NET, ttr)


@app.get("/api/exposure")
def exposure(ttr: float = 30.0):
    return [dict(r, tts_days=None if r["tts_days"] == float("inf") else r["tts_days"]) for r in _rei(ttr)]


class Shock(BaseModel):
    nodes: list[str] = []
    regions: list[str] = []
    severity: float = 1.0
    start: int = 5
    duration: int = 30
    days: int = 90
    reroute: bool = True


@app.post("/api/cascade")
def cascade(s: Shock):
    mult = {k: np.ones(s.days) for k in NET.nodes}
    hit = set(s.nodes) | {k for k, n in NET.nodes.items() if n.region in s.regions}
    for k in hit:
        mult[k][s.start:s.start + s.duration] = 1 - s.severity
    r = simulate(NET, mult, s.days, reroute=s.reroute, base=BASE, record=True)
    return {"hit": sorted(hit), "lost": r["lost"], "fill_rate": r["fill_rate"], "frames": r["frames"]}


@app.get("/api/montecarlo")
def montecarlo(n: int = 200, days: int = 180, seed: int = 0, reroute: bool = True):
    sc = sample_scenarios(NET, n, days, seed)
    return risk_profile(NET, sc, days, reroute=reroute)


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
    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(UI)
