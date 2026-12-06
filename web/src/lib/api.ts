// Typed client for the NexusRisk API (server.py). The backend is unchanged by the console.

export interface NetNode { id: string; item: string; region: string; tier: 1 | 2 | 3 | 4; capacity: number; inv_days: number; demand: number; price: number }
export interface Network { nodes: NetNode[]; edges: [string, string][]; bom: Record<string, Record<string, number>>; hazards: Record<string, { p_year: number }> }

export interface Exposure { node: string; item: string; region: string; tier: number; ttr_days: number; tts_days: number | null; pi_usd: number; rei: number }

export interface Shock { nodes: string[]; regions: string[]; severity: number; start: number; duration: number; days: number; reroute: boolean }
export interface Frame { day: number; stock: Record<string, number>; lost: number; [k: string]: unknown }
export interface Cascade { hit: string[]; lost: number; fill_rate: number; frames: Frame[] }

export interface MonteCarlo { mean: number; var95: number; cvar95: number; p_any_loss: number; losses: number[]; marginal_by_region: Record<string, number> }

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init)
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`)
  return r.json() as Promise<T>
}

export const api = {
  network: () => req<Network>("/api/network"),
  exposure: (ttr = 30) => req<Exposure[]>(`/api/exposure?ttr=${ttr}`),
  cascade: (s: Shock) => req<Cascade>("/api/cascade", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(s) }),
  montecarlo: (n: number, reroute: boolean) => req<MonteCarlo>(`/api/montecarlo?n=${n}&days=180&reroute=${reroute}`),
}

export const TIERS: Record<number, string> = { 4: "Raw materials", 3: "Components", 2: "Modules", 1: "Assembly" }

export const usd = (v: number) => {
  const a = Math.abs(v), s = v < 0 ? "−" : ""
  return a >= 1e9 ? `${s}$${(a / 1e9).toFixed(2)}B` : a >= 1e6 ? `${s}$${(a / 1e6).toFixed(1)}M` : a >= 1e3 ? `${s}$${Math.round(a / 1e3)}k` : `${s}$${Math.round(a)}`
}
