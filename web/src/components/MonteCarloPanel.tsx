import { useMemo } from "react"
import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, XAxis, YAxis } from "recharts"
import { Dices, Loader2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field"
import { Skeleton } from "@/components/ui/skeleton"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { usd, type MonteCarlo } from "@/lib/api"

const histConfig = { n: { label: "Scenarios", color: "var(--ink)" } } satisfies ChartConfig
const margConfig = { v: { label: "Extra loss when hit", color: "var(--loss)" } } satisfies ChartConfig

function bins(losses: number[], k = 16) {
  const max = Math.max(...losses, 1)
  const w = max / k
  const out = Array.from({ length: k }, (_, i) => ({ x0: i * w, x1: (i + 1) * w, n: 0 }))
  for (const l of losses) out[Math.min(k - 1, Math.floor(l / w))].n++
  return out
}

export function MonteCarloPanel({ n, onN, onRun, running, result, reroute }: {
  n: number; onN: (n: number) => void; onRun: () => void; running: boolean; result?: MonteCarlo; reroute: boolean
}) {
  const lossy = useMemo(() => (result?.losses ?? []).filter((l) => l > 0), [result])
  const hist = useMemo(() => (lossy.length ? bins(lossy) : []), [lossy])
  const marg = useMemo(() => Object.entries(result?.marginal_by_region ?? {}).map(([region, v]) => ({ region, v })).sort((a, b) => b.v - a.v), [result])

  return (
    <div className="grid gap-5 p-4">
      <Field>
        <FieldLabel>Scenarios</FieldLabel>
        <ToggleGroup value={[String(n)]} onValueChange={(v) => v[0] && onN(+v[0])} variant="outline" size="sm" spacing={1}>
          {[100, 200, 500].map((k) => <ToggleGroupItem key={k} value={String(k)}>{k}</ToggleGroupItem>)}
        </ToggleGroup>
        <FieldDescription>Each scenario samples a year of correlated regional hazards and simulates 180 days with {reroute ? "agile re-routing" : "fixed order shares"}. 200 scenarios take about 20 seconds.</FieldDescription>
      </Field>
      <Button onClick={onRun} disabled={running} className="w-full">{running ? <Loader2 className="animate-spin" /> : <Dices />}Run {n} scenarios</Button>

      {running && !result && <div className="grid gap-2"><Skeleton className="h-20" /><Skeleton className="h-40" /></div>}
      {!result && !running && (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon"><Dices /></EmptyMedia>
            <EmptyTitle>No loss distribution yet</EmptyTitle>
            <EmptyDescription>Run the scenarios to see expected loss, the 95% tail (CVaR) and which regions drive it.</EmptyDescription>
          </EmptyHeader>
          <EmptyContent><Button size="sm" variant="outline" onClick={onRun}>Run {n} scenarios</Button></EmptyContent>
        </Empty>
      )}

      {result && (
        <>
          <Card size="sm" data-testid="mc-result">
            <CardHeader>
              <CardTitle>Loss distribution</CardTitle>
              <CardDescription>{lossy.length} of {result.losses.length} scenarios lose revenue. The histogram shows those; brick bars are the 5% tail.</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4">
              <dl className="grid grid-cols-3 gap-3">
                <div><dt className="text-[12px] text-muted-foreground">Expected</dt><dd className="font-heading text-xl font-semibold tabular-nums">{usd(result.mean)}</dd></div>
                <div><dt className="text-[12px] text-muted-foreground">VaR 95%</dt><dd className="font-heading text-xl font-semibold tabular-nums">{usd(result.var95)}</dd></div>
                <div><dt className="text-[12px] text-muted-foreground">CVaR 95%</dt><dd className="font-heading text-xl font-semibold tabular-nums text-loss">{usd(result.cvar95)}</dd></div>
              </dl>
              <ChartContainer config={histConfig} className="aspect-auto h-40 w-full">
                <BarChart data={hist} margin={{ left: 0, right: 4, top: 4, bottom: 0 }} barCategoryGap={1}>
                  <CartesianGrid vertical={false} />
                  <XAxis dataKey="x0" tickLine={false} axisLine={false} tickMargin={6} interval={4} tickFormatter={(v) => usd(v)} />
                  <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={24} />
                  <ChartTooltip content={<ChartTooltipContent labelFormatter={(_, p) => { const b = p?.[0]?.payload; return b ? `${usd(b.x0)} to ${usd(b.x1)}` : "" }} />} />
                  <Bar dataKey="n" radius={[2, 2, 0, 0]}>
                    {hist.map((b) => <Cell key={b.x0} fill={b.x0 >= result.var95 ? "var(--loss)" : "var(--ink)"} fillOpacity={b.x0 >= result.var95 ? 0.9 : 0.55} />)}
                  </Bar>
                </BarChart>
              </ChartContainer>
            </CardContent>
          </Card>

          <Card size="sm">
            <CardHeader>
              <CardTitle>What drives the loss</CardTitle>
              <CardDescription>Average extra loss in scenarios where the region is hit, against those where it is not</CardDescription>
            </CardHeader>
            <CardContent>
              <ChartContainer config={margConfig} className="aspect-auto w-full" style={{ height: marg.length * 26 + 8 }}>
                <BarChart data={marg} layout="vertical" margin={{ left: 0, right: 8, top: 0, bottom: 0 }} barCategoryGap={5}>
                  <XAxis type="number" hide />
                  <YAxis type="category" dataKey="region" width={76} tickLine={false} axisLine={false} />
                  <ReferenceLine x={0} stroke="var(--border)" />
                  <ChartTooltip content={<ChartTooltipContent formatter={(v) => usd(Number(v))} />} />
                  <Bar dataKey="v" radius={2}>
                    {marg.map((m) => <Cell key={m.region} fill={m.v > 0 ? "var(--loss)" : "var(--muted-foreground)"} fillOpacity={m.v > 0 ? 0.9 : 0.35} />)}
                  </Bar>
                </BarChart>
              </ChartContainer>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  )
}
