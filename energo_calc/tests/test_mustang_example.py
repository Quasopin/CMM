"""Сверка с учебным примером ПК «МУСТАНГ»: установившийся режим и начальный момент КЗ в переходном процессе."""

import math

import pytest

from energo_calc import dynamics as D
from energo_calc.core import Event
from energo_calc.examples.mustang import REFERENCE as R, build
from energo_calc.statics import branch_admittances, solve_power_flow


@pytest.fixture(scope="module")
def pf_net():
    net = build()
    return net, solve_power_flow(net)


def _current(net, pf_or_v, k, end, idx=None):
    """Ток ветви k у конца end (0 начало, 1 конец) в кА."""
    br = net.branches[k - 1]
    yff, yft, ytf, ytt = branch_admittances(net, br)
    if idx is None:
        v = {b.id: pf_or_v.buses[b.id].u / b.u_nom * complex(math.cos(math.radians(pf_or_v.buses[b.id].angle)),
                                                              math.sin(math.radians(pf_or_v.buses[b.id].angle)))
             for b in net.buses}
    else:
        v = {bid: pf_or_v[i] for bid, i in idx.items()}
    vf, vt = v[br.from_bus], v[br.to_bus]
    i = yff * vf + yft * vt if end == 0 else ytf * vf + ytt * vt
    u = net.bus(br.from_bus if end == 0 else br.to_bus).u_nom
    return abs(i) * net.s_base / (math.sqrt(3) * u)


def test_voltages_and_generator_q(pf_net):
    net, pf = pf_net
    assert pf.converged
    for bid, u in R["u"].items():
        assert pf.buses[bid].u == pytest.approx(u, abs=0.01)
    assert pf.gen_q[1] == pytest.approx(R["q_gen"], abs=0.05)


def test_flows_currents_losses(pf_net):
    net, pf = pf_net
    for k, ref in R["flows"].items():
        sf, st = pf.branch_flows[k]
        assert [sf.real, sf.imag, st.real, st.imag] == pytest.approx(list(ref), abs=0.005)
    for k, (i_f, i_t) in R["i"].items():
        assert _current(net, pf, k, 0) == pytest.approx(i_f, abs=0.001)
        assert _current(net, pf, k, 1) == pytest.approx(i_t, abs=0.001)
    for k, dp in R["dp"].items():
        sf, st = pf.branch_flows[k]
        assert (sf + st).real == pytest.approx(dp, abs=0.001)
    assert pf.losses.real == pytest.approx(R["dp_total"], abs=0.01)


def test_fault_moment_matches_with_subtransient():
    """В МУСТАНГ в момент КЗ машина представлена E'' за x''d, система бесконечной мощности.
    Классическая модель с xd1 = x''d даёт те же U и ток Т1 в начальный момент."""
    net = build()
    net.generators[0].xd1 = net.generators[0].extra["xd2"]
    net.extra["sc"]["systems"]["9"]["sk"] = 1e7
    pf = solve_power_flow(net)
    n2 = D.with_systems(net)
    st = D.init_state(n2, pf)
    grid = D._Grid(n2, st)
    v, _ = grid.solve(st["delta"])
    assert _current(n2, v, 1, 0, grid.idx) == pytest.approx(R["dyn"]["i21_before"], abs=0.001)
    grid.apply(Event(0.2, "short_circuit", 2, {"x": 10.0}))
    v, _ = grid.solve(st["delta"])
    assert abs(v[grid.idx[2]]) * 220 == pytest.approx(R["dyn"]["u2_fault"], abs=0.05)
    assert _current(n2, v, 1, 0, grid.idx) == pytest.approx(R["dyn"]["i21_fault"], abs=0.002)


def test_transient_stays_stable():
    net = build()
    pf = solve_power_flow(net)
    ev = [Event(0.2, "short_circuit", 2, {"x": 10.0}), Event(0.28, "clear_short", 2), Event(0.28, "trip_branch", 5)]
    res = D.simulate(net, pf, ev, t_end=3.0, dt=0.01)
    assert res.stable
    assert 200 < res.series["bus:2:u"][-1] < 240
