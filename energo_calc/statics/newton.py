"""Установившийся режим методом Ньютона–Рафсона в полярных координатах.

Внутри расчёт в о.е.: база мощности net.s_base, база напряжения u_nom узла.
Сопротивления ветви в Ом приведены к напряжению узла начала, проводимости в мкСм.
Трансформатор: ветвь z со стороны начала, затем идеальный трансформатор ratio = Uнач/Uкон,
шунт g − jb трансформатора ставится в узел начала, B трансформатора положительна и индуктивна,
у ЛЭП ёмкостный шунт g + jb делится пополам по концам.
Нагрузка const_z входит в Y-матрицу. Нагрузка static_char считается по СХН от U/Uном, как в RastrWin:
P = P0·(a0 + a1·U + a2·U²), Q = Q0·(b0 + b1·U + b2·U²), ниже u_min — постоянное сопротивление. Коэффициенты
из Load.extra a0…b2 и u_min, иначе по номеру Load.extra["schn"]: 1 типовая 110 кВ, 2 типовая 6–10 кВ.
Остальные модели считаются как const_pq.
Матрицы Y и Якоби разреженные, scipy.sparse, система J·dx = небаланс решается spsolve, всё в float64.
"""

import cmath
import math

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import spsolve

from ..core import BusState, Network, PowerFlowResult
from ..core.calc_settings import METHODS, params


# типовые СХН RastrWin 1 и 2, те же числа в справочнике db/dynamics_data._LOAD: a0, a1, a2, b0, b1, b2
SCHN_TYPES = {"1": (0.83, -0.3, 0.47, 3.7, -7.0, 4.3), "2": (0.83, -0.3, 0.47, 4.9, -10.1, 6.2)}
SCHN_U_MIN = 0.7


def schn_coeffs(ld) -> tuple | None:
    """Коэффициенты СХН нагрузки a0, a1, a2, b0, b1, b2, u_min или None, если мощность от U не зависит."""
    if ld.model != "static_char":
        return None
    ex = ld.extra
    keys = ("a0", "a1", "a2", "b0", "b1", "b2")
    if all(k in ex for k in keys):
        c = tuple(float(ex[k]) for k in keys)
    else:
        c = SCHN_TYPES.get(str(ex.get("schn", "")).strip())
        if c is None:
            return None
    return (*c, float(ex.get("u_min", SCHN_U_MIN)))


def _schn_k(c, v: float) -> tuple[float, float, float, float]:
    """Множители P и Q по СХН и их производные по U в о.е."""
    a0, a1, a2, b0, b1, b2, um = c
    if v >= um or um <= 0:
        return a0 + a1 * v + a2 * v * v, b0 + b1 * v + b2 * v * v, a1 + 2 * a2 * v, b1 + 2 * b2 * v
    kp, kq = a0 + a1 * um + a2 * um * um, b0 + b1 * um + b2 * um * um
    r = v / um
    return kp * r * r, kq * r * r, 2 * kp * r / um, 2 * kq * r / um


def load_pq(ld, v: float) -> tuple[float, float]:
    """Фактическая P МВт и Q Мвар нагрузки при напряжении v = U/Uном."""
    if ld.model == "const_z":
        return ld.p * v * v, ld.q * v * v
    c = schn_coeffs(ld)
    if c is None:
        return ld.p, ld.q
    kp, kq, _, _ = _schn_k(c, v)
    return ld.p * kp, ld.q * kq


def _active(net: Network):
    branches = [br for br in net.branches if br.in_service]
    gens = [g for g in net.generators if g.in_service]
    loads = [ld for ld in net.loads if ld.in_service]
    return branches, gens, loads


def branch_admittances(net: Network, br, u_nom: dict[int, float] | None = None) -> tuple[complex, complex, complex, complex]:
    """Yff, Yft, Ytf, Ytt ветви в о.е. u_nom — словарь Uном по id узла, чтобы не искать узел перебором."""
    if u_nom is None:
        uf, ut = net.bus(br.from_bus).u_nom, net.bus(br.to_bus).u_nom
    else:
        uf, ut = u_nom[br.from_bus], u_nom[br.to_bus]
    z_base = uf * uf / net.s_base
    y = 1.0 / complex(br.r / z_base, br.x / z_base)
    ysh = complex(br.g, br.b) * 1e-6 * z_base
    t = br.ratio / (uf / ut) if br.kind == "trafo" else 1.0
    if br.kind == "trafo":
        # B трансформатора задаётся положительной и означает намагничивание, потребление ΔQх = U²·B, как в feeders
        ysh = complex(br.g, -br.b) * 1e-6 * z_base
        return y + ysh, -t * y, -t * y, t * t * y
    return y + ysh / 2, -t * y, -t * y, t * t * (y + ysh / 2)


def build_ybus(net: Network) -> tuple[sp.csr_matrix, dict[int, int]]:
    """Разреженная матрица узловых проводимостей в о.е., csr complex128, и соответствие id узла индексу."""
    idx = {b.id: i for i, b in enumerate(net.buses)}
    u_nom = {b.id: b.u_nom for b in net.buses}
    n = len(net.buses)
    branches, _, loads = _active(net)
    rows, cols, vals = [], [], []
    for br in branches:
        f, t = idx[br.from_bus], idx[br.to_bus]
        yff, yft, ytf, ytt = branch_admittances(net, br, u_nom)
        rows += (f, f, t, t)
        cols += (f, t, f, t)
        vals += (yff, yft, ytf, ytt)
    for ld in loads:
        if ld.model == "const_z":
            i = idx[ld.bus]
            rows.append(i)
            cols.append(i)
            vals.append(complex(ld.p, -ld.q) / net.s_base)
    # повторяющиеся пары индексов при переводе из coo складываются
    Y = sp.coo_matrix((np.asarray(vals, dtype=np.complex128), (rows, cols)), shape=(n, n)).tocsr()
    return Y, idx


def solve_power_flow(net: Network, method: str | None = None, tol: float | None = None, max_iter: int | None = None,
                     prev: PowerFlowResult | None = None) -> PowerFlowResult:
    """Расчёт режима методом Ньютона. Сеть не меняет, результат передаётся в dynamics.simulate.

    tol — небаланс мощности в о.е. При выходе Q генераторов PV-узла за пределы узел переводится в PQ.
    Не заданные аргументы берутся из параметров расчёта модели, core.calc_settings. prev — предыдущий
    результат для начального приближения «По предыдущему расчёту».
    """
    p = params(net, "pf")
    method = method or p["method"]
    tol = float(p["tol"]) if tol is None else tol
    max_iter = int(p["max_iter"]) if max_iter is None else max_iter
    if method not in METHODS:
        raise ValueError(f"Неизвестный метод: {method}")
    Y, idx = build_ybus(net)
    n = len(net.buses)
    sb = net.s_base
    _, gens, loads = _active(net)

    kind = [b.kind.upper() for b in net.buses]
    if kind.count("SLACK") != 1:
        raise ValueError("Нужен ровно один балансирующий узел SLACK")

    p_spec = np.zeros(n)
    q_spec = np.zeros(n)
    q_min = np.zeros(n)
    q_max = np.zeros(n)
    has_gen = np.zeros(n, dtype=bool)
    for g in gens:
        i = idx[g.bus]
        p_spec[i] += g.p / sb
        q_min[i] += g.q_min / sb
        q_max[i] += g.q_max / sb
        has_gen[i] = True
    q_load = np.zeros(n)
    schn = []  # (индекс узла, P0, Q0 в о.е., коэффициенты) нагрузок с СХН
    for ld in loads:
        if ld.model != "const_z":
            i = idx[ld.bus]
            c = schn_coeffs(ld)
            if c is not None:
                schn.append((i, ld.p / sb, ld.q / sb, c))
                continue
            p_spec[i] -= ld.p / sb
            q_load[i] += ld.q / sb

    def schn_load(vm):
        """P и Q нагрузок с СХН по узлам и их производные по модулю U, о.е."""
        pl, ql, dpl, dql = np.zeros(n), np.zeros(n), np.zeros(n), np.zeros(n)
        for i, p0, q0, c in schn:
            kp, kq, dkp, dkq = _schn_k(c, vm[i])
            pl[i] += p0 * kp
            ql[i] += q0 * kq
            dpl[i] += p0 * dkp
            dql[i] += q0 * dkq
        return pl, ql, dpl, dql

    V = np.ones(n)
    th = np.zeros(n)
    for i, b in enumerate(net.buses):
        if kind[i] in ("PV", "SLACK"):
            if b.u_set is not None:
                V[i] = b.u_set / b.u_nom
        if kind[i] == "SLACK":
            th[i] = math.radians(b.angle_set)
        if kind[i] == "PV" and not has_gen[i]:
            kind[i] = "PQ"
    if p["start"] == "previous" and prev is not None:
        for i, b in enumerate(net.buses):
            st = prev.buses.get(b.id)
            if st is None:
                continue
            if kind[i] != "SLACK":
                th[i] = math.radians(st.angle)
            if kind[i] == "PQ" and st.u > 0:
                V[i] = st.u / b.u_nom

    converged = False
    it = 0
    for _outer in range(max(1, int(p["max_switch"]))):
        pv = [i for i in range(n) if kind[i] == "PV"]
        pq = [i for i in range(n) if kind[i] == "PQ"]
        ang = pv + pq
        mag = pq
        for it_inner in range(max_iter + 1):
            Vc = V * np.exp(1j * th)
            S = Vc * np.conj(Y @ Vc)
            pl, ql, dpl, dql = schn_load(V)
            dP = p_spec[ang] - pl[ang] - S.real[ang]
            dQ = (q_spec[mag] - q_load[mag] - ql[mag]) - S.imag[mag]
            mis = np.concatenate([dP, dQ])
            if mis.size == 0 or np.max(np.abs(mis)) < tol:
                converged = True
                break
            if it_inner == max_iter:
                break
            # производные S по углу и по модулю, разреженные
            Ibus = Y @ Vc
            diagV = sp.diags(Vc)
            dS_dth = 1j * diagV @ (sp.diags(Ibus) - Y @ diagV).conj()
            dS_dV = diagV @ (Y @ sp.diags(Vc / V)).conj() + sp.diags(np.conj(Ibus) * Vc / V)
            dS_dth, dS_dV = dS_dth.tocsr(), dS_dV.tocsr()
            a_rows, m_rows = dS_dth[ang], dS_dth[mag]
            v_rows, w_rows = dS_dV[ang], dS_dV[mag]
            jpv, jqv = v_rows[:, mag].real, w_rows[:, mag].imag
            if schn:  # нагрузка с СХН зависит от модуля U своего узла
                pos = {b: k for k, b in enumerate(mag)}
                rr = [k for k, b in enumerate(ang) if b in pos]
                cc = [pos[ang[k]] for k in rr]
                jpv = jpv + sp.coo_matrix((dpl[[ang[k] for k in rr]], (rr, cc)), shape=jpv.shape)
                jqv = jqv + sp.diags(dql[mag])
            J = sp.bmat([
                [a_rows[:, ang].real, jpv],
                [m_rows[:, ang].imag, jqv],
            ], format="csc")
            dx = np.atleast_1d(spsolve(J, mis))
            if not np.all(np.isfinite(dx)):
                raise np.linalg.LinAlgError("Матрица Якоби вырождена")
            if method == "newton_limited":
                big = np.max(np.abs(dx)) if dx.size else 0.0
                if big > p["step_limit"] > 0:
                    dx *= p["step_limit"] / big
            th[ang] += dx[: len(ang)]
            V[mag] += dx[len(ang):]
            it += 1
        if not converged:
            break
        # контроль пределов Q в PV-узлах
        q_gen = S.imag + q_load + schn_load(V)[1]
        switched = False
        for i in pv:
            if q_gen[i] > q_max[i] + tol:
                kind[i], q_spec[i], switched = "PQ", q_max[i], True
            elif q_gen[i] < q_min[i] - tol:
                kind[i], q_spec[i], switched = "PQ", q_min[i], True
        if not switched:
            break
        converged = False

    Vc = V * np.exp(1j * th)
    S = Vc * np.conj(Y @ Vc)
    res = PowerFlowResult(converged=converged, iterations=it)
    for i, b in enumerate(net.buses):
        res.buses[b.id] = BusState(u=float(V[i] * b.u_nom), angle=math.degrees(th[i]))

    branches, _, _ = _active(net)
    u_nom = {b.id: b.u_nom for b in net.buses}
    losses = 0j
    for br in branches:
        f, t = idx[br.from_bus], idx[br.to_bus]
        yff, yft, ytf, ytt = branch_admittances(net, br, u_nom)
        i_f = yff * Vc[f] + yft * Vc[t]
        i_t = ytf * Vc[f] + ytt * Vc[t]
        s_f = complex(Vc[f] * np.conj(i_f)) * sb
        s_t = complex(Vc[t] * np.conj(i_t)) * sb
        res.branch_flows[br.id] = (s_f, s_t)
        losses += s_f + s_t
    res.losses = losses

    # Q генераторов: Q узла плюс нагрузка, делится пропорционально диапазону Q
    q_gen = (S.imag + q_load + schn_load(V)[1]) * sb
    gens_at: dict[int, list] = {}
    for g in gens:
        gens_at.setdefault(g.bus, []).append(g)
    for i, b in enumerate(net.buses):
        at_bus = gens_at.get(b.id, [])
        if not at_bus:
            continue
        spans = [max(g.q_max - g.q_min, 1e-9) for g in at_bus]
        total = sum(spans)
        for g, s in zip(at_bus, spans):
            res.gen_q[g.id] = float(q_gen[i] * s / total)
    return res


def slack_p(net: Network, res: PowerFlowResult) -> float:
    """Активная мощность генерации балансирующего узла, МВт."""
    Y, idx = build_ybus(net)
    Vc = np.array([cmath.rect(res.buses[b.id].u / b.u_nom, math.radians(res.buses[b.id].angle)) for b in net.buses])
    S = Vc * np.conj(Y @ Vc) * net.s_base
    b = next(b for b in net.buses if b.kind.upper() == "SLACK")
    i = idx[b.id]
    v = res.buses[b.id].u / b.u_nom
    p_load = sum(load_pq(ld, v)[0] for ld in net.loads if ld.in_service and ld.bus == b.id and ld.model != "const_z")
    return float(S[i].real + p_load)
