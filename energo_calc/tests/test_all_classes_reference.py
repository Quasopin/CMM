"""Сверка расчётов с независимым эталоном на всех классах напряжения схемы АО АЖК: 1150, 500, 220, 110, 35, 10, 6 кВ.

Эталон считается здесь же в именованных единицах: кВ, Ом, См, МВА, кА, с идеальными трансформаторами Kт = Uвн/Uнн,
без перевода в о.е. и без кода программы, только numpy. Программа считает в о.е. на базе Uном узла. Совпадение
двух разных путей до 1e-7 и точнее значит, что расчёт верен на каждом классе и на сети в целом.
Сеть: energo_calc/examples/all_classes.py.
"""

import cmath
import math

import numpy as np
import pytest

from energo_calc import dynamics as D
from energo_calc.core import Event
from energo_calc.examples.all_classes import CLASSES, SYSTEM_SK, SYSTEM_X_R, build
from energo_calc.losses import calc_losses
from energo_calc.losses.calc import branch_class
from energo_calc.shortcircuit import ScModel
from energo_calc.statics import slack_p, solve_power_flow

C = 1.1  # ГОСТ Р 52735, Uном выше 1 кВ
A = cmath.rect(1, 2 * math.pi / 3)
REL = 1e-7


# ---------- эталон в именованных единицах ----------

def _idx(net):
    return {b.id: i for i, b in enumerate(net.buses)}


def ref_ybus(net, shunts=True, tripped=()):
    """Y в См по фазным напряжениям в кВ: I кА = Y·U. Трансформатор: z со стороны ВН, затем идеальный Kт."""
    idx = _idx(net)
    y = np.zeros((len(idx), len(idx)), complex)
    for br in net.branches:
        if not br.in_service or br.id in tripped:
            continue
        f, t = idx[br.from_bus], idx[br.to_bus]
        ys = 1 / complex(br.r, br.x)
        if br.kind == "trafo":
            k = br.ratio
            y[f, f] += ys + (complex(br.g, -br.b) * 1e-6 if shunts else 0)
            y[f, t] -= k * ys
            y[t, f] -= k * ys
            y[t, t] += k * k * ys
        else:
            ysh = complex(br.g, br.b) * 1e-6 if shunts else 0
            y[f, f] += ys + ysh / 2
            y[t, t] += ys + ysh / 2
            y[f, t] -= ys
            y[t, f] -= ys
    return y


def ref_power_flow(net):
    """Ньютон в кВ и градусах с якобианом конечными разностями. Возвращает комплексные U, кВ."""
    idx = _idx(net)
    y = ref_ybus(net)
    for ld in net.loads:
        if ld.model == "const_z":
            y[idx[ld.bus], idx[ld.bus]] += complex(ld.p, -ld.q) / net.bus(ld.bus).u_nom ** 2
    n = len(idx)
    p_sp, q_sp = np.zeros(n), np.zeros(n)
    for g in net.generators:
        p_sp[idx[g.bus]] += g.p
    for ld in net.loads:
        if ld.model != "const_z":
            p_sp[idx[ld.bus]] -= ld.p
            q_sp[idx[ld.bus]] -= ld.q
    kind = [b.kind for b in net.buses]
    ang = [i for i in range(n) if kind[i] != "SLACK"]
    mag = [i for i in range(n) if kind[i] == "PQ"]
    u = np.array([b.u_set or b.u_nom for b in net.buses], float)
    th = np.zeros(n)

    def mis(x):
        uu, tt = u.copy(), th.copy()
        tt[ang] = x[:len(ang)]
        uu[mag] = x[len(ang):]
        v = uu * np.exp(1j * np.radians(tt))
        s = v * np.conj(y @ v)
        return np.concatenate([p_sp[ang] - s.real[ang], q_sp[mag] - s.imag[mag]]), v

    x = np.concatenate([th[ang], u[mag]])
    for _ in range(50):
        f0, v = mis(x)
        if np.max(np.abs(f0)) < 1e-9:
            return v, y
        jac = np.empty((len(x), len(x)))
        for j in range(len(x)):
            dx = np.zeros(len(x))
            dx[j] = 1e-6
            jac[:, j] = (mis(x + dx)[0] - mis(x - dx)[0]) / 2e-6
        x = x - np.linalg.solve(jac, f0)
    raise AssertionError("эталонный режим не сошёлся")


def ref_branch(net, br, v, idx):
    """S начала и конца, МВА, и нагрузочные потери в продольном сопротивлении, МВт."""
    f, t = idx[br.from_bus], idx[br.to_bus]
    ys = 1 / complex(br.r, br.x)
    k = br.ratio if br.kind == "trafo" else 1.0
    i_ser = ys * (v[f] - k * v[t])
    if br.kind == "trafo":
        i_f = i_ser + complex(br.g, -br.b) * 1e-6 * v[f]
        i_t = -k * i_ser
    else:
        ysh = complex(br.g, br.b) * 1e-6 / 2
        i_f = i_ser + ysh * v[f]
        i_t = -i_ser + ysh * v[t]
    return v[f] * np.conj(i_f), v[t] * np.conj(i_t), abs(v[f] - k * v[t]) ** 2 * ys.real


def _xr_gen(s_nom):
    return 20.0 if s_nom >= 100 else 1 / 0.07  # ГОСТ Р 52735: Rг = 0,05·X''d при Sном от 100 МВА, иначе 0,07


def ref_sc_y(net):
    """Y прямой и нулевой последовательностей в См для КЗ: без шунтов и нагрузок, с источниками."""
    idx = _idx(net)
    y1 = ref_ybus(net, shunts=False)
    y0 = np.zeros_like(y1)
    conn = {int(k): v["conn"] for k, v in net.extra["sc"]["branches"].items()}
    for br in net.branches:
        f, t = idx[br.from_bus], idx[br.to_bus]
        if br.kind == "line":
            ys = 1 / complex(br.r, 3 * br.x)
            y0[[f, t], [f, t]] += ys
            y0[f, t] -= ys
            y0[t, f] -= ys
        elif conn[br.id] == "YNa":
            ys, k = 1 / complex(br.r, br.x), br.ratio
            y0[f, f] += ys
            y0[t, t] += k * k * ys
            y0[f, t] -= k * ys
            y0[t, f] -= k * ys
        elif conn[br.id].startswith("YNd"):
            y0[f, f] += 1 / complex(br.r, br.x)
    zs = C * 1150.0 ** 2 / SYSTEM_SK * complex(1, SYSTEM_X_R) / math.hypot(1, SYSTEM_X_R)
    y1[idx[1], idx[1]] += 1 / zs
    y0[idx[1], idx[1]] += 1 / zs
    for g in net.generators:
        x = g.extra["xd2"] * net.bus(g.bus).u_nom ** 2 / g.s_nom
        y1[idx[g.bus], idx[g.bus]] += 1 / complex(x / _xr_gen(g.s_nom), x)
    return y1, y0


def _component(y, k):
    """Узлы, связанные с узлом k в схеме: для нулевой последовательности отделяет сети с изолированной нейтралью."""
    seen, stack = {k}, [k]
    while stack:
        i = stack.pop()
        for j in np.nonzero(np.abs(y[i]) > 0)[0]:
            if j not in seen:
                seen.add(int(j))
                stack.append(int(j))
    return sorted(seen)


def ref_zkk(y, k):
    """Z места КЗ, Ом; None, если в связанной части нет пути на землю: сумма строк Y равна нулю."""
    comp = _component(y, k)
    sub = y[np.ix_(comp, comp)]
    if np.max(np.abs(sub.sum(axis=1))) < 1e-12 * np.max(np.abs(sub)):
        return None
    e = np.zeros(len(comp), complex)
    e[comp.index(k)] = 1
    return np.linalg.solve(sub, e)[comp.index(k)]


def ref_fault(net, bus_id, kind):
    """Iп0 по ГОСТ Р 52735 через симметричные составляющие, кА, и Z1 места КЗ, Ом."""
    idx = _idx(net)
    k = idx[bus_id]
    u = net.bus(bus_id).u_nom
    e = C * u / math.sqrt(3)
    y1, y0 = ref_sc_y(net)
    z1 = ref_zkk(y1, k)
    z2 = z1
    z0 = ref_zkk(y0, k)
    if kind == "3":
        i1, i2, i0 = e / z1, 0, 0
    elif kind == "2":
        i1 = e / (z1 + z2)
        i2, i0 = -i1, 0
    elif kind == "1":
        i1 = i2 = i0 = e / (z1 + z2 + z0)
    else:
        i1 = e / (z1 + z2 * z0 / (z2 + z0))
        i2, i0 = -i1 * z0 / (z2 + z0), -i1 * z2 / (z2 + z0)
    ia, ib, ic = i0 + i1 + i2, i0 + A * A * i1 + A * i2, i0 + A * i1 + A * A * i2
    ik = {"3": abs(ia), "2": abs(ib), "1": abs(3 * i0), "11": max(abs(ib), abs(ic))}[kind]
    return ik, z1, z0, e / z1


# ---------- расчёт программы ----------

@pytest.fixture(scope="module")
def case():
    net = build()
    pf = solve_power_flow(net)
    v_ref, _ = ref_power_flow(net)
    return net, pf, v_ref


def _buses_of(net, u):
    return [b for b in net.buses if b.u_nom == u]


def test_every_class_present():
    net = build()
    assert sorted({b.u_nom for b in net.buses}, reverse=True) == list(CLASSES)
    assert {branch_class(net, br) for br in net.branches} >= set(CLASSES)
    assert {net.bus(ld.bus).u_nom for ld in net.loads} >= {500.0, 220.0, 110.0, 35.0, 10.0, 6.0}


@pytest.mark.parametrize("u", CLASSES)
def test_power_flow_by_class(case, u):
    net, pf, v_ref = case
    assert pf.converged
    idx = _idx(net)
    for b in _buses_of(net, u):
        vr = v_ref[idx[b.id]]
        assert pf.buses[b.id].u == pytest.approx(abs(vr), rel=REL, abs=1e-9), b.name
        assert pf.buses[b.id].angle == pytest.approx(math.degrees(cmath.phase(vr)), abs=1e-6), b.name
    for br in net.branches:
        if branch_class(net, br) != u:
            continue
        s_f, s_t, _ = ref_branch(net, br, v_ref, idx)
        assert abs(pf.branch_flows[br.id][0] - s_f) < 1e-5, br.extra["name"]
        assert abs(pf.branch_flows[br.id][1] - s_t) < 1e-5, br.extra["name"]


def test_power_flow_network_balance(case):
    """Сумма по сети: генерация = нагрузка + потери, Q генераторов в пределах, напряжения PV и БУ заданы."""
    net, pf, v_ref = case
    idx = _idx(net)
    p_load = sum(ld.p * (pf.buses[ld.bus].u / net.bus(ld.bus).u_nom) ** 2 if ld.model == "const_z" else ld.p
                 for ld in net.loads)
    p_gen = slack_p(net, pf) + sum(g.p for g in net.generators)
    assert p_gen - p_load - pf.losses.real == pytest.approx(0.0, abs=1e-6)
    ref_losses = sum(sum(ref_branch(net, br, v_ref, idx)[:2]) for br in net.branches)
    assert abs(pf.losses - ref_losses) < 1e-5
    for g in net.generators:
        assert g.q_min < pf.gen_q[g.id] < g.q_max
    for b in net.buses:
        if b.kind in ("PV", "SLACK"):
            assert pf.buses[b.id].u == pytest.approx(b.u_set, abs=1e-9)


def _sc_kinds(u):
    return ("3", "2", "1", "11") if u >= 110 else ("3", "2")  # 35, 10, 6 кВ: изолированная нейтраль


@pytest.mark.parametrize("u", CLASSES)
def test_short_circuit_by_class(u):
    net = build()
    m = ScModel(net)
    idx = _idx(net)
    for b in _buses_of(net, u):
        for kind in _sc_kinds(u):
            r = m.fault(b.id, kind)
            ik, z1, z0, i3 = ref_fault(net, b.id, kind)
            assert r.ik == pytest.approx(ik, rel=REL), (b.name, kind)
            assert r.z1 == pytest.approx(z1, rel=REL), (b.name, kind)
            if kind == "3":
                ta = z1.imag / (2 * math.pi * 50 * z1.real)
                assert r.ta == pytest.approx(ta, rel=REL)
                assert r.ip == pytest.approx(math.sqrt(2) * (1 + math.exp(-0.01 / ta)) * ik, rel=REL)
                # токи ветвей со стороны начала: ΔU = −Z·Iк, I = y·(ΔUн − Kт·ΔUк)
                y1, _ = ref_sc_y(net)
                col = np.linalg.solve(y1, np.eye(len(idx))[:, idx[b.id]])
                du = -col * i3
                cur = {f"branch:{br.id}": abs((du[idx[br.from_bus]] - (br.ratio if br.kind == "trafo" else 1)
                                               * du[idx[br.to_bus]]) / complex(br.r, br.x)) for br in net.branches}
                for row in r.branches:
                    if row["key"] in cur:
                        assert row["i1"] == pytest.approx(cur[row["key"]], rel=1e-6, abs=1e-6), row["name"]
            if kind in ("1", "11"):
                assert r.z0 == pytest.approx(z0, rel=REL)


@pytest.mark.parametrize("u", (35.0, 10.0, 6.0))
def test_isolated_neutral_no_single_phase_current(u):
    net = build()
    m = ScModel(net)
    for b in _buses_of(net, u):
        r = m.fault(b.id, "1")
        assert r.ik == 0.0 and r.z0 is None


def test_losses_by_class_and_total(case):
    """Потери за сутки по классам и баланс сети: отпуск по фактической мощности, в том числе нагрузки const_z."""
    net, pf, v_ref = case
    net.extra["losses"] = {"method": "curves", "period_days": 1}
    res = calc_losses(net)
    idx = _idx(net)
    by_class = {u: 0.0 for u in CLASSES}
    for br in net.branches:
        _, _, dp = ref_branch(net, br, v_ref, idx)
        uf = abs(v_ref[idx[br.from_bus]])
        dp_xx = br.g * 1e-6 * uf * uf if br.kind == "trafo" else 0.0
        assert res.branches[br.id].w_load == pytest.approx(24 * dp, rel=1e-6), br.extra["name"]
        assert res.branches[br.id].w_xx == pytest.approx(24 * dp_xx, rel=1e-6, abs=1e-9), br.extra["name"]
        by_class[branch_class(net, br)] += res.branches[br.id].total
    for u in CLASSES:
        assert by_class[u] > 0, u
    tot = res.total()
    p_load = sum(ld.p * abs(v_ref[idx[ld.bus]] / net.bus(ld.bus).u_nom) ** 2 if ld.model == "const_z" else ld.p
                 for ld in net.loads)
    assert tot.w_load == pytest.approx(24 * p_load, rel=1e-9)
    assert tot.w_loss == pytest.approx(24 * pf.losses.real, rel=1e-6)
    assert tot.unbalance == pytest.approx(0.0, abs=1e-6)


# ---------- динамика: свой RK4 по эталонной Y ----------

def ref_dynamics(net, pf, events, t_end, dt):
    sb, ws = net.s_base, 2 * math.pi * net.f_nom
    idx = _idx(net)
    un = np.array([b.u_nom for b in net.buses])
    to_pu = np.outer(un, un) / sb
    v = np.array([cmath.rect(pf.buses[b.id].u / b.u_nom, math.radians(pf.buses[b.id].angle)) for b in net.buses])
    y_net = ref_ybus(net) * to_pu
    s_bus = v * np.conj(y_net @ v)
    y_load = np.zeros(len(v), complex)
    for ld in net.loads:
        k = idx[ld.bus]
        s = complex(ld.p, ld.q) / sb
        y_load[k] += np.conj(s) if ld.model == "const_z" else np.conj(s) / abs(v[k]) ** 2
    s_bus = s_bus + np.conj(y_load) * np.abs(v) ** 2
    mach = [(g.id, idx[g.bus], g.xd1 * sb / g.s_nom, 2 * g.h * g.s_nom / sb, g.d * g.s_nom / sb)
            for g in net.generators]
    mach.append((-1, idx[1], sb / SYSTEM_SK, 2 * D.SYSTEM_H * SYSTEM_SK / sb, 0.0))
    e, pm = {}, {}
    for gid, k, x, _, _ in mach:
        cur = np.conj(s_bus[k] / v[k])
        e[gid] = abs(v[k] + 1j * x * cur)
        pm[gid] = s_bus[k].real
    delta = {gid: cmath.phase(v[k] + 1j * x * np.conj(s_bus[k] / v[k])) for gid, k, x, _, _ in mach}
    omega = {gid: 1.0 for gid, *_ in mach}
    state = {"fault": {}, "tripped": set()}

    def yaug():
        y = ref_ybus(net, tripped=state["tripped"]) * to_pu + np.diag(y_load)
        for gid, k, x, _, _ in mach:
            y[k, k] += 1 / (1j * x)
        for k, yf in state["fault"].items():
            y[k, k] += yf
        return y

    ya = yaug()

    def solve(d):
        inj = np.zeros(len(v), complex)
        for gid, k, x, _, _ in mach:
            inj[k] += cmath.rect(e[gid], d[gid]) / (1j * x)
        vv = np.linalg.solve(ya, inj)
        pe = {gid: (cmath.rect(e[gid], d[gid]) * np.conj((cmath.rect(e[gid], d[gid]) - vv[k]) / (1j * x))).real
              for gid, k, x, _, _ in mach}
        return vv, pe

    def deriv(d, w):
        _, pe = solve(d)
        return ({gid: ws * (w[gid] - 1) for gid, *_ in mach},
                {gid: (pm[gid] - pe[gid] - dmp * (w[gid] - 1)) / mm for gid, _, _, mm, dmp in mach})

    out = {"t": []}

    def record(t):
        vv, pe = solve(delta)
        out["t"].append(t)
        for gid, *_ in mach:
            if gid > 0:
                for key, val in (("delta", math.degrees(delta[gid])), ("omega", omega[gid]), ("pe", pe[gid] * sb)):
                    out.setdefault(f"gen:{gid}:{key}", []).append(val)
        for b in net.buses:
            out.setdefault(f"bus:{b.id}:u", []).append(abs(vv[idx[b.id]]) * b.u_nom)

    steps = round(t_end / dt)
    at = {}
    for ev in events:
        at.setdefault(round(ev.t / dt), []).append(ev)
    record(0.0)
    for n in range(steps + 1):
        if n in at:
            for ev in at[n]:
                k = idx.get(ev.target)
                if ev.kind == "short_circuit":
                    state["fault"][k] = 1 / complex(ev.params["r"], ev.params["x"]) * un[k] ** 2 / sb
                elif ev.kind == "clear_short":
                    state["fault"].pop(k, None)
                elif ev.kind == "trip_branch":
                    state["tripped"].add(ev.target)
            ya = yaug()
            record(n * dt)
        if n == steps:
            break
        k1 = deriv(delta, omega)
        st = [None] * 4
        st[0] = k1
        for j, c in ((1, 0.5), (2, 0.5), (3, 1.0)):
            prev = st[j - 1]
            st[j] = deriv({i: delta[i] + c * dt * prev[0][i] for i in delta},
                          {i: omega[i] + c * dt * prev[1][i] for i in omega})
        for i in delta:
            delta[i] += dt / 6 * (st[0][0][i] + 2 * st[1][0][i] + 2 * st[2][0][i] + st[3][0][i])
            omega[i] += dt / 6 * (st[0][1][i] + 2 * st[1][1][i] + 2 * st[2][1][i] + st[3][1][i])
        record((n + 1) * dt)
    return out


def test_dynamics_steady_state_is_flat(case):
    """Без возмущений режим стоит: P эл = P турбины у всех машин, на всех классах напряжение не меняется."""
    net, pf, _ = case
    res = D.simulate(net, pf, [], t_end=0.5, dt=0.01)
    for key, vals in res.series.items():
        assert max(vals) - min(vals) < 1e-7, key
    for b in net.buses:
        assert res.series[f"bus:{b.id}:u"][0] == pytest.approx(pf.buses[b.id].u, rel=1e-9)


def test_dynamics_fault_matches_reference(case):
    """КЗ 110 кВ через 0,5 + j3 Ом, отключение одной цепи ВЛ 110 через 0,1 с: все ряды совпадают с эталоном."""
    net, pf, _ = case
    events = [Event(0.1, "short_circuit", 7, {"r": 0.5, "x": 3.0}), Event(0.2, "clear_short", 7),
              Event(0.2, "trip_branch", 6)]
    res = D.simulate(net, pf, events, t_end=1.0, dt=0.01)
    ref = ref_dynamics(net, pf, events, 1.0, 0.01)
    assert res.t == pytest.approx(ref["t"], abs=1e-12)
    for key, vals in ref.items():
        if key == "t":
            continue
        assert res.series[key] == pytest.approx(vals, rel=1e-8, abs=1e-8), key
    assert res.stable
