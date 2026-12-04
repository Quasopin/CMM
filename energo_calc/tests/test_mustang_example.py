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


_EVENTS = [Event(0.2, "short_circuit", 2, {"x": 10.0}), Event(0.28, "clear_short", 2), Event(0.28, "trip_branch", 5)]


def _at(res, t, last=True):
    ids = [j for j, x in enumerate(res.t) if abs(x - t) < 1e-9]
    return ids[-1 if last else 0]


@pytest.fixture(scope="module")
def transient():
    """Полная модель машины с АРВ, как в примере: E'' за x''d, затухание по T''d0 и T''q0, АРВ."""
    net = build()
    pf = solve_power_flow(net)
    return D.simulate(net, pf, _EVENTS, t_end=3.0, dt=0.01, branches=[1])


def test_fault_moment(transient):
    u, i = transient.series["bus:2:u"], transient.series["branch:1:i"]
    assert u[_at(transient, 0.2, False)] == pytest.approx(R["dyn"]["u2_before"], abs=0.01)
    assert i[_at(transient, 0.2, False)] == pytest.approx(R["dyn"]["i21_before"], abs=0.001)
    assert u[_at(transient, 0.2)] == pytest.approx(R["dyn"]["u2_fault"], abs=0.05)
    assert i[_at(transient, 0.2)] == pytest.approx(R["dyn"]["i21_fault"], abs=0.002)


def test_fault_decay(transient):
    """Затухание сверхпереходной составляющей за время КЗ, таблица рис. 13 пособия."""
    u, i = transient.series["bus:2:u"], transient.series["branch:1:i"]
    for t, u_ref, i_ref in R["dyn"]["table"]:
        assert u[_at(transient, t)] == pytest.approx(u_ref, abs=0.3)
        assert i[_at(transient, t)] == pytest.approx(i_ref, abs=0.015)


def test_swing_after_clearing(transient):
    """Качания после отключения по рис. 14: ток около 0,25 кА в минимуме около 0,9 с, устойчиво."""
    assert transient.stable
    i, t = transient.series["branch:1:i"], transient.t
    j0 = _at(transient, 0.28)
    jmin = min(range(j0, len(t)), key=lambda j: i[j])
    assert 0.7 < t[jmin] < 1.0 and 0.15 < i[jmin] < 0.35
    assert 220 < transient.series["bus:2:u"][-1] < 232


def test_classic_model_still_available():
    net = build()
    net.generators[0].model = "classic"
    pf = solve_power_flow(net)
    res = D.simulate(net, pf, _EVENTS, t_end=1.0, dt=0.01, branches=[1])
    assert res.series["branch:1:i"][_at(res, 0.2)] == pytest.approx(1.307, abs=0.01)  # E' за x'd без затухания
