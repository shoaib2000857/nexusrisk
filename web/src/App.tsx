/*
 * NexusRisk console: "where does a shock hurt, how far does it travel, and what does it cost?"
 *   primary   — the tier map (React Flow), tinted by exposure or draining through a cascade
 *   secondary — the lens rail: exposure, cascade (policy ladder), Monte Carlo tail, buffer plan
 *   tertiary  — day scrubber, ⌘K palette; the Validation view holds the benchmark
 * Tokens in index.css: sage paper, evergreen ink, hi-vis amber for exposure only, brick for
 * lost revenue only. One family (Archivo), semi-condensed for headings and node tags.
 */
import { useCallback, useEffect, useMemo, useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { toast } from "sonner"
import { Command as CommandIcon, Dices, FlaskConical, Network as NetworkIcon, Pause, Play, Search, Waves } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Kbd } from "@/components/ui/kbd"
import { Slider } from "@/components/ui/slider"
import { Skeleton } from "@/components/ui/skeleton"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { CommandDialog, Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { api, usd, type Cascade, type Shock } from "@/lib/api"
import { TierMap, type Lens } from "@/components/TierMap"
import { ExposurePanel } from "@/components/ExposurePanel"
import { CascadePanel } from "@/components/CascadePanel"
import { MonteCarloPanel } from "@/components/MonteCarloPanel"
import { BuffersPanel, greedyPlan, type Plan } from "@/components/BuffersPanel"
import { Validation } from "@/components/Validation"

const DEFAULT_SHOCK: Shock = { nodes: [], regions: ["Taiwan"], severity: 1, start: 5, duration: 80, days: 120, policy: "reroute" }
type View = "network" | "validation"

export default function App() {
  const [view, setView] = useState<View>(() => (new URLSearchParams(location.search).get("view") === "validation" ? "validation" : "network"))
  const [lens, setLens] = useState<Lens>("exposure")
  const [shock, setShock] = useState<Shock>(DEFAULT_SHOCK)
  const [ttr, setTtr] = useState<number | null>(null)
  const [plan, setPlan] = useState<Plan | null>(null)
  const [day, setDay] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [palette, setPalette] = useState(false)
  const [mcN, setMcN] = useState(2000)

  const net = useQuery({ queryKey: ["network"], queryFn: api.network, staleTime: Infinity })
  const exposure = useQuery({ queryKey: ["exposure", ttr], queryFn: () => api.exposure(ttr), staleTime: Infinity })
  const bench = useQuery({ queryKey: ["bench"], queryFn: api.bench, staleTime: Infinity, retry: false })
  const buffers = plan ?? greedyPlan(bench.data)
  const rei = useMemo(() => new Map((exposure.data ?? []).map((r) => [r.node, r])), [exposure.data])

  const cascade = useMutation({
    mutationFn: api.cascade,
    onSuccess: (r: Cascade) => {
      const at = new URLSearchParams(location.search).get("day")      // ?day=N opens the replay paused on day N
      setLens("cascade"); setDay(at ? Math.min(+at, r.frames.length - 1) : 0); setPlaying(!at)
      const opt = r.ladder.optimal?.lost
      toast.success(`Cascade simulated: ${usd(r.lost)} lost`, { description: `${r.hit.length} facilit${r.hit.length === 1 ? "y" : "ies"} shocked. ${opt !== undefined ? `Best possible response: ${usd(opt)}.` : ""}` })
    },
    onError: (e) => toast.error("Cascade failed", { description: String(e) }),
  })
  const mc = useMutation({
    mutationFn: ({ n, policy }: { n: number; policy: Shock["policy"] }) => api.montecarlo(n, policy),
    onError: (e) => toast.error("Monte Carlo failed", { description: String(e) }),
  })

  const frames = cascade.data?.frames
  const hit = useMemo(() => new Set(cascade.data?.hit ?? []), [cascade.data])
  const picked = useMemo(() => new Set(lens === "buffers" ? Object.entries(buffers).filter(([, d]) => d > 0).map(([k]) => k) : shock.nodes), [shock.nodes, lens, buffers])

  // replay clock
  useEffect(() => {
    if (!playing || !frames) return
    const id = setInterval(() => setDay((d) => { if (d >= frames.length - 1) { setPlaying(false); return d } return d + 1 }), 70)
    return () => clearInterval(id)
  }, [playing, frames])

  const togglePick = useCallback((id: string) => {
    if (lens === "buffers") {
      setPlan((p) => { const cur = p ?? greedyPlan(bench.data); return { ...cur, [id]: (cur[id] ?? 0) > 0 ? 0 : 7 } })
      return
    }
    setShock((s) => ({ ...s, nodes: s.nodes.includes(id) ? s.nodes.filter((x) => x !== id) : [...s.nodes, id] }))
    setLens((l) => (l === "exposure" ? "cascade" : l))
  }, [lens, bench.data])

  const run = () => cascade.mutate(shock)
  // ?run=cascade replays the default shock on load (used for the README screenshot)
  useEffect(() => {
    if (new URLSearchParams(location.search).get("run") === "cascade") cascade.mutate(DEFAULT_SHOCK)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  const runMc = () => { setLens("montecarlo"); mc.mutate({ n: mcN, policy: shock.policy }) }

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((o) => !o) }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [])

  const regions = useMemo(() => [...new Set((net.data?.nodes ?? []).map((n) => n.region))].sort(), [net.data])
  const frame = lens === "cascade" ? frames?.[day] : undefined

  return (
    <div className="flex h-svh flex-col">
      <header className="flex h-14 shrink-0 items-center gap-6 border-b bg-card px-5">
        <div className="flex items-center gap-2.5">
          <Mark />
          <span className="font-heading text-[19px] font-semibold tracking-[-0.01em]">NexusRisk</span>
        </div>
        <p className="hidden text-[13px] text-muted-foreground xl:block">How a regional shock travels through a multi-tier supply network, and what it costs.</p>
        <ToggleGroup value={[view]} onValueChange={(v) => v[0] && setView(v[0] as View)} variant="outline" size="sm" spacing={0} className="ml-auto">
          <ToggleGroupItem value="network" className="gap-1.5"><NetworkIcon className="size-3.5" />Network</ToggleGroupItem>
          <ToggleGroupItem value="validation" className="gap-1.5"><FlaskConical className="size-3.5" />Validation</ToggleGroupItem>
        </ToggleGroup>
        <Button variant="outline" size="sm" className="gap-2 text-muted-foreground" onClick={() => setPalette(true)}>
          <Search className="size-3.5" />Commands<Kbd><CommandIcon className="size-3" />K</Kbd>
        </Button>
      </header>

      {view === "validation" ? <div className="min-h-0 flex-1 overflow-y-auto"><Validation bench={bench.data} loading={bench.isLoading} /></div> : (
      <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[minmax(0,1fr)_440px]">
        <main className="flex min-h-[520px] flex-col">
          <div className="relative min-h-0 flex-1 bg-background">
            {net.data ? <TierMap net={net.data} rei={rei} frame={frame} hit={lens === "cascade" ? hit : new Set()} picked={picked} lens={lens} onPick={togglePick} />
              : net.isError ? <p className="p-6 text-sm text-loss">Could not load the network. Is the API running on port 8003?</p>
                : <div className="grid h-full place-items-center"><Skeleton className="h-3/4 w-5/6" /></div>}
            <MapLegend lens={lens} />
          </div>
          {lens === "cascade" && frames && (
            <div className="flex h-14 shrink-0 items-center gap-4 border-t bg-card px-5" data-testid="scrubber">
              <Button size="icon-sm" variant="secondary" aria-label={playing ? "Pause replay" : "Play replay"} onClick={() => { if (day >= frames.length - 1) setDay(0); setPlaying((p) => !p) }}>
                {playing ? <Pause /> : <Play />}
              </Button>
              <span className="w-16 text-[13px] tabular-nums">Day {day}</span>
              <Slider aria-label="Day" className="flex-1" min={0} max={frames.length - 1} value={[day]} onValueChange={(v) => { setPlaying(false); setDay(Array.isArray(v) ? v[0] : v) }} />
              <span className="w-40 text-right text-[13px] tabular-nums text-muted-foreground">Lost today <span className="font-medium text-loss">{usd(frames[day].lost)}</span></span>
            </div>
          )}
        </main>

        <aside className="flex min-h-0 flex-col border-l bg-card">
          <Tabs value={lens} onValueChange={(v) => setLens(v as Lens)} className="flex min-h-0 flex-1 flex-col gap-0">
            <div className="border-b px-4 py-3">
              <TabsList className="w-full">
                <TabsTrigger value="exposure">Exposure</TabsTrigger>
                <TabsTrigger value="cascade">Cascade</TabsTrigger>
                <TabsTrigger value="montecarlo">Monte Carlo</TabsTrigger>
                <TabsTrigger value="buffers">Buffers</TabsTrigger>
              </TabsList>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto">
              <TabsContent value="exposure"><ExposurePanel rows={exposure.data} loading={exposure.isFetching} ttr={ttr} onTtr={setTtr} picked={picked} onPick={togglePick} /></TabsContent>
              <TabsContent value="cascade">
                <CascadePanel shock={shock} onShock={setShock} regions={regions} onRun={run} running={cascade.isPending} result={cascade.data} day={day} />
              </TabsContent>
              <TabsContent value="montecarlo"><MonteCarloPanel n={mcN} onN={setMcN} onRun={runMc} running={mc.isPending} result={mc.data} policy={shock.policy} /></TabsContent>
              <TabsContent value="buffers"><BuffersPanel net={net.data} bench={bench.data} plan={buffers} onPlan={setPlan} /></TabsContent>
            </div>
          </Tabs>
        </aside>
      </div>
      )}

      <CommandDialog open={palette} onOpenChange={setPalette} title="Commands" description="NexusRisk actions">
        <Command>
          <CommandInput placeholder="Type a command or region…" />
          <CommandList>
            <CommandEmpty>No match.</CommandEmpty>
            <CommandGroup heading="Run">
              <CommandItem onSelect={() => { run(); setPalette(false) }}><Waves />Simulate the current cascade</CommandItem>
              <CommandItem onSelect={() => { setView("network"); runMc(); setPalette(false) }}><Dices />Run {mcN.toLocaleString()} Monte Carlo scenarios</CommandItem>
              <CommandItem onSelect={() => { setView("validation"); setPalette(false) }}><FlaskConical />Open the validation report</CommandItem>
            </CommandGroup>
            <CommandGroup heading="Shock a region">
              {regions.map((r) => (
                <CommandItem key={r} value={`shock ${r}`} onSelect={() => { const s = { ...shock, regions: [r], nodes: [] }; setShock(s); cascade.mutate(s); setPalette(false) }}>
                  Shut down {r} for {shock.duration} days
                </CommandItem>
              ))}
            </CommandGroup>
            <CommandGroup heading="Lens">
              <CommandItem onSelect={() => { setLens("exposure"); setPalette(false) }}>Exposure</CommandItem>
              <CommandItem onSelect={() => { setLens("cascade"); setPalette(false) }}>Cascade</CommandItem>
              <CommandItem onSelect={() => { setLens("montecarlo"); setPalette(false) }}>Monte Carlo</CommandItem>
              <CommandItem onSelect={() => { setView("network"); setLens("buffers"); setPalette(false) }}>Buffers</CommandItem>
            </CommandGroup>
          </CommandList>
        </Command>
      </CommandDialog>
    </div>
  )
}

function MapLegend({ lens }: { lens: Lens }) {
  return (
    <div className="pointer-events-none absolute top-3 right-3 flex items-center gap-3 rounded-md border bg-card/95 px-3 py-1.5 text-[12px] text-muted-foreground">
      {lens === "buffers" ? (
        <span className="flex items-center gap-1.5"><i className="size-3 rounded-[3px] ring-2 ring-ink/70" />extra safety stock in the plan</span>
      ) : lens === "cascade" ? (
        <>
          <span className="flex items-center gap-1.5"><i className="h-[3px] w-5 rounded-full bg-stock" />stock healthy</span>
          <span className="flex items-center gap-1.5"><i className="h-[3px] w-5 rounded-full bg-signal" />drawing down</span>
          <span className="flex items-center gap-1.5"><i className="h-[3px] w-5 rounded-full bg-loss" />nearly out</span>
        </>
      ) : (
        <span className="flex items-center gap-2">Exposure
          <i className="h-2.5 w-24 rounded-sm bg-[linear-gradient(90deg,var(--card),color-mix(in_oklch,var(--signal)_55%,var(--card)))] ring-1 ring-border" />
          high
        </span>
      )}
    </div>
  )
}

function Mark() {
  // three tiers feeding one assembly node
  return (
    <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden>
      {[4, 11, 18].map((y) => <path key={y} d={`M4 ${y} C 11 ${y}, 11 11, 17 11`} fill="none" stroke="var(--ink)" strokeOpacity="0.45" strokeWidth="1.3" />)}
      {[4, 11, 18].map((y) => <circle key={y} cx="4" cy={y} r="2" fill="var(--ink)" />)}
      <rect x="15" y="8" width="6" height="6" rx="1.2" fill="var(--signal)" />
    </svg>
  )
}
