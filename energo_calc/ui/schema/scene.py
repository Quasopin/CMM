"""Сцена схемы: строит элементы из Network, собирает модель при рисовании, держит режимы и результаты."""

import copy

from PySide6.QtCore import QLineF, QPointF, Qt, Signal
from PySide6.QtGui import QPen
from PySide6.QtWidgets import QGraphicsItem, QGraphicsScene

from energo_calc.core import Branch, Bus, Generator, Load, Network

from .. import theme
from .coloring import element_colors
from . import ops
from .items import EDGE, GRID, BranchItem, BusItem, LeafItem, snap
from .labels import TEXT_LAYERS, declutter, load_result_view, load_text_layers, save_result_view, save_text_layers

# инструмент ветви: вид ветви в модели, значок, сколько узлов указать (3 у трёхобмоточных: ВН, СН, НН)
BRANCH_TOOLS = {
    "rx": ("line", "none", 2), "switch": ("switch", None, 2), "line": ("line", None, 2), "trafo": ("trafo", None, 2),
    "split": ("trafo", "split", 3), "trafo3": ("trafo", "trafo3", 3), "auto": ("trafo", "auto", 3),
    "reactor": ("reactor", None, 2),
}
# инструмент объекта узла: генератор или вид нагрузки Load.extra["object"]
LEAF_TOOLS = ("gen", "load", "sd", "ad", "shunt_reactor", "bsk")
TOOLS = ("select", "bus", *BRANCH_TOOLS, *LEAF_TOOLS)
# ступень напряжения ниже: конец трансформатора, нарисованный на пустом месте
# у двухобмоточного 110 → 10 кВ, у СН трёхобмоточного 110 → 35 кВ; НН трёхобмоточного 10 кВ
LOWER_U = {1150: 500.0, 750: 330.0, 500: 220.0, 330: 110.0, 220: 110.0, 150: 35.0, 110: 10.0, 35: 10.0, 20: 0.4,
           10: 0.4, 6: 0.4}
MID_U = {**LOWER_U, 110: 35.0}
STAR_TOOLS = {"split", "trafo3", "auto"}
LAYERS = {"geometry": "Геометрия", "labels": "Подписи", "results": "Результаты"}


def _next_id(items) -> int:
    return max((x.id for x in items), default=0) + 1


class SchemaScene(QGraphicsScene):
    element_selected = Signal(str)  # ключ bus:3 или пусто
    network_changed = Signal()
    properties_requested = Signal(str)
    note_requested = Signal(str)
    message = Signal(str)
    tool_finished = Signal()  # элемент поставлен, инструмент сброшен в выбор

    def __init__(self, net: Network | None = None, parent=None):
        super().__init__(parent)
        self.setSceneRect(-2000, -2000, 6000, 6000)
        self.net = net or Network()
        self.edit_mode = True
        self.tool = "select"
        self.color_mode = "voltage"  # режимы в coloring.MODES
        self.mode_colors: dict[str, str] = {}
        self.layers = dict.fromkeys(LAYERS, True)
        self.text_layers = load_text_layers()  # слои текста: номер узла, название, напряжение и другие
        self.result_view = load_result_view()  # вид результатов: pq — P+jQ, current — ток в амперах
        self.show_results = False
        self.result = None
        self._fit_after: set[int] = set()  # шины, которые укоротить после вставки
        self.notes: dict[str, int] = {}
        self.items_by_key: dict = {}
        self._bus_start: QPointF | None = None
        self._ghost = None
        self._picks: list[int] = []
        self._snapshot_taken = self._no_snapshot = False
        self._link_ghost = None  # узлы, уже указанные для ветви или трансформатора
        self.history = ops.History()
        self._press_layout = None  # layout до нажатия: перенос мышью попадает в историю
        self.subscheme = ""  # показанная подсхема, пусто — вся схема
        self.selectionChanged.connect(self._on_selection)
        self.rebuild()

    # построение
    def set_network(self, net: Network) -> None:
        self.net = net
        self.result = None
        self.history.clear()
        self.rebuild()

    # история
    def push_undo(self) -> None:
        """Снимок перед правкой: вызывается в начале каждой операции, меняющей сеть."""
        if self._no_snapshot:
            return
        self.history.push(copy.deepcopy(self.net))

    def undo(self) -> bool:
        self.cancel_tool()
        if self.history.undo(self.net):
            self._changed("")
            return True
        return False

    def redo(self) -> bool:
        self.cancel_tool()
        if self.history.redo(self.net):
            self._changed("")
            return True
        return False

    def rebuild(self) -> None:
        self.clear()
        self._ghost = None
        self._link_ghost = None
        self.items_by_key = {}
        self.mode_colors = element_colors(self.net, self.result, self.color_mode)
        lay = self.net.layout
        for bus in self.net.buses:
            k = f"bus:{bus.id}"
            if k in lay:
                self._add(BusItem(bus, lay[k]))
        lanes: dict = {}  # параллельные ветви одной пары шин: номер полосы и сколько их
        for br in self.net.branches:
            if not lay.get(f"branch:{br.id}", {}).get("points"):
                lanes.setdefault(frozenset((br.from_bus, br.to_bus)), []).append(br.id)
        lane_of = {bid: (i, len(ids)) for ids in lanes.values() for i, bid in enumerate(sorted(ids))}
        for br in self.net.branches:
            k = f"branch:{br.id}"
            a, b = self.items_by_key.get(f"bus:{br.from_bus}"), self.items_by_key.get(f"bus:{br.to_bus}")
            if a and b:
                item = BranchItem(br, lay.setdefault(k, {"points": []}))
                item.lane = lane_of.get(br.id, (0, 1))
                self._add(item)
                item.update_geometry(a, b)
        for prefix, objs in (("gen", self.net.generators), ("load", self.net.loads)):
            for o in objs:
                bi = self.items_by_key.get(f"bus:{o.bus}")
                if bi:
                    default = {"ax": 0, "dx": 0, "dy": -4 if prefix == "gen" else 4}
                    self._add(LeafItem(f"{prefix}:{o.id}", o, lay.setdefault(f"{prefix}:{o.id}", default), bi))
        self.apply_mode()
        self.declutter_labels()
        from .extras import decorate
        decorate(self)  # текстовые заметки, калька, показ одной подсхемы

    @property
    def color_by_voltage(self) -> bool:
        return self.color_mode == "voltage"

    @color_by_voltage.setter
    def color_by_voltage(self, on: bool) -> None:
        self.set_color_mode("voltage" if on else "none")

    def set_color_mode(self, mode: str) -> None:
        self.color_mode = mode
        self.refresh()

    def set_layer(self, layer: str, on: bool) -> None:
        self.layers[layer] = on
        self.refresh()

    def set_text_layer(self, name: str, on: bool) -> None:
        """Включить или выключить слой текста из TEXT_LAYERS на всей схеме."""
        if name in TEXT_LAYERS:
            self.text_layers[name] = on
            save_text_layers(self.text_layers)
            self.refresh()

    def set_result_view(self, view: str) -> None:
        """Вид результатов для всех подписей: pq — мощность P+jQ, current — ток."""
        self.result_view = view if view in ("pq", "current") else "pq"
        save_result_view(self.result_view)
        self.refresh()

    def declutter_labels(self) -> int:
        return declutter([it.label for it in self.items_by_key.values()])

    def _add(self, item) -> None:
        self.addItem(item)
        self.items_by_key[item.key] = item
        self.addItem(item.label)
        item.refresh_label()

    def apply_mode(self) -> None:
        for item in self.items_by_key.values():
            movable = self.edit_mode and not isinstance(item, BranchItem)
            item.setFlag(item.GraphicsItemFlag.ItemIsMovable, movable)

    def bus_moved(self, bus_id: int) -> None:
        a = self.items_by_key.get
        for br in self.net.branches:
            if bus_id in (br.from_bus, br.to_bus) and (it := a(f"branch:{br.id}")):
                it.update_geometry(a(f"bus:{br.from_bus}"), a(f"bus:{br.to_bus}"))
        for prefix, objs in (("gen", self.net.generators), ("load", self.net.loads)):
            for o in objs:
                if o.bus == bus_id and (it := a(f"{prefix}:{o.id}")):
                    it.follow_bus()

    def refresh(self) -> None:
        self.mode_colors = element_colors(self.net, self.result, self.color_mode)
        for it in self.items_by_key.values():
            it.prepareGeometryChange()
            it.update()
            it.refresh_label()
        self.declutter_labels()

    def selected_key(self) -> str:
        sel = self.selectedItems()
        return sel[0].key if len(sel) == 1 and hasattr(sel[0], "key") else ""

    def select_key(self, key: str) -> None:
        self.clearSelection()
        if it := self.items_by_key.get(key):
            it.setSelected(True)

    def _on_selection(self) -> None:
        self.element_selected.emit(self.selected_key())

    # сборка модели
    def add_bus(self, p1: QPointF, p2: QPointF, u_nom: float | None = None) -> Bus:
        self.push_undo()
        if u_nom is None:
            u_nom = self.net.buses[-1].u_nom if self.net.buses else 110.0
        bus = Bus(_next_id(self.net.buses), u_nom=u_nom)
        dx, dy = abs(p2.x() - p1.x()), abs(p2.y() - p1.y())
        vert = dy > dx
        x0, y0 = min(p1.x(), p2.x()), min(p1.y(), p2.y())
        if not vert:
            y0 = p1.y()
        else:
            x0 = p1.x()
        self.net.buses.append(bus)
        self.net.layout[f"bus:{bus.id}"] = {"x": snap(x0) / GRID, "y": snap(y0) / GRID,
                                            "size": round(max(dx, dy) / GRID), "vert": vert}
        self._changed(f"bus:{bus.id}")
        return bus

    def place_bus(self, bus_id: int, p: QPointF, size: int = 6) -> None:
        """Нанести существующий узел модели на схему."""
        self.push_undo()
        self.net.layout[f"bus:{bus_id}"] = {"x": snap(p.x()) / GRID, "y": snap(p.y()) / GRID, "size": size, "vert": False}
        self._changed(f"bus:{bus_id}")

    def place_all(self) -> int:
        """Нанести все ненарисованные узлы сеткой ниже схемы."""
        missing = [b for b in self.net.buses if f"bus:{b.id}" not in self.net.layout]
        rect = self.itemsBoundingRect()
        y0 = (rect.bottom() if self.items_by_key else 0) / GRID + 8
        if missing:
            self.push_undo()
            for i, b in enumerate(missing):
                self.net.layout[f"bus:{b.id}"] = {"x": (i % 6) * 14, "y": y0 + (i // 6) * 14, "size": 6, "vert": False}
            self._changed("")
        return len(missing)

    def add_branch(self, from_bus: int, to_bus: int, kind: str = "line", symbol: str | None = None) -> Branch:
        """Ветвь между узлами. kind: line, trafo, switch, reactor; symbol — значок extra symbol, например none."""
        self.push_undo()
        br = self._new_branch(from_bus, to_bus, kind)
        if symbol:
            br.extra["symbol"] = symbol
        self._changed(f"branch:{br.id}")
        return br

    def _new_branch(self, from_bus: int, to_bus: int, kind: str) -> Branch:
        u = self.net.bus(from_bus).u_nom
        if kind == "trafo":
            br = Branch(_next_id(self.net.branches), from_bus, to_bus, r=1.0, x=40.0, kind="trafo",
                        ratio=u / max(self.net.bus(to_bus).u_nom, 1e-6))
        elif kind == "switch":
            br = Branch(_next_id(self.net.branches), from_bus, to_bus, r=0.0, x=0.001, kind="switch")
        elif kind == "reactor":
            br = Branch(_next_id(self.net.branches), from_bus, to_bus, r=0.0, x=0.17 * max(u, 10.0) / 10.0, kind="reactor",
                        extra={"object": "reactor"})
        else:
            br = Branch(_next_id(self.net.branches), from_bus, to_bus, r=5.0, x=20.0, b=140.0)
        self.net.branches.append(br)
        self.net.layout[f"branch:{br.id}"] = {"points": []}
        return br

    def add_trafo3(self, hv: int, mv: int, lv: int, symbol: str = "trafo3") -> Bus:
        """Трёхобмоточный трансформатор, автотрансформатор или с расщеплённой обмоткой: схема замещения звездой.

        Узел-звезда на напряжении ВН рисуется значком трансформатора, три ветви к шинам ВН, СН, НН без значков.
        Сопротивления по умолчанию в омах, приведённых к ВН; правятся в свойствах ветвей.
        """
        self.push_undo()
        n = self.net
        u = n.bus(hv).u_nom
        star = Bus(_next_id(n.buses), name=f"Звезда {n.bus(hv).name}".strip(), u_nom=u, extra={"star": symbol})
        n.buses.append(star)
        a, others = self.items_by_key.get(f"bus:{hv}"), [self.items_by_key.get(f"bus:{i}") for i in (mv, lv)]
        p = self._star_point(a, [o for o in others if o is not None])
        n.layout[f"bus:{star.id}"] = {"x": p.x() / GRID, "y": p.y() / GRID, "size": 0, "vert": False,
                                      "label": {"hidden": True}}
        x_hv, x_mv, x_lv = (30.0, 1.0, 60.0) if symbol == "auto" else (40.0, 1.0, 25.0)
        for to, x, role in ((hv, x_hv, "hv"), (mv, x_mv, "mv"), (lv, x_lv, "lv")):
            ut = n.bus(to).u_nom
            br = Branch(_next_id(n.branches), star.id, to, r=x / 40.0, x=x, kind="trafo", ratio=u / max(ut, 1e-6),
                        extra={"symbol": "wire", "trafo3": symbol, "winding": role})
            if to == hv:  # к ВН: ветвь от шины к звезде, коэффициент 1
                br.from_bus, br.to_bus, br.ratio = hv, star.id, 1.0
            n.branches.append(br)
            n.layout[f"branch:{br.id}"] = {"points": []}
        self._changed(f"bus:{star.id}")
        return star

    @staticmethod
    def _star_point(a, others) -> QPointF:
        """Место звезды: под точкой подключения к шине ВН, посередине до шин СН и НН."""
        if a is None:
            return QPointF()
        c = (sum((o.scenePos() + o.end_local() / 2 for o in others), QPointF()) / len(others)) if others \
            else a.scenePos() + QPointF(0, 8 * GRID)
        at = a.attach(c)
        if a.vertical():
            d = snap((c.x() - at.x()) / 2)
            d = d if abs(d) >= 4 * GRID else (4 * GRID if d >= 0 else -4 * GRID)
            return QPointF(at.x() + d, at.y())
        d = snap((c.y() - at.y()) / 2)
        d = d if abs(d) >= 4 * GRID else (4 * GRID if d >= 0 else -4 * GRID)
        return QPointF(at.x(), at.y() + d)

    def add_leaf(self, kind: str, bus_id: int, at: QPointF | None = None):
        """Генератор или нагрузка у узла. kind: gen, load, sd, ad, shunt_reactor, bsk; at — место значка на схеме."""
        self.push_undo()
        if kind == "gen":
            o = Generator(_next_id(self.net.generators), bus_id, p=0.0)
            self.net.generators.append(o)
            prefix = "gen"
        else:
            model = "const_z" if kind in ("shunt_reactor", "bsk") else "const_pq"
            o = Load(_next_id(self.net.loads), bus_id, p=0.0, q=0.0, model=model)
            if kind != "load":
                o.extra["object"] = kind
            self.net.loads.append(o)
            prefix = "load"
        bi = self.items_by_key.get(f"bus:{bus_id}")
        vert = bool(bi and bi.vertical())
        side = -4 if kind == "gen" else 4
        lay = {"ax": EDGE / GRID, "dx": side if vert else 0, "dy": 0 if vert else side}
        if at is not None and bi:
            a = bi.attach(at)
            loc = bi.mapFromScene(a)
            lay["ax"] = (loc.y() if vert else loc.x()) / GRID
            d = QPointF(snap(at.x()), snap(at.y())) - a
            if QLineF(QPointF(), d).length() >= 2 * GRID:  # значок там, где кликнули
                lay["dx"], lay["dy"] = d.x() / GRID, d.y() / GRID
        self.net.layout[f"{prefix}:{o.id}"] = lay
        self._changed(f"{prefix}:{o.id}")
        return o

    def toggle(self, key: str) -> None:
        obj = self.items_by_key[key].obj
        if hasattr(obj, "in_service"):
            self.push_undo()
            obj.in_service = not obj.in_service
            if key.startswith("branch:"):
                obj.extra["off_from"] = obj.extra["off_to"] = not obj.in_service
            self.refresh()
            self.network_changed.emit()

    def unplace(self, key: str) -> None:
        """Убрать со схемы, запись в модели остаётся."""
        self.push_undo()
        kind, _, sid = key.partition(":")
        drop = [key]
        if kind == "bus":
            bid = int(sid)
            drop += [f"branch:{b.id}" for b in self.net.branches if bid in (b.from_bus, b.to_bus)]
            drop += [f"gen:{g.id}" for g in self.net.generators if g.bus == bid]
            drop += [f"load:{x.id}" for x in self.net.loads if x.bus == bid]
        for k in drop:
            self.net.layout.pop(k, None)
        self._changed("")

    def delete(self, key: str) -> None:
        """Удалить из модели вместе со связанными ветвями и объектами узла."""
        self.delete_keys([key])

    def delete_keys(self, keys: list[str]) -> int:
        """Удалить несколько элементов одной правкой: одна отмена возвращает все. Возвращает число удалённых."""
        n = self.net
        known = {f"{p}:{o.id}" for p, objs in (("bus", n.buses), ("branch", n.branches), ("gen", n.generators),
                                               ("load", n.loads)) for o in objs}
        keys = [k for k in keys if k in known]
        if not keys:
            return 0
        self.push_undo()
        for k in keys:
            self._delete(k)
        # звезда трансформатора без ветвей не нужна, ветвь звезды без звезды тоже
        stars = [b for b in n.buses if b.extra.get("star")]
        for b in stars:
            if sum(b.id in (br.from_bus, br.to_bus) for br in n.branches) < 3:
                self._delete(f"bus:{b.id}")
        self._changed("")
        return len(keys)

    def _delete(self, key: str) -> None:
        kind, _, sid = key.partition(":")
        i = int(sid)
        n = self.net
        if kind == "bus":
            for b in [b for b in n.branches if i in (b.from_bus, b.to_bus)]:
                self._delete(f"branch:{b.id}")
            for g in [g for g in n.generators if g.bus == i]:
                self._delete(f"gen:{g.id}")
            for x in [x for x in n.loads if x.bus == i]:
                self._delete(f"load:{x.id}")
            n.buses = [b for b in n.buses if b.id != i]
        elif kind == "branch":
            n.branches = [b for b in n.branches if b.id != i]
        elif kind == "gen":
            n.generators = [g for g in n.generators if g.id != i]
        elif kind == "load":
            n.loads = [x for x in n.loads if x.id != i]
        n.layout.pop(key, None)

    # выделение, буфер, поворот
    def selected_keys(self) -> list[str]:
        return [it.key for it in self.selectedItems() if hasattr(it, "key")]

    def select_keys(self, keys) -> None:
        self.blockSignals(True)
        self.clearSelection()
        for k in keys:
            if it := self.items_by_key.get(k):
                it.setSelected(True)
        self.blockSignals(False)
        self._on_selection()

    def select_all(self) -> None:
        self.select_keys(list(self.items_by_key))

    def copy_selection(self) -> dict | None:
        return ops.copy_fragment(self.net, self.selected_keys())

    def paste(self, frag: dict, at: QPointF | None = None) -> list[str]:
        """Вставить фрагмент: левый верхний угол в точку at, иначе со сдвигом на 4 клетки."""
        if not frag or not frag["buses"]:
            return []
        self.push_undo()
        dx = dy = 4
        if at is not None:
            pts = [(v["x"], v["y"]) for k, v in frag["layout"].items() if k.startswith("bus:")]
            dx = round(at.x() / GRID - min(p[0] for p in pts))
            dy = round(at.y() / GRID - min(p[1] for p in pts))
        keys = ops.paste_fragment(self.net, frag, dx, dy)
        self._changed("")
        self.select_keys(keys)
        return keys

    def transform_selection(self, op: str) -> bool:
        """Поворот rot_cw, rot_ccw или отражение flip_h, flip_v выделенного."""
        keys = self.selected_keys()
        if not keys:
            return False
        snap_net = copy.deepcopy(self.net)
        if not ops.transform(self.net, keys, op):
            return False
        self.history.push(snap_net)
        self._changed("")
        self.select_keys(keys)
        return True

    def _changed(self, select: str) -> None:
        self.rebuild()
        if select:
            self.select_key(select)
        self.network_changed.emit()

    FIT_MIN = 6  # шина короче не делается, клеток
    FIT_STEP = 2  # шаг присоединений на шине, клеток

    def fit_buses(self, bus_ids=None) -> int:
        """Укоротить шины по числу присоединений: шаг присоединений две клетки, с краю одна свободная клетка,
        не короче FIT_MIN клеток. Шина только укорачивается, ветви остаются на своих местах, генераторы и нагрузки
        встают на свободные места. Возвращает число изменённых шин."""
        changed = 0
        for it in list(self.items_by_key.values()):
            if not isinstance(it, BusItem) or it.star() or it.is_dot():
                continue
            if bus_ids is not None and it.obj.id not in bus_ids:
                continue
            if self._fit_bus(it):
                changed += 1
        if changed:
            self.declutter_labels()
        return changed

    def _bus_links(self, it: BusItem):
        bid = it.obj.id
        brs = [o for o in self.items_by_key.values()
               if isinstance(o, BranchItem) and bid in (o.obj.from_bus, o.obj.to_bus)]
        leaves = [o for o in self.items_by_key.values() if isinstance(o, LeafItem) and o.bus_item is it]
        return brs, leaves

    def _branch_ts(self, it: BusItem, brs) -> list[float]:
        ts = []
        for o in brs:
            pts = getattr(o, "_pts", None)
            if not pts:
                continue
            for end, q in ((o.obj.from_bus, pts[0]), (o.obj.to_bus, pts[-1])):
                if end == it.obj.id:
                    loc = it.mapFromScene(q)
                    ts.append(loc.y() if it.vertical() else loc.x())
        return ts

    def _set_bus_span(self, it: BusItem, start: float, n: int) -> None:
        """Сдвинуть начало шины на start пикселей вдоль оси и задать длину n клеток; объекты узла стоят на месте."""
        lay = self.net.layout[it.key]
        axis = "y" if it.vertical() else "x"
        lay[axis] = lay.get(axis, 0) + start / GRID
        lay["size"] = n
        _, leaves = self._bus_links(it)
        for lf in leaves:
            lf.lay["ax"] = lf.lay.get("ax", 0) - start / GRID
        it.prepareGeometryChange()
        it.setFlag(QGraphicsItem.ItemSendsGeometryChanges, False)
        it.setPos(lay.get("x", 0) * GRID, lay.get("y", 0) * GRID)
        it.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)
        it.update()
        self.bus_moved(it.obj.id)
        it.label.place()

    def _fit_bus(self, it: BusItem) -> bool:
        brs, leaves = self._bus_links(it)
        ts = self._branch_ts(it, brs)
        if not ts and not leaves:
            return False
        cur = round(it.length() / GRID)
        old_lay = dict(self.net.layout[it.key])
        old_ax = {lf: lf.lay.get("ax", 0) for lf in leaves}
        old_t = {lf: min(max(lf.lay.get("ax", 0) * GRID, it.free_span()[0]), it.free_span()[1]) for lf in leaves}
        conns = len(ts) + len(leaves)
        mid = (min(ts) + max(ts)) / 2 if ts else sum(old_t.values()) / len(old_t)
        n = max(self.FIT_MIN, self.FIT_STEP * conns)
        while n < cur:
            start = snap(mid - n * GRID / 2)
            self._set_bus_span(it, start, n)
            if self._place_leaves(it, brs, leaves, {lf: t - start for lf, t in old_t.items()}):
                return True
            # не вошло: вернуть как было и попробовать длиннее
            self.net.layout[it.key].clear()
            self.net.layout[it.key].update(old_lay)
            for lf, ax in old_ax.items():
                lf.lay["ax"] = ax
            self._set_bus_span(it, 0.0, cur)
            for lf, ax in old_ax.items():
                lf.lay["ax"] = ax
                lf.follow_bus()
            n += self.FIT_STEP
        return False

    def _place_leaves(self, it: BusItem, brs, leaves, want: dict) -> bool:
        """Проверить, что ветви на шине не сошлись в одну точку, и поставить объекты узла на свободные места."""
        ts = sorted(self._branch_ts(it, brs))
        if any(b - a < self.FIT_STEP * GRID - 0.5 for a, b in zip(ts, ts[1:])):
            return False
        lo, hi = it.free_span()
        slots = [lo + k * GRID for k in range(int(round((hi - lo) / GRID)) + 1)]
        free = [t for t in slots if all(abs(t - b) >= self.FIT_STEP * GRID for b in ts)]
        for lf in sorted(leaves, key=lambda x: want[x]):
            if not free:
                return False
            t = min(free, key=lambda f: abs(f - want[lf]))
            lf.lay["ax"] = t / GRID
            lf.follow_bus()
            free = [f for f in free if abs(f - t) >= self.FIT_STEP * GRID]
        return True

    def fit_all_buses(self) -> int:
        """Команда: укоротить все шины схемы по присоединениям, одной отменой."""
        self.push_undo()
        n = self.fit_buses()
        if n:
            self.network_changed.emit()
        else:
            self.history.undo_stack.pop()
        return n

    def bus_u_below(self, u: float) -> float:
        return LOWER_U.get(round(u) if u >= 1 else u, round(u / 10, 3) if u > 1 else u)

    # мышь
    def _bus_at(self, p: QPointF):
        for it in self.items(p):
            if isinstance(it, BusItem):
                return it
        return None

    HINTS = {
        "bus": "Кликните первый и второй край узла",
        "pick0": "Кликните узел начала",
        "pick": "Кликните узел конца или пустое место для нового узла",
        "pick_mv": "Кликните узел СН или пустое место для нового узла",
        "pick_lv": "Кликните узел НН или пустое место для нового узла",
        "leaf": "Кликните место значка у выделенного узла",
        "leaf0": "Кликните узел подключения",
    }

    def start_tool(self, tool: str) -> str:
        """Включить инструмент. Выделенный узел становится узлом начала. Возвращает подсказку."""
        self.cancel_tool()
        self.tool = tool
        sel = self.selected_key()
        if tool in BRANCH_TOOLS and sel.startswith("bus:"):
            self._picks = [int(sel[4:])]
        return self.hint()

    def hint(self) -> str:
        t = self.tool
        if t == "bus":
            return "Укажите второй край узла" if self._bus_start is not None else self.HINTS["bus"]
        if t in BRANCH_TOOLS:
            if not self._picks:
                return self.HINTS["pick0"]
            if t in STAR_TOOLS:
                return self.HINTS["pick_mv" if len(self._picks) == 1 else "pick_lv"]
            return self.HINTS["pick"]
        if t in LEAF_TOOLS:
            return self.HINTS["leaf" if self.selected_key().startswith("bus:") else "leaf0"]
        return ""

    def _finish(self, key: str, text: str) -> None:
        """Элемент поставлен: возврат в режим выбора, новый элемент выделен."""
        self.cancel_tool()
        if self._fit_after:
            self.fit_buses(self._fit_after)
            self._fit_after = set()
        if key:
            self.select_key(key)
        self.tool_finished.emit()
        self.message.emit(text)

    def _end_bus(self, p: QPointF, u: float, like) -> int:
        """Новый узел конца на пустом месте: шина в 6 клеток серединой в точке клика, ориентация как у начала."""
        vert = bool(like and like.vertical())
        x, y = snap(p.x()), snap(p.y())
        bus = Bus(_next_id(self.net.buses), u_nom=u)
        self.net.buses.append(bus)
        self.net.layout[f"bus:{bus.id}"] = {"x": x / GRID - (0 if vert else 3), "y": y / GRID - (3 if vert else 0),
                                            "size": 6, "vert": vert}
        self.rebuild()
        return bus.id

    def _pick_bus(self, p: QPointF) -> None:
        kind, symbol, need = BRANCH_TOOLS[self.tool]
        target = self._bus_at(p)
        if not self._picks:
            if target is None:
                self.message.emit("Сначала кликните узел начала: ветвь начинается от существующего узла")
                return
            self._picks = [target.obj.id]
            self.select_key(target.key)
            self.message.emit(self.hint())
            return
        if target is not None and target.obj.id in self._picks:
            self.message.emit("Этот узел уже указан")
            return
        first = self.items_by_key.get(f"bus:{self._picks[0]}")
        if target is None:  # узел конца рисуется на месте клика
            u = self.net.bus(self._picks[0]).u_nom
            if kind == "trafo":
                if self.tool not in STAR_TOOLS:
                    u = self.bus_u_below(u)
                elif self.tool == "split":  # обе НН одного напряжения
                    u = self.net.bus(self._picks[1]).u_nom if len(self._picks) == 2 else self.bus_u_below(u)
                elif len(self._picks) == 1:  # СН
                    u = MID_U.get(round(u), self.bus_u_below(u))
                else:  # НН
                    u = 10.0 if u >= 35 else 0.4
            if not self._snapshot_taken:
                self.push_undo()
                self._snapshot_taken = True
            bid = self._end_bus(p, u, first)
        else:
            bid = target.obj.id
        self._picks.append(bid)
        if len(self._picks) < need:
            self._update_link_ghost(p)
            self.message.emit(self.hint())
            return
        picks = self._picks
        # снимок уже сделан до нового узла: одна отмена убирает и узел, и ветвь
        self._no_snapshot = self._snapshot_taken
        self._fit_after = set(picks)
        try:
            if self.tool in STAR_TOOLS:
                star = self.add_trafo3(*picks, symbol=self.tool)
                key, text = f"bus:{star.id}", "Трансформатор добавлен"
            else:
                br = self.add_branch(picks[0], picks[1], kind, symbol)
                key, text = f"branch:{br.id}", "Ветвь добавлена"
        finally:
            self._no_snapshot = False
        self._finish(key, text)

    def _place_leaf(self, p: QPointF) -> None:
        sel = self.selected_key()
        target = self._bus_at(p)
        if sel.startswith("bus:") and (target is None or target.key == sel):
            bus_id = int(sel[4:])
        elif target is not None:
            bus_id = target.obj.id
        else:
            self.message.emit(self.HINTS["leaf0"])
            return
        o = self.add_leaf(self.tool, bus_id, p)
        self._fit_after = {bus_id}
        self._finish(f"{'gen' if self.tool == 'gen' else 'load'}:{o.id}", "Объект добавлен")

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.tool == "select" and self.edit_mode:
            self._press_layout = copy.deepcopy(self.net.layout)
        if e.button() != Qt.LeftButton or self.tool == "select" or not self.edit_mode:
            return super().mousePressEvent(e)
        e.accept()  # иначе вид после возврата в выбор начнёт рамку и снимет выделение нового элемента
        p = e.scenePos()
        if self.tool == "bus":
            if self._bus_start is None:
                self._bus_start = QPointF(snap(p.x()), snap(p.y()))
                self._ghost = self.addLine(p.x(), p.y(), p.x(), p.y(), QPen(theme.color("gray"), 4, Qt.DashLine))
                self.message.emit(self.hint())
            else:
                start, self._bus_start = self._bus_start, None
                bus = self.add_bus(start, p)
                self._finish(f"bus:{bus.id}", "Узел добавлен")
            return
        if self.tool in BRANCH_TOOLS:
            self._pick_bus(p)
        elif self.tool in LEAF_TOOLS:
            self._place_leaf(p)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        old, self._press_layout = self._press_layout, None
        if old is not None and old != self.net.layout:  # перенос мышью: снимок с прежним положением
            snap_net = copy.deepcopy(self.net)
            snap_net.layout = old
            self.history.push(snap_net)
            self.declutter_labels()
            self.network_changed.emit()

    def _update_link_ghost(self, p: QPointF) -> None:
        if not self._picks:
            return
        it = self.items_by_key.get(f"bus:{self._picks[-1]}")
        if it is None:
            return
        a = it.attach(p)
        if self._link_ghost is None:
            self._link_ghost = self.addLine(QLineF(a, p), QPen(theme.color("gray"), 1.5, Qt.DashLine))
            self._link_ghost.setZValue(10)
        else:
            self._link_ghost.setLine(QLineF(a, p))

    def mouseMoveEvent(self, e):
        if self._bus_start is not None and self._ghost is not None:
            p, s = e.scenePos(), self._bus_start
            if abs(p.x() - s.x()) >= abs(p.y() - s.y()):
                self._ghost.setLine(s.x(), s.y(), snap(p.x()), s.y())
            else:
                self._ghost.setLine(s.x(), s.y(), s.x(), snap(p.y()))
        if self.tool in BRANCH_TOOLS and self._picks:
            self._update_link_ghost(e.scenePos())
        super().mouseMoveEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self.tool != "select":
            return
        for it in self.items(e.scenePos()):
            if hasattr(it, "key"):
                self.properties_requested.emit(it.key)
                return
        super().mouseDoubleClickEvent(e)

    def cancel_tool(self) -> bool:
        """Сбросить инструмент в выбор. Возвращает True, если был не выбор."""
        was = self.tool != "select" or self._bus_start is not None
        self.tool = "select"
        self._bus_start = None
        self._picks = []
        self._snapshot_taken = False
        for name in ("_ghost", "_link_ghost"):
            g = getattr(self, name, None)
            if g is not None and g.scene() is self:
                self.removeItem(g)
            setattr(self, name, None)
        return was
