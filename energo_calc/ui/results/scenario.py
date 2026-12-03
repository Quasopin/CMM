"""Сценарий возмущений для динамики и итог расчёта, без Qt."""

from energo_calc.core import DynamicResult, Event

EVENT_KINDS = {
    "short_circuit": "Короткое замыкание в узле",
    "clear_short": "Отключение КЗ в узле",
    "trip_branch": "Отключение ветви",
    "trip_gen": "Отключение генератора",
    "load_step": "Наброс нагрузки",
}
KIND_BY_LABEL = {v: k for k, v in EVENT_KINDS.items()}


def make_event(t: float, kind: str, target: int, r: float = 0.0, x: float = 0.0, dp: float = 0.0, dq: float = 0.0) -> Event:
    params = {}
    if kind == "short_circuit":
        params = {"r": r, "x": x}
    elif kind == "load_step":
        params = {"dp": dp, "dq": dq}
    return Event(t=t, kind=kind, target=target, params=params)


def default_scenario(net) -> list[Event]:
    """Типовой сценарий: трёхфазное КЗ в первом узле с генератором на 0,1 с и его отключение через 0,1 с."""
    gens = [g for g in net.generators if g.in_service]
    if not gens:
        return []
    bus = gens[0].bus
    return [make_event(0.1, "short_circuit", bus), make_event(0.2, "clear_short", bus)]


def summary(res: DynamicResult) -> str:
    """Итог устойчивости: максимальный взаимный угол и наибольшее скольжение."""
    deltas = {k: v for k, v in res.series.items() if k.endswith(":delta")}
    lines = ["Динамическая устойчивость сохраняется" if res.stable else "Динамическая устойчивость нарушена"]
    if res.t:
        lines.append(f"Время расчёта до {res.t[-1]:.2f} с, шагов {len(res.t) - 1}")
    if len(deltas) > 1:
        n = len(res.t)
        spread = [max(v[i] for v in deltas.values()) - min(v[i] for v in deltas.values()) for i in range(n)]
        i = max(range(n), key=spread.__getitem__)
        lines.append(f"Максимальный взаимный угол {spread[i]:.1f} град при t {res.t[i]:.2f} с")
    slips = {k: max(abs(x) for x in v) for k, v in res.series.items() if k.endswith(":slip") and v}
    if slips:
        k = max(slips, key=slips.get)
        lines.append(f"Наибольшее скольжение {slips[k]:.4f} о.е., генератор {k.split(':')[1]}")
    us = [min(v) for k, v in res.series.items() if k.startswith("bus:") and v]
    if us:
        lines.append(f"Наименьшее напряжение в узлах {min(us):.2f} кВ")
    return "\n".join(lines)
