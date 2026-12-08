# NexusRisk

**Which single factory, four tiers upstream, could stop your production line, and for how long can you survive without it?** NexusRisk models a multi-tier supply network and answers that question three ways: an optimisation bound, a behavioural simulation, and a probabilistic risk profile.

> Status: **MVP code, not yet run**. The demo network is a stylised EV + laptop supply chain across 12 regions (illustrative numbers).

## Three complementary lenses
| Lens | Question | Method | File |
|---|---|---|---|
| **Optimisation bound** | If node *n* goes down for *T* days and the whole network responds perfectly, what is lost? | LP over production, flows, BOM and inventory (HiGHS). **Time-to-Survive** by bisection; **Risk Exposure Index** at time-to-recover (Simchi-Levi et al., 2014) | `lp.py` |
| **Behavioural cascade** | What actually propagates when each facility follows local ordering rules? | Daily simulation: baseline-share ordering, buffers, catch-up production, optional re-routing to alternate suppliers | `cascade.py` |
| **Probabilistic risk** | What is the loss distribution under correlated regional hazards? | Monte Carlo over region-level shocks, VaR/CVaR95, marginal loss by region, mitigation search with **common random numbers** | `montecarlo.py` |

The gap between the LP bound and the simulated loss puts a number on the **value of supply-chain agility**: how much revenue is lost to rigid sourcing rather than to physical scarcity.

## Quickstart
```bash
pip install -e ".[ui,dev]"
pytest -q
cd web && npm ci && npm run build && cd ..   # React console (a single-file fallback UI ships in ui/)
uvicorn server:app --port 8003      # http://localhost:8003
```
The console lays the network out as a tier map (raw materials → assembly) with three lenses. **Exposure** tints each node by its Risk Exposure Index and ranks Time-to-Survive at an adjustable time-to-recover. **Cascade** lets you shut down regions or individual nodes, then replays the 90 days as nodes drain, with cumulative lost revenue. **Monte Carlo** shows the loss histogram with VaR/CVaR95 and the marginal loss by region.

![NexusRisk console: a Taiwan shutdown cascading through the tier map](docs/console.png)

Dev mode: `uvicorn server:app --port 8003` plus `cd web && npm run dev` (Vite proxies `/api`).

## Console stack

| Concern | Library |
|---|---|
| App | React 19, TypeScript, Vite |
| Styling and components | Tailwind CSS v4, shadcn/ui (Base UI primitives: Tabs, Field, Card, Empty, HoverCard, ToggleGroup, Slider, Progress), lucide icons |
| Tier map | React Flow + dagre |
| Charts | Recharts through shadcn Chart (cascade losses, loss histogram, marginal loss by region) |
| Tables | TanStack Table (sortable exposure ranking) |
| Data | TanStack Query |
| Command palette | cmdk (⌘K) |
| Toasts | sonner |

`server.py` serves `web/dist` with an SPA fallback and falls back to `ui/index.html` when it is missing. The API is unchanged.

## Properties checked by tests
- The baseline network meets demand (LP loss ≈ 0)
- A single-sourced raw material (DRC cobalt) has finite TTS. A redundant minor source has TTS = ∞
- **LP loss ≤ simulated loss** for the same disruption (the LP is a valid bound)
- Re-routing never increases loss
- Monte Carlo is reproducible from a seed, and CVaR ≥ VaR

## Roadmap
**Phase 2, model depth**
- [ ] Shipping lead times and in-transit pipeline inventory; bullwhip measurement (order-variance amplification per tier)
- [ ] Multi-period LP (time-indexed) so the bound captures recovery curves, not just a fixed window
- [ ] Two-stage stochastic program: choose dual-sourcing and buffers *before* shocks, recourse after (SAA over Monte Carlo scenarios), compared with the greedy CVaR search
- [ ] Hidden-tier discovery: infer likely sub-tier suppliers from customs/BOM data with a link-prediction model

**Phase 3, scale & data**
- [ ] Load a real public network (e.g., semiconductor supply chain from public filings) at 1k–10k nodes; sparse LP with warm starts
- [ ] GPU Monte Carlo (JAX vectorised cascade) for 100k scenarios
- [ ] Live hazard feed (GDACS / ACLED) driving hazard rates

## Resume bullets (draft; fill in the X's)
- Built **NexusRisk**, a multi-tier supply-chain risk engine combining **Time-to-Survive / Risk-Exposure LPs** (HiGHS), a daily **disruption-cascade simulator**, and **Monte Carlo CVaR** under correlated regional hazards. Identified X "low-spend, high-impact" single points of failure invisible to spend-based ranking.
- Quantified the value of sourcing agility (LP bound vs. behavioural simulation gap of X% of lost revenue). A greedy buffer optimiser with common random numbers cut CVaR95 by X% for $X/yr of holding cost.

_Last reviewed: 2026-12-08_
