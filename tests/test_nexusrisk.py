import numpy as np

from nexusrisk.cascade import simulate
from nexusrisk.lp import performance_impact, solve, time_to_survive
from nexusrisk.montecarlo import risk_profile, sample_scenarios
from nexusrisk.network import demo_network

NET = demo_network()


def test_baseline_meets_demand():
    assert solve(NET, 60)["lost"] < 1.0


def test_single_source_cobalt_is_critical_but_buffered():
    tts = time_to_survive(NET, "CO-CD")
    assert 0 < tts < 180                 # inventories buy time, then the EV + laptop lines starve
    assert performance_impact(NET, "CO-CD", 60) > 0


def test_redundant_node_has_infinite_tts():
    # Australia rare earth is a minor second source; losing it is absorbed by China
    assert time_to_survive(NET, "RE-AU") == float("inf")


def test_lp_is_an_upper_bound_on_simulated_performance():
    days = 60
    mult = {k: np.ones(days) for k in NET.nodes}
    mult["FAB-TW"][:] = 0.0
    sim_lost = simulate(NET, mult, days)["lost"]
    lp_lost = performance_impact(NET, "FAB-TW", days)
    assert sim_lost >= lp_lost - 1e-6 * max(1.0, lp_lost)


def test_rerouting_never_hurts():
    days = 60
    mult = {k: np.ones(days) for k in NET.nodes}
    for k, n in NET.nodes.items():
        if n.region == "Korea":
            mult[k][10:40] = 0.0
    assert simulate(NET, mult, days, reroute=True)["lost"] <= simulate(NET, mult, days, reroute=False)["lost"] + 1e-6


def test_monte_carlo_is_reproducible():
    a = risk_profile(NET, sample_scenarios(NET, 20, 90, seed=3), 90)
    b = risk_profile(NET, sample_scenarios(NET, 20, 90, seed=3), 90)
    assert a["losses"] == b["losses"] and a["cvar95"] >= a["var95"] >= 0
