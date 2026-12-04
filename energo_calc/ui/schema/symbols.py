"""Условные графические обозначения однолинейной схемы по ГОСТ 2.721, 2.722, 2.723, 2.755 в духе EnergyCS.

Каждый значок рисуется в своей системе координат: центр в начале, ось ветви по +x, провод приходит слева.
Провод под значком закрывается цветом фона, поэтому значки читаются и в светлой, и в тёмной теме.
Буквы и знак «~» всегда стоят прямо, независимо от поворота ветви.
"""

import math

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainterPath, QPen

from ...db.ugo_data import px
from .. import theme

GEN_R = px("machine", "d") / 2  # радиус машины по ГОСТ 2.722: диаметр 10 мм
LETTER_FONT = QFont("Arial", 8, QFont.Bold)


def _pen(c: QColor, w: float = 1.6) -> QPen:
    return QPen(c, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def _blank(painter, path: QPainterPath) -> None:
    """Закрыть провод под значком цветом фона схемы."""
    painter.save()
    painter.setPen(Qt.NoPen)
    painter.setBrush(theme.canvas())
    painter.drawPath(path)
    painter.restore()


def _circle(painter, center: QPointF, r: float, c: QColor) -> None:
    painter.setPen(_pen(c))
    painter.setBrush(Qt.NoBrush)
    painter.drawEllipse(center, r, r)


def _blank_circles(painter, circles: list[tuple[QPointF, float]]) -> None:
    path = QPainterPath()
    path.setFillRule(Qt.WindingFill)  # иначе область пересечения окружностей остаётся незакрытой
    for center, r in circles:
        path.addEllipse(center, r, r)
    _blank(painter, path)


def _upright(painter, ang: float, fn) -> None:
    """Нарисовать содержимое без поворота ветви: буквы и синусоида всегда горизонтальны."""
    painter.save()
    painter.rotate(-ang)
    fn()
    painter.restore()


def _sine(painter, c: QColor, w: float = 6.0) -> None:
    wave = QPainterPath(QPointF(-w, 0))
    wave.cubicTo(QPointF(-w * 0.6, -w * 0.9), QPointF(-w * 0.15, -w * 0.9), QPointF(0, 0))
    wave.cubicTo(QPointF(w * 0.15, w * 0.9), QPointF(w * 0.6, w * 0.9), QPointF(w, 0))
    painter.setPen(_pen(c))
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(wave)


def _letter(painter, c: QColor, text: str, r: float = GEN_R) -> None:
    painter.setPen(QPen(c))
    painter.setFont(LETTER_FONT)
    painter.drawText(QRectF(-r, -r, 2 * r, 2 * r), Qt.AlignCenter, text)


# ---------- значки на ветви между двумя узлами ----------

def V(dx: float, dy: float) -> QPointF:
    """Точка из координат V11, где ВН сверху и ось вниз, в координаты значка, где ось ветви по +x."""
    return QPointF(dy, -dx)


# Обмотки трансформаторов: двухобмоточный по ГОСТ 2.723 из справочника УГО, остальные как в V11 (schemes/_common.py, TRANSFORMER_SYMBOLS): (dx, dy, r) от центра значка,
# первая окружность обмотка ВН. Автотрансформатор сдвинут на 12 вверх, чтобы центр значка был посередине.
_T2R, _T2C = px("trafo2", "d") / 2, px("trafo2", "centers") / 2  # ГОСТ 2.723: диаметр 10, центры через 6
TRAFO_CIRCLES = {
    "trafo2": ((0, -_T2C, _T2R), (0, _T2C, _T2R)),
    "trafo3": ((0, -5, 10), (0, 9, 10), (12, 2, 10)),
    "split": ((0, -5, 10), (-8, 10, 10), (8, 10, 10)),
    "auto": ((0, -6, 13), (0, 14, 13)),
}
# ввод ВН автотрансформатора: плавная дуга сверху касается обмотки ВН сбоку
AUTO_LEAD = ((0.0, -27.0), (2.26, -26.68), (4.45, -25.73), (6.5, -24.19), (8.36, -22.09), (9.96, -19.5),
             (11.26, -16.5), (12.22, -13.18), (12.8, -9.65), (13.0, -6.0))
_RPN = px("rpn_arrow", "length") / 2 / math.sqrt(2)
AUTO_ARROW = ((-_RPN + 6, 4 + _RPN), (_RPN + 6, 4 - _RPN))  # стрелка РПН 20 мм под 45° по ГОСТ 2.723


def _windings(painter, kind: str, c1, c2, c3=None) -> None:
    """Обмотки цветом своих сторон: первая ВН c1, остальные c2; у трёхобмоточного боковая обмотка СН c3."""
    circles = [(V(dx, dy), r) for dx, dy, r in TRAFO_CIRCLES[kind]]
    _blank_circles(painter, circles)
    for i, (center, r) in enumerate(circles):
        _circle(painter, center, r, c1 if i == 0 else (c3 if i == 2 and c3 is not None else c2))


def trafo2(painter, ang, c1, c2) -> None:
    """Двухобмоточный трансформатор: две пересекающиеся окружности, каждая цветом своего напряжения."""
    _windings(painter, "trafo2", c1, c2)


def trafo3(painter, ang, c1, c2, c3=None) -> None:
    """Трёхобмоточный трансформатор: ВН и НН по оси, обмотка СН сбоку."""
    _windings(painter, "trafo3", c1, c2, c3)


def trafo_split(painter, ang, c1, c2) -> None:
    """Трансформатор с расщеплённой обмоткой НН: две нижние окружности пересекают верхнюю и друг друга."""
    _windings(painter, "split", c1, c2)


def autotrafo(painter, ang, c1, c2) -> None:
    """Автотрансформатор по V11: ввод ВН дугой огибает обмотку и касается её сбоку, стрелка РПН."""
    gap = QPainterPath()  # провод до начала дуги ввода скрыт: он входит в дугу, а не в окружность
    gap.addRect(QRectF(V(0, -27).x(), -2.5, V(0, -19).x() - V(0, -27).x(), 5))
    _blank(painter, gap)
    _windings(painter, "auto", c1, c2)
    lead = QPainterPath(V(*AUTO_LEAD[0]))
    for pt in AUTO_LEAD[1:]:
        lead.lineTo(V(*pt))
    painter.setPen(_pen(c1))
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(lead)
    a, b = V(*AUTO_ARROW[0]), V(*AUTO_ARROW[1])
    painter.setPen(_pen(c1, 1.0))
    painter.drawLine(a, b)
    u = QLineF(b, a).unitVector()
    d = QPointF(u.dx(), u.dy())
    n = QPointF(-d.y(), d.x())
    painter.setBrush(c1)
    painter.drawPolygon([b, b + d * 8 + n * 3, b + d * 8 - n * 3])


def reactor(painter, ang, c1, c2=None) -> None:
    """Реактор по ГОСТ 2.723: провод до центра, радиус вбок, дуга в три четверти, выход снизу."""
    r = px("reactor", "d") / 2
    p = QPainterPath()
    p.addEllipse(QPointF(0, 0), r + 1, r + 1)
    _blank(painter, p)
    painter.setPen(_pen(c1))
    painter.setBrush(Qt.NoBrush)
    painter.drawLine(V(0, -r - 1), V(0, 0))  # ввод сверху до центра
    painter.drawLine(V(0, 0), V(-r, 0))  # радиус влево
    arc = QPainterPath(V(-r, 0))  # дуга от левого края через верх и правый край вниз
    for i in range(1, 37):
        t = math.pi - i * (1.5 * math.pi) / 36
        arc.lineTo(V(r * math.cos(t), -r * math.sin(t)))
    painter.drawPath(arc)
    painter.drawLine(V(0, r), V(0, r + 1))


def breaker(painter, ang, c1, c2=None, off: bool = False) -> None:
    """Выключатель по ГОСТ 2.755: квадрат, залитый когда отключён."""
    s = px("breaker", "side") / 2
    painter.setPen(_pen(c1))
    painter.setBrush(c1 if off else theme.canvas())
    painter.drawRect(QRectF(-s, -s, 2 * s, 2 * s))


def resistor(painter, ang, c1, c2=None) -> None:
    """Абстрактная ветвь, шунт: прямоугольник сопротивления по ГОСТ 2.728."""
    painter.setPen(_pen(c1))
    painter.setBrush(theme.canvas())
    w, h = px("resistor", "length"), px("resistor", "width")  # ГОСТ 2.728: 10 на 4 мм
    painter.drawRect(QRectF(-w / 2, -h / 2, w, h))


def emf(painter, ang, c1, c2=None) -> None:
    """Источник ЭДС в ветви: окружность с «~»."""
    r = 8.0
    _blank_circles(painter, [(QPointF(0, 0), r)])
    _circle(painter, QPointF(0, 0), r, c1)
    _upright(painter, ang, lambda: _sine(painter, c1, 4.5))


BREAKER_GAP = 12.0  # расстояние от шины до центра выключателя присоединения


def end_breaker(painter, at: QPointF, toward: QPointF, c, off: bool) -> None:
    """Выключатель присоединения у шины, как маркер EnergyCS: пустой квадрат включён, залитый красным отключён."""
    seg = QLineF(at, toward)
    if seg.length() < BREAKER_GAP + 5:
        return
    k = seg.pointAt(BREAKER_GAP / seg.length())
    s = 4.5
    painter.save()
    painter.translate(k)
    painter.rotate(-seg.angle())
    painter.setPen(_pen(c, 1.4))
    painter.setBrush(theme.color("red") if off else theme.canvas())
    painter.drawRect(QRectF(-s, -s, 2 * s, 2 * s))
    painter.restore()


BRANCH_SYMBOLS = {
    "trafo": trafo2, "trafo2": trafo2, "auto": autotrafo, "trafo3": trafo3, "split": trafo_split,
    "reactor": reactor, "switch": breaker, "none": resistor, "shunt": resistor, "load": resistor, "emf": emf,
    "wire": None,  # ветвь звезды трёхобмоточного трансформатора: значок рисует узел-звезда
}


def branch_symbol(br) -> str:
    """Вид значка ветви по модели: явный extra symbol, иначе по виду ветви и типу трансформатора."""
    ex = br.extra
    if ex.get("symbol") in BRANCH_SYMBOLS:
        return ex["symbol"]
    if ex.get("object") == "reactor" or br.kind == "reactor":
        return "reactor"
    if br.kind == "trafo":
        name = str(ex.get("type") or br.catalog_ref or "").upper().replace("A", "А").replace("T", "Т")
        if name.startswith("АТ"):
            return "auto"
        if name.startswith("ТР"):
            return "split"
        if ex.get("windings") == 3 or name.startswith(("ТДТ", "ТМТ", "ТТ")):
            return "trafo3"
        return "trafo2"
    return br.kind if br.kind in BRANCH_SYMBOLS else ""


def draw_branch_symbol(painter, kind: str, at: QPointF, ang: float, c1, c2, off: bool = False, c3=None) -> None:
    fn = BRANCH_SYMBOLS.get(kind)
    if fn is None:
        return
    painter.save()
    painter.translate(at)
    painter.rotate(ang)
    if fn is breaker:
        fn(painter, ang, c1, c2, off)
    elif c3 is not None and fn is trafo3:
        fn(painter, ang, c1, c2, c3)
    else:
        fn(painter, ang, c1, c2)
    painter.restore()


# ---------- значки ветвей-листов: генератор, двигатели, нагрузка, шунтирующий реактор ----------

def ground(painter, x: float, c) -> None:
    """Заземление по ГОСТ 2.721: три убывающие черты поперёк провода."""
    painter.setPen(_pen(c))
    for i, h in enumerate((7.0, 4.5, 2.0)):
        painter.drawLine(QPointF(x + 3 * i, -h), QPointF(x + 3 * i, h))


def generator(painter, ang, c) -> None:
    """Синхронный генератор: окружность со знаком «~»."""
    _blank_circles(painter, [(QPointF(0, 0), GEN_R)])
    _circle(painter, QPointF(0, 0), GEN_R, c)
    _upright(painter, ang, lambda: _sine(painter, c))


def motor_sync(painter, ang, c) -> None:
    """Синхронный двигатель или компенсатор: двойная окружность с буквой М."""
    _blank_circles(painter, [(QPointF(0, 0), GEN_R)])
    _circle(painter, QPointF(0, 0), GEN_R, c)
    _circle(painter, QPointF(0, 0), GEN_R - 3, c)
    _upright(painter, ang, lambda: _letter(painter, c, "М", GEN_R - 3))


def motor_async(painter, ang, c) -> None:
    """Асинхронный двигатель: окружность с буквой М."""
    _blank_circles(painter, [(QPointF(0, 0), GEN_R)])
    _circle(painter, QPointF(0, 0), GEN_R, c)
    _upright(painter, ang, lambda: _letter(painter, c, "М"))


def load_arrow(painter, ang, c) -> None:
    """Нагрузка: залитая стрелка, остриё от узла."""
    painter.setPen(_pen(c, 1.2))
    painter.setBrush(c)
    painter.drawPolygon([QPointF(0, 0), QPointF(-11, -5), QPointF(-11, 5)])


def shunt_reactor(painter, ang, c) -> None:
    """Шунтирующий реактор: реактор и заземление за ним."""
    reactor(painter, ang, c)
    r = px("reactor", "d") / 2
    painter.setPen(_pen(c))
    painter.drawLine(QPointF(r + 1, 0), QPointF(r + 6, 0))
    ground(painter, r + 6, c)


def capacitor(painter, ang, c) -> None:
    """Батарея конденсаторов по ГОСТ 2.728: две пластины поперёк провода и заземление."""
    g, h = px("capacitor", "gap") / 2, px("capacitor", "plate") / 2  # пластины 8 мм, зазор 1,5 мм
    p = QPainterPath()
    p.addRect(QRectF(-g, -h - 1, 2 * g, 2 * h + 2))
    _blank(painter, p)
    painter.setPen(_pen(c, 2))
    painter.drawLine(QPointF(-g, -h), QPointF(-g, h))
    painter.drawLine(QPointF(g, -h), QPointF(g, h))
    painter.setPen(_pen(c))
    painter.drawLine(QPointF(g, 0), QPointF(g + 6, 0))
    ground(painter, g + 6, c)


LEAF_SYMBOLS = {
    "gen": generator, "sd": motor_sync, "ad": motor_async, "load": load_arrow, "node": load_arrow,
    "shunt_reactor": shunt_reactor, "bsk": capacitor, "capacitor": capacitor,
}

# насколько значок выступает за точку объекта по оси от узла: для рамки выделения
LEAF_REACH = 32.0


def draw_leaf_symbol(painter, kind: str, ang: float, c) -> None:
    fn = LEAF_SYMBOLS.get(kind, load_arrow)
    painter.save()
    painter.rotate(ang)
    fn(painter, ang, c)
    painter.restore()
