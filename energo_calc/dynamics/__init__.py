"""Электромеханические переходные процессы, классическая модель машин.

Машина: ЭДС E' за xd' неизменна по модулю, уравнение движения
dδ/dt = ωс(ω − 1), dω/dt = (Pт − Pэ − D(ω − 1)) / 2H, H и D на Sном машины.
Нагрузки на время процесса заменяются постоянными проводимостями по напряжению установившегося режима.
Сеть решается на каждом этапе RK4: V = (Y + Yнагр + Yген + Yкз)⁻¹ · I, где I = E' / jxd'.

События Event:
- short_circuit, target узел, params r и x в Ом, по умолчанию металлическое КЗ;
- clear_short, target узел, снимает КЗ;
- trip_branch, target ветвь;
- trip_gen, target генератор, его угол дальше не меняется;
- load_step, target нагрузка, params dp МВт и dq Мвар, добавка как постоянная проводимость.

Ряды результата: gen:<id>:delta град, gen:<id>:omega о.е., gen:<id>:slip о.е., gen:<id>:pe МВт, bus:<id>:u кВ.
В момент события пишутся две точки с одним временем: до и после коммутации.
stable = False, если взаимный угол двух работающих машин превысил 180 градусов.
Балансирующий узел без генератора считается энергосистемой бесконечной инерции за сопротивлением Sбаз/Sк,
см. with_systems; угол станции к системе тоже проверяется на 180 градусов.
"""

import cmath
import dataclasses
import math

from ..core import DynamicResult, Event, Generator, Network, PowerFlowResult
from ..core.calc_settings import params
from .ybus import Factor, build_ybus, bus_index, invert, matvec

Y_METAL = 1e6  # о.е., проводимость металлического КЗ
EPS_T = 1e-12
SYSTEM_H = 1e6  # с, инерция эквивалента энергосистемы: шины бесконечной мощности
SYSTEM_SK = 10000.0  # МВА, мощность КЗ системы по умолчанию, как в shortcircuit

__all__ = ["init_state", "simulate", "with_systems"]


def with_systems(net: Network) -> Network:
    """Балансирующий узел без генератора — энергосистема. В динамике это ЭДС за сопротивлением Sбаз/Sк
    с бесконечной инерцией, иначе при пуске пропадала бы мощность, которую система давала в статике.
    Sк берётся из Network.extra["sc"]["systems"], как в расчёте КЗ. Сеть не меняется, возвращается копия."""
    slack = {b.id for b in net.buses if b.kind.upper() == "SLACK"}
    # генерация узла из таблицы узлов в балансирующем узле не машина, а сама система
    gens = [g for g in net.generators if not (g.bus in slack and is_node_placeholder(g))]
    gen_buses = {g.bus for g in gens if g.in_service}
    systems = net.extra.get("sc", {}).get("systems", {})
    extra = []
    for b in net.buses:
        if b.id in slack and b.id not in gen_buses:
            sk = (systems.get(str(b.id)) or {}).get("sk") or SYSTEM_SK
            extra.append(Generator(-b.id, b.id, 0.0, s_nom=sk, xd1=1.0, h=SYSTEM_H, extra={"system": True}))
    if not extra:
        return net
    return dataclasses.replace(net, generators=gens + extra)


def is_node_placeholder(g: Generator) -> bool:
    """Генерация, заданная в таблице узлов без машины: нет марки из справочника и параметров машины."""
    return g.extra.get("object") == "node" and not g.catalog_ref and "xd2" not in g.extra


def _bus_voltages(net: Network, pf: PowerFlowResult) -> list[complex]:
    return [cmath.rect(pf.buses[b.id].u / b.u_nom, math.radians(pf.buses[b.id].angle)) for b in net.buses]


def init_state(net: Network, pf: PowerFlowResult) -> dict:
    """Начальные ЭДС и углы машин из установившегося режима.

    Мощность машин берётся из баланса узла по pf, поэтому балансирующий узел получает свою P без отдельного поля.
    Если в узле несколько машин, P делится по Generator.p, Q по pf.gen_q, а без них по Sном.
    """
    if not pf.converged:
        raise ValueError("Установившийся режим не сошёлся, динамику считать не от чего")
    net = with_systems(net)
    idx = bus_index(net)
    v = _bus_voltages(net, pf)
    sb = net.s_base
    iy = matvec(build_ybus(net), v)
    s_load = [0j] * len(v)
    y_load = [0j] * len(v)
    for ld in net.loads:
        if ld.in_service:
            k = idx[ld.bus]
            s = complex(ld.p, ld.q) / sb
            yl = s.conjugate() if ld.model == "const_z" else s.conjugate() / abs(v[k]) ** 2
            s_load[k] += yl.conjugate() * abs(v[k]) ** 2
            y_load[k] += yl

    by_bus: dict[int, list] = {}
    for g in net.generators:
        if g.in_service:
            by_bus.setdefault(g.bus, []).append(g)

    st = {"e": {}, "delta": {}, "pm": {}, "x": {}, "y_load": y_load, "v": v}
    for bus_id, group in by_bus.items():
        k = idx[bus_id]
        s_bus = v[k] * iy[k].conjugate() + s_load[k]
        p_sum = sum(g.p for g in group)
        snom_sum = sum(g.s_nom for g in group)
        q_known = len(group) > 1 and all(g.id in pf.gen_q for g in group)
        for g in group:
            p = s_bus.real * (g.p / p_sum if p_sum else g.s_nom / snom_sum)
            q = pf.gen_q[g.id] / sb if q_known else s_bus.imag * g.s_nom / snom_sum
            x = g.xd1 * sb / g.s_nom
            e = v[k] + 1j * x * (complex(p, q) / v[k]).conjugate()
            st["e"][g.id] = abs(e)
            st["delta"][g.id] = cmath.phase(e)
            st["pm"][g.id] = p
            st["x"][g.id] = x
    return st


class _Grid:
    """Сеть в текущей топологии: обратная матрица пересчитывается только при событии."""

    def __init__(self, net: Network, st: dict):
        self.net, self.st = net, st
        self.idx = bus_index(net)
        self.tripped_br: set[int] = set()
        self.tripped_gen: set[int] = set()
        self.faults: dict[int, complex] = {}
        self.y_load = list(st["y_load"])
        self.gens = [g for g in net.generators if g.in_service]
        self.rebuild()

    def active(self):
        return [g for g in self.gens if g.id not in self.tripped_gen]

    def rebuild(self):
        diag = dict(enumerate(self.y_load))
        for g in self.active():
            k = self.idx[g.bus]
            diag[k] = diag.get(k, 0j) + 1 / (1j * self.st["x"][g.id])
        for bus_id, yf in self.faults.items():
            k = self.idx[bus_id]
            diag[k] = diag.get(k, 0j) + yf
        self.lu = Factor(build_ybus(self.net, self.tripped_br, diag))

    def solve(self, delta: dict) -> tuple[list[complex], dict]:
        inj = [0j] * len(self.idx)
        e = {}
        for g in self.active():
            e[g.id] = cmath.rect(self.st["e"][g.id], delta[g.id])
            inj[self.idx[g.bus]] += e[g.id] / (1j * self.st["x"][g.id])
        v = list(self.lu.solve(inj))
        pe = {}
        for g in self.active():
            i = (e[g.id] - v[self.idx[g.bus]]) / (1j * self.st["x"][g.id])
            pe[g.id] = (e[g.id] * i.conjugate()).real
        return v, pe

    def apply(self, ev: Event):
        sb = self.net.s_base
        if ev.kind == "short_circuit":
            r, x = ev.params.get("r", 0.0), ev.params.get("x", 0.0)
            z_base = self.net.bus(ev.target).u_nom ** 2 / sb
            self.faults[ev.target] = Y_METAL if r == 0 and x == 0 else 1 / complex(r / z_base, x / z_base)
        elif ev.kind == "clear_short":
            self.faults.pop(ev.target, None)
        elif ev.kind == "trip_branch":
            self.tripped_br.add(ev.target)
        elif ev.kind == "trip_gen":
            self.tripped_gen.add(ev.target)
        elif ev.kind == "load_step":
            ld = next(item for item in self.net.loads if item.id == ev.target)
            k = self.idx[ld.bus]
            s = complex(ev.params.get("dp", 0.0), ev.params.get("dq", 0.0)) / sb
            self.y_load[k] += s.conjugate() / abs(self.st["v"][k]) ** 2
        else:
            raise ValueError(f"Неизвестное событие: {ev.kind}")
        self.rebuild()


def simulate(
    net: Network, pf: PowerFlowResult, events: list[Event], t_end: float | None = None, dt: float | None = None
) -> DynamicResult:
    """Интегрирование уравнений движения роторов методом RK4 с событиями. Начальное состояние берётся из pf.

    Не заданные t_end и dt берутся из параметров расчёта модели, core.calc_settings.
    """
    dp = params(net, "dynamics")
    t_end = float(dp["t_end"]) if t_end is None else t_end
    dt = float(dp["dt"]) if dt is None else dt
    net = with_systems(net)
    st = init_state(net, pf)
    grid = _Grid(net, st)
    ws = 2 * math.pi * net.f_nom
    sb = net.s_base
    par = {g.id: (2 * g.h * g.s_nom / sb, g.d * g.s_nom / sb) for g in grid.gens}  # 2H и D на Sбаз
    delta = dict(st["delta"])
    omega = {g.id: 1.0 for g in grid.gens}
    res = DynamicResult(stable=True)

    def deriv(d, w):
        _, pe = grid.solve(d)
        dd, dw = {}, {}
        for g in grid.active():
            m, damp = par[g.id]
            dd[g.id] = ws * (w[g.id] - 1)
            dw[g.id] = (st["pm"][g.id] - pe[g.id] - damp * (w[g.id] - 1)) / m if m > 0 else 0.0
        return dd, dw

    def stage(k, c, h):
        d = {i: delta[i] + c * h * k[0].get(i, 0.0) for i in delta}
        w = {i: omega[i] + c * h * k[1].get(i, 0.0) for i in omega}
        return d, w

    def record(t):
        v, pe = grid.solve(delta)
        res.t.append(t)
        for g in grid.gens:
            if g.extra.get("system"):  # эквивалент системы служит опорой угла, рядов не пишет
                continue
            vals = (math.degrees(delta[g.id]), omega[g.id], 1 - omega[g.id], pe.get(g.id, 0.0) * sb)
            for key, val in zip(("delta", "omega", "slip", "pe"), vals):
                res.series.setdefault(f"gen:{g.id}:{key}", []).append(val)
        for b, vk in zip(net.buses, v):
            res.series.setdefault(f"bus:{b.id}:u", []).append(abs(vk) * b.u_nom)
        act = [delta[g.id] for g in grid.active()]
        if len(act) > 1 and max(act) - min(act) > math.pi:
            res.stable = False

    queue = sorted(events, key=lambda e: e.t)
    t = 0.0
    record(t)
    while True:
        if queue and queue[0].t <= t + EPS_T:
            while queue and queue[0].t <= t + EPS_T:
                grid.apply(queue.pop(0))
            record(t)
        if t >= t_end - EPS_T:
            break
        t_next = min(t + dt, t_end, queue[0].t if queue else t_end)
        for edge in (queue[0].t if queue else t_end, t_end):  # без шага в 1e-15 перед событием
            if abs(t_next - edge) < 1e-6 * dt:
                t_next = edge
        h = t_next - t
        k1 = deriv(delta, omega)
        k2 = deriv(*stage(k1, 0.5, h))
        k3 = deriv(*stage(k2, 0.5, h))
        k4 = deriv(*stage(k3, 1.0, h))
        for i in k1[0]:
            delta[i] += h / 6 * (k1[0][i] + 2 * k2[0][i] + 2 * k3[0][i] + k4[0][i])
            omega[i] += h / 6 * (k1[1][i] + 2 * k2[1][i] + 2 * k3[1][i] + k4[1][i])
        t = t_next
        record(t)
    return res
