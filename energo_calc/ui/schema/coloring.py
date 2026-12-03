"""Режимы раскраски схемы без Qt: ключ элемента → цвет словом. Общий расчёт связности для навигатора."""

import math

from energo_calc.core import Network, PowerFlowResult

# id режима → подпись
MODES = {
    "voltage": "По классу напряжения",
    "loading": "По загрузке Кз",
    "islands": "По связности",
    "switches": "По состоянию выключателей",
    "none": "Без раскраски",
}
ISLAND_COLORS = ["green", "blue", "darkorange", "purple", "teal", "olive", "crimson", "navy"]
DEAD_COLOR = "gray"
NO_DATA_COLOR = "silver"


def islands(net: Network) -> list[list[int]]:
    """Связные части по включённым ветвям. Первой идёт часть с балансирующим узлом."""
    parent = {b.id: b.id for b in net.buses}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for br in net.branches:
        if br.in_service and br.from_bus in parent and br.to_bus in parent:
            parent[root(br.from_bus)] = root(br.to_bus)
    groups: dict[int, list[int]] = {}
    for b in net.buses:
        groups.setdefault(root(b.id), []).append(b.id)
    slack = {b.id for b in net.buses if b.kind == "SLACK"}
    return sorted(groups.values(), key=lambda g: (not slack.intersection(g), min(g)))


def energized(net: Network, group: list[int]) -> bool:
    """Есть ли в части источник: балансирующий узел или включённый генератор."""
    ids = set(group)
    return any(b.kind == "SLACK" for b in net.buses if b.id in ids) or \
        any(g.in_service and g.bus in ids for g in net.generators)


def branch_loading(net: Network, result: PowerFlowResult | None, br) -> float | None:
    """Кз = I / Iдоп по большему из концов. None, если нет результата или Iдоп."""
    i_dop = br.extra.get("i_dop")
    if not result or not i_dop or br.id not in result.branch_flows:
        return None
    best = 0.0
    for s, bus_id in zip(result.branch_flows[br.id], (br.from_bus, br.to_bus)):
        st = result.buses.get(bus_id)
        u = st.u if st else net.bus(bus_id).u_nom
        if u > 0:
            best = max(best, abs(s) / (math.sqrt(3) * u) * 1000)
    return best / float(i_dop)


def loading_color(k: float | None) -> str:
    if k is None:
        return NO_DATA_COLOR
    return "green" if k < 0.8 else "darkorange" if k < 1.0 else "red"


def element_colors(net: Network, result: PowerFlowResult | None, mode: str) -> dict[str, str]:
    """Цвета элементов для режимов loading, islands, switches. Генераторы и нагрузки берут цвет узла."""
    out: dict[str, str] = {}
    if mode == "islands":
        for n, grp in enumerate(islands(net)):
            c = ISLAND_COLORS[n % len(ISLAND_COLORS)] if energized(net, grp) else DEAD_COLOR
            out.update({f"bus:{i}": c for i in grp})
        for br in net.branches:
            out[f"branch:{br.id}"] = out.get(f"bus:{br.from_bus}", DEAD_COLOR) if br.in_service else DEAD_COLOR
    elif mode == "loading":
        out.update({f"bus:{b.id}": "black" for b in net.buses})
        for br in net.branches:
            out[f"branch:{br.id}"] = loading_color(branch_loading(net, result, br)) if br.in_service else DEAD_COLOR
    elif mode == "switches":
        out.update({f"bus:{b.id}": "black" for b in net.buses})
        for br in net.branches:
            off = not br.in_service or br.extra.get("off_from") or br.extra.get("off_to")
            out[f"branch:{br.id}"] = "red" if off else "green" if br.kind == "switch" else "black"
    for prefix, objs in (("gen", net.generators), ("load", net.loads)):
        for o in objs:
            if f"bus:{o.bus}" in out:
                out[f"{prefix}:{o.id}"] = out[f"bus:{o.bus}"] if o.in_service else DEAD_COLOR
    return out
