import numpy as np
import pytest

from nexusrisk.cascade import POLICIES, Shocks, Simulator, bullwhip, outage, simulate, simulate_reference, simulated_tts
from nexusrisk.lp import AggregateLP, baseline, performance_impact, solve, solve_dynamic, time_to_survive
from nexusrisk.montecarlo import plan_uniform, risk_profile, run_losses, sample_shocks, var_cvar
from nexusrisk.network import compile_network, demo_network, synthetic_network

NET = demo_network()
SIM = Simulator(NET)
A = SIM.A


def test_baseline_meets_demand_within_capacity():
    b = SIM.base
    assert np.allclose(b.rate[A.finals], A.demand[A.finals])
    assert (b.rate <= A.cap + 1e-9).all()
    # every buffer is supplied exactly its BOM need
    inflow = np.bincount(A.e_buf, weights=b.flow, minlength=A.B)
    assert np.allclose(inflow, A.b_q * b.rate[A.b_node])
    assert solve(NET, 60)["lost"] < 1.0


@pytest.mark.parametrize("policy", POLICIES)
def test_no_shock_is_a_steady_state(policy):
    r = SIM.run(Shocks.fixed(A, np.ones((A.N, 120))), policy=policy)
    assert r["lost"][0] == 0.0


@pytest.mark.parametrize("policy", POLICIES)
def test_vectorised_simulator_matches_reference(policy):
    for regions, nodes in ((["Taiwan"], []), ([], ["CO-CD", "MEM-KR"]), (["Korea", "China"], [])):
        m = outage(A, 90, nodes=nodes, regions=regions, start=3, duration=60, severity=0.9)
        v = simulate(A, m, policy=policy, sim=SIM)["lost"]
        ref = simulate_reference(NET, m, policy=policy)["lost"]
        assert v == pytest.approx(ref, rel=1e-9, abs=1e-6)


def test_batched_scenarios_equal_single_runs():
    sh = sample_shocks(A, 40, 90, seed=4)
    batch = SIM.run(sh)["lost"]
    single = [SIM.run(sh.take([i]))["lost"][0] for i in range(0, 40, 7)]
    assert np.allclose(batch[::7], single)


@pytest.mark.parametrize("regions,nodes", [(["Taiwan"], []), (["China"], []), ([], ["CO-CD"]), (["Korea"], ["WF-JP"])])
def test_time_indexed_lp_bounds_every_policy(regions, nodes):
    m = outage(A, 90, nodes=nodes, regions=regions, start=5, duration=60)
    lp = solve_dynamic(A, m, SIM.base)["lost"]
    for pol in POLICIES:
        assert lp <= simulate(A, m, policy=pol, sim=SIM)["lost"] + 1e-6 * max(1.0, lp)


def test_time_indexed_lp_has_no_loss_without_a_shock():
    assert solve_dynamic(A, np.ones((A.N, 60)), SIM.base)["lost"] < 1.0


def test_single_source_cobalt_is_critical_but_buffered():
    tts = time_to_survive(NET, "CO-CD")
    assert 0 < tts < 365
    assert performance_impact(NET, "CO-CD", tts + 30) > 0
    assert simulated_tts(SIM, A.ids.index("CO-CD")) <= tts      # coordination can only shorten survival


def test_redundant_node_has_infinite_tts():
    assert time_to_survive(NET, "RE-AU") == float("inf")


def test_aggregate_lp_reuse_matches_fresh_build():
    lp = AggregateLP(NET)
    i = A.ids.index("FAB-TW")
    assert lp.solve(120, {i: 1.0})["lost"] == pytest.approx(solve(NET, 120, {"FAB-TW": 1.0})["lost"])


def test_var_cvar_exact():
    x = np.arange(1, 101, dtype=float)          # 1..100
    var, cvar = var_cvar(x, 0.95)
    assert var == 95 and cvar == pytest.approx(np.mean([96, 97, 98, 99, 100]))
    assert var_cvar(np.r_[np.zeros(97), 10, 20, 30]) == (0.0, pytest.approx(12.0))   # worst 5: 0, 0, 10, 20, 30


def test_monte_carlo_is_reproducible_and_ordered():
    a = risk_profile(NET, sample_shocks(NET, 200, 90, seed=3), sim=SIM, ci=False)
    b = risk_profile(NET, sample_shocks(NET, 200, 90, seed=3), sim=SIM, ci=False)
    assert a["losses"] == b["losses"]
    assert a["cvar95"] >= a["var95"] >= 0


def test_more_stock_never_hurts_on_average():
    sh = sample_shocks(A, 300, 120, seed=8)
    base = run_losses(SIM, sh)
    more = run_losses(SIM, sh, extra_inv=plan_uniform(SIM, 2e6)["extra"])
    assert more.mean() <= base.mean() + 1e-6


def test_bullwhip_grows_upstream():
    bw = bullwhip(NET, sim=SIM)["by_tier"]
    assert bw[4] > bw[2] > 1


def test_synthetic_network_is_feasible():
    net = synthetic_network(products=3, tiers=4, items_per_tier=5, seed=2)
    Asyn = compile_network(net)
    b = baseline(Asyn)
    assert (b.rate <= Asyn.cap * 0.9 + 1e-9).all()
    sim = Simulator(Asyn, b)
    assert sim.run(Shocks.fixed(Asyn, np.ones((Asyn.N, 60))))["lost"][0] == 0.0
