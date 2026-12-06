"""Multi-tier supply network model.

Each node is a facility that produces exactly one item type in one region, with a
daily capacity and an output inventory (days of cover). Items have bills of
materials (BOM). Edges are qualified supplier→customer links, so an item can be
dual- or multi-sourced. Final products have demand and price.

`demo_network()` builds a stylised EV + laptop network (raw materials →
components → modules → assembly) across 12 regions, modelled on public
reporting about real concentration risks (Taiwan foundry, DRC cobalt, China
rare earths and so on). The numbers are illustrative, not proprietary data.
"""
from __future__ import annotations

from dataclasses import dataclass, field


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

    def add(self, *nodes: Node) -> None:
        for n in nodes:
            self.nodes[n.id] = n

    def suppliers(self, nid: str) -> list[str]:
        return [a for a, b in self.edges if b == nid]

    def customers(self, nid: str) -> list[str]:
        return [b for a, b in self.edges if a == nid]

    def finals(self) -> list[str]:
        return [k for k, n in self.nodes.items() if n.demand > 0]

    def topo(self) -> list[str]:
        order = sorted(self.nodes, key=lambda k: -self.nodes[k].tier)   # raw (high tier) first
        return order

    def validate(self) -> None:
        for nid, n in self.nodes.items():
            for item in self.bom.get(n.item, {}):
                if not any(self.nodes[s].item == item for s in self.suppliers(nid)):
                    raise ValueError(f"{nid} needs {item} but has no qualified supplier")

    def to_json(self) -> dict:
        return {"nodes": [vars(n) for n in self.nodes.values()], "edges": self.edges, "bom": self.bom}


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
    N.validate()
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
