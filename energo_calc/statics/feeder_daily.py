"""Фидеры: Umin-Umax по суточным графикам и определение коэффициента загрузки ТП Кт.

Umin-Umax: режим «По отпуску в фидер» считается для каждого часа суток. Отпуск в фидер в час h равен
заданному отпуску, умноженному на коэффициент графика узла источника фидера; без своего графика берётся
общий default, без него ровный график. Для узлов фидера находятся наименьшее и наибольшее напряжение и часы.

Кт: отпуск в фидер распределяется по трансформаторам ТП пропорционально Sном. Кт = Pнагрузки ТП / ΣSном·cosφ,
где Pнагрузки = отпуск минус потери фидера, cosφ по отпуску. Нагрузки ТП принимаются равными Кт·Sном.
"""

import copy
import math
from dataclasses import dataclass, field

from ..core.model import Load, Network
from ..losses.settings import HOURS, bus_curve
from .feeders import feeder_regime, feeder_tree


@dataclass
class BusRange:
    bus: int
    u_min: float
    h_min: int
    u_max: float
    h_max: int


@dataclass
class DailyResult:
    name: str
    buses: list[BusRange] = field(default_factory=list)
    dp_hours: list[float] = field(default_factory=list)  # потери P по часам, МВт
    u_head: float = 0.0


def feeder_daily(net: Network, head_id: int, u_head: float, p_head: float, q_head: float,
                 name: str = "", u_curve: list[float] | None = None) -> DailyResult:
    """Umin и Umax узлов фидера за сутки. u_curve: напряжение на шинах источника по часам, кВ, иначе u_head."""
    head = next(b for b in net.branches if b.id == head_id)
    kp, kq = bus_curve(net, head.from_bus)
    out = DailyResult(name, u_head=u_head)
    lo: dict[int, tuple[float, int]] = {}
    hi: dict[int, tuple[float, int]] = {}
    for h in range(HOURS):
        u = u_curve[h] if u_curve else u_head
        res = feeder_regime(net, head_id, u, p_head * kp[h], q_head * kq[h], name=name)
        out.dp_hours.append(res.dp)
        for e in res.elements:
            v = e.u_end
            if e.child not in lo or v < lo[e.child][0]:
                lo[e.child] = (v, h)
            if e.child not in hi or v > hi[e.child][0]:
                hi[e.child] = (v, h)
    for e in feeder_tree(net, head_id, name=name):
        if e.child in lo:
            out.buses.append(BusRange(e.child, lo[e.child][0], lo[e.child][1] + 1, hi[e.child][0], hi[e.child][1] + 1))
    return out


@dataclass
class KtResult:
    kt: float  # коэффициент загрузки по активной мощности
    s_nom: float  # суммарная Sном ТП фидера, МВА
    cos: float
    dp: float
    dq: float
    trafos: list[tuple[int, int, float]] = field(default_factory=list)  # id ветви, узел НН, Sном


def feeder_trafos(net: Network, head_id: int) -> list[tuple[int, int, float]]:
    """Трансформаторы ТП фидера с заданной Sном: id ветви, узел НН, Sном МВА."""
    out = []
    for e in feeder_tree(net, head_id):
        br = e.branch
        s = float(br.extra.get("s_nom") or 0)
        if br.kind == "trafo" and s > 0:
            out.append((br.id, e.child, s))
    return out


def determine_kt(net: Network, head_id: int, u_head: float, p_head: float, q_head: float) -> KtResult:
    """Кт по отпуску в фидер. Сеть не меняется: расчёт идёт на копии с нагрузками ТП, равными Sном."""
    trafos = feeder_trafos(net, head_id)
    if not trafos:
        raise ValueError("В фидере нет трансформаторов с заданной Sном")
    s_head = math.hypot(p_head, q_head)
    cos = p_head / s_head if s_head else 1.0
    sin = math.sqrt(max(0.0, 1 - cos * cos))
    work = copy.deepcopy(net)
    _set_tp_loads(work, trafos, 1.0, cos, sin)
    res = feeder_regime(work, head_id, u_head, p_head, q_head)
    s_nom = sum(s for _b, _n, s in trafos)
    kt = (p_head - res.dp) / (s_nom * cos) if s_nom and cos else 0.0
    return KtResult(kt, s_nom, cos, res.dp, res.dq, trafos)


def apply_kt(net: Network, res: KtResult) -> int:
    """Нагрузки ТП = Кт·Sном с cosφ отпуска. Возвращает число изменённых узлов."""
    sin = math.sqrt(max(0.0, 1 - res.cos * res.cos))
    return _set_tp_loads(net, res.trafos, res.kt, res.cos, sin)


def _set_tp_loads(net: Network, trafos, k: float, cos: float, sin: float) -> int:
    next_id = max((ld.id for ld in net.loads), default=0) + 1
    for _bid, bus, s in trafos:
        loads = [ld for ld in net.loads if ld.bus == bus and ld.in_service]
        p, q = k * s * cos, k * s * sin
        if loads:
            loads[0].p, loads[0].q = p, q
            for ld in loads[1:]:
                ld.p = ld.q = 0.0
        else:
            net.loads.append(Load(next_id, bus, p, q))
            next_id += 1
    return len(trafos)
