import { useMemo } from "react"
import { Area, AreaChart, CartesianGrid, ReferenceLine, XAxis, YAxis } from "recharts"
import { Loader2, Waves, X } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { Field, FieldDescription, FieldGroup, FieldLabel, FieldSet, FieldLegend } from "@/components/ui/field"
import { Slider } from "@/components/ui/slider"
import { Switch } from "@/components/ui/switch"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { usd, type Cascade, type Shock } from "@/lib/api"

const chartConfig = { cum: { label: "Cumulative lost revenue", color: "var(--loss)" } } satisfies ChartConfig
const one = (v: number | readonly number[]) => (Array.isArray(v) ? v[0] : (v as number))

export function CascadePanel({ shock, onShock, regions, onRun, running, result, day }: {
  shock: Shock; onShock: (s: Shock) => void; regions: string[]; onRun: () => void; running: boolean; result?: Cascade; day: number
}) {
  const set = (p: Partial<Shock>) => onShock({ ...shock, ...p })
  const series = useMemo(() => {
    let c = 0
    return (result?.frames ?? []).map((f) => ({ day: f.day, cum: (c += f.lost) }))
  }, [result])
  const empty = !shock.regions.length && !shock.nodes.length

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
            <div className="flex items-baseline justify-between"><FieldLabel>Severity</FieldLabel><span className="text-sm tabular-nums">{Math.round(shock.severity * 100)}% capacity lost</span></div>
            <Slider min={0.1} max={1} step={0.05} value={[shock.severity]} onValueChange={(v) => set({ severity: one(v) })} aria-label="Severity" />
          </Field>
          <Field>
            <div className="flex items-baseline justify-between"><FieldLabel>Outage window</FieldLabel><span className="text-sm tabular-nums">day {shock.start} to {shock.start + shock.duration}</span></div>
            <Slider min={0} max={shock.days} step={1} minStepsBetweenValues={1} value={[shock.start, shock.start + shock.duration]}
              onValueChange={(v) => { const [a, b] = v as number[]; set({ start: a, duration: b - a }) }} aria-label="Outage window" />
          </Field>
          <Field orientation="horizontal">
            <Switch id="reroute" checked={shock.reroute} onCheckedChange={(c) => set({ reroute: c })} />
            <div className="grid gap-0.5">
              <FieldLabel htmlFor="reroute">Agile re-routing</FieldLabel>
              <FieldDescription>{shock.reroute ? "Buyers shift orders to surviving dual sources." : "Order shares stay fixed (rigid contracts)."}</FieldDescription>
            </div>
          </Field>
        </FieldGroup>
      </FieldSet>

      <Button onClick={onRun} disabled={running || empty} className="w-full">
        {running ? <Loader2 className="animate-spin" /> : <Waves />}Simulate 90 days
      </Button>

      {result && (
        <Card size="sm" data-testid="cascade-result">
          <CardHeader>
            <CardTitle>Result</CardTitle>
            <CardDescription>{result.hit.length} node{result.hit.length === 1 ? "" : "s"} shocked: {result.hit.join(", ")}</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-4">
            <dl className="grid grid-cols-2 gap-3">
              <div><dt className="text-[12px] text-muted-foreground">Lost revenue</dt><dd className="font-heading text-2xl font-semibold tabular-nums text-loss">{usd(result.lost)}</dd></div>
              <div><dt className="text-[12px] text-muted-foreground">Fill rate</dt><dd className="font-heading text-2xl font-semibold tabular-nums">{(result.fill_rate * 100).toFixed(1)}%</dd></div>
            </dl>
            <ChartContainer config={chartConfig} className="aspect-auto h-36 w-full">
              <AreaChart data={series} margin={{ left: 0, right: 4, top: 4, bottom: 0 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="day" tickLine={false} axisLine={false} tickMargin={6} interval="preserveStartEnd" tickFormatter={(d) => `d${d}`} />
                <YAxis tickLine={false} axisLine={false} width={44} tickFormatter={(v) => usd(v)} />
                <ChartTooltip content={<ChartTooltipContent labelFormatter={(_, p) => `Day ${p?.[0]?.payload?.day}`} formatter={(v) => usd(Number(v))} />} />
                <ReferenceLine x={day} stroke="var(--ink)" strokeDasharray="3 3" />
                <Area dataKey="cum" type="monotone" fill="var(--color-cum)" fillOpacity={0.14} stroke="var(--color-cum)" strokeWidth={1.6} isAnimationActive={false} />
              </AreaChart>
            </ChartContainer>
          </CardContent>
        </Card>
      )}
    </div>
  )
}
