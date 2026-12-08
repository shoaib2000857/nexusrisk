// Typed client for the NexusRisk API (server.py).

export type Policy = "rigid" | "reroute" | "visibility"
export const POLICY_LABEL: Record<Policy | "optimal", string> = {
  rigid: "Rigid", reroute: "Re-route", visibility: "Visibility", optimal: "Optimal (LP bound)",
}
export const POLICY_HINT: Record<Policy, string> = {
  rigid: "Order shares stay fixed; unfilled orders wait for the same supplier.",
  reroute: "Unfilled orders go to other qualified suppliers, which ramp up as orders arrive.",
  visibility: "Buyers see supplier capacity and raise safety stock on inputs at risk the day a shock lands.",
}

export interface NetNode { id: string; item: string; region: string; tier: 1 | 2 | 3 | 4; capacity: number; inv_days: number; demand: number; price: number }
export interface Network {
  nodes: NetNode[]; edges: [string, string][]; bom: Record<string, Record<string, number>>
  hazards: Record<string, { p_year: number; severity: [number, number]; median_days: number }>
  unit_cost: Record<string, number>; ttr: Record<string, number>; lead: number[]
  rate: Record<string, number>; spend: Record<string, number>; daily_revenue: number; policies: Policy[]
}

export interface Exposure {
  node: string; item: string; region: string; tier: number; ttr_days: number
  tts_days: number | null; tts_sim_days: number | null; pi_usd: number; rei: number; spend_usd: number
}

export interface Shock { nodes: string[]; regions: string[]; severity: number; start: number; duration: number; days: number; policy: Policy }
export interface Frame { day: number; stock: Record<string, number>; util: Record<string, number>; lost: number }
export interface Cascade {
  hit: string[]; policy: Policy; lost: number; fill_rate: number; frames: Frame[]
  ladder: Partial<Record<Policy | "optimal", { lost: number; daily: number[] }>>
}

export interface Interval { mean: [number, number]; var95: [number, number]; cvar95: [number, number] }
export interface MonteCarlo {
  n: number; days: number; policy: Policy; mean: number; var95: number; cvar95: number; p_any_loss: number
  losses: number[]; marginal_by_region: Record<string, number>; ci95: Interval
  convergence: { n: number; cvar95: number; lo: number; hi: number }[]
  worst: { loss: number; events: { region: string; start: number; days: number; severity: number }[] }[]
}

export interface PlanResult { cvar95: number; mean: number; spent: number; reduction?: number; reduction_ci?: [number, number]; per_dollar?: number }
export interface Evaluation { annual_cost: number; none: PlanResult; plan: PlanResult }

export interface BoundRow { regions: string[]; nodes: string[]; start: number; duration: number; severity: number; rigid: number; reroute: number; visibility: number; lp: number }
export interface Bench {
  seconds?: number
  network: { nodes: number; edges: number; buffers: number; regions: number; daily_revenue: number }
  reference: { runs: number; max_rel_diff: number; speedup: number; reference_s_per_scenario: number; vector_s_per_scenario: number }
  bound: {
    disruptions: number; days: number; bound_held: Record<Policy, number>; total_loss: Record<Policy | "lp", number>
    with_loss: number; reroute_better: number; reroute_worse: number; visibility_better: number; visibility_worse: number
    lp_solve_s_median: number; rows: BoundRow[]
  }
  exposure: {
    rows: Exposure[]; spearman_spend_rei: number; top_rei: string[]; low_spend_high_impact: string[]; median_spend: number
    tts_sim_over_lp: { median: number; min: number; max: number; nodes: number }
  }
  montecarlo: {
    scenarios: number; days: number; seconds: number; scenarios_per_s: number
    policies: Record<Policy, { mean: number; var95: number; cvar95: number; p_loss: number; ci95: Interval }>
    convergence: { n: number; cvar95: number; lo: number; hi: number }[]
    alert_sweep: { alert_days: number; cvar95: number; mean: number }[]
    marginal_by_region: Record<string, number>
  }
  bullwhip: { by_tier: Record<string, number>; by_node: Record<string, number>; demand_cv: number }
  mitigation: {
    budget: number; in_sample: number; out_of_sample: number; search_s: number
    greedy_plan: { node: string; add_days: number; annual_cost: number; cvar_before: number; cvar_after: number }[]
    greedy_path: { step: number; cvar95: number; spent: number }[]
    by_spend_nodes: string[]
    results: Record<"none" | "risk_greedy" | "by_spend" | "uniform", PlanResult>
  }
  scaling: { nodes: number; edges: number; buffers: number; aggregate_lp_s: number; dynamic_lp_s: number; dynamic_lp_vars: number; sim_scenarios_per_s: number }[]
}

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init)
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`)
  return r.json() as Promise<T>
}
const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) })

export const api = {
  network: () => req<Network>("/api/network"),
  exposure: (ttr: number | null) => req<Exposure[]>(ttr === null ? "/api/exposure" : `/api/exposure?ttr=${ttr}`),
  cascade: (s: Shock) => req<Cascade>("/api/cascade", post(s)),
  montecarlo: (n: number, policy: Policy) => req<MonteCarlo>(`/api/montecarlo?n=${n}&days=180&policy=${policy}`),
  evaluate: (extra_days: Record<string, number>, n = 2000) => req<Evaluation>("/api/mitigation/evaluate", post({ extra_days, n })),
  bench: () => req<Bench>("/api/bench"),
}

export const TIERS: Record<number, string> = { 4: "Raw materials", 3: "Components", 2: "Modules", 1: "Assembly" }

/** Compact dollars. Truncates rather than rounds up, so $999,999 reads $999.9k, never $1M. */
export const usd = (v: number) => {
  const a = Math.abs(v), s = v < 0 ? "−" : ""
  const t = (x: number, d: number) => (Math.floor(x * 10 ** d) / 10 ** d).toFixed(d)
  return a >= 1e9 ? `${s}$${t(a / 1e9, 2)}B` : a >= 1e6 ? `${s}$${t(a / 1e6, 1)}M` : a >= 1e3 ? `${s}$${t(a / 1e3, 0)}k` : `${s}$${Math.round(a)}`
}
export const days = (v: number | null) => (v === null ? "∞" : `${Math.round(v)} d`)
