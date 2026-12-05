"""Слепая сверка расчётов на схемах ЕЭС РК 100, 1000 и 2000 узлов, examples/rk_*.ecs.json, с независимым эталоном tests/reference.py.

В каждой сети все классы напряжения АО АЖК и опорная сеть РК: 1150, 500, 220, 110, 35, 10, 6 кВ, ЭГРЭС-1 — БШМ.
Проверяется весь путь: режим с СХН и пределами Q, перетоки и потери, баланс сети, КЗ всех видов на каждом классе
с токами ветвей, потери за сутки, утяжеление, динамика с АРВ и событиями КЗ, отключение ветви, наброс нагрузки.
Небаланс режима сравнивается с точностью расчёта 1e-6 о.е., то есть 0,0001 МВт, остальное — до 1e-7 относительных.
"""

import math
from pathlib import Path

import numpy as np
import pytest

from energo_calc import dynamics as D
from energo_calc.core import Event
from energo_calc.core.io_json import load_network
from energo_calc.losses import calc_losses
from energo_calc.shortcircuit import ScModel
from energo_calc.statics import Action, WeightingSettings, run_weighting, slack_p, solve_power_flow

from . import reference as R

EX = Path(__file__).resolve().parents[1] / "examples"
NETS = ("rk_100", "rk_1000", "rk_2000")
CLASSES = (1150.0, 500.0, 220.0, 110.0, 35.0, 10.0, 6.0)
TOL_MW = 1e-4  # точность режима по небалансу: tol 1e-6 о.е. × Sбаз 100 МВА
REL = 1e-7

_cache = {}


def case(name):
    """Сеть и её режим. Пока в файле нет всех классов, сеть ещё не собрана по схеме РК: тест пропускается."""
    if name not in _cache:
        path = EX / f"{name}.ecs.json"
        net = load_network(path) if path.exists() else None
        ok = net is not None and set(CLASSES) <= {b.u_nom for b in net.buses}
        _cache[name] = (net, solve_power_flow(net)) if ok else None
    if _cache[name] is None:
        pytest.skip(f"{name}: нет файла или в нём не все классы {CLASSES}, ждёт схему РК")
    return _cache[name]


def _real_buses(net, u):
    """Узлы класса без звёзд трёхобмоточных трансформаторов."""
    return [b for b in net.buses if b.u_nom == u and not b.extra.get("star")]


@pytest.mark.parametrize("name", NETS)
def test_all_classes_present(name):
    net, _ = case(name)
    assert set(CLASSES) <= {b.u_nom for b in net.buses}
    assert sum(b.kind == "SLACK" for b in net.buses) == 1
    assert any(ld.model == "static_char" for ld in net.loads) and any(ld.model == "const_z" for ld in net.loads)


@pytest.mark.parametrize("name", NETS)
def test_power_flow_exact(name):
    """Небаланс каждого узла по эталонной Y, по классам и в целом; заданные U; Q машин в пределах."""
    net, pf = case(name)
    assert pf.converged
    mis, s_gen = R.bus_residual(net, pf)
    ix = R.idx(net)
    for u in CLASSES:
        worst = max(abs(mis[ix[b.id]]) for b in net.buses if b.u_nom == u)
        assert worst < TOL_MW, (u, worst)
    assert np.max(np.abs(mis)) < TOL_MW
    for b in net.buses:
        if b.kind in ("PV", "SLACK") and b.u_set and any(g.bus == b.id for g in net.generators) or b.kind == "SLACK":
            if not any(abs(pf.gen_q.get(g.id, 0) - lim) < 1e-6 for g in net.generators if g.bus == b.id
                       for lim in (g.q_min, g.q_max)):
                assert pf.buses[b.id].u == pytest.approx(b.u_set, abs=1e-9), b.name
    for g in net.generators:
        assert g.q_min - 1e-6 <= pf.gen_q[g.id] <= g.q_max + 1e-6, g.id
    # баланс сети: генерация = нагрузка с СХН + потери
    u = R.voltages(net, pf)
    p_load = sum(R.load_s(ld, abs(u[ix[ld.bus]]) / net.bus(ld.bus).u_nom).real for ld in net.loads if ld.in_service)
    p_gen = slack_p(net, pf) + sum(g.p for g in net.generators if g.in_service and net.bus(g.bus).kind != "SLACK")
    assert p_gen - p_load - pf.losses.real == pytest.approx(0.0, abs=TOL_MW * 10)
    assert slack_p(net, pf) == pytest.approx(s_gen[ix[next(b.id for b in net.buses if b.kind == "SLACK")]].real,
                                             abs=TOL_MW)


@pytest.mark.parametrize("name", NETS)
def test_branch_flows_and_losses(name):
    net, pf = case(name)
    u = R.voltages(net, pf)
    total = 0j
    for br in net.branches:
        if not br.in_service:
            continue
        s_f, s_t, _ = R.branch(net, br, u)
        assert abs(pf.branch_flows[br.id][0] - s_f) < 1e-6 * max(1.0, abs(s_f)), br.id
        assert abs(pf.branch_flows[br.id][1] - s_t) < 1e-6 * max(1.0, abs(s_t)), br.id
        total += s_f + s_t
    assert abs(pf.losses - total) < 1e-6 * abs(total)


@pytest.mark.parametrize("name", NETS)
@pytest.mark.parametrize("u", CLASSES)
def test_short_circuit_every_class(name, u):
    """Iп0, Z1, Z2, Z0, ударный ток и токи всех ветвей на первом и последнем узле класса, все виды КЗ."""
    net, _ = case(name)
    m = ScModel(net)
    ys = R.sc_y(net)
    buses = _real_buses(net, u)
    for b in {buses[0].id: buses[0], buses[-1].id: buses[-1]}.values():
        for kind in ("3", "2", "1", "11"):
            r = m.fault(b.id, kind)
            ref = R.fault(net, ys, b.id, kind)
            assert r.ik == pytest.approx(ref["ik"], rel=REL, abs=1e-9), (b.name, kind)
            assert r.z1 == pytest.approx(ref["z1"], rel=REL), (b.name, kind)
            assert r.z2 == pytest.approx(ref["z2"], rel=REL), (b.name, kind)
            if ref["z0"] is None:
                assert r.z0 is None, (b.name, kind)
            else:
                assert r.z0 == pytest.approx(ref["z0"], rel=REL), (b.name, kind)
            if kind == "3":
                z1 = ref["z1"]
                ta = z1.imag / (2 * math.pi * net.f_nom * z1.real)
                assert r.ip == pytest.approx(math.sqrt(2) * (1 + math.exp(-0.01 / ta)) * ref["ik"], rel=REL)
                cur = R.fault_branch_currents(net, ref)
                for row in r.branches:
                    if row["key"].startswith("branch:"):
                        bid = int(row["key"].split(":")[1])
                        assert row["i1"] == pytest.approx(cur[bid], rel=1e-6, abs=1e-6), row["name"]


@pytest.mark.parametrize("name", NETS)
def test_losses_day(name):
    """Потери за сутки по каждой ветви и баланс сети с отпуском по фактической мощности нагрузок."""
    net, pf = case(name)
    net.extra["losses"] = {"method": "curves", "period_days": 1}
    res = calc_losses(net)
    u = R.voltages(net, pf)
    ix = R.idx(net)
    for br in net.branches:
        if not br.in_service:
            assert res.branches[br.id].total == 0.0
            continue
        _, _, dp = R.branch(net, br, u)
        assert res.branches[br.id].w_load == pytest.approx(24 * dp, rel=1e-6, abs=1e-9), br.id
        if br.kind == "trafo":
            assert res.branches[br.id].w_xx == pytest.approx(24 * br.g * 1e-6 * abs(u[ix[br.from_bus]]) ** 2,
                                                             rel=1e-6, abs=1e-9), br.id
    tot = res.total()
    p_load = sum(R.load_s(ld, abs(u[ix[ld.bus]]) / net.bus(ld.bus).u_nom).real for ld in net.loads if ld.in_service)
    assert tot.w_load == pytest.approx(24 * p_load, rel=1e-9)
    assert tot.w_loss == pytest.approx(24 * pf.losses.real, rel=1e-6)
    assert tot.unbalance == pytest.approx(0.0, abs=1e-3)


@pytest.mark.parametrize("name", NETS)
def test_weighting(name):
    """Утяжеление юга: рост нагрузки Шымкента 500 и ПС 110 кВ. Предельная сеть = исходная + k·приращения,
    режим предельной сети точный по эталону."""
    net, _ = case(name)
    def loaded(lo, hi):
        """Узел с наибольшей нагрузкой в диапазоне Uном."""
        p = {}
        for ld in net.loads:
            if ld.in_service and ld.p > 0 and lo <= net.bus(ld.bus).u_nom <= hi:
                p[ld.bus] = p.get(ld.bus, 0.0) + ld.p
        return max(p, key=p.get)
    acts = [Action(loaded(220.0, 1150.0), dp_load=60.0, dq_load=24.0), Action(loaded(6.0, 10.0), dp_load=1.0,
                                                                              dq_load=0.4)]
    res = run_weighting(net, acts, WeightingSettings(max_steps=2, trajectory=True))
    assert res.steps == 2 and res.k == pytest.approx(2.0)
    for a in acts:
        base = next(ld for ld in net.loads if ld.bus == a.bus and ld.in_service and not ld.extra.get("weighting"))
        lim = next(ld for ld in res.limit_network.loads if ld.id == base.id)
        assert lim.p == pytest.approx(base.p + res.k * a.dp_load) and lim.q == pytest.approx(base.q + res.k * a.dq_load)
    mis, _ = R.bus_residual(res.limit_network, res.result)
    assert np.max(np.abs(mis)) < TOL_MW
    assert len(res.trajectory) == 3


def _safe_line(net, bus_id):
    """ВЛ у узла, отключение которой не делит сеть."""
    for br in net.branches:
        if br.kind != "line" or bus_id not in (br.from_bus, br.to_bus):
            continue
        adj = {b.id: set() for b in net.buses}
        for o in net.branches:
            if o.in_service and o.id != br.id:
                adj[o.from_bus].add(o.to_bus)
                adj[o.to_bus].add(o.from_bus)
        seen, stack = {bus_id}, [bus_id]
        while stack:
            for j in adj[stack.pop()] - seen:
                seen.add(j)
                stack.append(j)
        if len(seen) == len(net.buses):
            return br
    raise AssertionError("нет ВЛ для отключения")


@pytest.mark.parametrize("name", NETS)
def test_dynamics_steady_state_flat(name):
    """Без возмущений режим стоит на всех классах: машины с АРВ и система в равновесии."""
    net, pf = case(name)
    res = D.simulate(net, pf, [], t_end=0.1, dt=0.01)
    for key, vals in res.series.items():
        assert max(vals) - min(vals) < 1e-6 * max(1.0, abs(vals[0])), key


@pytest.mark.parametrize("name", NETS)
def test_dynamics_events_match_reference(name):
    """КЗ на ПС 110 кВ через 1 + j5 Ом, отключение ВЛ 110 с узла КЗ, наброс нагрузки 10 кВ: все ряды как у эталона."""
    net, pf = case(name)
    b110 = _real_buses(net, 110.0)[len(_real_buses(net, 110.0)) // 2]
    line = _safe_line(net, b110.id)
    ld = next(item for item in net.loads if net.bus(item.bus).u_nom == 10.0 and item.in_service and item.p > 0)
    events = [Event(0.05, "short_circuit", b110.id, {"r": 1.0, "x": 5.0}), Event(0.12, "clear_short", b110.id),
              Event(0.12, "trip_branch", line.id), Event(0.2, "load_step", ld.id, {"dp": 2.0, "dq": 0.8})]
    res = D.simulate(net, pf, events, t_end=0.3, dt=0.01)
    ref = R.dynamics(net, pf, events, 0.3, 0.01)
    assert res.t == pytest.approx(ref["t"], abs=1e-12)
    for key, vals in ref.items():
        if key != "t":
            assert res.series[key] == pytest.approx(vals, rel=1e-8, abs=1e-8), key
