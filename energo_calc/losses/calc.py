"""Технические потери ЭЭ за период и балансы по районам, подсхемам и фидерам.

Метод curves: режим считается на каждый час типовых суток по графикам узлов, энергия умножается
на число суток периода. Метод tau: один режим наибольших нагрузок, нагрузочные потери ΔPнб·τ,
условно-постоянные ΔP·Tпериода. Нагрузочные потери — продольные сопротивления ветвей, условно-постоянные —
холостой ход трансформаторов, поперечная проводимость или корона ВЛ и утечки по изоляторам.
Энергия в МВт·ч. Сеть не меняется: режимы считаются на копии.
"""

import copy
from dataclasses import dataclass, field

from ..core.model import Branch, Network
from ..statics import feeder_tree, solve_power_flow
from .settings import CORONA, HOURS, WEATHER, bus_curve, settings, tau_hours

NO_NAME = "Без района"


@dataclass
class BranchLoss:
    w_load: float = 0.0  # нагрузочные
    w_xx: float = 0.0  # холостой ход трансформатора
    w_shunt: float = 0.0  # поперечная проводимость ВЛ или корона по таблице 326
    w_leak: float = 0.0  # токи утечки по изоляторам

    @property
    def w_const(self) -> float:
        return self.w_xx + self.w_shunt + self.w_leak

    @property
    def total(self) -> float:
        return self.w_load + self.w_const


@dataclass
class Balance:
    kind: str  # Район, Подсхема, Фидер, Сеть
    name: str
    w_gen: float = 0.0  # выработка в группе
    w_import: float = 0.0  # поступление из смежных сетей
    w_load: float = 0.0  # отпуск потребителям
    w_export: float = 0.0  # отпуск в смежные сети
    w_loss_load: float = 0.0
    w_loss_const: float = 0.0

    @property
    def w_in(self) -> float:
        return self.w_gen + self.w_import

    @property
    def w_out(self) -> float:
        return self.w_load + self.w_export

    @property
    def w_loss(self) -> float:
        return self.w_loss_load + self.w_loss_const

    @property
    def unbalance(self) -> float:
        return self.w_in - self.w_out - self.w_loss

    @property
    def loss_pct(self) -> float:
        return 100.0 * self.w_loss / self.w_in if self.w_in > 0 else 0.0


@dataclass
class LossesResult:
    method: str
    period_h: float
    t_max: float = 0.0
    tau: float = 0.0
    branches: dict[int, BranchLoss] = field(default_factory=dict)
    balances: list[Balance] = field(default_factory=list)
    hourly_p: list[float] = field(default_factory=list)  # суммарная нагрузка по часам, МВт
    hourly_dp: list[float] = field(default_factory=list)  # нагрузочные потери по часам, МВт
    failed_hours: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def total(self) -> Balance:
        return next(b for b in self.balances if b.kind == "Сеть")


def branch_class(net: Network, br: Branch) -> float:
    """Класс напряжения ветви: для трансформатора сторона ВН."""
    uf, ut = net.bus(br.from_bus).u_nom, net.bus(br.to_bus).u_nom
    return max(uf, ut) if br.kind == "trafo" else uf


def _scaled(net: Network, hour: int | None, kmax: dict[int, tuple[float, float]] | None = None) -> Network:
    """Копия сети с нагрузками на час hour или на максимум графика при hour=None."""
    n = copy.deepcopy(net)
    for ld in n.loads:
        if hour is None:
            kp, kq = kmax[ld.bus]
        else:
            p, q = bus_curve(net, ld.bus)
            kp, kq = p[hour], q[hour]
        ld.p *= kp
        ld.q *= kq
    return n


def _snapshot(net: Network, n: Network):
    """Режим копии n: потери по ветвям, инъекции и нагрузки узлов, потоки. None если не сошёлся."""
    pf = solve_power_flow(n)
    if not pf.converged:
        return None
    series, shunt, inj = {}, {}, {b.id: 0.0 for b in net.buses}
    for br in n.branches:
        if br.id not in pf.branch_flows:
            continue
        s_f, s_t = pf.branch_flows[br.id]
        uf, ut = pf.buses[br.from_bus].u, pf.buses[br.to_bus].u
        g = br.g * 1e-6
        sh = g * uf * uf if br.kind == "trafo" else g / 2 * (uf * uf + ut * ut)
        shunt[br.id] = sh
        series[br.id] = (s_f + s_t).real - sh
        inj[br.from_bus] += s_f.real
        inj[br.to_bus] += s_t.real
    load = {b.id: 0.0 for b in net.buses}
    for ld in n.loads:
        if ld.in_service:
            # нагрузка постоянной проводимости потребляет P·(U/Uном)², как в Y-матрице режима
            k = (pf.buses[ld.bus].u / net.bus(ld.bus).u_nom) ** 2 if ld.model == "const_z" else 1.0
            load[ld.bus] += ld.p * k
    flows = {k: (v[0].real, v[1].real) for k, v in pf.branch_flows.items()}
    return series, shunt, inj, load, flows


def groups(net: Network) -> list[tuple[str, str, set[int], set[int]]]:
    """Группы баланса: вид, имя, узлы группы, ветви группы."""
    out = []
    for kind, key in (("Район", "region"), ("Подсхема", "subscheme")):
        names: dict[str, set[int]] = {}
        for b in net.buses:
            nm = str(b.extra.get(key, "") or "")
            if nm or kind == "Район":
                names.setdefault(nm or NO_NAME, set()).add(b.id)
        if kind == "Подсхема" and not names:
            continue
        bus_grp = {bid: nm for nm, ids in names.items() for bid in ids}
        for nm, ids in sorted(names.items()):
            brs = set()
            for br in net.branches:
                own = str(br.extra.get(key, "") or "") or bus_grp.get(br.from_bus)
                if own == nm:
                    brs.add(br.id)
            out.append((kind, nm, ids, brs))
    for head, nm in settings(net)["feeders"].items():
        try:
            elems = feeder_tree(net, int(head), name=nm)
        except (ValueError, StopIteration) as e:
            out.append(("Фидер", f"{nm}: {e}", set(), set()))
            continue
        out.append(("Фидер", nm or str(head), {e.child for e in elems}, {e.branch.id for e in elems}))
    out.append(("Сеть", "Итого по сети", {b.id for b in net.buses}, {br.id for br in net.branches}))
    return out


def _accumulate(net: Network, bal: Balance, ids: set[int], brs: set[int], snap, w_flow: float) -> None:
    """Выработка, нагрузка и обмен группы за снимок режима с весом w_flow часов."""
    _, _, inj, load, flows = snap
    for bid in ids:
        bal.w_gen += (inj[bid] + load[bid]) * w_flow  # у БУ может быть меньше нуля
        bal.w_load += load[bid] * w_flow
    for br in net.branches:
        if br.id not in flows:
            continue
        f_in, t_in = br.from_bus in ids, br.to_bus in ids
        if f_in == t_in:
            continue  # внутренняя или чужая ветвь
        if br.id in brs:  # своя ветвь, учёт на чужом конце: поток из смежной сети в ветвь
            p = flows[br.id][1] if f_in else flows[br.id][0]
        else:  # чужая ветвь, учёт на своём конце: поток из группы в ветвь со знаком минус
            p = -(flows[br.id][0] if f_in else flows[br.id][1])
        if p >= 0:
            bal.w_import += p * w_flow
        else:
            bal.w_export -= p * w_flow


def calc_losses(net: Network) -> LossesResult:
    s = settings(net)
    days = float(s["period_days"])
    period_h = HOURS * days
    method = s["method"]
    res = LossesResult(method, period_h)
    grp = groups(net)
    bals = [Balance(k, nm) for k, nm, _, _ in grp]
    for br in net.branches:
        res.branches[br.id] = BranchLoss()

    curves = {ld.bus: bus_curve(net, ld.bus) for ld in net.loads}
    p_hour = [sum(ld.p * curves[ld.bus][0][h] for ld in net.loads if ld.in_service) for h in range(HOURS)]
    res.hourly_p = p_hour

    if method == "tau":
        kmax = {b: (max(p), max(q)) for b, (p, q) in curves.items()}
        p_max = sum(ld.p * kmax[ld.bus][0] for ld in net.loads if ld.in_service)
        if s["curves"] and p_max > 0:
            res.t_max = sum(p_hour) / p_max * days  # Тнб за период по графикам
        else:
            res.t_max = float(s["t_max"]) * days / 365.0
        res.tau = tau_hours(res.t_max * 365.0 / days) * days / 365.0
        snap = _snapshot(net, _scaled(net, None, kmax))
        if snap is None:
            res.warnings.append("Режим наибольших нагрузок не сошёлся")
            res.failed_hours = list(range(HOURS))
            snaps = []
        else:
            snaps = [(snap, res.t_max, res.tau, period_h)]
            res.hourly_dp = [sum(snap[0].values())] * HOURS
    else:
        snaps = []
        for h in range(HOURS):
            snap = _snapshot(net, _scaled(net, h))
            if snap is None:
                res.failed_hours.append(h)
                res.hourly_dp.append(0.0)
                continue
            snaps.append((snap, days, days, days))
            res.hourly_dp.append(sum(snap[0].values()))
        if res.failed_hours:
            res.warnings.append("Не сошлись часы: " + ", ".join(str(h + 1) for h in res.failed_hours))

    corona_types = {br.id: br.extra.get("corona_type") for br in net.branches}
    for snap, w_flow, w_load, w_const in snaps:
        series, shunt = snap[0], snap[1]
        for bid, dp in series.items():
            res.branches[bid].w_load += dp * w_load
        for bid, dp in shunt.items():
            bl = res.branches[bid]
            if net_branch(net, bid).kind == "trafo":
                bl.w_xx += dp * w_const
            elif not corona_types.get(bid):
                bl.w_shunt += dp * w_const
        for bal, (_, _, ids, brs) in zip(bals, grp):
            _accumulate(net, bal, ids, brs, snap, w_flow)

    # корона по таблице 326 и утечки по изоляторам: за год, пересчёт на период
    k_year = days / 365.0
    hours = s["weather_hours"]
    for br in net.branches:
        if br.kind != "line" or not br.in_service:
            continue
        length = float(br.extra.get("length", 0.0) or 0.0)
        ct = corona_types.get(br.id)
        if ct in CORONA and length:
            kw = sum(CORONA[ct][i] * float(hours.get(w, 0.0)) for i, w in enumerate(WEATHER))
            res.branches[br.id].w_shunt += kw * length / 1000.0 * k_year
        leak = s["leak"].get(str(int(branch_class(net, br)))) or s["leak"].get(str(branch_class(net, br)))
        if leak and length:
            res.branches[br.id].w_leak += float(leak) * length * k_year  # тыс кВт·ч = МВт·ч

    for bal, (_, _, _, brs) in zip(bals, grp):
        for bid in brs:
            bal.w_loss_load += res.branches[bid].w_load
            bal.w_loss_const += res.branches[bid].w_const
    res.balances = bals
    return res


def net_branch(net: Network, bid: int) -> Branch:
    return next(b for b in net.branches if b.id == bid)


def structure(net: Network, res: LossesResult) -> list[tuple[float, str, float]]:
    """Структура потерь по классам напряжения: класс, составляющая, МВт·ч."""
    acc: dict[tuple[float, str], float] = {}
    for br in net.branches:
        bl = res.branches.get(br.id)
        if bl is None:
            continue
        u = branch_class(net, br)
        trafo = br.kind == "trafo"
        parts = [("Нагрузочные в трансформаторах" if trafo else "Нагрузочные в линиях", bl.w_load),
                 ("Холостой ход трансформаторов", bl.w_xx),
                 ("Корона и проводимость линий", bl.w_shunt), ("Утечки по изоляторам линий", bl.w_leak)]
        for name, w in parts:
            if w:
                acc[(u, name)] = acc.get((u, name), 0.0) + w
    return [(u, n, w) for (u, n), w in sorted(acc.items(), key=lambda x: (-x[0][0], x[0][1]))]
