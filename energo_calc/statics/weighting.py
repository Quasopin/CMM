"""Утяжеление режима по спецификации 6: серия установившихся режимов вдоль траектории приращений.

Сеть на входе не меняется: результат несёт изменённую копию limit_network с параметрами предельного режима,
окно заменяет ею исходную сеть после подтверждения пользователя.
Параметр утяжеления k: состояние = исходное + k · приращения, шаг h начинается с заданного в параметрах
расчёта, по умолчанию 1, и делится пополам при расхождении расчёта.
"""

import copy
import math
from dataclasses import dataclass, field

from ..core.calc_settings import params
from ..core.model import Load, Network
from ..core.results import PowerFlowResult
from .newton import solve_power_flow

MAX_HALVINGS = 10  # значения по умолчанию, рабочие берутся из params(net, "weighting")
SAFETY_STEPS = 1000  # предел числа шагов при «Максимальное число шагов» = 0

BUS_PARAMS = ("p_load", "q_load", "p_gen", "q_gen", "u", "delta")
BRANCH_PARAMS = ("p", "q", "dp", "dq", "i", "delta")


@dataclass
class Action:
    """Строка «Список воздействий»: приращения на один шаг. МВт, Мвар, кВ, град."""

    bus: int
    dp_load: float = 0.0
    dq_load: float = 0.0
    dp_gen: float = 0.0
    dq_gen: float = 0.0
    du: float = 0.0  # снижение заданного модуля, только SLACK и PV
    ddelta: float = 0.0  # только SLACK


@dataclass
class WeightingSettings:
    """Окно «Утяжеление. Общие данные». Ноль в числовых полях означает «не контролировать»."""

    max_steps: int = 0
    u_min: float = 0.0  # о.е.
    u_max: float = 0.0  # о.е.
    tg_phi: float = 0.0
    check_current: bool = False
    trajectory: bool = False


@dataclass
class WeightingResult:
    steps: int
    k: float  # итоговый параметр утяжеления
    stop_reason: str
    limit_network: Network
    result: PowerFlowResult | None
    trajectory: list[dict] = field(default_factory=list)


def action_from_dp(bus: int, dp_load: float, tg_phi: float) -> Action:
    """Ввод dPн: dQн = dPн · tgφ, дальше можно править вручную."""
    return Action(bus, dp_load=dp_load, dq_load=dp_load * tg_phi)


def validate_actions(net: Network, actions: list[Action]) -> list[str]:
    """Сообщения о недопустимых воздействиях, пустой список — всё верно."""
    msgs = []
    for a in actions:
        kind = net.bus(a.bus).kind.upper()
        if a.du and kind not in ("SLACK", "PV"):
            msgs.append(f"Узел {a.bus}: утяжеление по напряжению возможно только для балансирующих узлов "
                        "и узлов с заданным модулем напряжения")
        if a.ddelta and kind != "SLACK":
            msgs.append(f"Узел {a.bus}: утяжеление по углу напряжения возможно только для балансирующих узлов")
    return msgs


def _apply(base: Network, actions: list[Action], k: float) -> Network:
    """Копия исходной сети при параметре утяжеления k."""
    net = copy.deepcopy(base)
    next_load = max((ld.id for ld in net.loads), default=0) + 1
    for a in actions:
        bus = net.bus(a.bus)
        loads = [ld for ld in net.loads if ld.bus == a.bus and ld.in_service and not ld.extra.get("weighting")]
        if a.dp_load or a.dq_load:
            if loads:
                loads[0].p += k * a.dp_load
                loads[0].q += k * a.dq_load
            else:
                net.loads.append(Load(next_load, a.bus, k * a.dp_load, k * a.dq_load, extra={"weighting": "load"}))
                next_load += 1
        gens = [g for g in net.generators if g.bus == a.bus and g.in_service]
        if a.dp_gen:
            if gens:
                gens[0].p += k * a.dp_gen
            else:  # генерации нет: учитываем отрицательной нагрузкой
                net.loads.append(Load(next_load, a.bus, -k * a.dp_gen, 0.0, extra={"weighting": "gen_p"}))
                next_load += 1
        if a.dq_gen:  # Q генерации задаётся только в узлах PQ, учитываем отрицательной нагрузкой
            net.loads.append(Load(next_load, a.bus, 0.0, -k * a.dq_gen, extra={"weighting": "gen_q"}))
            next_load += 1
        if a.du and bus.u_set is not None:
            bus.u_set -= k * a.du
        if a.ddelta:
            bus.angle_set += k * a.ddelta
    return net


def _current(net: Network, res: PowerFlowResult, br_id: int) -> float:
    """Ток в начале ветви, А."""
    br = next(b for b in net.branches if b.id == br_id)
    s_f, _ = res.branch_flows[br_id]
    u = res.buses[br.from_bus].u
    return abs(s_f) / (math.sqrt(3) * u) * 1000 if u > 0 else 0.0


def _over_current(net: Network, res: PowerFlowResult, i_dop: dict[int, float]) -> bool:
    return any(br_id in res.branch_flows and lim > 0 and _current(net, res, br_id) > lim
               for br_id, lim in i_dop.items())


def _voltage_stop(net: Network, res: PowerFlowResult, s: WeightingSettings) -> str:
    for b in net.buses:
        u = res.buses[b.id].u / b.u_nom
        if s.u_min > 0 and u < s.u_min:
            return f"Напряжение в узле {b.id} ниже критического"
        if s.u_max > 0 and u >= s.u_max:
            return f"Напряжение в узле {b.id} достигло критического максимума"
    return ""


def _snapshot(net: Network, res: PowerFlowResult, step: int, k: float,
              ctrl_buses: list[int], ctrl_branches: list[int]) -> dict:
    """Значения контролируемых параметров на шаге."""
    buses = {}
    for bid in ctrl_buses:
        loads = [ld for ld in net.loads if ld.bus == bid and ld.in_service]
        gens = [g for g in net.generators if g.bus == bid and g.in_service]
        weight_gen = [ld for ld in loads if ld.extra.get("weighting") in ("gen_p", "gen_q")]
        real = [ld for ld in loads if ld not in weight_gen]
        st = res.buses[bid]
        buses[bid] = {
            "p_load": sum(ld.p for ld in real), "q_load": sum(ld.q for ld in real),
            "p_gen": sum(g.p for g in gens) - sum(ld.p for ld in weight_gen),
            "q_gen": sum(res.gen_q.get(g.id, 0.0) for g in gens) - sum(ld.q for ld in weight_gen),
            "u": st.u, "delta": st.angle,
        }
    branches = {}
    for br_id in ctrl_branches:
        if br_id not in res.branch_flows:
            continue
        br = next(b for b in net.branches if b.id == br_id)
        s_f, s_t = res.branch_flows[br_id]
        branches[br_id] = {
            "p": s_f.real, "q": s_f.imag, "dp": (s_f + s_t).real, "dq": (s_f + s_t).imag,
            "i": _current(net, res, br_id),
            "delta": res.buses[br.from_bus].angle - res.buses[br.to_bus].angle,
        }
    return {"step": step, "k": k, "buses": buses, "branches": branches}


def run_weighting(net: Network, actions: list[Action], settings: WeightingSettings | None = None,
                  i_dop: dict[int, float] | None = None, ctrl_buses: list[int] | None = None,
                  ctrl_branches: list[int] | None = None, tol: float | None = None,
                  max_iter: int | None = None) -> WeightingResult:
    """Утяжеление по алгоритму 6.0. i_dop — допустимый ток ветвей в А по id, окно берёт его из справочника."""
    s = settings or WeightingSettings()
    wp = params(net, "weighting")
    max_halvings = int(wp["max_halvings"])
    i_dop = i_dop or {}
    msgs = validate_actions(net, actions)
    if msgs:
        raise ValueError("; ".join(msgs))
    ctrl_buses = list(ctrl_buses or [])
    ctrl_branches = list(ctrl_branches or [])

    def solve(k):
        n = _apply(net, actions, k)
        try:
            r = solve_power_flow(n, tol=tol, max_iter=max_iter)
        except (ValueError, ArithmeticError, IndexError):
            return n, None
        return n, (r if r.converged else None)

    cur_net, cur_res = solve(0.0)
    if cur_res is None:
        return WeightingResult(0, 0.0, "Исходный режим не сходится", cur_net, None)
    traj = [_snapshot(cur_net, cur_res, 0, 0.0, ctrl_buses, ctrl_branches)] if s.trajectory else []
    limit_steps = s.max_steps if s.max_steps > 0 else int(wp["safety_steps"])

    k, h, step, halvings = 0.0, float(wp["step"]), 0, 0
    reason = ""
    while not reason:
        if step >= limit_steps:
            reason = "Достигнуто максимальное число шагов"
            break
        n_try, r_try = solve(k + h)
        if r_try is None:
            halvings += 1
            if halvings > max_halvings:
                reason = f"Предельный режим: расчёт не сходится после {max_halvings} делений шага"
                break
            h /= 2
            continue
        if s.check_current and _over_current(n_try, r_try, i_dop):
            lo, hi = 0.0, h  # подбор параметра, при котором ток не больше допустимого
            for _ in range(max_halvings):
                mid = (lo + hi) / 2
                n_mid, r_mid = solve(k + mid)
                if r_mid is not None and not _over_current(n_mid, r_mid, i_dop):
                    lo, cur_net, cur_res = mid, n_mid, r_mid
                else:
                    hi = mid
            if lo > 0:
                k += lo
                step += 1
                if s.trajectory:
                    traj.append(_snapshot(cur_net, cur_res, step, k, ctrl_buses, ctrl_branches))
            reason = "Ток ветви достиг допустимого"
            break
        k += h
        step += 1
        cur_net, cur_res = n_try, r_try
        if s.trajectory:
            traj.append(_snapshot(cur_net, cur_res, step, k, ctrl_buses, ctrl_branches))
        reason = _voltage_stop(cur_net, cur_res, s)
    return WeightingResult(step, k, reason, cur_net, cur_res, traj)
