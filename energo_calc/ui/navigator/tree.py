"""Дерево модели без Qt: районы, классы напряжения, подсхемы, фидеры, выключатели. Узел дерева: Node(text, key, children)."""

from dataclasses import dataclass, field

from energo_calc.core import Network
from energo_calc.statics.feeders import FeederRingError, feeder_tree

from ..schema.coloring import energized, islands


@dataclass
class Node:
    text: str
    key: str = ""  # bus:3, branch:7, gen:2, load:5 или пусто у группы
    children: list["Node"] = field(default_factory=list)


def bus_text(b) -> str:
    return f"{b.id} {b.name}".strip()


def branch_text(net: Network, br) -> str:
    kinds = {"line": "Линия", "trafo": "Тр", "switch": "Выкл"}
    names = {b.id: b.name for b in net.buses}
    a, z = names.get(br.from_bus) or br.from_bus, names.get(br.to_bus) or br.to_bus
    return f"{kinds.get(br.kind, br.kind)} {br.from_bus}-{br.to_bus} {a} - {z}"


def _bus_node(net: Network, b) -> Node:
    """Узел с подключёнными генераторами и нагрузками."""
    kids = [Node(f"Генератор {g.id} P {g.p:g}", f"gen:{g.id}") for g in net.generators if g.bus == b.id]
    kids += [Node(f"Нагрузка {x.id} P {x.p:g}", f"load:{x.id}") for x in net.loads if x.bus == b.id]
    return Node(bus_text(b), f"bus:{b.id}", kids)


def _group(title: str, nodes: list[Node]) -> Node:
    return Node(f"{title}: {len(nodes)}", "", nodes)


def build_tree(net: Network, feeders: dict[int, dict] | None = None) -> list[Node]:
    """Корневые группы дерева. feeders: id головной ветви → {"name"}, как в окне фидеров."""
    buses = {b.id: b for b in net.buses}
    roots = []

    regions: dict[str, list] = {}
    for b in net.buses:
        regions.setdefault(b.extra.get("region") or "Без района", []).append(b)
    roots.append(_group("Районы", [_group(r, [_bus_node(net, b) for b in bs]) for r, bs in sorted(regions.items())]))

    levels: dict[float, Node] = {}
    for u in sorted({b.u_nom for b in net.buses}, reverse=True):
        lvl = levels[u] = Node(f"{u:g} кВ")
        lvl.children.append(_group("Узлы", [_bus_node(net, b) for b in net.buses if b.u_nom == u]))
        lvl.children.append(Node("Ветви"))
    for br in net.branches:
        ends = [buses[i].u_nom for i in (br.from_bus, br.to_bus) if i in buses]
        if ends:
            levels[max(ends)].children[1].children.append(Node(branch_text(net, br), f"branch:{br.id}"))
    for lvl in levels.values():
        lvl.children[1].text = f"Ветви: {len(lvl.children[1].children)}"
        lvl.text += f": {len(lvl.children[0].children)} узлов"
    roots.append(Node("Классы напряжения", "", list(levels.values())))

    subs = []
    for n, grp in enumerate(islands(net), 1):
        state = "под напряжением" if energized(net, grp) else "без питания"
        subs.append(_group(f"Подсхема {n} {state}", [_bus_node(net, buses[i]) for i in grp]))
    roots.append(_group("Подсхемы", subs))

    fdr = []
    for head_id, f in (feeders or {}).items():
        name = f.get("name") or f"Фидер {head_id}"
        try:
            elems = feeder_tree(net, head_id, name=name)
        except (FeederRingError, StopIteration):
            fdr.append(Node(f"{name}: кольцо или нет ветви", f"branch:{head_id}"))
            continue
        fdr.append(Node(name, f"branch:{head_id}",
                        [Node("  " * e.depth + branch_text(net, e.branch), f"branch:{e.branch.id}") for e in elems]))
    roots.append(_group("Фидеры", fdr))

    sw = [br for br in net.branches if br.kind == "switch" or br.extra.get("off_from") or br.extra.get("off_to")]
    roots.append(_group("Выключатели", [
        Node(f"{branch_text(net, br)} {'включён' if br.in_service else 'отключён'}", f"branch:{br.id}") for br in sw]))
    return roots
