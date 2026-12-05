"""Слепая сверка на схемах РК: сценарии и эталонные результаты.

python -m energo_calc.tests.blind_rk <папка> пишет в папку scenarios.json, только id и уставки сценариев, и
ref/rk_N.ref.json — результаты независимого эталона tests/reference.py: свой Ньютон в кВ и МВА со СХН и пределами Q,
КЗ, потери за сутки, утяжеление, динамика. Кодом программы эталон не пользуется, только загрузкой файла сети.
Формат результатов такой же, как у файла программы, см. test_rk_blind.py.
"""

import cmath
import copy
import json
import math
import sys
from pathlib import Path

import numpy as np

from energo_calc.core.io_json import load_network

from . import reference as R

EX = Path(__file__).resolve().parents[1] / "examples"
NETS = ("rk_100", "rk_1000", "rk_2000")
KINDS = ("3", "2", "1", "11")


# ---------- сценарии ----------

def _real(net, u):
    return [b for b in net.buses if b.u_nom == u and not b.extra.get("star")]


def _safe_line(net, bus_id):
    for br in net.branches:
        if br.kind != "line" or not br.in_service or bus_id not in (br.from_bus, br.to_bus):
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
        live = {b.id for b in net.buses if adj[b.id] or any(o.in_service and b.id in (o.from_bus, o.to_bus)
                                                             for o in net.branches)}
        if live <= seen:
            return br
    raise ValueError("нет ВЛ для отключения")


def _loaded(net, lo, hi):
    p = {}
    for ld in net.loads:
        if ld.in_service and ld.p > 0 and lo <= net.bus(ld.bus).u_nom <= hi:
            p[ld.bus] = p.get(ld.bus, 0.0) + ld.p
    return max(p, key=p.get)


def scenario(net):
    sc = []
    for u in sorted({b.u_nom for b in net.buses}, reverse=True):
        bs = _real(net, u)
        if bs:
            sc += sorted({min(b.id for b in bs), max(b.id for b in bs)})
    b110 = _real(net, 110.0)[len(_real(net, 110.0)) // 2]
    line = _safe_line(net, b110.id)
    ld = next(item for item in net.loads if net.bus(item.bus).u_nom == 10.0 and item.in_service and item.p > 0)
    return {
        "sc_buses": sc, "sc_kinds": list(KINDS), "losses": {"method": "curves", "period_days": 1},
        "weighting": {"max_steps": 2, "actions": [
            {"bus": _loaded(net, 220.0, 1150.0), "dp_load": 60.0, "dq_load": 24.0},
            {"bus": _loaded(net, 6.0, 10.0), "dp_load": 1.0, "dq_load": 0.4}]},
        "dynamics": {"t_end": 0.3, "dt": 0.01, "events": [
            {"t": 0.05, "kind": "short_circuit", "target": b110.id, "params": {"r": 1.0, "x": 5.0}},
            {"t": 0.12, "kind": "clear_short", "target": b110.id, "params": {}},
            {"t": 0.12, "kind": "trip_branch", "target": line.id, "params": {}},
            {"t": 0.2, "kind": "load_step", "target": ld.id, "params": {"dp": 2.0, "dq": 0.8}}]},
    }


# ---------- свой режим ----------

class _Bus:
    def __init__(self, u, angle):
        self.u, self.angle = u, angle


class Flow:
    """Результат эталонного режима в виде, который понимают функции reference: buses[id].u, .angle."""

    def __init__(self, net, v):
        self.buses = {b.id: _Bus(abs(v[i]), math.degrees(cmath.phase(v[i]))) for i, b in enumerate(net.buses)}
        self.v = v
        self.converged = True


def power_flow(net, tol=1e-8, max_iter=40, max_switch=10):
    """Ньютон в кВ и МВА, плотный якобиан аналитически. PV при выходе Q генераторов за пределы → PQ."""
    ix = R.idx(net)
    n = len(ix)
    y = R.ybus(net)
    un = np.array([b.u_nom for b in net.buses])
    p_gen, qmin, qmax = np.zeros(n), np.zeros(n), np.zeros(n)
    has = np.zeros(n, bool)
    for g in net.generators:
        if g.in_service:
            k = ix[g.bus]
            p_gen[k] += g.p
            qmin[k] += g.q_min
            qmax[k] += g.q_max
            has[k] = True
    loads = [ld for ld in net.loads if ld.in_service]
    kind = [b.kind.upper() for b in net.buses]
    kind = ["PQ" if kd == "PV" and not has[i] else kd for i, kd in enumerate(kind)]
    vm = np.array([(b.u_set if b.u_set and kind[i] in ("PV", "SLACK") else b.u_nom) for i, b in enumerate(net.buses)])
    th = np.array([math.radians(b.angle_set) if kind[i] == "SLACK" else 0.0 for i, b in enumerate(net.buses)])
    q_fix = np.zeros(n)

    def load(vm_):
        s, ds = np.zeros(n, complex), np.zeros(n, complex)  # нагрузка МВА и её производная по |U| кВ
        for ld in loads:
            k = ix[ld.bus]
            v = vm_[k] / un[k]
            s[k] += R.load_s(ld, v)
            h = 1e-7
            ds[k] += (R.load_s(ld, v + h) - R.load_s(ld, v - h)) / (2 * h) / un[k]
        return s, ds

    for _ in range(max_switch):
        ang = [i for i in range(n) if kind[i] != "SLACK"]
        mag = [i for i in range(n) if kind[i] == "PQ"]
        for _it in range(max_iter + 1):
            v = vm * np.exp(1j * th)
            cur = y @ v
            s = v * np.conj(cur)
            sl, dsl = load(vm)
            q_spec = np.where(has, q_fix, 0.0)
            f = np.concatenate([(p_gen - sl.real - s.real)[ang], (q_spec - sl.imag - s.imag)[mag]])
            if np.max(np.abs(f)) < tol:
                break
            dth = 1j * np.diag(v) @ np.conj(np.diag(cur) - y @ np.diag(v))
            dvm = np.diag(v) @ np.conj(y @ np.diag(v / vm)) + np.diag(np.conj(cur) * v / vm)
            dvm = dvm + np.diag(dsl)
            jac = np.block([[dth[np.ix_(ang, ang)].real, dvm[np.ix_(ang, mag)].real],
                            [dth[np.ix_(mag, ang)].imag, dvm[np.ix_(mag, mag)].imag]])
            dx = np.linalg.solve(jac, f)
            th[ang] += dx[:len(ang)]
            vm[mag] += dx[len(ang):]
        else:
            raise ArithmeticError("эталонный режим не сошёлся")
        q_gen = s.imag + sl.imag
        switched = False
        for i in range(n):
            if kind[i] == "PV":
                if q_gen[i] > qmax[i] + 1e-4:
                    kind[i], q_fix[i], switched = "PQ", qmax[i], True
                elif q_gen[i] < qmin[i] - 1e-4:
                    kind[i], q_fix[i], switched = "PQ", qmin[i], True
        if not switched:
            break
    v = vm * np.exp(1j * th)
    flow = Flow(net, v)
    sl, _ = load(vm)
    q_bus = (v * np.conj(y @ v)).imag + sl.imag
    flow.gen_q = {}
    for b in net.buses:
        at = [g for g in net.generators if g.in_service and g.bus == b.id]
        spans = [max(g.q_max - g.q_min, 1e-9) for g in at]
        for g, sp in zip(at, spans):
            flow.gen_q[g.id] = float(q_bus[ix[b.id]] * sp / sum(spans))
    return flow


# ---------- результаты ----------

def results(net, scn):
    ix = R.idx(net)
    pf = power_flow(net)
    v = pf.v
    out = {"net": net.name, "pf": {"bus": {}, "branch": {}, "gen_q": {str(k): q for k, q in pf.gen_q.items()}}}
    for b in net.buses:
        out["pf"]["bus"][str(b.id)] = {"u": pf.buses[b.id].u, "angle": pf.buses[b.id].angle}
    tot = 0j
    day, w_loss = {}, 0.0
    for br in net.branches:
        if not br.in_service:
            day[str(br.id)] = 0.0
            continue
        s_f, s_t, dp = R.branch(net, br, v)
        tot += s_f + s_t
        out["pf"]["branch"][str(br.id)] = {"p_from": s_f.real, "q_from": s_f.imag, "p_to": s_t.real, "q_to": s_t.imag}
        uf, ut = abs(v[ix[br.from_bus]]), abs(v[ix[br.to_bus]])
        g = br.g * 1e-6
        const = g * uf * uf if br.kind == "trafo" else g / 2 * (uf * uf + ut * ut)
        day[str(br.id)] = 24 * (dp + const)
        w_loss += day[str(br.id)]
    out["pf"]["losses"] = {"p": tot.real, "q": tot.imag}
    w_load = 24 * sum(R.load_s(ld, abs(v[ix[ld.bus]]) / net.bus(ld.bus).u_nom).real for ld in net.loads
                      if ld.in_service)
    out["losses_day"] = {"branch": day, "w_load": w_load, "w_loss": w_loss}
    ys = R.sc_y(net)
    out["sc"] = {}
    for bid in scn["sc_buses"]:
        row = {}
        for kind in scn["sc_kinds"]:
            r = R.fault(net, ys, bid, kind)
            row[kind] = float(r["ik"])
            if kind == "3":
                z1 = r["z1"]
                ta = z1.imag / (2 * math.pi * net.f_nom * z1.real)
                row["ip3"] = math.sqrt(2) * (1 + math.exp(-0.01 / ta)) * r["ik"]
        out["sc"][str(bid)] = row
    # утяжеление: шаг 1, все шаги сходятся, k = числу шагов
    w = scn["weighting"]
    lim = copy.deepcopy(net)
    k = float(w["max_steps"])
    for a in w["actions"]:
        ld = next(item for item in lim.loads if item.bus == a["bus"] and item.in_service)
        ld.p += k * a["dp_load"]
        ld.q += k * a["dq_load"]
    wf = power_flow(lim)
    out["weighting"] = {"steps": w["max_steps"], "k": k, "bus_u": {str(b.id): wf.buses[b.id].u for b in lim.buses}}
    from energo_calc.core import Event
    d = scn["dynamics"]
    evs = [Event(e["t"], e["kind"], e["target"], e["params"]) for e in d["events"]]
    dyn = R.dynamics(net, pf, evs, d["t_end"], d["dt"])
    out["dynamics"] = {"t": dyn.pop("t"), "series": {k: v for k, v in dyn.items() if not k.endswith(":efd")}}
    return out


def main(folder: Path) -> None:
    (folder / "ref").mkdir(parents=True, exist_ok=True)
    scns = {}
    for name in NETS:
        net = load_network(EX / f"{name}.ecs.json")
        scns[name] = scenario(net)
        res = results(net, scns[name])
        res["net"] = name
        (folder / "ref" / f"{name}.ref.json").write_text(json.dumps(res), encoding="utf-8")
        print(name, "готово")
    (folder / "scenarios.json").write_text(json.dumps(scns, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
