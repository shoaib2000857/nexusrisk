import { useMemo } from "react"
import { Area, Bar, BarChart, CartesianGrid, Cell, ComposedChart, Line, ReferenceLine, XAxis, YAxis } from "recharts"
import { Dices, Loader2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field"
import { Skeleton } from "@/components/ui/skeleton"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { POLICY_LABEL, usd, type MonteCarlo, type Policy } from "@/lib/api"

const histConfig = { n: { label: "Scenarios", color: "var(--ink)" } } satisfies ChartConfig
const margConfig = { v: { label: "Extra loss when hit", color: "var(--loss)" } } satisfies ChartConfig
const convConfig = { cvar95: { label: "CVaR 95%", color: "var(--loss)" }, band: { label: "95% interval", color: "var(--loss)" } } satisfies ChartConfig

function bins(losses: number[], k = 24) {
  const max = Math.max(...losses, 1)
  const w = max / k
  const out = Array.from({ length: k }, (_, i) => ({ x0: i * w, x1: (i + 1) * w, n: 0 }))
  for (const l of losses) out[Math.min(k - 1, Math.floor(l / w))].n++
  return out
}

export function MonteCarloPanel({ n, onN, onRun, running, result, policy }: {
  n: number; onN: (n: number) => void; onRun: () => void; running: boolean; result?: MonteCarlo; policy: Policy
}) {
  const lossy = useMemo(() => (result?.losses ?? []).filter((l) => l > 0), [result])
  const hist = useMemo(() => (lossy.length ? bins(lossy) : []), [lossy])
  const marg = useMemo(() => Object.entries(result?.marginal_by_region ?? {}).map(([region, v]) => ({ region, v })).sort((a, b) => b.v - a.v), [result])
  const conv = useMemo(() => (result?.convergence ?? []).map((c) => ({ ...c, band: [c.lo, c.hi] as [number, number] })), [result])

  return (
    <div className="grid gap-5 p-4">
      <Field>
        <FieldLabel>Scenarios</FieldLabel>
        <ToggleGroup value={[String(n)]} onValueChange={(v) => v[0] && onN(+v[0])} variant="outline" size="sm" spacing={1}>
          {[1000, 2000, 5000, 10000].map((k) => <ToggleGroupItem key={k} value={String(k)}>{k.toLocaleString()}</ToggleGroupItem>)}
        </ToggleGroup>
        <FieldDescription>
          Each scenario draws correlated regional hazards for 180 days and simulates every facility day by day under the {POLICY_LABEL[policy].toLowerCase()} policy (set it in Cascade). All scenarios advance together as arrays: about a thousand a second.
        </FieldDescription>
      </Field>
      <Button onClick={onRun} disabled={running} className="w-full">{running ? <Loader2 className="animate-spin" /> : <Dices />}Run {n.toLocaleString()} scenarios</Button>

      {running && !result && <div className="grid gap-2"><Skeleton className="h-20" /><Skeleton className="h-40" /></div>}
      {!result && !running && (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon"><Dices /></EmptyMedia>
            <EmptyTitle>No loss distribution yet</EmptyTitle>
            <EmptyDescription>Run the scenarios to see expected loss, the 95% tail (CVaR) with its confidence interval, and which regions drive it.</EmptyDescription>
          </EmptyHeader>
          <EmptyContent><Button size="sm" variant="outline" onClick={onRun}>Run {n.toLocaleString()} scenarios</Button></EmptyContent>
        </Empty>
      )}

      {result && (
        <>
          <Card size="sm" data-testid="mc-result">
            <CardHeader>
              <CardTitle>Loss distribution</CardTitle>
              <CardDescription>{lossy.length.toLocaleString()} of {result.n.toLocaleString()} scenarios lose revenue ({POLICY_LABEL[result.policy].toLowerCase()}). Brick bars lie beyond VaR 95%.</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4">
              <dl className="grid grid-cols-3 gap-3">
                <Stat label="Expected" v={result.mean} ci={result.ci95?.mean} />
                <Stat label="VaR 95%" v={result.var95} ci={result.ci95?.var95} />
                <Stat label="CVaR 95%" v={result.cvar95} ci={result.ci95?.cvar95} loss />
              </dl>
              <ChartContainer config={histConfig} className="aspect-auto h-36 w-full">
                <BarChart data={hist} margin={{ left: 0, right: 4, top: 4, bottom: 0 }} barCategoryGap={1}>
                  <CartesianGrid vertical={false} />
                  <XAxis dataKey="x0" tickLine={false} axisLine={false} tickMargin={6} interval={5} tickFormatter={(v) => usd(v)} />
                  <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={30} />
                  <ChartTooltip content={<ChartTooltipContent labelFormatter={(_, p) => { const b = p?.[0]?.payload; return b ? `${usd(b.x0)} to ${usd(b.x1)}` : "" }} />} />
                  <Bar dataKey="n" radius={[2, 2, 0, 0]} isAnimationActive={false}>
                    {hist.map((b) => <Cell key={b.x0} fill={b.x0 >= result.var95 ? "var(--loss)" : "var(--ink)"} fillOpacity={b.x0 >= result.var95 ? 0.9 : 0.5} />)}
                  </Bar>
                </BarChart>
              </ChartContainer>
            </CardContent>
          </Card>

          <Card size="sm">
            <CardHeader>
              <CardTitle>Is {result.n.toLocaleString()} enough?</CardTitle>
              <CardDescription>CVaR 95% and its bootstrap interval as scenarios are added</CardDescription>
            </CardHeader>
            <CardContent>
              <ChartContainer config={convConfig} className="aspect-auto h-32 w-full">
                <ComposedChart data={conv} margin={{ left: 0, right: 4, top: 4, bottom: 0 }}>
                  <CartesianGrid vertical={false} />
                  <XAxis dataKey="n" type="number" scale="log" domain={["dataMin", "dataMax"]} ticks={[100, 300, 1000, 3000, 10000].filter((t) => t <= result.n)} tickLine={false} axisLine={false} tickMargin={6} tickFormatter={(v) => (v >= 1000 ? `${v / 1000}k` : String(v))} />
                  <YAxis tickLine={false} axisLine={false} width={54} tickFormatter={(v) => usd(v)} />
                  <ChartTooltip content={<ChartTooltipContent labelFormatter={(_, p) => `${p?.[0]?.payload?.n?.toLocaleString()} scenarios`} formatter={(v, name) => name === "band" ? `${usd((v as number[])[0])} to ${usd((v as number[])[1])}` : usd(Number(v))} />} />
                  <Area dataKey="band" stroke="none" fill="var(--color-band)" fillOpacity={0.12} isAnimationActive={false} />
                  <Line dataKey="cvar95" dot={false} stroke="var(--color-cvar95)" strokeWidth={1.6} isAnimationActive={false} />
                </ComposedChart>
              </ChartContainer>
            </CardContent>
          </Card>

          <Card size="sm">
            <CardHeader>
              <CardTitle>What drives the loss</CardTitle>
              <CardDescription>Average extra loss in scenarios where the region is hit, against those where it is not</CardDescription>
            </CardHeader>
            <CardContent>
              <ChartContainer config={margConfig} className="aspect-auto w-full" style={{ height: marg.length * 24 + 8 }}>
                <BarChart data={marg} layout="vertical" margin={{ left: 0, right: 8, top: 0, bottom: 0 }} barCategoryGap={5}>
                  <XAxis type="number" hide />
                  <YAxis type="category" dataKey="region" width={76} tickLine={false} axisLine={false} />
                  <ReferenceLine x={0} stroke="var(--border)" />
                  <ChartTooltip content={<ChartTooltipContent formatter={(v) => usd(Number(v))} />} />
                  <Bar dataKey="v" radius={2} isAnimationActive={false}>
                    {marg.map((m) => <Cell key={m.region} fill={m.v > 0 ? "var(--loss)" : "var(--muted-foreground)"} fillOpacity={m.v > 0 ? 0.9 : 0.35} />)}
                  </Bar>
                </BarChart>
              </ChartContainer>
            </CardContent>
          </Card>

          <Card size="sm">
            <CardHeader><CardTitle>Worst scenarios</CardTitle></CardHeader>
            <CardContent>
              <ul className="grid gap-2 text-[13px]">
                {result.worst.map((w, i) => (
                  <li key={i} className="flex items-baseline justify-between gap-3">
                    <span className="text-muted-foreground">{w.events.map((e) => `${e.region} ${e.days}d at ${Math.round(e.severity * 100)}%`).join(" + ") || "no event"}</span>
                    <span className="shrink-0 font-medium tabular-nums text-loss">{usd(w.loss)}</span>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  )
}

function Stat({ label, v, ci, loss }: { label: string; v: number; ci?: [number, number]; loss?: boolean }) {
  return (
    <div>
      <dt className="text-[12px] text-muted-foreground">{label}</dt>
      <dd className={`font-heading text-xl font-semibold tabular-nums ${loss ? "text-loss" : ""}`}>{usd(v)}</dd>
      {ci && <dd className="text-[11px] tabular-nums text-muted-foreground">{usd(ci[0])} to {usd(ci[1])}</dd>}
    </div>
  )
}
