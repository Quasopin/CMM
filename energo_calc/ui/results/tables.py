"""Таблицы результатов расчёта режима без Qt: строки для окон, отчётов и экспорта.

Знаки: в таблице ветвей Pв(н) и Pв(к) положительны при потоке от начала к концу.
В таблице ветвей узла Pв положителен, когда узел принимает мощность.
"""

import math
from dataclasses import dataclass, field

from energo_calc.core import Network, PowerFlowResult
from energo_calc.statics import slack_p

SQRT3 = math.sqrt(3)
NO_REGION = "Без района"


def region(b) -> str:
    """Район узла из Bus.extra["region"], его заполняет таблица узлов."""
    return str(b.extra.get("region", "") or "") or NO_REGION


def load_factor(net: Network, br, s_f: complex) -> float | None:
    """Кз по току начала: линия Iв/Iдоп, трансформатор Sрас/Sном, где Sном = √3·Uном·Iдоп. Iдоп из Branch.extra["i_dop"], А."""
    i_dop = br.extra.get("i_dop")
    if not i_dop:
        return None
    s_nom = SQRT3 * net.bus(br.from_bus).u_nom * i_dop / 1000
    return abs(s_f) / s_nom


@dataclass
class Table:
    title: str
    columns: list[str]
    rows: list[list] = field(default_factory=list)
    keys: list = field(default_factory=list)  # id объекта строки
    classes: list = field(default_factory=list)  # Uном строки для цвета, None если отключено


def _current(s: complex, u: float) -> float:
    """Ток в А по мощности МВА и напряжению кВ."""
    return abs(s) / (SQRT3 * u) * 1000 if u > 0 else 0.0


def _shunt(net: Network, br, pf: PowerFlowResult) -> tuple[complex, complex]:
    """Мощность поперечных проводимостей в начале и конце ветви, МВА, потребление."""
    uf = pf.buses[br.from_bus].u
    ut = pf.buses[br.to_bus].u
    y = complex(br.g, -br.b) * 1e-6
    if br.kind == "trafo":
        return complex(br.g, br.b) * 1e-6 * uf * uf, 0j  # B трансформатора индуктивная, потребление
    return y / 2 * uf * uf, y / 2 * ut * ut


def bus_loads(net: Network, pf: PowerFlowResult, bus_id: int) -> complex:
    """Расчётная нагрузка узла: постоянное сопротивление пересчитывается по напряжению."""
    b = net.bus(bus_id)
    k = (pf.buses[bus_id].u / b.u_nom) ** 2
    s = 0j
    for ld in net.loads:
        if ld.in_service and ld.bus == bus_id:
            s += complex(ld.p, ld.q) * (k if ld.model == "const_z" else 1.0)
    return s


def bus_gens(net: Network, pf: PowerFlowResult, bus_id: int) -> complex | None:
    gens = [g for g in net.generators if g.in_service and g.bus == bus_id]
    if not gens:
        return None
    if net.bus(bus_id).kind.upper() == "SLACK":
        p = slack_p(net, pf)
    else:
        p = sum(g.p for g in gens)
    return complex(p, sum(pf.gen_q.get(g.id, 0.0) for g in gens))


def node_table(net: Network, pf: PowerFlowResult) -> Table:
    t = Table("Установившийся режим по узлам", [
        "Номер узла", "Наименование", "Тип", "Район", "U, кВ", "Угол U, град", "dU, %",
        "P нагр, МВт", "Q нагр, Мвар", "P ген, МВт", "Q ген, Мвар"])
    for b in net.buses:
        st = pf.buses[b.id]
        ld = bus_loads(net, pf, b.id)
        g = bus_gens(net, pf, b.id)
        kind = {"SLACK": "БУ", "PV": "PV"}.get(b.kind.upper(), "")
        t.rows.append([b.id, b.name, kind, region(b), st.u, st.angle, (st.u - b.u_nom) / b.u_nom * 100,
                       ld.real, ld.imag, None if g is None else g.real, None if g is None else g.imag])
        t.keys.append(b.id)
        t.classes.append(b.u_nom)
    return t


def branch_table(net: Network, pf: PowerFlowResult) -> Table:
    t = Table("Установившийся режим по ветвям", [
        "Номера узлов", "Узел начала", "Узел конца", "Вид", "Uном н, кВ",
        "Pв н, МВт", "Qв н, Мвар", "Pв к, МВт", "Qв к, Мвар", "dP, МВт", "dQ, Мвар", "dP, %",
        "Pп, МВт", "Qп, Мвар", "Iв н, А", "Iв к, А", "Iдоп, А", "Кз", "Состояние"])
    for br in net.branches:
        bf, bt = net.bus(br.from_bus), net.bus(br.to_bus)
        kind = "трансформатор" if br.kind == "trafo" else "линия"
        flows = pf.branch_flows.get(br.id)
        if not br.in_service or flows is None:
            t.rows.append([f"{bf.id}-{bt.id}", bf.name, bt.name, kind, bf.u_nom] + [None] * 11 + [br.extra.get("i_dop"), None, "откл"])
            t.classes.append(None)
        else:
            s_f, s_t = flows
            sh_f, sh_t = _shunt(net, br, pf)
            sh = sh_f + sh_t
            d = s_f + s_t - sh
            t.rows.append([f"{bf.id}-{bt.id}", bf.name, bt.name, kind, bf.u_nom,
                           s_f.real, s_f.imag, -s_t.real, -s_t.imag, d.real, d.imag,
                           abs(d.real / s_f.real) * 100 if abs(s_f.real) > 1e-9 else None,
                           sh.real, sh.imag,
                           _current(s_f, pf.buses[bf.id].u), _current(s_t, pf.buses[bt.id].u),
                           br.extra.get("i_dop"), load_factor(net, br, s_f), "вкл"])
            t.classes.append(bf.u_nom)
        t.keys.append(br.id)
    return t


def node_branches_table(net: Network, pf: PowerFlowResult, bus_id: int) -> Table:
    """Ветви, связанные с узлом. Pв положителен, когда узел принимает мощность."""
    b = net.bus(bus_id)
    t = Table(f"Ветви, связанные с узлом № {b.id} {b.name}".rstrip(), [
        "Номер", "Наименование узла конца", "Вид", "Pв, МВт", "Qв, Мвар",
        "dP, МВт", "dQ, Мвар", "Qc, Мвар", "Iв, А", "Кз"])
    u = pf.buses[bus_id].u
    g = bus_gens(net, pf, bus_id)
    if g is not None:
        t.rows.append(["-", "", "генератор", g.real, g.imag, None, None, None, _current(g, u), None])
        t.keys.append(None)
        t.classes.append(b.u_nom)
    for br in net.branches:
        if bus_id not in (br.from_bus, br.to_bus) or not br.in_service or br.id not in pf.branch_flows:
            continue
        s_f, s_t = pf.branch_flows[br.id]
        own, other = (s_f, br.to_bus) if br.from_bus == bus_id else (s_t, br.from_bus)
        sh_f, sh_t = _shunt(net, br, pf)
        d = s_f + s_t - sh_f - sh_t
        qc = (sh_f + sh_t).imag if br.kind == "line" else None
        nb = net.bus(other)
        t.rows.append([nb.id, nb.name, "трансформатор" if br.kind == "trafo" else "линия",
                       -own.real, -own.imag, d.real, d.imag, qc, _current(own, u), load_factor(net, br, s_f)])
        t.keys.append(br.id)
        t.classes.append(b.u_nom)
    return t


def balance_table(net: Network, pf: PowerFlowResult) -> Table:
    """Баланс мощности по районам. Потери межрайонной ветви относятся к району, который принимает мощность,
    зарядная мощность межрайонной линии делится пополам. Первая строка «Сумма» по всей сети."""
    t = Table("Баланс мощности по районам", ["Район", "Pг, МВт", "Qг, Мвар", "Pн, МВт", "Qн, Мвар",
                                             "dP, МВт", "dQ, Мвар", "Qc, Мвар", "Pпотр, МВт", "Qпотр, Мвар",
                                             "Pнб, МВт", "Qнб, Мвар"])
    acc: dict = {}

    def add(reg, i, v):
        acc.setdefault(reg, [0.0] * 7)[i] += v

    for b in net.buses:
        g = bus_gens(net, pf, b.id) or 0j
        ld = bus_loads(net, pf, b.id)
        reg = region(b)
        add(reg, 0, g.real), add(reg, 1, g.imag), add(reg, 2, ld.real), add(reg, 3, ld.imag)
    for br in net.branches:
        if not br.in_service or br.id not in pf.branch_flows:
            continue
        s_f, s_t = pf.branch_flows[br.id]
        sh_f, sh_t = _shunt(net, br, pf)
        rf, rt = region(net.bus(br.from_bus)), region(net.bus(br.to_bus))
        d = s_f + s_t
        if br.kind == "line":
            d -= sh_f + sh_t
            add(rf, 6, sh_f.imag), add(rt, 6, sh_t.imag)
        add(rt if s_f.real >= 0 else rf, 4, d.real)
        add(rt if s_f.imag >= 0 else rf, 5, d.imag)

    def row(name, v):
        pg, qg, pn, qn, dp, dq, qc = v
        return [name, pg, qg, pn, qn, dp, dq, qc, pn + dp, qn + dq, pn + dp - pg, qn + dq + qc - qg]

    total = [sum(v[i] for v in acc.values()) for i in range(7)]
    t.rows.append(row("Сумма", total))
    t.keys.append(None)
    t.classes.append(0)
    for reg in sorted(acc):
        t.rows.append(row(reg, acc[reg]))
        t.keys.append(reg)
        t.classes.append(0)  # 0 даёт чёрный цвет, районы без класса напряжения
    return t


def voltage_levels_table(net: Network, pf: PowerFlowResult) -> Table:
    """Уровни напряжений по классам Uном: минимум и максимум по о.е., среднее и среднеквадратичное отклонение от 1."""
    t = Table("Уровни напряжений по Uном", ["Uном, кВ", "Umin, кВ", "Umin, о.е.", "Узел min",
                                           "Umax, кВ", "Umax, о.е.", "Узел max", "Uср, о.е.", "dUск, о.е."])
    groups: dict = {}
    for b in net.buses:
        groups.setdefault(b.u_nom, []).append((pf.buses[b.id].u / b.u_nom, b))
    for cls in sorted(groups, reverse=True):
        g = groups[cls]
        lo, hi = min(g, key=lambda x: x[0]), max(g, key=lambda x: x[0])
        n = len(g)
        t.rows.append([cls, pf.buses[lo[1].id].u, lo[0], f"{lo[1].id} {lo[1].name}".strip(),
                       pf.buses[hi[1].id].u, hi[0], f"{hi[1].id} {hi[1].name}".strip(),
                       sum(x[0] for x in g) / n, math.sqrt(sum((x[0] - 1) ** 2 for x in g) / n)])
        t.keys.append(cls)
        t.classes.append(cls)
    return t


def protocol(net: Network, pf: PowerFlowResult, elapsed: float | None = None) -> str:
    lines = [f"Сеть: {net.name or 'без имени'}",
             f"Узлов {len(net.buses)}, ветвей {len(net.branches)}, генераторов {len(net.generators)}, нагрузок {len(net.loads)}",
             "Метод Ньютона",
             f"Итераций {pf.iterations}",
             "Расчёт сошёлся" if pf.converged else "Расчёт не сошёлся"]
    if elapsed is not None:
        lines.append(f"Время расчёта {elapsed:.3f} с")
    if pf.converged:
        lines.append(f"Потери в сети {pf.losses.real:.3f} МВт, {pf.losses.imag:.3f} Мвар")
        try:
            lines.append(f"Мощность балансирующего узла {slack_p(net, pf):.3f} МВт")
        except StopIteration:
            pass
        for b in net.buses:
            d = (pf.buses[b.id].u - b.u_nom) / b.u_nom * 100
            if abs(d) > 10:
                lines.append(f"Внимание: узел {b.id} {b.name}, отклонение напряжения {d:+.1f} %")
    return "\n".join(lines)


def all_tables(net: Network, pf: PowerFlowResult) -> list[Table]:
    return [node_table(net, pf), branch_table(net, pf), balance_table(net, pf), voltage_levels_table(net, pf)]
