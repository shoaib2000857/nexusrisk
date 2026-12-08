"""Multi-tier supply network model.

Each node is a facility that makes one item in one region. It has a daily capacity and an output
inventory, measured in days of capacity. Items have bills of materials (BOM). Edges are qualified
supplier→customer links, so an item can be dual- or multi-sourced. Final products have demand and
a price. Every edge has a shipping lead time.

`demo_network()` is a stylised EV + laptop network with four tiers (raw materials → components →
modules → assembly) across 12 regions. Its concentrations follow public reporting (Taiwan foundry,
DRC cobalt, China rare earths and magnets, Ukraine neon). The capacities, costs and recovery times
are illustrative, not proprietary data. `synthetic_network()` generates larger networks of the same
shape for the scaling benchmark.

`compile_network()` turns a Network into flat index arrays. The LPs and the simulator are written
against those arrays, so both see exactly the same structure.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class Node:
    id: str
    item: str
    region: str
    tier: int
    capacity: float            # units of `item` per day
    inv_days: float            # output inventory, in days of capacity
    demand: float = 0.0        # final products only (units/day)
    price: float = 0.0         # final products only ($/unit)

    @property
    def inventory(self) -> float:
        return self.capacity * self.inv_days


@dataclass
class Network:
    nodes: dict[str, Node] = field(default_factory=dict)
    bom: dict[str, dict[str, float]] = field(default_factory=dict)   # item -> {input item: qty per unit}
    edges: list[tuple[str, str]] = field(default_factory=list)       # supplier node -> customer node
    unit_cost: dict[str, float] = field(default_factory=dict)        # item -> $ per unit (for spend and holding cost)
    ttr: dict[str, float] = field(default_factory=dict)              # item -> days to recover a lost facility
    lead: dict[tuple[str, str], int] = field(default_factory=dict)   # edge -> shipping days (>= 1)
    buffer_days: float = 3.0                                         # input safety stock, days of use

    def add(self, *nodes: Node) -> None:
        for n in nodes:
            self.nodes[n.id] = n

    def suppliers(self, nid: str) -> list[str]:
        return [a for a, b in self.edges if b == nid]

    def customers(self, nid: str) -> list[str]:
        return [b for a, b in self.edges if a == nid]

    def finals(self) -> list[str]:
        return [k for k, n in self.nodes.items() if n.demand > 0]

    def regions(self) -> list[str]:
        return sorted({n.region for n in self.nodes.values()})

    def lead_time(self, s: str, m: str) -> int:
        return int(self.lead.get((s, m), 1))

    def validate(self) -> None:
        for nid, n in self.nodes.items():
            for item in self.bom.get(n.item, {}):
                if not any(self.nodes[s].item == item for s in self.suppliers(nid)):
                    raise ValueError(f"{nid} needs {item} but has no qualified supplier")
        for s, m in self.edges:
            if self.nodes[s].item not in self.bom.get(self.nodes[m].item, {}):
                raise ValueError(f"edge {s}->{m}: {m} does not use {self.nodes[s].item}")

    def to_json(self) -> dict:
        return {"nodes": [vars(n) for n in self.nodes.values()], "edges": self.edges, "bom": self.bom,
                "unit_cost": self.unit_cost, "ttr": self.ttr,
                "lead": [self.lead_time(s, m) for s, m in self.edges]}


# --------------------------------------------------------------------------- compiled arrays
@dataclass
class Arrays:
    """Index form of a Network. Nodes 0..N-1, edges 0..E-1, input buffers 0..B-1.

    A buffer is one (customer node, input item) pair: the stock of that item at that node.
    Every edge delivers into exactly one buffer.
    """
    ids: list[str]
    cap: np.ndarray            # (N,)
    inv0: np.ndarray           # (N,) output inventory
    demand: np.ndarray         # (N,) 0 for non-finals
    price: np.ndarray          # (N,)
    cost: np.ndarray           # (N,) unit cost of the node's item
    region: np.ndarray         # (N,) region index
    regions: list[str]
    tier: np.ndarray           # (N,)
    finals: np.ndarray         # indices of final products
    e_sup: np.ndarray          # (E,) supplier node
    e_cus: np.ndarray          # (E,) customer node
    e_buf: np.ndarray          # (E,) buffer it delivers into
    e_lead: np.ndarray         # (E,) lead time, days >= 1
    b_node: np.ndarray         # (B,) node owning the buffer
    b_item: list[str]          # (B,) item held
    b_q: np.ndarray            # (B,) units of item per unit of the node's output
    node_bufs: np.ndarray      # (N, K) buffer indices per node, padded with B (a sentinel)
    buffer_days: float

    @property
    def N(self) -> int: return len(self.ids)
    @property
    def E(self) -> int: return len(self.e_sup)
    @property
    def B(self) -> int: return len(self.b_node)


def compile_network(net: Network) -> Arrays:
    ids = list(net.nodes)
    ix = {k: i for i, k in enumerate(ids)}
    nodes = [net.nodes[k] for k in ids]
    regions = net.regions()
    rix = {r: i for i, r in enumerate(regions)}
    b_node, b_item, b_q, bix = [], [], [], {}
    for i, n in enumerate(nodes):
        for item, q in net.bom.get(n.item, {}).items():
            bix[(i, item)] = len(b_node)
            b_node.append(i); b_item.append(item); b_q.append(q)
    B = len(b_node)
    K = max((len(net.bom.get(n.item, {})) for n in nodes), default=0) or 1
    node_bufs = np.full((len(ids), K), B, dtype=np.int64)
    fill = np.zeros(len(ids), dtype=np.int64)
    for b, i in enumerate(b_node):
        node_bufs[i, fill[i]] = b; fill[i] += 1
    e_sup = np.array([ix[s] for s, _ in net.edges], dtype=np.int64)
    e_cus = np.array([ix[m] for _, m in net.edges], dtype=np.int64)
    e_buf = np.array([bix[(ix[m], net.nodes[s].item)] for s, m in net.edges], dtype=np.int64)
    e_lead = np.array([max(1, net.lead_time(s, m)) for s, m in net.edges], dtype=np.int64)
    return Arrays(
        ids=ids, cap=np.array([n.capacity for n in nodes], float), inv0=np.array([n.inventory for n in nodes], float),
        demand=np.array([n.demand for n in nodes], float), price=np.array([n.price for n in nodes], float),
        cost=np.array([net.unit_cost.get(n.item, 100.0) for n in nodes], float),
        region=np.array([rix[n.region] for n in nodes], dtype=np.int64), regions=regions,
        tier=np.array([n.tier for n in nodes], dtype=np.int64),
        finals=np.array([i for i, n in enumerate(nodes) if n.demand > 0], dtype=np.int64),
        e_sup=e_sup, e_cus=e_cus, e_buf=e_buf, e_lead=e_lead,
        b_node=np.array(b_node, dtype=np.int64), b_item=b_item, b_q=np.array(b_q, float),
        node_bufs=node_bufs, buffer_days=net.buffer_days)


# --------------------------------------------------------------------------- lead times
CONTINENT = {"China": "Asia", "Taiwan": "Asia", "Korea": "Asia", "Japan": "Asia", "Vietnam": "Asia",
             "Germany": "Europe", "Ukraine": "Europe", "USA": "Americas", "Mexico": "Americas",
             "Chile": "Americas", "DRC": "Africa", "Australia": "Oceania"}
AIR_FREIGHT = {"logic_chip", "memory_chip"}        # small, high-value: flown, not shipped


def default_lead(net: Network, s: str, m: str) -> int:
    a, b = net.nodes[s], net.nodes[m]
    if a.item in AIR_FREIGHT:
        return 2 if a.region == b.region else 5
    if a.region == b.region:
        return 2
    if CONTINENT.get(a.region) == CONTINENT.get(b.region):
        return 7
    return 21


def demo_network() -> Network:
    N = Network()
    N.bom = {
        "cathode": {"lithium": 1.0, "cobalt": 0.4},
        "battery_cell": {"cathode": 1.0},
        "magnet": {"rare_earth": 1.0},
        "logic_chip": {"wafer": 1.0, "neon": 0.2},
        "memory_chip": {"wafer": 1.0},
        "pcb": {},
        "battery_pack": {"battery_cell": 8.0},
        "motor": {"magnet": 2.0},
        "ecu": {"logic_chip": 4.0, "pcb": 1.0},
        "mainboard": {"logic_chip": 1.0, "memory_chip": 2.0, "pcb": 1.0},
        "ev": {"battery_pack": 1.0, "motor": 2.0, "ecu": 3.0},
        "laptop": {"mainboard": 1.0, "battery_cell": 1.0},
    }
    # $ per unit, roughly proportional to the value each tier adds (illustrative)
    N.unit_cost = {"lithium": 18, "cobalt": 30, "rare_earth": 55, "wafer": 110, "neon": 6,
                   "cathode": 85, "battery_cell": 120, "magnet": 60, "logic_chip": 40, "memory_chip": 22,
                   "pcb": 12, "battery_pack": 9500, "motor": 1300, "ecu": 380, "mainboard": 240,
                   "ev": 31000, "laptop": 640}
    # days to restore a lost facility: a fab or a mine takes far longer than an assembly line
    N.ttr = {"lithium": 60, "cobalt": 75, "rare_earth": 90, "wafer": 120, "neon": 150, "cathode": 60,
             "battery_cell": 90, "magnet": 60, "logic_chip": 180, "memory_chip": 120, "pcb": 21,
             "battery_pack": 45, "motor": 45, "ecu": 30, "mainboard": 30, "ev": 30, "laptop": 21}
    R = lambda *a, **k: N.add(Node(*a, **k))
    # tier 4: raw materials
    R("LI-CL", "lithium", "Chile", 4, 1500, 20); R("LI-AU", "lithium", "Australia", 4, 1100, 20)
    R("CO-CD", "cobalt", "DRC", 4, 1100, 15)
    R("RE-CN", "rare_earth", "China", 4, 900, 25); R("RE-AU", "rare_earth", "Australia", 4, 150, 25)
    R("WF-JP", "wafer", "Japan", 4, 5200, 15); R("WF-DE", "wafer", "Germany", 4, 1400, 15)
    R("NE-UA", "neon", "Ukraine", 4, 600, 30); R("NE-US", "neon", "USA", 4, 250, 30)
    # tier 3: components
    R("CA-CN", "cathode", "China", 3, 1800, 10); R("CA-KR", "cathode", "Korea", 3, 900, 10)
    R("BC-CN", "battery_cell", "China", 3, 1600, 7); R("BC-KR", "battery_cell", "Korea", 3, 800, 7); R("BC-JP", "battery_cell", "Japan", 3, 300, 7)
    R("MG-CN", "magnet", "China", 3, 850, 14); R("MG-JP", "magnet", "Japan", 3, 120, 14)
    R("FAB-TW", "logic_chip", "Taiwan", 3, 4200, 10); R("FAB-KR", "logic_chip", "Korea", 3, 900, 10); R("FAB-US", "logic_chip", "USA", 3, 450, 10)
    R("MEM-KR", "memory_chip", "Korea", 3, 2600, 12); R("MEM-US", "memory_chip", "USA", 3, 400, 12)
    R("PCB-CN", "pcb", "China", 3, 1500, 10); R("PCB-VN", "pcb", "Vietnam", 3, 700, 10)
    # tier 2: modules
    R("BP-US", "battery_pack", "USA", 2, 60, 5); R("BP-DE", "battery_pack", "Germany", 2, 45, 5); R("BP-MX", "battery_pack", "Mexico", 2, 40, 5)
    R("MO-CN", "motor", "China", 2, 260, 8); R("MO-DE", "motor", "Germany", 2, 120, 8)
    R("ECU-MX", "ecu", "Mexico", 2, 300, 6); R("ECU-DE", "ecu", "Germany", 2, 160, 6)
    R("MB-CN", "mainboard", "China", 2, 1200, 6); R("MB-VN", "mainboard", "Vietnam", 2, 600, 6)
    # tier 1: final assembly
    R("EV-US", "ev", "USA", 1, 80, 4, demand=70, price=42000); R("EV-DE", "ev", "Germany", 1, 60, 4, demand=50, price=45000)
    R("LT-CN", "laptop", "China", 1, 1100, 5, demand=950, price=900); R("LT-VN", "laptop", "Vietnam", 1, 600, 5, demand=500, price=900)

    def link(item: str, customers: list[str]) -> None:
        for s in [k for k, n in N.nodes.items() if n.item == item]:
            for c in customers:
                N.edges.append((s, c))

    link("lithium", ["CA-CN", "CA-KR"]); link("cobalt", ["CA-CN", "CA-KR"])
    link("cathode", ["BC-CN", "BC-KR", "BC-JP"])
    link("rare_earth", ["MG-CN", "MG-JP"])
    link("wafer", ["FAB-TW", "FAB-KR", "FAB-US", "MEM-KR", "MEM-US"])
    link("neon", ["FAB-TW", "FAB-KR", "FAB-US"])
    link("battery_cell", ["BP-US", "BP-DE", "BP-MX", "LT-CN", "LT-VN"])
    link("magnet", ["MO-CN", "MO-DE"])
    link("logic_chip", ["ECU-MX", "ECU-DE", "MB-CN", "MB-VN"])
    link("memory_chip", ["MB-CN", "MB-VN"]); link("pcb", ["ECU-MX", "ECU-DE", "MB-CN", "MB-VN"])
    link("battery_pack", ["EV-US", "EV-DE"]); link("motor", ["EV-US", "EV-DE"]); link("ecu", ["EV-US", "EV-DE"])
    link("mainboard", ["LT-CN", "LT-VN"])
    N.lead = {(s, m): default_lead(N, s, m) for s, m in N.edges}
    N.validate()
    return N


def synthetic_network(products: int = 4, tiers: int = 5, items_per_tier: int = 12, seed: int = 0,
                      slack: tuple[float, float] = (1.2, 1.6)) -> Network:
    """A random multi-tier network with the demo's structure, for scaling runs.

    Items at tier k take 1-3 inputs from tier k+1. Each item has 1-5 facilities, clustered in one
    dominant region, with total capacity `slack` times the steady-state need. Each customer qualifies
    up to three facilities of each input item.
    """
    rng = np.random.default_rng(seed)
    regions = list(HAZARDS)
    N = Network()
    levels = [[f"P{j}" for j in range(products)]]
    for k in range(2, tiers + 1):
        levels.append([f"I{k}_{j}" for j in range(items_per_tier * (k - 1))])
    for k, items in enumerate(levels[:-1]):
        below = levels[k + 1]
        for it in items:
            n_in = int(rng.integers(1, 4))
            N.bom[it] = {x: float(rng.choice([0.5, 1, 1, 2, 4])) for x in rng.choice(below, n_in, replace=False)}
    for it in levels[-1]:
        N.bom[it] = {}
    # make sure every lower-tier item is used by something
    for k in range(1, len(levels)):
        used = {x for it in levels[k - 1] for x in N.bom[it]}
        for x in levels[k]:
            if x not in used:
                N.bom[str(rng.choice(levels[k - 1]))][x] = 1.0
    demand = {p: float(rng.uniform(50, 500)) for p in levels[0]}
    need = dict(demand)
    for k in range(len(levels) - 1):
        for it in levels[k]:
            for x, q in N.bom[it].items():
                need[x] = need.get(x, 0.0) + q * need.get(it, 0.0)
    value = {it: float(rng.uniform(5, 50)) for it in levels[-1]}
    for k in range(len(levels) - 2, -1, -1):
        for it in levels[k]:
            value[it] = sum(q * value[x] for x, q in N.bom[it].items()) * float(rng.uniform(1.15, 1.6))
    N.unit_cost = value
    facilities: dict[str, list[str]] = {}
    for k, items in enumerate(levels):
        tier = k + 1
        for it in items:
            m = int(rng.choice([1, 1, 2, 2, 3, 4, 5]))
            home = rng.choice(regions)
            share = rng.dirichlet(np.ones(m) * 1.5)
            total = need[it] * float(rng.uniform(*slack))
            facilities[it] = []
            for j in range(m):
                reg = home if rng.random() < 0.6 else rng.choice(regions)
                nid = f"{it}-{j}"
                is_final = tier == 1
                N.add(Node(nid, it, str(reg), tier, max(1.0, total * share[j]) if not is_final else need[it] * 1.3 / m,
                           float(rng.uniform(4, 25)), demand=demand[it] / m if is_final else 0.0,
                           price=value[it] * 1.4 if is_final else 0.0))
                facilities[it].append(nid)
    N.ttr = {it: float(rng.choice([21, 30, 45, 60, 90, 120, 180])) for lv in levels for it in lv}
    for lv in levels[:-1]:
        for it in lv:
            for c in facilities[it]:
                for x in N.bom[it]:
                    fs = facilities[x]
                    for s in (fs if len(fs) <= 3 else list(rng.choice(fs, 3, replace=False))):
                        N.edges.append((s, c))
    # every facility must have a customer, or its capacity is unreachable
    for lv in levels[1:]:
        for it in lv:
            for s in facilities[it]:
                if not N.customers(s):
                    users = [p for p in N.bom if it in N.bom[p]]
                    N.edges.append((s, facilities[users[0]][0]))
    N.lead = {(s, m): default_lead(N, s, m) for s, m in N.edges}
    N.validate()
    # partial qualification can overload a supplier under the capacity-proportional split: resize those
    from .lp import baseline
    for _ in range(50):
        A = compile_network(N)
        u = baseline(A).rate / A.cap
        if u.max() <= 0.9:
            break
        for i in np.flatnonzero(u > 0.9):
            N.nodes[A.ids[i]].capacity *= u[i] / float(rng.uniform(0.6, 0.85))
    return N


# Region-level hazards: (annual probability, capacity loss fraction range, duration days (median, sigma))
HAZARDS = {
    "Taiwan": (0.10, (0.3, 1.0), (45, 0.8)), "China": (0.15, (0.2, 0.7), (30, 0.7)),
    "Korea": (0.06, (0.2, 0.6), (20, 0.6)), "Japan": (0.10, (0.3, 0.9), (40, 0.7)),
    "Ukraine": (0.25, (0.5, 1.0), (90, 0.6)), "DRC": (0.20, (0.3, 0.8), (45, 0.7)),
    "Chile": (0.08, (0.2, 0.6), (25, 0.6)), "Australia": (0.05, (0.2, 0.5), (20, 0.5)),
    "Germany": (0.04, (0.2, 0.5), (15, 0.5)), "USA": (0.06, (0.2, 0.6), (15, 0.6)),
    "Mexico": (0.07, (0.2, 0.6), (15, 0.6)), "Vietnam": (0.08, (0.2, 0.6), (20, 0.6)),
}
