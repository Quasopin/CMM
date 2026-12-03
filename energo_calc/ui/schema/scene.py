"""Сцена схемы: строит элементы из Network, собирает модель при рисовании, держит режимы и результаты."""

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import QGraphicsScene

from energo_calc.core import Branch, Bus, Generator, Load, Network

from .. import theme
from .coloring import element_colors
from .items import GRID, BranchItem, BusItem, LeafItem, snap

TOOLS = ("select", "bus", "line", "trafo", "switch", "gen", "load")
LAYERS = {"geometry": "Геометрия", "labels": "Подписи", "results": "Результаты"}


def _next_id(items) -> int:
    return max((x.id for x in items), default=0) + 1


class SchemaScene(QGraphicsScene):
    element_selected = Signal(str)  # ключ bus:3 или пусто
    network_changed = Signal()
    properties_requested = Signal(str)
    note_requested = Signal(str)
    message = Signal(str)

    def __init__(self, net: Network | None = None, parent=None):
        super().__init__(parent)
        self.setSceneRect(-2000, -2000, 6000, 6000)
        self.net = net or Network()
        self.edit_mode = True
        self.tool = "select"
        self.color_mode = "voltage"  # режимы в coloring.MODES
        self.mode_colors: dict[str, str] = {}
        self.layers = dict.fromkeys(LAYERS, True)
        self.show_results = False
        self.result = None
        self.notes: dict[str, int] = {}
        self.items_by_key: dict = {}
        self._bus_start: QPointF | None = None
        self._ghost = None
        self.selectionChanged.connect(self._on_selection)
        self.rebuild()

    # построение
    def set_network(self, net: Network) -> None:
        self.net = net
        self.result = None
        self.rebuild()

    def rebuild(self) -> None:
        self.clear()
        self._ghost = None
        self.items_by_key = {}
        self.mode_colors = element_colors(self.net, self.result, self.color_mode)
        lay = self.net.layout
        for bus in self.net.buses:
            k = f"bus:{bus.id}"
            if k in lay:
                self._add(BusItem(bus, lay[k]))
        for br in self.net.branches:
            k = f"branch:{br.id}"
            a, b = self.items_by_key.get(f"bus:{br.from_bus}"), self.items_by_key.get(f"bus:{br.to_bus}")
            if a and b:
                item = BranchItem(br, lay.setdefault(k, {"points": []}))
                self._add(item)
                item.update_geometry(a, b)
        for prefix, objs in (("gen", self.net.generators), ("load", self.net.loads)):
            for o in objs:
                bi = self.items_by_key.get(f"bus:{o.bus}")
                if bi:
                    default = {"ax": 0, "dx": 0, "dy": -4 if prefix == "gen" else 4}
                    self._add(LeafItem(f"{prefix}:{o.id}", o, lay.setdefault(f"{prefix}:{o.id}", default), bi))
        self.apply_mode()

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
        self.net.layout[f"bus:{bus_id}"] = {"x": snap(p.x()) / GRID, "y": snap(p.y()) / GRID, "size": size, "vert": False}
        self._changed(f"bus:{bus_id}")

    def place_all(self) -> int:
        """Нанести все ненарисованные узлы сеткой ниже схемы."""
        missing = [b for b in self.net.buses if f"bus:{b.id}" not in self.net.layout]
        rect = self.itemsBoundingRect()
        y0 = (rect.bottom() if self.items_by_key else 0) / GRID + 8
        for i, b in enumerate(missing):
            self.net.layout[f"bus:{b.id}"] = {"x": (i % 6) * 14, "y": y0 + (i // 6) * 14, "size": 6, "vert": False}
        if missing:
            self._changed("")
        return len(missing)

    def add_branch(self, from_bus: int, to_bus: int, kind: str = "line") -> Branch:
        u = self.net.bus(from_bus).u_nom
        if kind == "trafo":
            br = Branch(_next_id(self.net.branches), from_bus, to_bus, r=1.0, x=40.0, kind="trafo",
                        ratio=u / max(self.net.bus(to_bus).u_nom, 1e-6))
        elif kind == "switch":
            br = Branch(_next_id(self.net.branches), from_bus, to_bus, r=0.0, x=0.001, kind="switch")
        else:
            br = Branch(_next_id(self.net.branches), from_bus, to_bus, r=5.0, x=20.0, b=140.0)
        self.net.branches.append(br)
        self.net.layout[f"branch:{br.id}"] = {"points": []}
        self._changed(f"branch:{br.id}")
        return br

    def add_leaf(self, kind: str, bus_id: int, at: QPointF | None = None):
        if kind == "gen":
            o = Generator(_next_id(self.net.generators), bus_id, p=0.0)
            self.net.generators.append(o)
        else:
            o = Load(_next_id(self.net.loads), bus_id, p=0.0, q=0.0)
            self.net.loads.append(o)
        lay = {"ax": 0, "dx": 0, "dy": -4 if kind == "gen" else 4}
        bi = self.items_by_key.get(f"bus:{bus_id}")
        if at is not None and bi:
            a = bi.attach(at)
            loc = bi.mapFromScene(a)
            lay["ax"] = (loc.y() if bi.vertical() else loc.x()) / GRID
        self.net.layout[f"{kind}:{o.id}"] = lay
        self._changed(f"{kind}:{o.id}")
        return o

    def toggle(self, key: str) -> None:
        obj = self.items_by_key[key].obj
        if hasattr(obj, "in_service"):
            obj.in_service = not obj.in_service
            if key.startswith("branch:"):
                obj.extra["off_from"] = obj.extra["off_to"] = not obj.in_service
            self.refresh()
            self.network_changed.emit()

    def unplace(self, key: str) -> None:
        """Убрать со схемы, запись в модели остаётся."""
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
        kind, _, sid = key.partition(":")
        i = int(sid)
        n = self.net
        if kind == "bus":
            for b in [b for b in n.branches if i in (b.from_bus, b.to_bus)]:
                self.delete(f"branch:{b.id}")
            for g in [g for g in n.generators if g.bus == i]:
                self.delete(f"gen:{g.id}")
            for x in [x for x in n.loads if x.bus == i]:
                self.delete(f"load:{x.id}")
            n.buses = [b for b in n.buses if b.id != i]
        elif kind == "branch":
            n.branches = [b for b in n.branches if b.id != i]
        elif kind == "gen":
            n.generators = [g for g in n.generators if g.id != i]
        elif kind == "load":
            n.loads = [x for x in n.loads if x.id != i]
        n.layout.pop(key, None)
        self._changed("")

    def _changed(self, select: str) -> None:
        self.rebuild()
        if select:
            self.select_key(select)
        self.network_changed.emit()

    # мышь
    def _bus_at(self, p: QPointF):
        for it in self.items(p):
            if isinstance(it, BusItem):
                return it
        return None

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or self.tool == "select" or not self.edit_mode:
            return super().mousePressEvent(e)
        p = e.scenePos()
        if self.tool == "bus":
            if self._bus_start is None:
                self._bus_start = QPointF(snap(p.x()), snap(p.y()))
                self._ghost = self.addLine(p.x(), p.y(), p.x(), p.y(), QPen(theme.color("gray"), 4, Qt.DashLine))
                self.message.emit("Укажите второй край узла")
            else:
                start, self._bus_start = self._bus_start, None
                self.add_bus(start, p)
                self.message.emit("Узел добавлен")
            return
        sel = self.selected_key()
        if not sel.startswith("bus:"):
            self.message.emit("Сначала выделите узел подключения")
            return super().mousePressEvent(e)
        from_bus = int(sel[4:])
        if self.tool in ("line", "trafo", "switch"):
            target = self._bus_at(p)
            if target is None or target.obj.id == from_bus:
                self.message.emit("Укажите узел конца ветви")
                return
            self.add_branch(from_bus, target.obj.id, self.tool)
            self.tool = "select"
            self.message.emit("Ветвь добавлена")
        elif self.tool in ("gen", "load"):
            self.add_leaf(self.tool, from_bus, p)
            self.tool = "select"
            self.message.emit("Объект добавлен")

    def mouseMoveEvent(self, e):
        if self._bus_start is not None and self._ghost is not None:
            p, s = e.scenePos(), self._bus_start
            if abs(p.x() - s.x()) >= abs(p.y() - s.y()):
                self._ghost.setLine(s.x(), s.y(), snap(p.x()), s.y())
            else:
                self._ghost.setLine(s.x(), s.y(), s.x(), snap(p.y()))
        super().mouseMoveEvent(e)

    def mouseDoubleClickEvent(self, e):
        for it in self.items(e.scenePos()):
            if hasattr(it, "key"):
                self.properties_requested.emit(it.key)
                return
        super().mouseDoubleClickEvent(e)

    def cancel_tool(self) -> None:
        self.tool = "select"
        self._bus_start = None
        if self._ghost is not None:
            self.removeItem(self._ghost)
            self._ghost = None
