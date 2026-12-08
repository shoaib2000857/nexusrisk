/*
 * Exposure lens. Deviations from the dashboard patterns, on purpose:
 *  - the scatter uses a log spend axis: spend spans five orders of magnitude across tiers
 *  - "Survives" shows two numbers per row (LP / simulated) because their gap is the finding
 */
import { useMemo, useState } from "react"
import { CartesianGrid, Scatter, ScatterChart, XAxis, YAxis, ZAxis } from "recharts"
import { createColumnHelper, flexRender, getCoreRowModel, getSortedRowModel, useReactTable, type SortingState } from "@tanstack/react-table"
import { ArrowDown, ArrowUp } from "lucide-react"
import { ChartContainer, ChartTooltip, type ChartConfig } from "@/components/ui/chart"
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field"
import { Slider } from "@/components/ui/slider"
import { Progress } from "@/components/ui/progress"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { cn } from "@/lib/utils"
import { days, usd, type Exposure } from "@/lib/api"

const col = createColumnHelper<Exposure>()
const scatterConfig = { rei: { label: "Exposure", color: "var(--signal)" } } satisfies ChartConfig
const SPEND_TICKS = [1e5, 1e6, 1e7, 1e8, 1e9]

export function ExposurePanel({ rows, loading, ttr, onTtr, picked, onPick }: {
  rows?: Exposure[]; loading: boolean; ttr: number | null; onTtr: (v: number | null) => void; picked: Set<string>; onPick: (id: string) => void
}) {
  const [draft, setDraft] = useState(ttr ?? 30)
  const [sorting, setSorting] = useState<SortingState>([{ id: "rei", desc: true }])

  // facilities the exposure ranking puts in its top 10 but spend ranking does not
  const hidden = useMemo(() => {
    if (!rows) return new Set<string>()
    const topSpend = new Set([...rows].sort((a, b) => b.spend_usd - a.spend_usd).slice(0, 10).map((r) => r.node))
    return new Set(rows.filter((r) => r.rei > 0).slice(0, 10).filter((r) => !topSpend.has(r.node)).map((r) => r.node))
  }, [rows])
  const points = useMemo(() => (rows ?? []).map((r) => ({ ...r, x: Math.max(r.spend_usd, 1e5), y: r.rei, hidden: hidden.has(r.node) })), [rows, hidden])
  const plain = useMemo(() => points.filter((p) => !p.hidden), [points])
  const flagged = useMemo(() => points.filter((p) => p.hidden), [points])

  const columns = useMemo(() => [
    col.accessor("node", {
      header: "Facility", enableSorting: false,
      cell: (c) => (
        <div>
          <div className="flex items-center gap-1.5 font-heading font-semibold">{c.getValue()}{hidden.has(c.getValue()) && <span className="size-1.5 rounded-full bg-signal" aria-label="low spend, high exposure" />}</div>
          <div className="text-[12px] text-muted-foreground">{c.row.original.item.replace(/_/g, " ")}, {c.row.original.region}</div>
        </div>
      ),
    }),
    col.accessor((r) => r.tts_days ?? Infinity, {
      id: "tts", header: "Survives",
      cell: (c) => {
        const r = c.row.original
        const short = r.tts_sim_days !== null && r.tts_sim_days < r.ttr_days
        return (
          <div className="tabular-nums">
            <div className={cn(short && "font-medium text-loss")}>{days(r.tts_sim_days)}</div>
            <div className="text-[12px] text-muted-foreground">LP {days(r.tts_days)}</div>
          </div>
        )
      },
    }),
    col.accessor("rei", {
      header: "Exposure",
      cell: (c) => (
        <div className="grid w-20 gap-1">
          <Progress value={c.getValue() * 100} className="h-1.5 [&_[data-slot=progress-indicator]]:bg-signal" aria-label="Risk exposure index" />
          <span className="text-[12px] tabular-nums text-muted-foreground">{usd(c.row.original.pi_usd)}</span>
        </div>
      ),
    }),
    col.accessor("spend_usd", {
      header: "Spend/yr",
      cell: (c) => <span className="text-[13px] tabular-nums text-muted-foreground">{usd(c.getValue())}</span>,
    }),
  ], [hidden])
  const table = useReactTable({ data: rows ?? [], columns, state: { sorting }, onSortingChange: setSorting, getCoreRowModel: getCoreRowModel(), getSortedRowModel: getSortedRowModel() })

  return (
    <div className="grid gap-5 p-4">
      <Field>
        <FieldLabel>Time to recover</FieldLabel>
        <ToggleGroup value={[ttr === null ? "item" : "same"]} onValueChange={(v) => v[0] && onTtr(v[0] === "item" ? null : draft)} variant="outline" size="sm" spacing={1}>
          <ToggleGroupItem value="item">Per facility type</ToggleGroupItem>
          <ToggleGroupItem value="same">Same for all</ToggleGroupItem>
        </ToggleGroup>
        {ttr !== null && (
          <div className="grid gap-2 pt-1">
            <div className="flex justify-end text-sm font-medium tabular-nums">{draft} days</div>
            <Slider min={5} max={180} step={5} value={[draft]} onValueChange={(v) => setDraft(Array.isArray(v) ? v[0] : v)} onValueCommitted={(v) => onTtr(Array.isArray(v) ? v[0] : v)} aria-label="Time to recover" />
          </div>
        )}
        <FieldDescription>
          Each facility is knocked out for its recovery time: 6 months for a fab, 3 weeks for a laptop line. Survives is the longest outage with no lost sales, simulated (top) and under perfect coordination (LP).
        </FieldDescription>
      </Field>

      {!rows ? <div className="grid gap-2">{Array.from({ length: 8 }, (_, i) => <Skeleton key={i} className="h-11" />)}</div> : (
        <>
          <div className="grid gap-2">
            <div className="flex items-baseline justify-between text-[13px]">
              <span className="font-medium">Spend does not find exposure</span>
              <span className="flex items-center gap-1.5 text-[12px] text-muted-foreground"><span className="size-2 rounded-full bg-signal" />top-10 exposure, not top-10 spend</span>
            </div>
            <ChartContainer config={scatterConfig} className="aspect-auto h-44 w-full">
              <ScatterChart margin={{ left: 0, right: 8, top: 6, bottom: 0 }}>
                <CartesianGrid />
                <XAxis type="number" dataKey="x" scale="log" domain={[1e5, 2e9]} ticks={SPEND_TICKS} tickFormatter={(v) => usd(v)} tickLine={false} axisLine={false} tickMargin={6} name="Spend" />
                <YAxis type="number" dataKey="y" domain={[0, 1]} ticks={[0, 0.5, 1]} tickLine={false} axisLine={false} width={28} name="Exposure" />
                <ZAxis range={[36, 36]} />
                <ChartTooltip cursor={false} content={({ payload }) => {
                  const p = payload?.[0]?.payload as (Exposure & { x: number }) | undefined
                  if (!p) return null
                  return (
                    <div className="rounded-md border bg-popover px-2.5 py-1.5 text-[12px] shadow-sm">
                      <div className="font-heading font-semibold">{p.node}</div>
                      <div className="tabular-nums text-muted-foreground">spend {usd(p.spend_usd)}/yr, exposure {(p.rei * 100).toFixed(0)}%</div>
                    </div>
                  )
                }} />
                <Scatter data={plain} fill="var(--ink)" fillOpacity={0.35} isAnimationActive={false} onClick={(p) => onPick((p as unknown as Exposure).node)} />
                <Scatter data={flagged} fill="var(--signal)" isAnimationActive={false} onClick={(p) => onPick((p as unknown as Exposure).node)} />
              </ScatterChart>
            </ChartContainer>
          </div>

          <div className={cn("rounded-md border transition-opacity", loading && "opacity-60")}>
            <Table>
              <TableHeader>
                {table.getHeaderGroups().map((hg) => (
                  <TableRow key={hg.id} className="hover:bg-transparent">
                    {hg.headers.map((h) => (
                      <TableHead key={h.id} className="h-9 text-[12px] text-muted-foreground">
                        {h.column.getCanSort() ? (
                          <button className="inline-flex items-center gap-1 hover:text-foreground" onClick={h.column.getToggleSortingHandler()}>
                            {flexRender(h.column.columnDef.header, h.getContext())}
                            {h.column.getIsSorted() === "asc" ? <ArrowUp className="size-3" /> : h.column.getIsSorted() === "desc" ? <ArrowDown className="size-3" /> : null}
                          </button>
                        ) : flexRender(h.column.columnDef.header, h.getContext())}
                      </TableHead>
                    ))}
                  </TableRow>
                ))}
              </TableHeader>
              <TableBody>
                {table.getRowModel().rows.map((r) => (
                  <TableRow key={r.id} data-state={picked.has(r.original.node) ? "selected" : undefined} className="cursor-pointer" onClick={() => onPick(r.original.node)}>
                    {r.getVisibleCells().map((c) => <TableCell key={c.id} className="py-2">{flexRender(c.column.columnDef.cell, c.getContext())}</TableCell>)}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </>
      )}
      <p className="text-[12px] text-muted-foreground">Click a facility, here or on the map, to add it to the cascade scenario.</p>
    </div>
  )
}
