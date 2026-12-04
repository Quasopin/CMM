"""Правка схемы как в EnergyCS: история отмены, копирование и вставка фрагмента, поворот и отражение.

Всё работает с Network и его layout, без элементов сцены: сцена после правки перестраивается.
Координаты layout в единицах сетки: узел x, y, size, vert; ветвь points; объект узла ax, dx, dy.
"""

import copy
from dataclasses import fields

from energo_calc.core import Network

UNDO_LIMIT = 50


class History:
    """Отмена и повтор: снимки сети целиком. Восстановление меняет поля того же объекта Network,
    поэтому ссылки оболочки и таблиц на сеть остаются верными."""

    def __init__(self):
        self.undo_stack: list[Network] = []
        self.redo_stack: list[Network] = []

    def push(self, snap: Network) -> None:
        self.undo_stack.append(snap)
        del self.undo_stack[:-UNDO_LIMIT]
        self.redo_stack.clear()

    def clear(self) -> None:
        self.undo_stack.clear()
        self.redo_stack.clear()

    def undo(self, net: Network) -> bool:
        if not self.undo_stack:
            return False
        self.redo_stack.append(copy.deepcopy(net))
        restore(net, self.undo_stack.pop())
        return True

    def redo(self, net: Network) -> bool:
        if not self.redo_stack:
            return False
        self.undo_stack.append(copy.deepcopy(net))
        restore(net, self.redo_stack.pop())
        return True


def restore(net: Network, snap: Network) -> None:
    for f in fields(net):
        setattr(net, f.name, getattr(snap, f.name))


# ---------- копирование и вставка ----------

def copy_fragment(net: Network, keys: list[str]) -> dict | None:
    """Фрагмент для буфера: выделенные узлы, их генераторы и нагрузки, ветви между выделенными узлами.
    Узел-звезда трёхобмоточного трансформатора берётся вместе со своими ветвями, если выделены все его узлы."""
    bus_ids = {int(k[4:]) for k in keys if k.startswith("bus:")}
    for b in net.buses:  # звезда трансформатора идёт с ним, если выделены все концы
        if b.extra.get("star") and b.id not in bus_ids:
            ends = {x for br in net.branches if b.id in (br.from_bus, br.to_bus) for x in (br.from_bus, br.to_bus)} - {b.id}
            if ends and ends <= bus_ids:
                bus_ids.add(b.id)
    if not bus_ids:
        return None
    lay = net.layout
    return {
        "buses": [copy.deepcopy(b) for b in net.buses if b.id in bus_ids and f"bus:{b.id}" in lay],
        "branches": [copy.deepcopy(br) for br in net.branches if br.from_bus in bus_ids and br.to_bus in bus_ids],
        "gens": [copy.deepcopy(g) for g in net.generators if g.bus in bus_ids],
        "loads": [copy.deepcopy(x) for x in net.loads if x.bus in bus_ids],
        "layout": {k: copy.deepcopy(v) for k, v in lay.items() if _owner_in(net, k, bus_ids)},
    }


def _owner_in(net: Network, key: str, bus_ids: set[int]) -> bool:
    kind, _, sid = key.partition(":")
    if not sid.isdigit():
        return False
    i = int(sid)
    if kind == "bus":
        return i in bus_ids
    if kind == "branch":
        return any(br.id == i and br.from_bus in bus_ids and br.to_bus in bus_ids for br in net.branches)
    objs = {"gen": net.generators, "load": net.loads}.get(kind, [])
    return any(o.id == i and o.bus in bus_ids for o in objs)


def paste_fragment(net: Network, frag: dict, dx: float, dy: float) -> list[str]:
    """Вставить копию фрагмента со сдвигом dx, dy в единицах сетки. Номера новые. Возвращает ключи узлов."""
    frag = copy.deepcopy(frag)
    nxt = lambda items: max((x.id for x in items), default=0) + 1  # noqa: E731
    bus_map, keys = {}, []
    for b in frag["buses"]:
        old, b.id = b.id, nxt(net.buses)
        bus_map[old] = b.id
        net.buses.append(b)
        lay = frag["layout"].get(f"bus:{old}", {})
        lay["x"], lay["y"] = lay.get("x", 0) + dx, lay.get("y", 0) + dy
        net.layout[f"bus:{b.id}"] = lay
        keys.append(f"bus:{b.id}")
    for br in frag["branches"]:
        old, br.id = br.id, nxt(net.branches)
        br.from_bus, br.to_bus = bus_map[br.from_bus], bus_map[br.to_bus]
        net.branches.append(br)
        lay = frag["layout"].get(f"branch:{old}", {"points": []})
        lay["points"] = [[x + dx, y + dy] for x, y in lay.get("points", [])]
        net.layout[f"branch:{br.id}"] = lay
    for prefix, src, dst in (("gen", frag["gens"], net.generators), ("load", frag["loads"], net.loads)):
        for o in src:
            old, o.id = o.id, nxt(dst)
            o.bus = bus_map[o.bus]
            dst.append(o)
            if (lay := frag["layout"].get(f"{prefix}:{old}")) is not None:
                net.layout[f"{prefix}:{o.id}"] = lay
    return keys


# ---------- поворот и отражение ----------

OPS = {  # линейная часть преобразования в экранных координатах, ось y вниз
    "rot_cw": lambda x, y: (-y, x),
    "rot_ccw": lambda x, y: (y, -x),
    "flip_h": lambda x, y: (-x, y),
    "flip_v": lambda x, y: (x, -y),
}


def _bus_ends(lay: dict) -> tuple[tuple[float, float], tuple[float, float]]:
    x, y, s = lay.get("x", 0), lay.get("y", 0), lay.get("size", 6)
    return (x, y), ((x, y + s) if lay.get("vert") else (x + s, y))


def transform(net: Network, keys: list[str], op: str) -> bool:
    """Повернуть на 90° или отразить выделенное. Один узел поворачивается вокруг своей середины,
    группа узлов вокруг середины рамки; генераторы и нагрузки поворачиваются вместе с узлом.
    Выделенный без узла объект поворачивается вокруг точки подключения, ветвь — изломы вокруг середины."""
    f = OPS[op]
    lay = net.layout
    buses = [int(k[4:]) for k in keys if k.startswith("bus:") and k in lay]
    changed = False
    if buses:
        ends = [p for b in buses for p in _bus_ends(lay[f"bus:{b}"])]
        cx = round((min(p[0] for p in ends) + max(p[0] for p in ends)) / 2)
        cy = round((min(p[1] for p in ends) + max(p[1] for p in ends)) / 2)

        def tp(x, y):
            u, v = f(x - cx, y - cy)
            return cx + u, cy + v
        for b in buses:
            bl = lay[f"bus:{b}"]
            (x1, y1), (x2, y2) = (tp(*p) for p in _bus_ends(bl))
            old_start, old_vert = (bl.get("x", 0), bl.get("y", 0)), bl.get("vert", False)
            bl["x"], bl["y"] = min(x1, x2), min(y1, y2)
            bl["vert"] = abs(x1 - x2) < 1e-9 and bl.get("size", 6) > 0
            for prefix, objs in (("gen", net.generators), ("load", net.loads)):
                for o in objs:
                    ol = lay.get(f"{prefix}:{o.id}")
                    if o.bus != b or ol is None:
                        continue
                    # точка подключения на шине переходит вместе с шиной
                    ax = ol.get("ax", 0)
                    a = (old_start[0], old_start[1] + ax) if old_vert else (old_start[0] + ax, old_start[1])
                    na = tp(*a)
                    ol["ax"] = (na[1] - bl["y"]) if bl["vert"] else (na[0] - bl["x"])
                    ol["dx"], ol["dy"] = f(ol.get("dx", 0), ol.get("dy", 4))
        sel = set(buses)
        for br in net.branches:
            bl = lay.get(f"branch:{br.id}")
            if bl and br.from_bus in sel and br.to_bus in sel:
                bl["points"] = [list(tp(x, y)) for x, y in bl.get("points", [])]
        changed = True
    for k in keys:
        kind, _, sid = k.partition(":")
        ol = lay.get(k)
        if ol is None:
            continue
        if kind in ("gen", "load"):
            objs = net.generators if kind == "gen" else net.loads
            o = next((o for o in objs if o.id == int(sid)), None)
            if o is not None and o.bus not in buses:
                ol["dx"], ol["dy"] = f(ol.get("dx", 0), ol.get("dy", 4))
                changed = True
        elif kind == "branch" and ol.get("points"):
            br = next((b for b in net.branches if b.id == int(sid)), None)
            if br is not None and not (br.from_bus in buses and br.to_bus in buses):
                pts = ol["points"]
                cx = round(sum(p[0] for p in pts) / len(pts))
                cy = round(sum(p[1] for p in pts) / len(pts))
                ol["points"] = [[cx + u, cy + v] for u, v in (f(x - cx, y - cy) for x, y in pts)]
                changed = True
    return changed
