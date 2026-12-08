/*
 * Validation view: every number in the README, from results/bench.json.
 * Charts are memoised and use no ErrorBar (Recharts 3 loops on ErrorBar inside log-scale charts).
 */
import { useMemo } from "react"
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ReferenceLine, Scatter, ScatterChart, XAxis, YAxis, ZAxis } from "recharts"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { POLICY_LABEL, usd, type Bench } from "@/lib/api"

const ladderCfg = { v: { label: "Lost revenue", color: "var(--loss)" } } satisfies ChartConfig
const ttsCfg = { y: { label: "Simulated", color: "var(--ink)" } } satisfies ChartConfig
const sweepCfg = { cvar95: { label: "CVaR 95%", color: "var(--loss)" } } satisfies ChartConfig
const bwCfg = { v: { label: "Amplification", color: "var(--signal)" } } satisfies ChartConfig
const TIER_NAME: Record<string, string> = { "2": "Modules", "3": "Components", "4": "Raw materials" }

export function Validation({ bench, loading }: { bench?: Bench; loading: boolean }) {
  const ladder = useMemo(() => bench ? (["rigid", "reroute", "visibility", "lp"] as const).map((k) => ({
    k, label: k === "lp" ? "Optimal (LP)" : POLICY_LABEL[k], v: bench.bound.total_loss[k],
  })) : [], [bench])
  const tts = useMemo(() => (bench?.exposure.rows ?? []).filter((r) => r.tts_days !== null && r.tts_sim_days !== null && Number.isFinite(r.tts_days) && Number.isFinite(r.tts_sim_days))
    .map((r) => ({ node: r.node, x: r.tts_days as number, y: r.tts_sim_days as number })), [bench])
  const sweep = useMemo(() => bench?.montecarlo.alert_sweep ?? [], [bench])
  const bw = useMemo(() => Object.entries(bench?.bullwhip.by_tier ?? {}).map(([t, v]) => ({ tier: TIER_NAME[t] ?? t, v })).reverse(), [bench])

  if (!bench) {
    return loading ? <div className="grid gap-4 p-6 md:grid-cols-2">{Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-64" />)}</div>
      : <p className="p-6 text-sm text-muted-foreground">No benchmark yet. Run <code className="rounded bg-muted px-1">python -m nexusrisk.bench</code> to write results/bench.json.</p>
  }
  const b = bench.bound, mc = bench.montecarlo, ex = bench.exposure, m = bench.mitigation, ref = bench.reference
  const held = Math.min(...Object.values(b.bound_held))
  const cut = (k: "risk_greedy" | "by_spend" | "uniform") => 1 - m.results[k].cvar95 / m.results.none.cvar95
  const maxTts = Math.ceil(Math.max(...tts.map((t) => Math.max(t.x, t.y)), 30) / 60) * 60
  const ttsTicks = Array.from({ length: maxTts / 60 + 1 }, (_, i) => i * 60)

  return (
    <div className="mx-auto grid max-w-[1400px] gap-4 p-5" data-testid="validation">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Kpi label="Simulator vs plain reference" value={`${ref.max_rel_diff.toExponential(0)}`} sub={`max relative difference over ${ref.runs} runs; ${Math.round(ref.speedup)}× faster`} />
        <Kpi label="LP lower bound held" value={`${held}/${b.disruptions}`} sub={`random disruptions, every policy; LP median ${b.lp_solve_s_median.toFixed(2)} s`} />
        <Kpi label="Monte Carlo throughput" value={`${Math.round(mc.scenarios_per_s).toLocaleString()}/s`} sub={`${mc.scenarios.toLocaleString()} scenarios × ${mc.days} days`} />
        <Kpi label="Tail cut, risk-based stock" value={`${Math.round(cut("risk_greedy") * 100)}%`} sub={`CVaR 95% for ${usd(m.results.risk_greedy.spent)}/yr, out of sample; by spend ${Math.round(cut("by_spend") * 100)}%`} />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>What agility is worth</CardTitle>
            <CardDescription>Total lost revenue over {b.disruptions} random disruptions ({b.days} days each). Re-routing beat rigid in {b.reroute_better} and lost to it in {b.reroute_worse}; visibility beat re-routing in {b.visibility_better} and lost in {b.visibility_worse}.</CardDescription>
          </CardHeader>
          <CardContent>
            <ChartContainer config={ladderCfg} className="aspect-auto h-48 w-full">
              <BarChart data={ladder} layout="vertical" margin={{ left: 0, right: 56, top: 0, bottom: 0 }} barCategoryGap={8}>
                <XAxis type="number" hide domain={[0, "dataMax"]} />
                <YAxis type="category" dataKey="label" width={96} tickLine={false} axisLine={false} />
                <ChartTooltip content={<ChartTooltipContent formatter={(v) => usd(Number(v))} />} />
                <Bar dataKey="v" radius={2} isAnimationActive={false} label={{ position: "right", formatter: (v: unknown) => usd(Number(v)), className: "fill-foreground text-[12px] tabular-nums" }}>
                  {ladder.map((r) => <Cell key={r.k} fill={r.k === "lp" ? "var(--ink)" : "var(--loss)"} fillOpacity={r.k === "lp" ? 0.55 : r.k === "rigid" ? 0.95 : 0.75} />)}
                </Bar>
              </BarChart>
            </ChartContainer>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Time-to-Survive: LP against simulation</CardTitle>
            <CardDescription>Longest single-facility outage with no lost sales. The simulated network survives a median {Math.round(ex.tts_sim_over_lp.median * 100)}% of the LP figure, which assumes perfect coordination.</CardDescription>
          </CardHeader>
          <CardContent>
            <ChartContainer config={ttsCfg} className="aspect-auto h-48 w-full">
              <ScatterChart margin={{ left: 0, right: 8, top: 6, bottom: 0 }}>
                <CartesianGrid />
                <XAxis type="number" dataKey="x" domain={[0, maxTts]} ticks={ttsTicks} tickLine={false} axisLine={false} tickFormatter={(v) => `${v} d`} name="LP" />
                <YAxis type="number" dataKey="y" domain={[0, maxTts]} ticks={ttsTicks} tickLine={false} axisLine={false} width={40} tickFormatter={(v) => `${v} d`} name="Simulated" />
                <ZAxis range={[40, 40]} />
                <ReferenceLine segment={[{ x: 0, y: 0 }, { x: maxTts, y: maxTts }]} stroke="var(--muted-foreground)" strokeDasharray="4 3" />
                <ChartTooltip cursor={false} content={({ payload }) => {
                  const p = payload?.[0]?.payload as { node: string; x: number; y: number } | undefined
                  return p ? <div className="rounded-md border bg-popover px-2.5 py-1.5 text-[12px] shadow-sm"><div className="font-heading font-semibold">{p.node}</div><div className="tabular-nums text-muted-foreground">LP {Math.round(p.x)} d, simulated {Math.round(p.y)} d</div></div> : null
                }} />
                <Scatter data={tts} fill="var(--ink)" fillOpacity={0.6} isAnimationActive={false} />
              </ScatterChart>
            </ChartContainer>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Visibility helps until it becomes panic buying</CardTitle>
            <CardDescription>CVaR 95% as buyers add more alert stock the day a supplier loses capacity ({sweep.length ? "3,000" : "—"} scenarios, same draws for every point)</CardDescription>
          </CardHeader>
          <CardContent>
            <ChartContainer config={sweepCfg} className="aspect-auto h-44 w-full">
              <LineChart data={sweep} margin={{ left: 0, right: 8, top: 6, bottom: 0 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="alert_days" type="number" domain={[0, "dataMax"]} ticks={sweep.map((s) => s.alert_days)} tickLine={false} axisLine={false} tickFormatter={(v) => `${v} d`} />
                <YAxis tickLine={false} axisLine={false} width={48} tickFormatter={(v) => usd(v)} domain={["auto", "auto"]} />
                <ChartTooltip content={<ChartTooltipContent labelFormatter={(_, p) => `${p?.[0]?.payload?.alert_days} days of alert stock`} formatter={(v) => usd(Number(v))} />} />
                <Line dataKey="cvar95" stroke="var(--color-cvar95)" strokeWidth={1.8} dot={{ r: 3 }} isAnimationActive={false} />
              </LineChart>
            </ChartContainer>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Bullwhip</CardTitle>
            <CardDescription>Variance of orders each tier receives, relative to consumer demand (CV {Math.round(bench.bullwhip.demand_cv * 100)}%, no disruption). Median facility per tier.</CardDescription>
          </CardHeader>
          <CardContent>
            <ChartContainer config={bwCfg} className="aspect-auto h-44 w-full">
              <BarChart data={bw} margin={{ left: 0, right: 8, top: 16, bottom: 0 }} barCategoryGap={28}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="tier" tickLine={false} axisLine={false} />
                <YAxis scale="log" domain={[1, "auto"]} ticks={[1, 10, 100, 1000]} tickLine={false} axisLine={false} width={40} tickFormatter={(v) => `${v}×`} allowDataOverflow />
                <ChartTooltip content={<ChartTooltipContent formatter={(v) => `${Number(v).toFixed(1)}×`} />} />
                <Bar dataKey="v" fill="var(--color-v)" radius={[2, 2, 0, 0]} isAnimationActive={false} label={{ position: "top", formatter: (v: unknown) => `${Number(v).toFixed(0)}×`, className: "fill-foreground text-[12px]" }} />
              </BarChart>
            </ChartContainer>
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Where the risk hides</CardTitle>
            <CardDescription>Spearman correlation of annual spend with exposure: {ex.spearman_spend_rei.toFixed(2)}. Top-10 exposure facilities outside the top-10 spend: {ex.low_spend_high_impact.join(", ") || "none"}.</CardDescription>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader><TableRow className="hover:bg-transparent">
                <TableHead className="h-8 text-[12px]">Facility</TableHead><TableHead className="h-8 text-right text-[12px]">Exposure</TableHead>
                <TableHead className="h-8 text-right text-[12px]">Survives (sim / LP)</TableHead><TableHead className="h-8 text-right text-[12px]">Spend/yr</TableHead>
              </TableRow></TableHeader>
              <TableBody>
                {ex.rows.filter((r) => r.rei > 0).slice(0, 8).map((r) => (
                  <TableRow key={r.node}>
                    <TableCell className="py-1.5"><span className="font-heading font-semibold">{r.node}</span> <span className="text-[12px] text-muted-foreground">{r.item.replace(/_/g, " ")}</span></TableCell>
                    <TableCell className="py-1.5 text-right tabular-nums">{usd(r.pi_usd)}</TableCell>
                    <TableCell className="py-1.5 text-right tabular-nums">{r.tts_sim_days === null ? "∞" : Math.round(r.tts_sim_days)} / {r.tts_days === null ? "∞" : Math.round(r.tts_days)} d</TableCell>
                    <TableCell className="py-1.5 text-right tabular-nums text-muted-foreground">{usd(r.spend_usd)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Scaling</CardTitle>
            <CardDescription>Synthetic five-tier networks of the same shape, one CPU core</CardDescription>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader><TableRow className="hover:bg-transparent">
                {["Facilities", "Links", "TTS LP", "30-day LP", "LP variables", "Simulated scenarios/s"].map((h) => <TableHead key={h} className="h-8 text-right text-[12px] first:text-left">{h}</TableHead>)}
              </TableRow></TableHeader>
              <TableBody>
                {bench.scaling.map((s) => (
                  <TableRow key={s.nodes}>
                    <TableCell className="py-1.5 tabular-nums">{s.nodes.toLocaleString()}</TableCell>
                    <TableCell className="py-1.5 text-right tabular-nums">{s.edges.toLocaleString()}</TableCell>
                    <TableCell className="py-1.5 text-right tabular-nums">{(s.aggregate_lp_s * 1000).toFixed(0)} ms</TableCell>
                    <TableCell className="py-1.5 text-right tabular-nums">{s.dynamic_lp_s.toFixed(1)} s</TableCell>
                    <TableCell className="py-1.5 text-right tabular-nums">{s.dynamic_lp_vars.toLocaleString()}</TableCell>
                    <TableCell className="py-1.5 text-right tabular-nums">{Math.round(s.sim_scenarios_per_s).toLocaleString()}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}

function Kpi({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <Card size="sm">
      <CardContent className="grid gap-1">
        <div className="text-[12px] text-muted-foreground">{label}</div>
        <div className="font-heading text-2xl font-semibold tabular-nums">{value}</div>
        <div className="text-[12px] text-muted-foreground">{sub}</div>
      </CardContent>
    </Card>
  )
}
