"""Независимый эталон расчётов для сверочных тестов: только numpy, в именованных единицах, без кода statics,
shortcircuit, losses и dynamics.

Сеть: U кВ междуфазное, Y См, S = U·(Y·U)* в МВА. Трансформатор: z со стороны начала ветви, затем идеальный
трансформатор Kт = Uнач/Uкон, шунт g − jb у начала. ЛЭП: П-схема, g + jb пополам по концам.
Нагрузки: постоянная мощность, постоянное сопротивление, СХН из справочника db: P = P0·(a0 + a1·U + a2·U²),
U = U/Uном, ниже u_min — постоянное сопротивление. КЗ по ГОСТ Р 52735: эквивалентный источник c·Uном/√3,
симметричные составляющие, плотные матрицы. Динамика: свой RK4 по эталонной Y, машины классические и полные
с E'' за x''d и АРВ.
"""

import cmath
import math

import numpy as np

from energo_calc.db.dynamics_data import _LOAD

C = 1.1  # ГОСТ Р 52735, Uном выше 1 кВ
A = cmath.rect(1, 2 * math.pi / 3)
SCHN = {"1": dict(_LOAD[0][2]), "2": dict(_LOAD[1][2])}  # типовые СХН 1 и 2 справочника


def idx(net):
    return {b.id: i for i, b in enumerate(net.buses)}


def ybus(net, shunts=True, tripped=()):
    """Y сети в См без нагрузок и машин."""
    ix = idx(net)
    y = np.zeros((len(ix), len(ix)), complex)
    for br in net.branches:
        if not br.in_service or br.id in tripped:
            continue
        f, t = ix[br.from_bus], ix[br.to_bus]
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


def load_s(ld, v):
    """Фактическая мощность нагрузки, МВА, при v = U/Uном."""
    if ld.model == "const_z":
        return complex(ld.p, ld.q) * v * v
    if ld.model == "static_char":
        ex = ld.extra
        c = {k: ex[k] for k in ("a0", "a1", "a2", "b0", "b1", "b2") if k in ex}
        if len(c) < 6:
            c = SCHN.get(str(ex.get("schn", "")).strip())
        if c:
            um = float(ex.get("u_min", c.get("u_min", 0.7)))
            w = max(v, um)
            kp = c["a0"] + c["a1"] * w + c["a2"] * w * w
            kq = c["b0"] + c["b1"] * w + c["b2"] * w * w
            r = (v / um) ** 2 if v < um else 1.0
            return complex(ld.p * kp, ld.q * kq) * r
    return complex(ld.p, ld.q)


def voltages(net, pf):
    """Комплексные U узлов в кВ из результата программы."""
    return np.array([cmath.rect(pf.buses[b.id].u, math.radians(pf.buses[b.id].angle)) for b in net.buses])


def bus_residual(net, pf):
    """Небаланс мощности узлов, МВА, по эталонной Y и напряжениям программы. В БУ P и Q, в PV Q не контролируются.
    Возвращает небалансы и мощность генерации узлов."""
    ix = idx(net)
    u = voltages(net, pf)
    s_net = u * np.conj(ybus(net) @ u)
    s_load = np.zeros(len(u), complex)
    for ld in net.loads:
        if ld.in_service:
            b = net.bus(ld.bus)
            s_load[ix[ld.bus]] += load_s(ld, abs(u[ix[ld.bus]]) / b.u_nom)
    s_gen = s_net + s_load
    mis = np.zeros(len(u), complex)
    p_set = np.zeros(len(u))
    for g in net.generators:
        if g.in_service:
            p_set[ix[g.bus]] += g.p
    for b in net.buses:
        i = ix[b.id]
        kind = b.kind.upper()
        has_gen = any(g.in_service and g.bus == b.id for g in net.generators)
        if kind == "SLACK":
            continue
        dp = p_set[i] - s_gen[i].real
        dq = 0.0 if (kind == "PV" and has_gen) else -s_gen[i].imag
        mis[i] = complex(dp, dq)
    return mis, s_gen


def branch(net, br, u):
    """S начала и конца ветви, МВА, и нагрузочные потери в продольном сопротивлении, МВт. u — кВ по индексу узла."""
    ix = idx(net)
    f, t = ix[br.from_bus], ix[br.to_bus]
    ys = 1 / complex(br.r, br.x)
    k = br.ratio if br.kind == "trafo" else 1.0
    i_ser = ys * (u[f] - k * u[t])
    if br.kind == "trafo":
        i_f = i_ser + complex(br.g, -br.b) * 1e-6 * u[f]
        i_t = -k * i_ser
    else:
        ysh = complex(br.g, br.b) * 1e-6 / 2
        i_f = i_ser + ysh * u[f]
        i_t = -i_ser + ysh * u[t]
    return u[f] * np.conj(i_f), u[t] * np.conj(i_t), abs(u[f] - k * u[t]) ** 2 * ys.real


# ---------- КЗ ----------

def _grounded(conn):
    """Заземлены ли нейтрали начала и конца: YN и автотрансформатор a — да, Y и D — нет."""
    s = conn.strip().lower().rstrip("0123456789")
    out = []
    for _ in range(2):
        for p in ("yn", "y", "d", "a"):
            if s.startswith(p):
                out.append(p in ("yn", "a"))
                s = s[len(p):]
                break
        else:
            out.append(False)
    return out


def _xr_gen(s_nom):
    return 20.0 if s_nom >= 100 else 1 / 0.07  # ГОСТ Р 52735: Rг = 0,05·X''d при Sном от 100 МВА, иначе 0,07


def sc_y(net, c=C, sk_default=10000.0, x0_x1_line=3.0):
    """Y прямой, обратной и нулевой последовательностей в См: без шунтов и нагрузок, с источниками."""
    ix = idx(net)
    sc = net.extra.get("sc", {})
    bd, gd = sc.get("branches", {}), sc.get("gens", {})
    y1 = ybus(net, shunts=False)
    y2 = y1.copy()
    y0 = np.zeros_like(y1)
    for br in net.branches:
        if not br.in_service:
            continue
        f, t = ix[br.from_bus], ix[br.to_bus]
        d = bd.get(str(br.id), {})
        if br.kind != "trafo":  # ЛЭП x0 = 3·x1, реактор и выключатель x0 = x1
            kx = x0_x1_line if br.kind == "line" else 1.0
            ys, k = 1 / complex(d.get("r0", br.r), d.get("x0", kx * br.x)), 1.0
            gf = gt = series = True
        else:
            ys, k = 1 / complex(d.get("r0", br.r), d.get("x0", br.x)), br.ratio
            gf, gt = _grounded(d.get("conn", "YNd"))
            series = gf and gt
        if series:
            y0[f, f] += ys
            y0[t, t] += k * k * ys
            y0[f, t] -= k * ys
            y0[t, f] -= k * ys
        elif gf:
            y0[f, f] += ys
        elif gt:
            y0[t, t] += k * k * ys
    slack = {b.id for b in net.buses if b.kind.upper() == "SLACK"}
    gen_buses = set()
    for g in net.generators:
        if not g.in_service or (g.bus in slack and g.extra.get("object") == "node" and not g.catalog_ref
                                and "xd2" not in g.extra):
            continue
        gen_buses.add(g.bus)
        d = gd.get(str(g.id), {})
        zb = net.bus(g.bus).u_nom ** 2 / g.s_nom
        x1 = g.extra.get("xd2", g.xd1)
        x2 = d.get("x2", g.extra.get("x2", x1))  # Z2 машины по паспорту x2
        xr = d.get("x_r", _xr_gen(g.s_nom))
        k = ix[g.bus]
        y1[k, k] += 1 / (complex(x1 / xr, x1) * zb)
        y2[k, k] += 1 / (complex(x2 / xr, x2) * zb)
        if d.get("x0"):
            y0[k, k] += 1 / (complex(d["x0"] / xr, d["x0"]) * zb)
    systems = dict(sc.get("systems", {}))
    for b in net.buses:
        if b.id in slack and b.id not in gen_buses and str(b.id) not in systems:
            systems[str(b.id)] = {"sk": sk_default}
    for key, d in systems.items():
        b = net.bus(int(key))
        xr = d.get("x_r", 10.0)
        z = c * b.u_nom ** 2 / d["sk"] * complex(1, xr) / math.hypot(1, xr)
        k = ix[b.id]
        y1[k, k] += 1 / z
        y2[k, k] += 1 / z
        if d.get("x0_x1", 1.0) > 0:
            y0[k, k] += 1 / (z * d.get("x0_x1", 1.0))
    return y1, y2, y0


def _component(y, k):
    seen, stack = {k}, [k]
    while stack:
        i = stack.pop()
        for j in np.nonzero(np.abs(y[i]) > 0)[0]:
            if int(j) not in seen:
                seen.add(int(j))
                stack.append(int(j))
    return sorted(seen)


def zcol(y, k):
    """Столбец k матрицы Z = Y⁻¹ по связанной с узлом k части, Ом, или None, если пути на землю нет."""
    comp = _component(y, k)
    sub = y[np.ix_(comp, comp)]
    if np.max(np.abs(sub.sum(axis=1))) <= 1e-12 * np.max(np.abs(sub)):
        return None
    e = np.zeros(len(comp), complex)
    e[comp.index(k)] = 1
    col = np.zeros(len(y), complex)
    col[comp] = np.linalg.solve(sub, e)
    return col


def fault(net, ys, bus_id, kind, c=C):
    """Iп0 кА по виду КЗ, Z1, Z2, Z0 места КЗ Ом и токи последовательностей в месте КЗ, кА."""
    ix = idx(net)
    k = ix[bus_id]
    e = c * net.bus(bus_id).u_nom / math.sqrt(3)
    cols = [zcol(y, k) for y in ys]
    z1, z2 = cols[0][k], cols[1][k]
    z0 = None if cols[2] is None else cols[2][k]
    if kind == "3":
        i1, i2, i0 = e / z1, 0, 0
    elif kind == "2" or (kind == "11" and z0 is None):
        i1 = e / (z1 + z2)
        i2, i0 = -i1, 0
    elif kind == "1":
        i1 = i2 = i0 = 0 if z0 is None else e / (z1 + z2 + z0)
    else:
        i1 = e / (z1 + z2 * z0 / (z2 + z0))
        i2, i0 = -i1 * z0 / (z2 + z0), -i1 * z2 / (z2 + z0)
    ia, ib, ic = i0 + i1 + i2, i0 + A * A * i1 + A * i2, i0 + A * i1 + A * A * i2
    ik = {"3": abs(ia), "2": abs(ib), "1": abs(3 * i0), "11": max(abs(ib), abs(ic))}[kind]
    return {"ik": ik, "z1": z1, "z2": z2, "z0": z0, "i": (i1, i2, i0), "cols": cols}


def fault_branch_currents(net, res):
    """Токи I1 ветвей со стороны начала, кА, по столбцу Z1 места КЗ: ΔU = −Z·I1, I = y·(ΔUн − Kт·ΔUк)."""
    ix = idx(net)
    du = -res["cols"][0] * res["i"][0]
    out = {}
    for br in net.branches:
        if br.in_service:
            k = br.ratio if br.kind == "trafo" else 1.0
            out[br.id] = abs((du[ix[br.from_bus]] - k * du[ix[br.to_bus]]) / complex(br.r, br.x))
    return out


# ---------- динамика ----------

AVR = {"ku": 50.0, "te": 0.05, "efd_max": 2.0, "efd_min": -1.6}


def _dq(x, d):
    return x * cmath.exp(-1j * (d - math.pi / 2))


def _ri(x, d):
    return x * cmath.exp(1j * (d - math.pi / 2))


def dynamics(net, pf, events, t_end, dt, system_h=1e6, system_sk=10000.0):
    """RK4 машин по эталонной Y в о.е. на Uном узлов. Ряды как у simulate: gen:<id>:delta град, omega, pe МВт,
    efd у полных машин, bus:<id>:u кВ; в момент события две точки."""
    sb, ws = net.s_base, 2 * math.pi * net.f_nom
    ix = idx(net)
    un = np.array([b.u_nom for b in net.buses])
    pu = np.outer(un, un) / sb
    v = np.array([cmath.rect(pf.buses[b.id].u / b.u_nom, math.radians(pf.buses[b.id].angle)) for b in net.buses])
    s_bus = v * np.conj((ybus(net) * pu) @ v)
    y_load = np.zeros(len(v), complex)
    for ld in net.loads:
        if ld.in_service:
            k = ix[ld.bus]
            if ld.model == "const_z":
                y_load[k] += complex(ld.p, -ld.q) / sb
            else:
                y_load[k] += np.conj(load_s(ld, abs(v[k]))) / sb / abs(v[k]) ** 2
    s_bus = s_bus + np.conj(y_load) * np.abs(v) ** 2
    slack = {b.id for b in net.buses if b.kind.upper() == "SLACK"}
    gens = [g for g in net.generators if g.in_service]
    sk = net.extra.get("sc", {}).get("systems", {})
    mach = []  # id, узел, x о.е., M, D, полная модель или None
    for g in gens:
        kk = sb / g.s_nom
        ex = g.extra
        full = None
        if g.model in ("detail", "avr") and ex.get("xd") and ex.get("xd2"):
            xd, xd1, xd2 = float(ex["xd"]), g.xd1, float(ex["xd2"])
            xq = float(ex.get("xq") or xd)
            cos = float(ex.get("cos_phi") or 0.85)
            sin = math.sqrt(max(1 - cos * cos, 0.0))
            xq1 = min(float(ex.get("xq1") or max(0.5, 1.6 * xd1)), xq)
            full = {"xd": xd * kk, "xd1": xd1 * kk, "xd2": xd2 * kk, "xq": xq * kk, "xq1": xq1 * kk,
                    "td01": float(ex.get("td01") or 6.0), "td02": float(ex.get("td02") or 0.1),
                    "tq01": float(ex.get("tq01") or 1.0), "tq02": float(ex.get("tq02") or 0.1),
                    "efd_nom": abs(complex(1 + xd * sin, xd * cos)),
                    "avr": {**AVR, **(ex.get("avr") or {})} if g.model == "avr" else None}
        x = full["xd2"] if full else g.xd1 * kk
        mach.append([g.id, ix[g.bus], x, 2 * g.h * g.s_nom / sb, g.d * g.s_nom / sb, full])
    gen_buses = {g.bus for g in gens}
    for b in net.buses:
        if b.id in slack and b.id not in gen_buses:
            s = (sk.get(str(b.id)) or {}).get("sk") or system_sk
            mach.append([-b.id, ix[b.id], sb / s, 2 * system_h * s / sb, 0.0, None])
    st = {}
    for gid, k, x, _, _, full in mach:
        cur = np.conj(s_bus[k] / v[k])
        if full:
            rot = cmath.phase(v[k] + 1j * full["xq"] * cur)
            vdq, idq = _dq(v[k], rot), _dq(cur, rot)
            efd = vdq.imag + full["xd"] * idq.real
            st[gid] = {"d": rot, "w": 1.0, "eq1": vdq.imag + full["xd1"] * idq.real,
                       "eq2": vdq.imag + full["xd2"] * idq.real, "ed2": vdq.real - full["xd2"] * idq.imag,
                       "ed1": (full["xq"] - full["xq1"]) * idq.imag, "efd": efd}
            full["uref"] = abs(v[k]) + (efd / full["avr"]["ku"] if full["avr"] else 0.0)
            full["pm"] = s_bus[k].real
        else:
            e = v[k] + 1j * x * cur
            st[gid] = {"d": cmath.phase(e), "w": 1.0, "e": abs(e), "pm": s_bus[k].real}
    names = ("d", "w", "eq1", "eq2", "ed1", "ed2", "efd")
    topo = {"fault": {}, "tripped": set(), "y_load": y_load.copy()}

    def zinv():
        y = ybus(net, tripped=topo["tripped"]) * pu + np.diag(topo["y_load"])
        for _, k, x, _, _, _ in mach:
            y[k, k] += 1 / (1j * x)
        for k, yf in topo["fault"].items():
            y[k, k] += yf
        return np.linalg.inv(y)

    z = zinv()

    def emf(s):
        return {m[0]: _ri(complex(s[m[0]]["ed2"], s[m[0]]["eq2"]), s[m[0]]["d"]) if m[5]
                else cmath.rect(st[m[0]]["e"], s[m[0]]["d"]) for m in mach}

    def network(s):
        e = emf(s)
        inj = np.zeros(len(v), complex)
        for gid, k, x, *_ in mach:
            inj[k] += e[gid] / (1j * x)
        vv = z @ inj
        cur = {gid: (e[gid] - vv[k]) / (1j * x) for gid, k, x, *_ in mach}
        return vv, {gid: (e[gid] * np.conj(cur[gid])).real for gid in cur}, cur

    def deriv(s):
        vv, pe, cur = network(s)
        out = {}
        for gid, k, x, m, dmp, full in mach:
            a = s[gid]
            pm = full["pm"] if full else st[gid]["pm"]
            r = {"d": ws * (a["w"] - 1), "w": (pm - pe[gid] - dmp * (a["w"] - 1)) / m}
            if full:
                f = full
                idq = _dq(cur[gid], a["d"])
                i_d, i_q = idq.real, idq.imag
                r["eq1"] = (a["efd"] - a["eq1"] - (f["xd"] - f["xd1"]) * i_d) / f["td01"]
                r["eq2"] = (a["eq1"] - a["eq2"] - (f["xd1"] - f["xd2"]) * i_d) / f["td02"]
                r["ed1"] = (-a["ed1"] + (f["xq"] - f["xq1"]) * i_q) / f["tq01"]
                r["ed2"] = (a["ed1"] - a["ed2"] + (f["xq1"] - f["xd2"]) * i_q) / f["tq02"]
                r["efd"] = 0.0
                if f["avr"]:
                    av = f["avr"]
                    lo, hi = sorted((av["efd_min"] * f["efd_nom"], av["efd_max"] * f["efd_nom"]))
                    r["efd"] = (av["ku"] * (f["uref"] - abs(vv[k])) - a["efd"]) / av["te"]
                    if (a["efd"] >= hi and r["efd"] > 0) or (a["efd"] <= lo and r["efd"] < 0):
                        r["efd"] = 0.0
            out[gid] = r
        return out

    def shift(s, kd, c):
        return {gid: {n: s[gid][n] + c * kd[gid].get(n, 0.0) for n in names if n in s[gid]} for gid in s}

    out = {"t": []}

    def record(t):
        vv, pe, _ = network(st)
        out["t"].append(t)
        for gid, _, _, _, _, full in mach:
            if gid < 0:
                continue
            vals = [("delta", math.degrees(st[gid]["d"])), ("omega", st[gid]["w"]), ("pe", pe[gid] * sb)]
            if full:
                vals.append(("efd", st[gid]["efd"]))
            for key, val in vals:
                out.setdefault(f"gen:{gid}:{key}", []).append(val)
        for b in net.buses:
            out.setdefault(f"bus:{b.id}:u", []).append(abs(vv[ix[b.id]]) * b.u_nom)

    steps = round(t_end / dt)
    at = {}
    for ev in events:
        at.setdefault(round(ev.t / dt), []).append(ev)
    record(0.0)
    for n in range(steps + 1):
        if n in at:
            for ev in at[n]:
                k = ix.get(ev.target)
                if ev.kind == "short_circuit":
                    topo["fault"][k] = 1 / complex(ev.params["r"], ev.params["x"]) * un[k] ** 2 / sb
                elif ev.kind == "clear_short":
                    topo["fault"].pop(k, None)
                elif ev.kind == "trip_branch":
                    topo["tripped"].add(ev.target)
                elif ev.kind == "load_step":
                    ld = next(item for item in net.loads if item.id == ev.target)
                    kb = ix[ld.bus]
                    s = complex(ev.params.get("dp", 0.0), ev.params.get("dq", 0.0)) / sb
                    topo["y_load"][kb] += np.conj(s) / abs(v[kb]) ** 2
            z = zinv()
            record(n * dt)
        if n == steps:
            break
        k1 = deriv(st)
        k2 = deriv(shift(st, k1, dt / 2))
        k3 = deriv(shift(st, k2, dt / 2))
        k4 = deriv(shift(st, k3, dt))
        for gid in st:
            for nm in names:
                if nm in st[gid]:
                    st[gid][nm] += dt / 6 * (k1[gid].get(nm, 0) + 2 * k2[gid].get(nm, 0) + 2 * k3[gid].get(nm, 0)
                                             + k4[gid].get(nm, 0))
        record((n + 1) * dt)
    return out
