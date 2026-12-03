"""Фидеры по спецификации 5, раздел 12: дерево фидера и установившийся режим «По отпуску в фидер».

Фидер — разомкнутое дерево от головной ветви в сторону от шин источника. Мощность головного участка
распределяется по конечным нагрузкам пропорционально их заданным значениям, затем обратным и прямым
ходом считаются потоки, потери и напряжения. Сеть не меняется. Единицы: кВ, МВт, Мвар, Ом, мкСм, А.
"""

import math
from dataclasses import dataclass, field

from ..core.model import Branch, Network


class FeederRingError(ValueError):
    """Фидер замкнут в кольцо."""


@dataclass
class FeederElement:
    branch: Branch
    parent: int  # узел со стороны источника
    child: int
    depth: int
    p: float = 0.0  # поток в начале элемента
    q: float = 0.0
    dp: float = 0.0
    dq: float = 0.0
    i: float = 0.0
    u_end: float = 0.0
    du_pct: float = 0.0  # потеря напряжения на элементе


@dataclass
class FeederResult:
    name: str
    elements: list[FeederElement]
    u_bus: dict[int, float] = field(default_factory=dict)
    dp: float = 0.0
    dq: float = 0.0
    dp_const: float = 0.0  # холостой ход трансформаторов
    dq_const: float = 0.0
    dp_var: float = 0.0
    dq_var: float = 0.0
    du_max_pct: float = 0.0
    shortage: complex | None = None  # отпуск меньше потерь: недостающая мощность


def feeder_tree(net: Network, head_id: int, source_bus: int | None = None, name: str = "") -> list[FeederElement]:
    """Элементы фидера в порядке обхода от головы. source_bus по умолчанию — начало головной ветви."""
    head = next(b for b in net.branches if b.id == head_id)
    src = head.from_bus if source_bus is None else source_bus
    first = head.to_bus if src == head.from_bus else head.from_bus
    adj: dict[int, list[Branch]] = {}
    for br in net.branches:
        if br.in_service and br.id != head_id:
            adj.setdefault(br.from_bus, []).append(br)
            adj.setdefault(br.to_bus, []).append(br)
    elems = [FeederElement(head, src, first, 0)]
    seen = {src, first}
    used = {head_id}
    stack = [(first, 1)]
    while stack:
        bus, depth = stack.pop()
        for br in adj.get(bus, []):
            if br.id in used:
                continue
            used.add(br.id)
            other = br.to_bus if br.from_bus == bus else br.from_bus
            if other in seen:
                raise FeederRingError(f"Фидер {name or head_id} замкнут в кольцо")
            seen.add(other)
            elems.append(FeederElement(br, bus, other, depth))
            stack.append((other, depth + 1))
    return elems


def feeder_summary(elems: list[FeederElement], info: dict[int, dict] | None = None) -> dict:
    """Схемные параметры: длины ВЛ и КЛ, число и мощность ТП. info по id ветви: length, cable, s_nom."""
    info = info or {}
    s = {"l_overhead": 0.0, "l_cable": 0.0, "n_trafo": 0, "s_trafo": 0.0}
    for e in elems:
        d = info.get(e.branch.id, {})
        if e.branch.kind == "trafo":
            s["n_trafo"] += 1
            s["s_trafo"] += d.get("s_nom", 0.0)
        else:
            s["l_cable" if d.get("cable") else "l_overhead"] += d.get("length", 0.0)
    return s


def _step_voltage(e: FeederElement, u_parent: float, p: float, q: float) -> tuple[float, float]:
    """Напряжение в конце элемента и потеря напряжения в процентах, p и q — поток в начале."""
    br = e.branch
    forward = e.parent == br.from_bus
    u_hv = u_parent if forward else u_parent * br.ratio
    du = (p * br.r + q * br.x) / u_hv
    dv = (p * br.x - q * br.r) / u_hv
    u2 = math.hypot(u_hv - du, dv)
    return (u2 / br.ratio if forward else u2), 100 * du / u_hv


def feeder_regime(net: Network, head_id: int, u_head: float, p_head: float, q_head: float,
                  source_bus: int | None = None, name: str = "", iters: int = 30) -> FeederResult:
    """Режим «По отпуску в фидер»: отпуск p_head + j q_head при напряжении u_head на шинах источника."""
    elems = feeder_tree(net, head_id, source_bus, name)
    buses = {e.child for e in elems}
    loads = [ld for ld in net.loads if ld.in_service and ld.bus in buses]
    p0 = {b: 0.0 for b in buses}
    q0 = {b: 0.0 for b in buses}
    for ld in loads:
        p0[ld.bus] += ld.p
        q0[ld.bus] += ld.q
    sp, sq = sum(p0.values()), sum(q0.values())
    children: dict[int, list[FeederElement]] = {}
    for e in elems:
        children.setdefault(e.parent, []).append(e)

    u = {e.child: u_head for e in elems}
    u[elems[0].parent] = u_head
    kp = kq = 1.0
    res = FeederResult(name, elems)
    for _ in range(iters):
        # обратный ход: от листьев к голове
        for e in reversed(elems):
            br = e.branch
            fwd = e.parent == br.from_bus
            u_end_hv = u[e.child] * br.ratio if fwd else u[e.child]
            p_end = kp * p0[e.child] + sum(c.p for c in children.get(e.child, []))
            q_end = kq * q0[e.child] + sum(c.q for c in children.get(e.child, []))
            if br.kind == "line":
                q_end -= u_end_hv ** 2 * br.b * 1e-6 / 2
            s2 = (p_end ** 2 + q_end ** 2) / u_end_hv ** 2
            e.dp, e.dq = s2 * br.r, s2 * br.x
            u_par_hv = u[e.parent] if fwd else u[e.parent] * br.ratio
            sh_p = u_par_hv ** 2 * br.g * 1e-6 if br.kind == "trafo" else 0.0
            sh_q = u_par_hv ** 2 * br.b * 1e-6 * (1.0 if br.kind == "trafo" else -0.5)
            e.p = p_end + e.dp + sh_p
            e.q = q_end + e.dq + sh_q
        head = elems[0]
        loss_p = head.p - kp * sp
        loss_q = head.q - kq * sq
        new_kp = (p_head - loss_p) / sp if sp else 0.0
        new_kq = (q_head - loss_q) / sq if sq else 0.0
        # прямой ход: напряжения от головы
        for e in elems:
            u[e.child], e.du_pct = _step_voltage(e, u[e.parent], e.p, e.q)
            e.u_end = u[e.child]
            e.i = math.hypot(e.p, e.q) / (math.sqrt(3) * u[e.parent]) * 1000
        done = abs(new_kp - kp) < 1e-9 and abs(new_kq - kq) < 1e-9
        kp, kq = new_kp, new_kq
        if done:
            break

    res.u_bus = u
    for e in elems:
        br = e.branch
        if br.kind == "trafo":
            u_hv = u[e.parent] if e.parent == br.from_bus else u[e.parent] * br.ratio
            res.dp_const += u_hv ** 2 * br.g * 1e-6
            res.dq_const += u_hv ** 2 * br.b * 1e-6
        res.dp_var += e.dp
        res.dq_var += e.dq
    res.dp = res.dp_const + res.dp_var
    res.dq = res.dq_const + res.dq_var
    res.du_max_pct = max((e.du_pct for e in elems if e.branch.kind == "line"), default=0.0)
    lack_p = res.dp - p_head if p_head < res.dp else 0.0
    lack_q = res.dq - q_head if sq > 0 and q_head < res.dq else 0.0
    if lack_p > 1e-9 or lack_q > 1e-9:
        res.shortage = complex(lack_p, lack_q)
    return res
