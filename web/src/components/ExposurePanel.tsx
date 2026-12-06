import { useMemo, useState } from "react"
import { createColumnHelper, flexRender, getCoreRowModel, getSortedRowModel, useReactTable, type SortingState } from "@tanstack/react-table"
import { ArrowDown, ArrowUp } from "lucide-react"
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field"
import { Slider } from "@/components/ui/slider"
import { Progress } from "@/components/ui/progress"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { cn } from "@/lib/utils"
import { usd, type Exposure } from "@/lib/api"

const col = createColumnHelper<Exposure>()

export function ExposurePanel({ rows, loading, ttr, onTtr, picked, onPick }: {
  rows?: Exposure[]; loading: boolean; ttr: number; onTtr: (v: number) => void; picked: Set<string>; onPick: (id: string) => void
}) {
  const [draft, setDraft] = useState(ttr)
  const [sorting, setSorting] = useState<SortingState>([{ id: "rei", desc: true }])
  const columns = useMemo(() => [
    col.accessor("node", {
      header: "Node", enableSorting: false,
      cell: (c) => <div><div className="font-heading font-semibold">{c.getValue()}</div><div className="text-[12px] text-muted-foreground">{c.row.original.item.replace(/_/g, " ")}, {c.row.original.region}</div></div>,
    }),
    col.accessor((r) => r.tts_days ?? Infinity, {
      id: "tts", header: "Survives",
      cell: (c) => { const v = c.row.original.tts_days; return <span className={cn("tabular-nums", v !== null && v < ttr && "font-medium text-loss")}>{v === null ? "always" : `${v.toFixed(1)} d`}</span> },
    }),
    col.accessor("rei", {
      header: "Exposure",
      cell: (c) => (
        <div className="grid w-24 gap-1">
          <Progress value={c.getValue() * 100} className="h-1.5 [&_[data-slot=progress-indicator]]:bg-signal" aria-label="Risk exposure index" />
          <span className="text-[12px] tabular-nums text-muted-foreground">{usd(c.row.original.pi_usd)}</span>
        </div>
      ),
    }),
  ], [ttr])
  const table = useReactTable({ data: rows ?? [], columns, state: { sorting }, onSortingChange: setSorting, getCoreRowModel: getCoreRowModel(), getSortedRowModel: getSortedRowModel() })

  return (
    <div className="grid gap-5 p-4">
      <Field>
        <div className="flex items-baseline justify-between">
          <FieldLabel>Time to recover</FieldLabel>
          <span className="text-sm font-medium tabular-nums">{draft} days</span>
        </div>
        <Slider min={5} max={90} step={5} value={[draft]} onValueChange={(v) => setDraft(Array.isArray(v) ? v[0] : v)} onValueCommitted={(v) => onTtr(Array.isArray(v) ? v[0] : v)} aria-label="Time to recover" />
        <FieldDescription>Each node is knocked out for this long. Survives is how many days the rest of the network still meets all demand (an LP over the whole network). Exposure is the revenue lost, ranked against the worst node.</FieldDescription>
      </Field>

      {!rows ? <div className="grid gap-2">{Array.from({ length: 8 }, (_, i) => <Skeleton key={i} className="h-11" />)}</div> : (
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
      )}
      <p className="text-[12px] text-muted-foreground">Click a node, here or on the map, to add it to the cascade scenario.</p>
    </div>
  )
}
