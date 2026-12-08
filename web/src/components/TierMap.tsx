/*
 * The tier map: the console's one bold element. Raw materials on the left, final assembly on
 * the right (React Flow, laid out by dagre). Each node is a manifest tag. In Exposure it is
 * tinted by its Risk Exposure Index; in Cascade it drains as its stock falls on the selected day.
 */
import { memo, useEffect, useMemo, useRef } from "react"
import { Background, BackgroundVariant, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps, type ReactFlowInstance } from "@xyflow/react"
import "@xyflow/react/dist/style.css"
import { graphlib, layout } from "@dagrejs/dagre"
import { Zap } from "lucide-react"
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui/hover-card"
import { Progress } from "@/components/ui/progress"
import { cn } from "@/lib/utils"
import { TIERS, usd, type Exposure, type Frame, type NetNode, type Network } from "@/lib/api"

export type Lens = "exposure" | "cascade" | "montecarlo" | "buffers"
type TagData = { n: NetNode; rei?: Exposure; stock?: number; hit: boolean; picked: boolean; lens: Lens }
type TagNode = Node<TagData, "tag">
type LabelNode = Node<{ label: string }, "label">

const W = 150, H = 42

const Tag = memo(function Tag({ data }: NodeProps<TagNode>) {
  const { n, rei, stock, hit, picked, lens } = data
  const exposure = rei?.rei ?? 0
  const draining = lens === "cascade" && stock !== undefined
  const s = Math.max(0, Math.min(1, stock ?? 1))
  return (
    <HoverCard>
      <HoverCardTrigger
        render={
          <div
            className={cn(
              "relative flex h-[42px] w-[150px] flex-col justify-between overflow-hidden rounded-[5px] border bg-card px-2.5 py-[3px] text-left shadow-[0_1px_0_var(--line)] transition-colors",
              picked && "ring-2 ring-ink/70",
              hit && "border-loss",
            )}
            style={lens === "exposure" ? { background: `color-mix(in oklch, var(--signal) ${Math.round(exposure * 55)}%, var(--card))` } : undefined}
          />
        }
      >
        <Handle type="target" position={Position.Left} className="!size-1.5 !border-0 !bg-ink/30" />
        <div className="flex items-center justify-between gap-1">
          <span className="font-heading text-[13px] leading-tight font-semibold tracking-[0.01em] text-ink">{n.id}</span>
          {hit && <Zap className="size-3.5 fill-loss text-loss" aria-label="shocked" />}
        </div>
        <div className="flex items-baseline justify-between gap-2 text-[11px] leading-tight text-muted-foreground">
          <span className="truncate">{n.item.replace(/_/g, " ")}</span>
          <span className="shrink-0">{n.region}</span>
        </div>
        {draining && (
          <Progress value={s * 100} aria-label={`${n.id} stock`}
            className={cn("absolute inset-x-0 bottom-0 h-[3px] rounded-none bg-line/60", s < 0.35 ? "[&_[data-slot=progress-indicator]]:bg-loss" : s < 0.75 ? "[&_[data-slot=progress-indicator]]:bg-signal" : "[&_[data-slot=progress-indicator]]:bg-stock")} />
        )}
        <Handle type="source" position={Position.Right} className="!size-1.5 !border-0 !bg-ink/30" />
      </HoverCardTrigger>
      <HoverCardContent side="top" className="w-64 text-[13px]">
        <div className="font-heading text-sm font-semibold">{n.id} <span className="font-normal text-muted-foreground">{n.item.replace(/_/g, " ")}, {n.region}</span></div>
        <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 tabular-nums">
          <dt className="text-muted-foreground">Tier</dt><dd>{TIERS[n.tier]}</dd>
          <dt className="text-muted-foreground">Capacity</dt><dd>{n.capacity.toLocaleString()} / day</dd>
          <dt className="text-muted-foreground">Safety stock</dt><dd>{n.inv_days} days</dd>
          {rei && <><dt className="text-muted-foreground">Time to survive</dt><dd>{rei.tts_days === null ? "unlimited" : `${rei.tts_days.toFixed(1)} days`}</dd>
            <dt className="text-muted-foreground">Loss at TTR</dt><dd>{usd(rei.pi_usd)}</dd></>}
          {draining && <><dt className="text-muted-foreground">Stock today</dt><dd>{Math.round((stock ?? 1) * 100)}%</dd></>}
        </dl>
      </HoverCardContent>
    </HoverCard>
  )
})

const TierLabel = memo(function TierLabel({ data }: NodeProps<LabelNode>) {
  return <div className="w-[150px] text-[12px] font-medium text-muted-foreground">{data.label}</div>
})

const nodeTypes = { tag: Tag, label: TierLabel }

const STAGES = ["Raw materials", "Refining", "Components", "Modules", "Assembly"]

/** Column per facility: raw materials first, final assembly last, everything else just left of its nearest customer. */
function stages(net: Network): Map<string, number> {
  const customers = new Map<string, string[]>(net.nodes.map((n) => [n.id, []]))
  net.edges.forEach(([s, t]) => customers.get(s)!.push(t))
  const tier = new Map(net.nodes.map((n) => [n.id, n.tier]))
  const hops = new Map<string, number>()
  const toEnd = (id: string): number => {
    if (!hops.has(id)) { const cs = customers.get(id)!; hops.set(id, cs.length ? 1 + Math.max(...cs.map(toEnd)) : 0) }
    return hops.get(id)!
  }
  const last = Math.max(...net.nodes.map((n) => toEnd(n.id)))
  const col = new Map<string, number>()
  const place = (id: string): number => {
    if (!col.has(id)) {
      const cs = customers.get(id)!
      col.set(id, tier.get(id) === 4 ? 0 : cs.length ? Math.min(...cs.map(place)) - 1 : last)
    }
    return col.get(id)!
  }
  net.nodes.forEach((n) => place(n.id))
  return col
}

export function TierMap({ net, rei, frame, hit, picked, lens, onPick }: {
  net: Network
  rei: Map<string, Exposure>
  frame?: Frame
  hit: Set<string>
  picked: Set<string>
  lens: Lens
  onPick: (id: string) => void
}) {
  // layout once per network. Columns are production stages, not data tiers: a facility sits one
  // column left of its nearest customer, raw materials as late as possible, assembly flush right.
  const pos = useMemo(() => {
    const stage = stages(net)
    const g = new graphlib.Graph()
    g.setGraph({ rankdir: "LR", nodesep: 6, ranksep: 56, marginx: 16, marginy: 16 })
    g.setDefaultEdgeLabel(() => ({}))
    net.nodes.forEach((n) => g.setNode(n.id, { width: W, height: H }))
    net.edges.forEach(([s, t]) => g.setEdge(s, t, { minlen: Math.max(1, stage.get(t)! - stage.get(s)!) }))
    layout(g)
    const p = new Map(net.nodes.map((n) => { const q = g.node(n.id); return [n.id, { x: q.x - W / 2, y: q.y - H / 2 }] }))
    const top = Math.min(...[...p.values()].map((v) => v.y))
    const colX = new Map<number, number>()
    net.nodes.forEach((n) => colX.set(stage.get(n.id)!, p.get(n.id)!.x))
    return { p, top, colX }
  }, [net])

  const nodes = useMemo<(TagNode | LabelNode)[]>(() => [
    ...[...pos.colX.entries()].map(([c, x]): LabelNode => ({ id: `col-${c}`, type: "label", position: { x, y: pos.top - 30 }, data: { label: STAGES[c] ?? `Stage ${c + 1}` }, selectable: false, draggable: false })),
    ...net.nodes.map((n): TagNode => ({
      id: n.id, type: "tag", width: W, height: H, position: pos.p.get(n.id)!, draggable: false,
      data: { n, rei: rei.get(n.id), stock: frame?.stock[n.id], hit: hit.has(n.id), picked: picked.has(n.id), lens },
    })),
  ], [net, pos, rei, frame, hit, picked, lens])

  const edges = useMemo<Edge[]>(() => net.edges.map(([s, t]) => {
    const live = lens === "cascade" && hit.has(s)
    return {
      id: `${s}>${t}`, source: s, target: t, type: "smoothstep", animated: live,
      style: { stroke: live ? "var(--loss)" : "var(--edge)", strokeWidth: live ? 1.8 : 1.1 },
      markerEnd: { type: MarkerType.ArrowClosed, color: live ? "var(--loss)" : "var(--edge)", width: 12, height: 12 },
    }
  }), [net, hit, lens])

  const box = useRef<HTMLDivElement>(null)
  const rf = useRef<ReactFlowInstance<TagNode | LabelNode, Edge> | null>(null)
  const fit = () => requestAnimationFrame(() => rf.current?.fitView({ padding: "4%", maxZoom: 1.2 }))
  useEffect(() => {
    const ro = new ResizeObserver(fit)
    if (box.current) ro.observe(box.current)
    return () => ro.disconnect()
  }, [])

  return (
    <div ref={box} className="absolute inset-0" data-testid="tier-map">
      <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: "4%", maxZoom: 1.2 }}
        nodesConnectable={false} nodesDraggable={false} proOptions={{ hideAttribution: true }} minZoom={0.3}
        onInit={(i) => { rf.current = i; fit() }} onNodeClick={(_, n) => n.type === "tag" && onPick(n.id)}>
        <Background variant={BackgroundVariant.Lines} gap={28} color="var(--grid)" />
        <Controls showInteractive={false} className="!overflow-hidden !rounded-md !border !border-border !shadow-none" />
      </ReactFlow>
    </div>
  )
}
