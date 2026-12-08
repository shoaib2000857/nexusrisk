# NexusRisk

**Which factory, four tiers upstream, could stop your production line? How long can you survive without it? And what is the cheapest stock that protects you?**

NexusRisk models a multi-tier supply network (raw materials → refining → components → modules → assembly) and answers those questions with four connected tools:
- **Time-to-Survive LPs** that rank hidden single points of failure.
- A **vectorised disruption simulator** with lead times, in-transit stock and real ordering behaviour (bullwhip included).
- A **time-indexed LP** that provably bounds the simulator from below, so every simulated loss can be compared with the best response physically possible.
- **Monte Carlo CVaR** over correlated regional hazards, with a buffer planner validated on scenarios it never saw.

![NexusRisk console: an 80-day Taiwan outage, replayed under three buyer policies against the LP bound](docs/console.png)

## Results

From `python -m nexusrisk.bench` (`results/bench.json`, 9 min on one CPU core). The demo network is a stylised EV + laptop supply chain: 36 facilities, 93 qualified supplier links and 42 input buffers across 12 regions, selling $6.4M a day. The console's Validation view shows the same data.

| Check | Result |
|---|---|
| **Simulator correctness**: vectorised simulator against a plain-Python loop of the same policy | 20 random disruptions × 3 policies agree to 2e-14 relative; the vectorised code is **73× faster** per scenario |
| **LP lower bound** on 150 random disruptions (1–2 regions or 1–3 facilities, 10–80 days) | held **150/150** for every policy. The 90-day time-indexed LP (18,990 variables) solves in a median 1.3 s |
| **What coordination is worth** | the best possible response loses **22% less** than the simulated buyers ($1.89B vs $2.42B across all 150) |
| **Time-to-Survive**: the classic LP metric against the simulator | simulated survival is a median **53%** of the LP figure (range 23%–100% over 27 facilities) |
| **Hidden risk** | spend and exposure have a Spearman correlation of only 0.50; **3 of the 10 most exposed facilities are not in the top 10 by spend** (FAB-TW, MEM-KR, BC-CN) |
| **Monte Carlo**, 10,000 scenarios × 180 days | 523 scenarios/s. CVaR95 $13.0M (95% CI $11.4M–$14.7M), VaR95 $2.4M, P(any loss) 8% |
| **Buffer planning**, $2.0M/yr of holding cost, tested out of sample on 10,000 fresh scenarios | risk-based greedy search (common random numbers) cuts CVaR95 by **45%** for $1.3M/yr; stocking the largest-spend facilities cuts 33%, and spreading days evenly cuts 17%. That is **2.1× the tail reduction per dollar** of the spend rule |
| **Bullwhip**, demand CV 15%, no disruption | order variance relative to consumer demand: 14× at modules, 26× at components, 301× at raw materials |

**Visibility helps until it turns into panic buying.** When buyers see a supplier lose capacity, they raise safety stock on that input. A little alert stock lowers CVaR95 from $14.2M to $13.2M at 10 days. Past that, the extra orders ride the bullwhip, and CVaR95 climbs to $20.2M at 60 days:

| alert stock (days) | 0 | 5 | 10 | 15 | 20 | 30 | 45 | 60 |
|---|---|
| CVaR95 | $14.2M | $13.7M | $13.2M | $13.3M | $13.3M | $13.9M | $17.4M | $20.2M |

Across the 150 random disruptions, re-routing beat rigid ordering in 21 and lost to it in 2. Visibility beat re-routing in 17 and lost in 8. Pro-rata re-routing can hand scarce stock to a customer that is blocked on another input, so it is not always an improvement. The gap to the LP is mostly **foresight**: the LP ramps the healthy suppliers on day one, while reactive buyers ramp them only after the disrupted supplier's stock runs out.

Scaling, on synthetic five-tier networks of the same shape (one core):

| facilities | 171 | 318 | 645 | 1,242 |
|---|---|
| links | 551 | 1,094 | 2,161 | 4,210 |
| Time-to-Survive LP | 7 ms | 11 ms | 18 ms | 34 ms |
| 30-day time-indexed LP | 0.3 s | 0.6 s | 1.4 s | 3.1 s |
| simulated scenarios/s (180 days) | 181 | 59 | 25 | 10 |

![Validation view](docs/validation.png)

## How it works

```mermaid
flowchart LR
  NET["Network<br/>facilities · BOM · lead times"] --> BASE["Baseline<br/>capacity-proportional sourcing"]
  BASE --> TTS["Time-to-Survive LP<br/>REI · spend vs exposure"]
  BASE --> SIM["Vectorised simulator<br/>S scenarios × N facilities"]
  BASE --> DLP["Time-indexed LP<br/>lower bound on any policy"]
  HAZ["Regional hazards"] --> MC["Monte Carlo<br/>VaR · CVaR · bootstrap CI"]
  SIM --> MC
  MC --> PLAN["Buffer search (CRN)<br/>out-of-sample test"]
  DLP --> LAD["Policy ladder<br/>rigid · re-route · visibility · optimal"]
  SIM --> LAD
```

**The network.** Each facility makes one item in one region, with a daily capacity and an output stock. Items have bills of materials. Every qualified supplier→customer link has a shipping lead time: 2 days within a region, 7 within a continent, 21 across oceans, and 5 days for air-freighted chips. The baseline splits each customer's need across its qualified suppliers in proportion to their capacity, so the network starts dual-sourced, the way buyers actually source.

**Time-to-Survive (Simchi-Levi, Schmidt & Wei, 2014).** For each facility, an LP removes it for T days and lets the rest of the network respond as well as it can: re-route through any qualified supplier and draw down every stock, including stock in transit. Time-to-Survive is the largest T with no lost sales (bisection). The Risk Exposure Index is the revenue lost when the facility is down for its own recovery time: 6 months for a fab, 3 weeks for a laptop line. Ranking by exposure instead of spend is how the method finds low-spend, high-impact suppliers.

**The simulator.** It advances every scenario one day at a time as (scenarios × facilities) arrays. Each day, each facility:
1. receives the shipments due that day;
2. produces its demand forecast plus a correction toward normal stock, limited by capacity and inputs;
3. orders up to a target inventory position (on hand + in transit) that moves with its forecast, which is the classic mechanism behind the bullwhip effect;
4. ships pro rata when short. Unfilled demand is lost, not backlogged.

Three buyer policies are built in:
- **Rigid:** order shares never change.
- **Re-route:** unfilled orders go to the other qualified suppliers, in proportion to their spare stock and capacity. Those suppliers count the requests as demand, so they ramp up.
- **Visibility:** re-routing, plus extra safety stock on any input whose supplier lost capacity today.

A plain-Python loop of the same policy is in `simulate_reference`, and the tests hold the two to 1e-9.

**The provable bound.** `solve_dynamic` is the same network as a daily LP with inventory state, lead-time arrivals and in-transit stock. Its constraints are exactly the physical ones the simulator obeys:
- stock never goes negative;
- production stays within capacity × availability;
- shipments arrive L days later;
- sales stay within demand.

Every simulated policy is therefore a feasible plan of the LP, so the LP's loss is a lower bound on any policy's loss. The benchmark checks this on every disruption it runs. The gap between a policy and the bound is what better coordination could still recover.

**Monte Carlo.** Each region draws at most one event per horizon from its annual hazard rate, with a uniform start, a log-normal duration and a uniform severity. Capacity recovers linearly over the last 30% of the event. Every facility in a hit region loses capacity together; that correlation is what makes geographic concentration dangerous. VaR and CVaR are the exact empirical quantile and tail mean (Rockafellar-Uryasev), with bootstrap intervals.

**Buffer planning.** A greedy search adds a week of stock at the facility with the largest CVaR95 reduction per dollar of holding cost (25% of unit value a year), until the budget runs out. Every candidate is scored on the same scenarios (common random numbers), so differences come from the stock, not sampling noise. The plan is then tested on fresh scenarios against two conventional rules, with a paired bootstrap on the reduction.

## Quickstart

```bash
pip install -e ".[ui,dev]"
pytest -q                                   # 21 tests: reference equivalence, LP bound, CVaR exactness, ...
python -m nexusrisk.bench                   # results/bench.json (--quick for a fast check, --only <step>)
cd web && npm ci && npm run build && cd ..
uvicorn server:app --port 8003              # http://localhost:8003
```

The console has two views.

**Network.** The tier map, with four lenses:
- **Exposure:** survival times, the Risk Exposure Index, and spend against exposure.
- **Cascade:** shut down regions or facilities; all three policies and the LP bound are replayed day by day.
- **Monte Carlo:** loss distribution, confidence intervals, convergence, regional drivers and worst scenarios.
- **Buffers:** edit a stock plan and evaluate it on fresh scenarios.

**Validation.** The benchmark above.

### API

| Endpoint | |
|---|---|
| `GET /api/network` | facilities, links, BOM, lead times, baseline rates and spend |
| `GET /api/exposure?ttr=` | Time-to-Survive (LP and simulated), exposure and spend per facility |
| `POST /api/cascade` | a disruption under every policy, plus the LP bound and a day-by-day replay |
| `GET /api/montecarlo?n=&policy=` | loss distribution, VaR/CVaR with CIs, convergence, regional drivers |
| `POST /api/mitigation/evaluate` | CVaR95 with and without a buffer plan, on common random numbers |
| `GET /api/bench` | benchmark results |

## Code map

| Module | |
|---|---|
| `nexusrisk/network.py` | network model, compiled index arrays, lead times, demo and synthetic networks, hazards |
| `nexusrisk/lp.py` | baseline sourcing, Time-to-Survive LP, exposure ranking, time-indexed bound |
| `nexusrisk/cascade.py` | vectorised simulator, three policies, plain reference, simulated TTS, bullwhip |
| `nexusrisk/montecarlo.py` | hazard sampling, VaR/CVaR, bootstrap, convergence, buffer planners |
| `nexusrisk/bench.py` | the benchmark above |
| `web/` | React console |

## Console stack

| Concern | Library |
|---|---|
| App | React 19, TypeScript, Vite |
| Styling and components | Tailwind CSS v4, shadcn/ui (Base UI primitives), lucide icons |
| Tier map | React Flow + dagre |
| Charts | Recharts through shadcn Chart |
| Tables | TanStack Table |
| Data | TanStack Query |
| Command palette, toasts | cmdk (⌘K), sonner |

## Limits

- The demo network's capacities, costs, lead times and recovery times are illustrative. Its concentrations follow public reporting, not proprietary data.
- Demand for each final product is fixed at its assembly plant; a laptop sale lost in China cannot be made up in Vietnam.
- Shocks remove capacity; they do not raise prices, add transport delays or change demand.
- The buffer search is greedy over weekly steps. It is not a stochastic program, and the LP bound is not used to choose stock.

## Roadmap

- [x] Lead times, in-transit stock and order-up-to ordering, with bullwhip measured
- [x] Time-indexed LP that provably bounds every simulated policy
- [x] Vectorised Monte Carlo with bootstrap intervals and convergence
- [x] Buffer planning with common random numbers and an out-of-sample test
- [ ] Two-stage stochastic program (SAA) that chooses buffers against the LP recourse, compared with the greedy search
- [ ] Policies that use the LP's plan (model-predictive ordering) to close the foresight gap
- [ ] A real public network, such as the semiconductor supply chain from public filings, at thousands of facilities
- [ ] Live hazard feeds (GDACS, ACLED) driving the hazard rates

## Resume bullets

- Built **NexusRisk**, a multi-tier supply-chain risk engine. A vectorised day-by-day disruption simulator (lead times, in-transit stock, order-up-to ordering) runs **523 scenarios/s**, 73× faster than a reference loop it matches to 2e-14. A time-indexed LP **provably lower-bounds every simulated policy**; the bound held on 150/150 random disruptions.
- Showed that the classic Time-to-Survive LP overstates survival: simulated buyers last a median **53%** as long. Risk-exposure ranking surfaced **3 of the 10 most critical facilities that spend-based ranking misses**.
- Planned safety stock with Monte Carlo CVaR and common random numbers. On 10,000 unseen scenarios, the plan cut tail loss (CVaR95) by **45%** for $1.3M/yr, 2.1× the reduction per dollar of stocking by spend. Also quantified when supplier visibility turns into bullwhip-driven panic buying.

_Last reviewed: 2026-12-08_
