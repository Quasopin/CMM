"""Элементы схемы: узел-шина или кружок, ветвь, генератор, нагрузка. Геометрия хранится в Network.layout в единицах сетки.

Условные обозначения рисует модуль symbols.
"""

from PySide6.QtCore import QLineF, QPointF, QRectF, QSettings, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainterPath, QPainterPathStroker, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QGraphicsItem

from .. import theme
from . import symbols
from .labels import LabelItem
from .colors import SELECTED_COLOR, voltage_color

GRID = 10.0  # пикселей сцены на единицу чертежа
EDGE = GRID  # свободный край шины без присоединений
# выводы обмоток значков трёхобмоточных трансформаторов в координатах V11 (ВН сверху): точка и направление наружу
STAR_TERMINALS = {
    "trafo3": {"hv": ((0, -15), (0, -1)), "lv": ((0, 19), (0, 1)), "mv": ((22, 2), (1, 0))},
    "split": {"hv": ((0, -15), (0, -1)), "lv1": ((-8, 20), (0, 1)), "lv2": ((8, 20), (0, 1)),
              "mv": ((-8, 20), (0, 1)), "lv": ((8, 20), (0, 1))},
    "auto": {"hv": ((0, -27), (0, -1)), "lv": ((0, 27), (0, 1)), "mv": ((-13, -6), (-1, 0))},
}
FONT = QFont("Arial", 8)


def snap(v: float) -> float:
    return round(v / GRID) * GRID


ORTHO_KEY = "schema/ortho"
_ortho: bool | None = None


def ortho_enabled() -> bool:
    """Режим линий только по горизонтали и вертикали; выбор хранится в QSettings, по умолчанию включён."""
    global _ortho
    if _ortho is None:
        _ortho = QSettings("EnergoCalc", "EnergoCalc").value(ORTHO_KEY, True, type=bool)
    return _ortho


def set_ortho(on: bool) -> None:
    global _ortho
    _ortho = bool(on)
    QSettings("EnergoCalc", "EnergoCalc").setValue(ORTHO_KEY, _ortho)


def _vertical(a: QPointF, b: QPointF) -> bool:
    return abs(a.x() - b.x()) < 0.5


def orthogonal(pts: list[QPointF], start_vertical: bool, end_vertical: bool | None = None) -> list[QPointF]:
    """Ломаная только из горизонталей и вертикалей, как трассы в V11.

    Косой участок получает излом. Первый участок выходит перпендикулярно шине начала, последний при
    заданном end_vertical входит перпендикулярно шине конца; если для этого нужно два излома, ставится ступенька
    посередине. Точки на одной прямой убираются.
    """
    if len(pts) < 2 or not ortho_enabled():
        return list(pts)
    res = [QPointF(pts[0])]
    for i, b in enumerate(pts[1:], start=1):
        a = res[-1]
        if abs(a.x() - b.x()) > 0.5 and abs(a.y() - b.y()) > 0.5:
            came_v = _vertical(res[-2], a) if len(res) > 1 else start_vertical
            want = end_vertical if i == len(pts) - 1 else None
            if want is not None and want == came_v:
                if came_v:
                    my = snap((a.y() + b.y()) / 2)
                    res += [QPointF(a.x(), my), QPointF(b.x(), my)]
                else:
                    mx = snap((a.x() + b.x()) / 2)
                    res += [QPointF(mx, a.y()), QPointF(mx, b.y())]
            else:
                res.append(QPointF(a.x(), b.y()) if came_v else QPointF(b.x(), a.y()))
        if QLineF(res[-1], b).length() > 0.5:
            res.append(QPointF(b))
    out = [res[0]]
    for i in range(1, len(res) - 1):
        a, b, c = out[-1], res[i], res[i + 1]
        if (_vertical(a, b) and _vertical(b, c)) or (abs(a.y() - b.y()) < 0.5 and abs(b.y() - c.y()) < 0.5):
            continue
        out.append(b)
    if len(res) > 1:
        out.append(res[-1])
    return out


def simplify_bends(pts: list[QPointF]) -> list[list[float]]:
    """Изломы ломаной без концов у шин: повторы и точки на одной прямой с соседями убираются."""
    out: list[QPointF] = []
    for p in pts:
        if out and QLineF(out[-1], p).length() < 0.5:
            continue
        out.append(p)
    i = 1
    while i < len(out) - 1:
        a, b, c = out[i - 1], out[i], out[i + 1]
        if (_vertical(a, b) and _vertical(b, c)) or (abs(a.y() - b.y()) < 0.5 and abs(b.y() - c.y()) < 0.5):
            out.pop(i)
        else:
            i += 1
    inner = out[1:-1]
    if not inner and len(out) == 2:  # прямая: середина держит её на месте, иначе трасса вернётся к середине шин
        inner = [QLineF(out[0], out[1]).center()]
    return [[round(p.x() / GRID, 3), round(p.y() / GRID, 3)] for p in inner]


def bus_u(sch, bus_id: int) -> float:
    """Напряжение узла по расчёту, иначе номинальное, кВ."""
    st = sch.result.buses.get(bus_id) if sch.result else None
    if st is not None and st.u > 0:
        return st.u
    try:
        return sch.net.bus(bus_id).u_nom
    except StopIteration:
        return 1.0


def current_a(s: complex, u_kv: float) -> float:
    """Ток по полной мощности МВА и линейному напряжению кВ, А."""
    return abs(s) * 1000.0 / (3 ** 0.5 * max(u_kv, 1e-6))


class SchemaItem(QGraphicsItem):
    """Общая часть: ключ объекта как у заметок, доступ к сцене, значок заметки."""

    def __init__(self, key: str, obj):
        super().__init__()
        self.key = key
        self.obj = obj
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setAcceptHoverEvents(True)
        self.label = LabelItem(self)  # надпись: состав и положение в lay["label"]

    def refresh_label(self) -> None:
        if hasattr(self, "lay"):
            self.label.refresh()

    def label_base(self) -> QPointF:
        """Точка элемента, от которой отсчитывается сдвиг перенесённой надписи."""
        return QPointF(0, 0)

    def label_box(self) -> QRectF:
        """Рамка значка, вокруг которой ставится надпись справа, слева, сверху или снизу."""
        return QRectF(-12, -12, 24, 24)

    @property
    def sch(self):
        return self.scene()

    def color(self, u_nom: float, enabled: bool = True) -> QColor:
        if self.isSelected():
            return theme.color(SELECTED_COLOR)
        sch = self.sch
        mode = sch.color_mode if sch is not None else "voltage"
        if mode == "voltage":
            return voltage_color(u_nom, enabled)
        if mode == "none":
            return theme.color("black" if enabled else "gray")
        return theme.color(sch.mode_colors.get(self.key, "black" if enabled else "gray"))

    def on(self, layer: str) -> bool:
        """Слой включён: geometry, labels, results."""
        return self.sch is None or self.sch.layers.get(layer, True)

    def paint_note(self, painter, at: QPointF) -> None:
        n = self.sch.notes.get(self.key, 0) if self.sch else 0
        if not n or not self.on("labels"):
            return
        r = QRectF(at.x(), at.y() - 10, 11, 11)
        painter.setPen(QPen(theme.color("darkgoldenrod"), 1))
        painter.setBrush(theme.color("gold"))
        painter.drawRect(r)
        painter.setFont(QFont("Arial", 6))
        painter.drawText(r, Qt.AlignCenter, str(n))

    def note_rect(self) -> QRectF:
        return QRectF()

    def result_lines(self) -> list[str]:
        return []


class BusItem(SchemaItem):
    def __init__(self, bus, lay: dict):
        super().__init__(f"bus:{bus.id}", bus)
        self.lay = lay
        self.setZValue(2)
        self.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)
        self.setPos(lay.get("x", 0) * GRID, lay.get("y", 0) * GRID)

    # геометрия
    def length(self) -> float:
        return self.lay.get("size", 6) * GRID

    def vertical(self) -> bool:
        return bool(self.lay.get("vert", False))

    def end_local(self) -> QPointF:
        return QPointF(0, self.length()) if self.vertical() else QPointF(self.length(), 0)

    def is_dot(self) -> bool:
        return self.length() == 0

    def star(self) -> str:
        """Узел-звезда трёхобмоточного трансформатора: вид значка trafo3, split, auto или пусто."""
        return str(self.obj.extra.get("star") or "") if self.is_dot() else ""

    def star_geometry(self) -> tuple[float, QColor, QColor]:
        """Угол значка от шины ВН к звезде и цвета обмоток ВН и самой низкой стороны."""
        sch, ang = self.sch, 90.0
        c1 = c2 = self.color(self.obj.u_nom)
        if sch is None:
            return ang, c1, c2
        ends = []
        for br in sch.net.branches:
            if self.obj.id in (br.from_bus, br.to_bus):
                other = br.from_bus if br.to_bus == self.obj.id else br.to_bus
                if (it := sch.items_by_key.get(f"bus:{other}")) is not None:
                    ends.append((br, it))
        hv = next((it for br, it in ends if br.to_bus == self.obj.id), None)
        if hv is not None:
            a = hv.attach(self.scenePos())
            if QLineF(a, self.scenePos()).length() > 0.5:
                ang = -QLineF(a, self.scenePos()).angle()
        low = min((it for _, it in ends), key=lambda it: it.obj.u_nom, default=None)
        if low is not None:
            c2 = self.color(low.obj.u_nom)
        return ang, c1, c2

    def winding_color(self, role: str):
        """Цвет обмотки звезды по напряжению шины, к которой идёт её вывод; None, если вывода нет."""
        sch = self.sch
        if sch is None:
            return None
        for br in sch.net.branches:
            if self.obj.id in (br.from_bus, br.to_bus) and br.extra.get("winding") == role:
                other = br.to_bus if br.from_bus == self.obj.id else br.from_bus
                if (it := sch.items_by_key.get(f"bus:{other}")) is not None:
                    return self.color(it.obj.u_nom)
        return None

    def label_box(self) -> QRectF:
        if self.is_dot():
            return QRectF(-5, -5, 10, 10)
        return QRectF(QPointF(0, 0), self.end_local()).normalized().adjusted(0, -2, 0, 2)

    def boundingRect(self) -> QRectF:
        e = self.end_local()
        if self.star():
            return QRectF(-40, -40, 130, 80)
        return QRectF(QPointF(0, 0), e).normalized().adjusted(-8, -34, 90, 34)

    def shape(self) -> QPainterPath:
        p = QPainterPath()
        if self.star():
            p.addEllipse(QPointF(0, 0), 20, 20)
        elif self.is_dot():
            p.addEllipse(QPointF(0, 0), 7, 7)
        else:
            p.addRect(QRectF(QPointF(0, 0), self.end_local()).normalized().adjusted(-4, -4, 4, 4))
        return p

    def attach(self, toward: QPointF) -> QPointF:
        """Точка присоединения ветви: ближайшая точка шины к направлению ветви, в координатах сцены."""
        if self.is_dot():
            return self.scenePos()
        loc = self.mapFromScene(toward)
        lo, hi = self.free_span()
        if self.vertical():
            y = min(max(snap(loc.y()), lo), hi)
            return self.mapToScene(QPointF(0, y))
        x = min(max(snap(loc.x()), lo), hi)
        return self.mapToScene(QPointF(x, 0))

    def free_span(self) -> tuple[float, float]:
        """Часть шины для присоединений: край в одну клетку остаётся свободным, если шина длиннее двух клеток."""
        n = self.length()
        return (EDGE, n - EDGE) if n > 2 * EDGE else (0.0, n)

    def axis_point(self, t: float) -> QPointF:
        """Точка шины на расстоянии t от её начала, в координатах сцены; t ограничено свободной частью."""
        lo, hi = self.free_span()
        t = min(max(snap(t), lo), hi)
        return self.mapToScene(QPointF(0, t) if self.vertical() else QPointF(t, 0))

    def terminal(self, role: str) -> tuple[QPointF, QPointF] | None:
        """Вывод обмотки звезды трансформатора: точка на окружности обмотки и направление наружу, в сцене.
        role: hv, mv, lv, lv1, lv2."""
        kind = self.star()
        pt = STAR_TERMINALS.get(kind, {}).get(role)
        if pt is None:
            return None
        ang = self.star_geometry()[0]
        (dx, dy), (ox, oy) = pt
        t = QTransform().rotate(ang)
        if self.star_mirror(ang):
            t.scale(1, -1)
        # координаты V11: ВН сверху, ось вниз; в значке ось ветви по +x
        loc = t.map(symbols.V(dx, dy))
        out = t.map(symbols.V(ox, oy))
        return self.scenePos() + loc, out

    def star_mirror(self, ang: float) -> bool:
        """Отразить значок звезды, когда шина СН лежит по другую сторону оси, чем обмотка СН на значке:
        тогда провод СН выходит прямо к своей шине, а не через значок."""
        sch, kind = self.sch, self.star()
        pt = STAR_TERMINALS.get(kind, {}).get("mv")
        if sch is None or pt is None:
            return False
        sid = self.obj.id
        outs = sorted((br for br in sch.net.branches if br.from_bus == sid),
                      key=lambda br: (-sch.net.bus(br.to_bus).u_nom, br.id))
        mv = next((br for br in outs if br.extra.get("winding") == "mv"), outs[0] if outs else None)
        it = sch.items_by_key.get(f"bus:{mv.to_bus}") if mv else None
        if it is None:
            return False
        v = QTransform().rotate(-ang).map(it.scenePos() + it.end_local() / 2 - self.scenePos())
        side = symbols.V(*pt[0]).y()
        return abs(v.y()) > 0.5 and (v.y() > 0) != (side > 0)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange:
            return QPointF(snap(value.x()), snap(value.y()))
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.lay["x"] = self.pos().x() / GRID
            self.lay["y"] = self.pos().y() / GRID
            self.label.place()
            if self.sch:
                self.sch.bus_moved(self.obj.id)
        return super().itemChange(change, value)

    def result_lines(self) -> list[str]:
        sch = self.sch
        if not (sch and sch.show_results and self.on("results") and sch.result) or self.star():
            return []
        st = sch.result.buses.get(self.obj.id)
        if st is None:
            return []
        return [f"{st.u:.2f} кВ  {st.angle:.2f}°"]

    def paint(self, painter, option, widget=None):
        c = self.color(self.obj.u_nom)
        painter.setFont(FONT)
        if self.on("geometry"):
            if self.star():
                ang, c1, c2 = self.star_geometry()
                c3 = self.winding_color("mv")
                if self.isSelected():
                    c1 = c2 = c3 = c
                painter.save()
                painter.rotate(ang)
                if self.star_mirror(ang):  # обмотка СН со стороны своей шины
                    painter.scale(1, -1)
                symbols.draw_branch_symbol(painter, self.star(), QPointF(0, 0), 0.0, c1, c2, c3=c3)
                painter.restore()
            elif self.is_dot():
                painter.setPen(QPen(c, 2))
                painter.setBrush(QBrush(c))
                painter.drawEllipse(QPointF(0, 0), 4, 4)
            else:
                painter.setPen(QPen(c, 4, Qt.SolidLine, Qt.FlatCap))
                painter.drawLine(QPointF(0, 0), self.end_local())
                if self.isSelected():
                    painter.setPen(QPen(theme.color("black"), 1))
                    painter.setBrush(theme.color("white"))
                    m = self.end_local() / 2
                    painter.drawRect(QRectF(m.x() - 3, m.y() - 3, 6, 6))
        self.paint_note(painter, QPointF(-12, -4))


class BranchItem(SchemaItem):
    def __init__(self, branch, lay: dict):
        super().__init__(f"branch:{branch.id}", branch)
        self.lay = lay
        self.setZValue(1)
        self._path = QPainterPath()
        self._pts: list[QPointF] = []
        self._u = (110.0, 110.0)

    def winding(self, star_side: "BusItem") -> str:
        """Какой обмотке звезды принадлежит ветвь: hv, mv, lv."""
        w = self.obj.extra.get("winding")
        if w:
            return w
        if self.obj.to_bus == star_side.obj.id:
            return "hv"
        sch = self.sch
        if sch is None:
            return "lv"
        # к СН и НН: ветвь к шине большего напряжения — СН; при равных напряжениях по порядку номеров
        sid = star_side.obj.id
        outs = sorted((br for br in sch.net.branches if br.from_bus == sid),
                      key=lambda br: (-sch.net.bus(br.to_bus).u_nom, br.id))
        return "mv" if outs and outs[0].id == self.obj.id else "lv"

    def update_geometry(self, a: BusItem, b: BusItem) -> None:
        self.prepareGeometryChange()
        bends = [QPointF(x * GRID, y * GRID) for x, y in self.lay.get("points", [])]
        start = end = None  # вывод обмотки звезды: точка и направление
        if a.star():
            start = a.terminal(self.winding(a))
        if b.star():
            end = b.terminal(self.winding(b))
        auto = None if bends or start or end else self.lane_route(a, b)
        if auto is not None:
            pts = auto
        else:
            first = bends[0] if bends else (end[0] if end else b.scenePos() + b.end_local() / 2)
            last = bends[-1] if bends else (start[0] if start else a.scenePos() + a.end_local() / 2)
            head = [start[0], start[0] + start[1] * GRID] if start else [a.attach(first)]
            tail = [end[0] + end[1] * GRID, end[0]] if end else [b.attach(last)]
            sv = abs(start[1].x()) < 0.5 if start else not a.vertical()
            ev = abs(end[1].x()) < 0.5 if end else not b.vertical()
            # выход из шины и вход в шину перпендикулярно ей, без косых участков; у звезды прямо от обмотки
            pts = orthogonal([*head, *bends, *tail], sv, ev)
        self._pts = pts
        ua, ub = a.obj.u_nom, b.obj.u_nom
        if a.star():  # вывод обмотки от звезды целиком цвета своей стороны, а не ВН звезды
            ua = ub
        if b.star():
            ub = ua
        self._u = (ua, ub)
        self._star_end = (bool(a.star()), bool(b.star()))  # у звезды трансформатора выключателя нет
        path = QPainterPath(pts[0])
        for p in pts[1:]:
            path.lineTo(p)
        self._path = path
        self.update()
        self.label.place()

    def lane_route(self, a: BusItem, b: BusItem) -> list[QPointF] | None:
        """Маршрут без изломов из layout. Параллельные ветви между одной парой шин идут вложенными
        прямоугольниками: внутренняя ближе к шинам, внешняя дальше. Шины рядом на одном уровне соединяются
        скобой снизу. Возвращает None, когда подходит обычная трасса."""
        k, n = getattr(self, "lane", (0, 1))
        if a.is_dot() or b.is_dot() or a.vertical() or b.vertical():
            if n == 1:
                return None
            # вертикальные шины и точки: только раздвинуть точки присоединения
            off = (k - (n - 1) / 2) * 2 * GRID
            pa = a.attach(b.scenePos() + b.end_local() / 2)
            pb = b.attach(a.scenePos() + a.end_local() / 2)
            pa = a.axis_point(a.mapFromScene(pa).y() + off) if a.vertical() else pa
            pb = b.axis_point(b.mapFromScene(pb).y() + off) if b.vertical() else pb
            return orthogonal([pa, pb], not a.vertical(), not b.vertical())
        ya, yb = a.scenePos().y(), b.scenePos().y()
        if abs(ya - yb) < 4 * GRID:
            # шины рядом: скоба вниз, внешняя ветвь шире и глубже
            left, right = (a, b) if a.scenePos().x() <= b.scenePos().x() else (b, a)
            pl = left.axis_point(left.length() - GRID * (1 + 3 * k))
            pr = right.axis_point(GRID * (1 + 3 * k))
            if pl.x() >= pr.x():
                return None
            depth = snap(max(ya, yb) + GRID * (5 + 3 * k))
            pts = [pl, QPointF(pl.x(), depth), QPointF(pr.x(), depth), pr]
            return pts if left is a else pts[::-1]
        if n == 1:
            return None
        # шины одна над другой: параллельные ветви со сдвигом, ступеньки не пересекаются
        off = (k - (n - 1) / 2) * 3 * GRID
        ca, cb = a.scenePos() + a.end_local() / 2, b.scenePos() + b.end_local() / 2
        pa = a.axis_point(a.mapFromScene(a.attach(cb)).x() + off)
        pb = b.axis_point(b.mapFromScene(b.attach(ca)).x() + off)
        if abs(pa.x() - pb.x()) < 0.5:
            return [pa, pb]
        dx, dy = pb.x() - pa.x(), pb.y() - pa.y()
        ymid = snap((pa.y() + pb.y()) / 2 - off * (1 if dx * dy > 0 else -1))
        return [pa, QPointF(pa.x(), ymid), QPointF(pb.x(), ymid), pb]

    def label_base(self) -> QPointF:
        return self.mid()[0]

    # перенос участка мышью, как в EnergyCS: участок двигается поперёк себя, соседние участки тянутся за ним,
    # конец у шины скользит по шине; изломы пишутся в lay["points"]
    SEG_PICK = 6.0  # насколько близко к участку нужно нажать, пикселей сцены

    def _ends(self):
        sch = self.sch
        if sch is None:
            return None, None
        return sch.items_by_key.get(f"bus:{self.obj.from_bus}"), sch.items_by_key.get(f"bus:{self.obj.to_bus}")

    def _editable(self) -> bool:
        sch = self.sch
        return bool(sch and sch.edit_mode and sch.tool == "select")

    def segment_at(self, p: QPointF) -> int:
        """Номер участка ломаной под точкой p или -1."""
        best, idx = self.SEG_PICK, -1
        for i, (a, b) in enumerate(zip(self._pts, self._pts[1:])):
            seg = QLineF(a, b)
            if seg.length() < 0.5:
                continue
            if abs(a.x() - b.x()) < 0.5:  # вертикальный
                lo, hi = sorted((a.y(), b.y()))
                d = abs(p.x() - a.x()) if lo - 2 <= p.y() <= hi + 2 else 1e9
            elif abs(a.y() - b.y()) < 0.5:
                lo, hi = sorted((a.x(), b.x()))
                d = abs(p.y() - a.y()) if lo - 2 <= p.x() <= hi + 2 else 1e9
            else:
                continue
            if d <= best:
                best, idx = d, i
        return idx

    def hoverMoveEvent(self, e):
        i = self.segment_at(e.pos()) if self._editable() else -1
        if i < 0:
            self.unsetCursor()
        else:
            a, b = self._pts[i], self._pts[i + 1]
            self.setCursor(Qt.SizeHorCursor if abs(a.x() - b.x()) < 0.5 else Qt.SizeVerCursor)
        super().hoverMoveEvent(e)

    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        self._drag = None
        if e.button() != Qt.LeftButton or not self._editable() or e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
            return
        i = self.segment_at(e.pos())
        if i < 0:
            return
        pts = [QPointF(p) for p in self._pts]
        # участок у шины: точка у шины удваивается, чтобы сдвинутый участок соединился с шиной новым отрезком
        if i == len(pts) - 2:
            pts.append(QPointF(pts[-1]))
        if i == 0:
            pts.insert(0, QPointF(pts[0]))
            i += 1
        vertical = abs(pts[i].x() - pts[i + 1].x()) < 0.5
        self._drag = (i, pts, e.scenePos(), vertical)
        e.accept()

    def mouseMoveEvent(self, e):
        drag = getattr(self, "_drag", None)
        if not drag:
            return super().mouseMoveEvent(e)
        i, pts, start, vertical = drag
        d = e.scenePos() - start
        moved = [QPointF(p) for p in pts]
        for k in (i, i + 1):
            if vertical:
                moved[k].setX(snap(pts[k].x() + d.x()))
            else:
                moved[k].setY(snap(pts[k].y() + d.y()))
        a, b = self._ends()
        # конец сошёл с шины вдоль её оси: отступ на 2 клетки, чтобы провод входил в шину поперёк, а не лежал на ней
        for k, nb, bus in ((1, 2, a), (len(moved) - 2, len(moved) - 3, b)):
            if bus is None or not 0 <= nb < len(moved) or bus.is_dot():
                continue
            q = moved[k]
            at = bus.attach(q)
            if QLineF(at, q).length() < 0.5:
                continue
            if bus.vertical() and abs(q.x() - at.x()) < 0.5:
                q.setX(at.x() + (2 * GRID if moved[nb].x() >= at.x() else -2 * GRID))
            elif not bus.vertical() and abs(q.y() - at.y()) < 0.5:
                q.setY(at.y() + (2 * GRID if moved[nb].y() >= at.y() else -2 * GRID))
        self.lay["points"] = [[round(p.x() / GRID, 3), round(p.y() / GRID, 3)] for p in moved[1:-1]]
        if a and b:
            self.update_geometry(a, b)

    def mouseReleaseEvent(self, e):
        if getattr(self, "_drag", None):
            self._drag = None
            self.lay["points"] = simplify_bends(self._pts)
            a, b = self._ends()
            if a and b:
                self.update_geometry(a, b)
        super().mouseReleaseEvent(e)

    def label_box(self) -> QRectF:
        m = self.mid()[0]
        return QRectF(m.x() - 16, m.y() - 16, 32, 32)

    SYMBOL_CLEAR = 18.0  # от значка до излома, пикселей сцены: значок стоит на прямом участке

    def mid(self) -> tuple[QPointF, float]:
        """Место значка и угол участка в градусах: середина ломаной, сдвинутая с излома на прямой участок.
        Если участок с серединой короче значка, берётся середина самого длинного участка."""
        segs = [QLineF(p, q) for p, q in zip(self._pts, self._pts[1:]) if QLineF(p, q).length() > 0.5]
        if not segs:
            return (self._pts[0] if self._pts else QPointF()), 0.0
        half = sum(sg.length() for sg in segs) / 2
        r = self.SYMBOL_CLEAR
        for sg in segs:
            if sg.length() >= half:
                if sg.length() >= 2 * r:
                    d = min(max(half, r), sg.length() - r)
                    return sg.pointAt(d / sg.length()), -sg.angle()
                break
            half -= sg.length()
        sg = max(segs, key=QLineF.length)
        return sg.center(), -sg.angle()

    def boundingRect(self) -> QRectF:
        return self._path.boundingRect().adjusted(-32, -32, 120, 32)

    def shape(self) -> QPainterPath:
        st = QPainterPathStroker()
        st.setWidth(8)
        p = st.createStroke(self._path)
        m, _ = self.mid()
        p.addEllipse(m, 12, 12)
        return p

    def result_lines(self) -> list[str]:
        sch = self.sch
        if not (sch and sch.show_results and self.on("results") and sch.result):
            return []
        fl = sch.result.branch_flows.get(self.obj.id)
        if not fl or self.obj.extra.get("symbol") == "wire" and not self.obj.extra.get("winding") == "hv":
            return []
        s = fl[0]
        if sch.result_view == "current":
            return [f"{current_a(s, bus_u(sch, self.obj.from_bus)):.0f} А"]
        return [f"{s.real:.1f}{s.imag:+.1f}j МВА"]

    def flow_arrow(self, painter, c) -> None:
        """Стрелка направления перетока активной мощности на ветви, когда показаны результаты."""
        sch = self.sch
        if not (sch and sch.show_results and sch.result and self.on("results")) or self._path.length() < 40:
            return
        fl = sch.result.branch_flows.get(self.obj.id)
        if not fl or abs(fl[0].real) < 1e-3:
            return
        L = self._path.length()
        t = self._path.percentAtLength(min(L * 0.25, max(L * 0.5 - 28, 14)))
        at, ang = self._path.pointAtPercent(t), -self._path.angleAtPercent(t)
        if fl[0].real < 0:
            ang += 180
        painter.save()
        painter.translate(at)
        painter.rotate(ang)
        painter.setPen(Qt.NoPen)
        painter.setBrush(c)
        painter.drawPolygon(QPolygonF([QPointF(5, 0), QPointF(-4, -4), QPointF(-4, 4)]))
        painter.restore()

    def paint(self, painter, option, widget=None):
        if len(self._pts) < 2:
            return
        on = self.obj.in_service
        m, ang = self.mid()
        c1, c2 = self.color(self._u[0], on), self.color(self._u[1], on)
        style = Qt.SolidLine if on else Qt.DashLine
        if self.on("geometry"):
            painter.setBrush(Qt.NoBrush)
            # первая половина цветом начала, вторая цветом конца
            rest = sum(QLineF(p, q).length() for p, q in zip(self._pts, self._pts[1:])) / 2
            for p, q in zip(self._pts, self._pts[1:]):
                seg = QLineF(p, q)
                if rest <= 0:
                    painter.setPen(QPen(c2, 2, style))
                    painter.drawLine(seg)
                elif seg.length() > rest:
                    k = seg.pointAt(rest / seg.length())
                    painter.setPen(QPen(c1, 2, style))
                    painter.drawLine(QLineF(p, k))
                    painter.setPen(QPen(c2, 2, style))
                    painter.drawLine(QLineF(k, q))
                else:
                    painter.setPen(QPen(c1, 2, style))
                    painter.drawLine(seg)
                rest -= seg.length()
            self.flow_arrow(painter, c1)
            kind = symbols.branch_symbol(self.obj)
            if kind:
                symbols.draw_branch_symbol(painter, kind, m, ang, c1, c2, off=not on)
            # выключатели присоединения у обеих шин: пустой включён, залитый отключён
            ex = self.obj.extra
            ends = ((self._pts[0], self._pts[1], "off_from", c1), (self._pts[-1], self._pts[-2], "off_to", c2))
            for (p, q, side, col), star in zip(ends, getattr(self, "_star_end", (False, False))):
                if star:
                    continue
                off = bool(ex.get(side)) or (not on and not ex.get("off_from") and not ex.get("off_to"))
                symbols.end_breaker(painter, p, q, col, off)
        self.paint_note(painter, m + QPointF(-16, -8))


class LeafItem(SchemaItem):
    """Генератор или нагрузка: значок на отводе от узла, смещение dx, dy от точки узла."""

    def __init__(self, key: str, obj, lay: dict, bus_item: BusItem):
        super().__init__(key, obj)
        self.lay = lay
        self.bus_item = bus_item
        self.setZValue(3)
        self.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)
        self._anchor = QPointF()
        self._route: list[QPointF] = []
        self.follow_bus()

    @property
    def is_gen(self) -> bool:
        return self.key.startswith("gen:")

    def follow_bus(self) -> None:
        b = self.bus_item
        lo, hi = b.free_span()  # точка подключения не на свободном крае шины: провод идёт поперёк шины
        t = min(max(self.lay.get("ax", 0) * GRID, lo), hi)
        base = b.scenePos() + (QPointF(0, t) if b.vertical() else QPointF(t, 0))
        self.setFlag(QGraphicsItem.ItemSendsGeometryChanges, False)
        self.setPos(base + QPointF(self.lay.get("dx", 0) * GRID, self.lay.get("dy", 4) * GRID))
        self.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)
        self._update_anchor()
        if hasattr(self, "lay") and self.scene() is not None:
            self.label.place()

    def _update_anchor(self) -> None:
        self.prepareGeometryChange()
        self._anchor = self.mapFromScene(self.bus_item.attach(self.scenePos()))
        self._route = orthogonal([self._anchor, QPointF(0, 0)], not self.bus_item.vertical())
        self.update()

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange:
            return QPointF(snap(value.x()), snap(value.y()))
        if change == QGraphicsItem.ItemPositionHasChanged:
            a = self.bus_item.attach(self.scenePos())
            loc = self.bus_item.mapFromScene(a)
            self.lay["ax"] = (loc.y() if self.bus_item.vertical() else loc.x()) / GRID
            d = self.scenePos() - a
            self.lay["dx"], self.lay["dy"] = d.x() / GRID, d.y() / GRID
            self._update_anchor()
            self.label.place()
        return super().itemChange(change, value)

    def symbol_kind(self) -> str:
        if self.is_gen:
            return "gen"
        return self.obj.extra.get("object", "load")

    def boundingRect(self) -> QRectF:
        r = symbols.LEAF_REACH
        return QRectF(QPointF(0, 0), self._anchor).normalized().adjusted(-r, -r, 110, 30)

    def shape(self) -> QPainterPath:
        p = QPainterPath()
        p.addEllipse(QPointF(0, 0), 13, 13)
        return p

    def result_lines(self) -> list[str]:
        sch = self.sch
        o = self.obj
        if not (sch and sch.show_results and self.on("results")):
            return []
        if self.is_gen:
            q = sch.result.gen_q.get(o.id) if sch.result else None
            s = complex(o.p, q or 0.0)
            if sch.result_view == "current":
                return [f"{current_a(s, bus_u(sch, o.bus)):.0f} А"]
            return [f"{o.p:.1f}" + (f"{q:+.1f}j" if q is not None else " МВт")]
        if sch.result_view == "current":
            return [f"{current_a(complex(o.p, o.q), bus_u(sch, o.bus)):.0f} А"]
        return [f"{o.p:.1f}{o.q:+.1f}j"]

    def paint(self, painter, option, widget=None):
        on = self.obj.in_service
        c = self.color(self.bus_item.obj.u_nom, on)
        pen = QPen(c, 2, Qt.SolidLine if on else Qt.DashLine)
        painter.setPen(pen)
        route = self._route if len(self._route) > 1 else [self._anchor, QPointF(0, 0)]
        line = QLineF(route[-2], route[-1])
        if self.on("geometry"):
            if line.length() > 0:
                painter.drawPolyline(route)
                # выключатель присоединения у шины, только в начале ветви-листа
                symbols.end_breaker(painter, route[0], route[1], c, not on)
            # ось значка направлена от узла к объекту; объект прямо на узле рисуется вниз
            ang = -line.angle() if line.length() > 0 else 90.0
            symbols.draw_leaf_symbol(painter, self.symbol_kind(), ang, c)
        self.paint_note(painter, QPointF(-14, -12))
