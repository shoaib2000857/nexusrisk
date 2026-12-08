import { useMemo } from "react"
import { useMutation } from "@tanstack/react-query"
import { Loader2, Minus, Plus, ShieldCheck, X } from "lucide-react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field"
import { api, usd, type Bench, type Network } from "@/lib/api"

const HOLDING = 0.25
const STEP = 7

export type Plan = Record<string, number>

export function greedyPlan(b?: Bench): Plan {
  const p: Plan = {}
  for (const s of b?.mitigation?.greedy_plan ?? []) p[s.node] = (p[s.node] ?? 0) + s.add_days
  return p
}

export function BuffersPanel({ net, bench, plan, onPlan }: { net?: Network; bench?: Bench; plan: Plan; onPlan: (p: Plan) => void }) {
  const items = useMemo(() => new Map((net?.nodes ?? []).map((n) => [n.id, n.item])), [net])
  const cost = (node: string, d: number) => (net ? (net.rate[node] ?? 0) * d * (net.unit_cost[items.get(node) ?? ""] ?? 0) * HOLDING : 0)
  const rows = Object.entries(plan).filter(([, d]) => d > 0).sort((a, b) => cost(b[0], b[1]) - cost(a[0], a[1]))
  const total = rows.reduce((s, [k, d]) => s + cost(k, d), 0)
  const evalM = useMutation({ mutationFn: () => api.evaluate(plan, 2000), onError: (e) => toast.error("Evaluation failed", { description: String(e) }) })
  const set = (k: string, d: number) => onPlan({ ...plan, [k]: Math.max(0, d) })
  const m = bench?.mitigation
  const res = m?.results
  const r = evalM.data

  return (
    <div className="grid gap-5 p-4">
      <Field>
        <FieldLabel>Extra safety stock</FieldLabel>
        <FieldDescription>
          Days of each facility's normal output held on top of today's stock, at {HOLDING * 100}% of unit value a year. Click a facility on the map to add a week there.
        </FieldDescription>
        <div className="flex flex-wrap gap-2 pt-1">
          <Button size="sm" variant="outline" disabled={!m} onClick={() => onPlan(greedyPlan(bench))}>Risk-based plan</Button>
          <Button size="sm" variant="outline" disabled={!m} onClick={() => onPlan(Object.fromEntries((m?.by_spend_nodes ?? []).map((k) => [k, STEP])))}>Largest spend</Button>
          <Button size="sm" variant="ghost" onClick={() => onPlan({})}>Clear</Button>
        </div>
      </Field>

      <div className="rounded-md border">
        {rows.length === 0 ? <p className="p-4 text-[13px] text-muted-foreground">No extra stock. The plan costs nothing and changes nothing.</p> : (
          <ul className="divide-y">
            {rows.map(([k, d]) => (
              <li key={k} className="grid grid-cols-[1fr_auto_72px_24px] items-center gap-2 px-3 py-2 text-[13px]">
                <div><div className="font-heading font-semibold">{k}</div><div className="text-[12px] text-muted-foreground">{items.get(k)?.replace(/_/g, " ")}</div></div>
                <div className="flex items-center gap-1">
                  <Button size="icon-xs" variant="outline" aria-label={`One week less at ${k}`} onClick={() => set(k, d - STEP)}><Minus /></Button>
                  <span className="w-10 text-center tabular-nums">{d} d</span>
                  <Button size="icon-xs" variant="outline" aria-label={`One week more at ${k}`} onClick={() => set(k, d + STEP)}><Plus /></Button>
                </div>
                <span className="text-right tabular-nums text-muted-foreground">{usd(cost(k, d))}/yr</span>
                <button aria-label={`Remove ${k}`} className="grid place-items-center rounded-sm text-muted-foreground hover:bg-muted" onClick={() => set(k, 0)}><X className="size-3.5" /></button>
              </li>
            ))}
          </ul>
        )}
        <div className="flex items-baseline justify-between border-t bg-muted/40 px-3 py-2 text-[13px]"><span>Holding cost</span><span className="font-medium tabular-nums">{usd(total)}/yr</span></div>
      </div>

      <Button onClick={() => evalM.mutate()} disabled={evalM.isPending || rows.length === 0} className="w-full">
        {evalM.isPending ? <Loader2 className="animate-spin" /> : <ShieldCheck />}Evaluate on 2,000 fresh scenarios
      </Button>

      {r && (
        <Card size="sm" data-testid="buffer-result">
          <CardHeader>
            <CardTitle>Tail loss with this plan</CardTitle>
            <CardDescription>The same scenarios with and without the extra stock (common random numbers)</CardDescription>
          </CardHeader>
          <CardContent className="grid grid-cols-3 gap-3">
            <div><div className="text-[12px] text-muted-foreground">CVaR 95% now</div><div className="font-heading text-xl font-semibold tabular-nums">{usd(r.none.cvar95)}</div></div>
            <div><div className="text-[12px] text-muted-foreground">With plan</div><div className="font-heading text-xl font-semibold tabular-nums text-stock">{usd(r.plan.cvar95)}</div></div>
            <div>
              <div className="text-[12px] text-muted-foreground">Cut</div>
              <div className="font-heading text-xl font-semibold tabular-nums">{r.none.cvar95 > 0 ? `${Math.round(((r.plan.reduction ?? 0) / r.none.cvar95) * 100)}%` : "—"}</div>
              {r.plan.reduction_ci && <div className="text-[11px] tabular-nums text-muted-foreground">{usd(r.plan.reduction_ci[0])} to {usd(r.plan.reduction_ci[1])}</div>}
            </div>
          </CardContent>
        </Card>
      )}

      {res && m && (
        <Card size="sm">
          <CardHeader>
            <CardTitle>Three ways to spend {usd(m.budget)} a year</CardTitle>
            <CardDescription>CVaR 95% on {m.out_of_sample.toLocaleString()} scenarios the risk-based search never saw</CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="grid gap-2 text-[13px]">
              {([["none", "No extra stock"], ["uniform", "Same days everywhere"], ["by_spend", "Largest spend first"], ["risk_greedy", "Risk-based (greedy, CRN)"]] as const).map(([k, label]) => {
                const v = res[k]
                const w = v.cvar95 / res.none.cvar95
                return (
                  <li key={k} className="grid grid-cols-[130px_1fr_60px] items-center gap-2">
                    <span className={k === "risk_greedy" ? "font-medium" : ""}>{label}</span>
                    <span className="h-2 overflow-hidden rounded-full bg-line/60"><span className="block h-full rounded-full" style={{ width: `${w * 100}%`, background: k === "risk_greedy" ? "var(--stock)" : k === "none" ? "var(--loss)" : "var(--muted-foreground)" }} /></span>
                    <span className="text-right tabular-nums">{usd(v.cvar95)}</span>
                  </li>
                )
              })}
            </ul>
          </CardContent>
        </Card>
      )}
    </div>
  )
}
