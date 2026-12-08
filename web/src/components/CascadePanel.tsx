import { useMemo } from "react"
import { CartesianGrid, Line, LineChart, ReferenceArea, ReferenceLine, XAxis, YAxis } from "recharts"
import { Loader2, Waves, X } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { Field, FieldDescription, FieldGroup, FieldLabel, FieldSet, FieldLegend } from "@/components/ui/field"
import { Slider } from "@/components/ui/slider"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { cn } from "@/lib/utils"
import { POLICY_HINT, POLICY_LABEL, usd, type Cascade, type Policy, type Shock } from "@/lib/api"

// one colour per policy, warm only where money is lost
const ladderConfig = {
  rigid: { label: POLICY_LABEL.rigid, color: "var(--loss)" },
  reroute: { label: POLICY_LABEL.reroute, color: "var(--signal)" },
  visibility: { label: POLICY_LABEL.visibility, color: "var(--stock)" },
  optimal: { label: "Optimal", color: "var(--ink)" },
} satisfies ChartConfig
const ORDER = ["rigid", "reroute", "visibility", "optimal"] as const
const one = (v: number | readonly number[]) => (Array.isArray(v) ? v[0] : (v as number))

export function CascadePanel({ shock, onShock, regions, onRun, running, result, day }: {
  shock: Shock; onShock: (s: Shock) => void; regions: string[]; onRun: () => void; running: boolean; result?: Cascade; day: number
}) {
  const set = (p: Partial<Shock>) => onShock({ ...shock, ...p })
  const series = useMemo(() => {
    if (!result) return []
    const keys = ORDER.filter((k) => result.ladder[k])
    const c: Record<string, number> = {}
    return result.ladder[result.policy]!.daily.map((_, d) => {
      const row: Record<string, number> = { day: d }
      for (const k of keys) row[k] = (c[k] = (c[k] ?? 0) + result.ladder[k]!.daily[d])
      return row
    })
  }, [result])
  const empty = !shock.regions.length && !shock.nodes.length
  const worst = result ? Math.max(...ORDER.map((k) => result.ladder[k]?.lost ?? 0), 1) : 1

  return (
    <div className="grid gap-5 p-4">
      <FieldSet>
        <FieldLegend>Shock scenario</FieldLegend>
        <FieldGroup className="gap-5">
          <Field>
            <FieldLabel>Regions shut down</FieldLabel>
            <ToggleGroup multiple value={shock.regions} onValueChange={(v) => set({ regions: v as string[] })} variant="outline" size="sm" spacing={1} className="flex-wrap">
              {regions.map((r) => <ToggleGroupItem key={r} value={r} className="data-[pressed]:border-loss data-[pressed]:bg-loss/10 data-[pressed]:text-loss">{r}</ToggleGroupItem>)}
            </ToggleGroup>
          </Field>
          {shock.nodes.length > 0 && (
            <Field>
              <FieldLabel>Individual nodes</FieldLabel>
              <div className="flex flex-wrap gap-1.5">
                {shock.nodes.map((n) => (
                  <Badge key={n} variant="outline" className="gap-1 pr-1">
                    {n}
                    <button aria-label={`Remove ${n}`} className="rounded-sm hover:bg-muted" onClick={() => set({ nodes: shock.nodes.filter((x) => x !== n) })}><X className="size-3" /></button>
                  </Badge>
                ))}
              </div>
            </Field>
          )}
          <Field>
            <div className="flex items-baseline justify-between"><FieldLabel>Severity</FieldLabel><span className="text-sm tabular-nums">{Math.round(shock.severity * 100)}% of capacity lost</span></div>
            <Slider min={0.1} max={1} step={0.05} value={[shock.severity]} onValueChange={(v) => set({ severity: one(v) })} aria-label="Severity" />
          </Field>
          <Field>
            <div className="flex items-baseline justify-between"><FieldLabel>Outage</FieldLabel><span className="text-sm tabular-nums">day {shock.start} to {shock.start + shock.duration} ({shock.duration} days)</span></div>
            <Slider min={0} max={shock.days} step={1} minStepsBetweenValues={1} value={[shock.start, shock.start + shock.duration]}
              onValueChange={(v) => { const [a, b] = v as number[]; set({ start: a, duration: b - a }) }} aria-label="Outage window" />
          </Field>
          <Field>
            <FieldLabel>Buyer policy replayed on the map</FieldLabel>
            <ToggleGroup value={[shock.policy]} onValueChange={(v) => v[0] && set({ policy: v[0] as Policy })} variant="outline" size="sm" spacing={1}>
              {(["rigid", "reroute", "visibility"] as Policy[]).map((p) => <ToggleGroupItem key={p} value={p}>{POLICY_LABEL[p]}</ToggleGroupItem>)}
            </ToggleGroup>
            <FieldDescription>{POLICY_HINT[shock.policy]} All three run every time, next to the LP's best possible response.</FieldDescription>
          </Field>
        </FieldGroup>
      </FieldSet>

      <Button onClick={onRun} disabled={running || empty} className="w-full">
        {running ? <Loader2 className="animate-spin" /> : <Waves />}Simulate {shock.days} days
      </Button>

      {result && (
        <Card size="sm" data-testid="cascade-result">
          <CardHeader>
            <CardTitle>Lost revenue by policy</CardTitle>
            <CardDescription>{result.hit.length} facilit{result.hit.length === 1 ? "y" : "ies"} shocked: {result.hit.join(", ")}</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-4">
            <ul className="grid gap-2">
              {ORDER.filter((k) => result.ladder[k]).map((k) => {
                const v = result.ladder[k]!.lost
                return (
                  <li key={k} className={cn("grid grid-cols-[88px_1fr_64px] items-center gap-2 text-[13px]", k === result.policy && "font-medium")}>
                    <span className={cn(k === "optimal" ? "text-muted-foreground" : "")}>{k === "optimal" ? "Optimal" : POLICY_LABEL[k]}</span>
                    <span className="h-2 overflow-hidden rounded-full bg-line/60">
                      <span className="block h-full rounded-full" style={{ width: `${(v / worst) * 100}%`, background: ladderConfig[k].color, opacity: k === "optimal" ? 0.7 : 1 }} />
                    </span>
                    <span className="text-right tabular-nums">{usd(v)}</span>
                  </li>
                )
              })}
            </ul>
            <ChartContainer config={ladderConfig} className="aspect-auto h-40 w-full">
              <LineChart data={series} margin={{ left: 0, right: 4, top: 4, bottom: 0 }}>
                <CartesianGrid vertical={false} />
                <ReferenceArea x1={shock.start} x2={Math.min(shock.days - 1, shock.start + shock.duration)} fill="var(--loss)" fillOpacity={0.06} />
                <XAxis dataKey="day" tickLine={false} axisLine={false} tickMargin={6} interval="preserveStartEnd" tickFormatter={(d) => `d${d}`} />
                <YAxis tickLine={false} axisLine={false} width={54} tickFormatter={(v) => usd(v)} />
                <ChartTooltip content={<ChartTooltipContent labelFormatter={(_, p) => `Day ${p?.[0]?.payload?.day}, cumulative`} formatter={(v, n) => <span className="flex w-full justify-between gap-3"><span>{ladderConfig[n as keyof typeof ladderConfig]?.label}</span><span className="tabular-nums">{usd(Number(v))}</span></span>} />} />
                <ReferenceLine x={day} stroke="var(--ink)" strokeDasharray="3 3" />
                {ORDER.filter((k) => result.ladder[k]).map((k) => (
                  <Line key={k} dataKey={k} type="monotone" dot={false} stroke={`var(--color-${k})`} strokeWidth={k === result.policy ? 2 : 1.2}
                    strokeDasharray={k === "optimal" ? "4 3" : undefined} isAnimationActive={false} />
                ))}
              </LineChart>
            </ChartContainer>
            <p className="text-[12px] text-muted-foreground">
              Fill rate under {POLICY_LABEL[result.policy].toLowerCase()} {(result.fill_rate * 100).toFixed(1)}%. The dashed line is a lower bound: no ordering policy can lose less.
            </p>
          </CardContent>
        </Card>
      )}
    </div>
  )
}
