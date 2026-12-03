"""Цветные значки панели инструментов, нарисованные QPainter. Контур берёт цвет темы, акценты цветные и видны на обеих темах."""

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

from .. import theme

SIZE = 24  # логический размер, рисуется вдвое крупнее для чётких экранов

RED, GREEN, BLUE, ORANGE, GOLD, PURPLE = "red", "limegreen", "dodgerblue", "darkorange", "gold", "mediumorchid"
EXCEL, WORD, BROWN = "darkgreen", "royalblue", "peru"
PLUS = "green"  # круг под белым плюсом, белый на нём хорошо виден
OUTLINE = QColor(45, 45, 48)  # контур залитых фигур, один для обеих тем
LINE = "steelblue"  # одиночные линии без заливки: видны и на белом, и на тёмном фоне


def _pen(color, w=1.6) -> QPen:
    p = QPen(QColor(color) if isinstance(color, str) else color, w)
    p.setCapStyle(Qt.RoundCap)
    p.setJoinStyle(Qt.RoundJoin)
    return p


def _paper() -> QColor:
    return QColor("white")


def _sheet(p, x, y, w, h, fill=None):
    p.setPen(_pen(OUTLINE, 1.4))
    p.setBrush(fill or _paper())
    p.drawRect(QRectF(x, y, w, h))


def _letter_box(p, color, text, size=11):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawRoundedRect(QRectF(3, 3, 18, 18), 3, 3)
    f = QFont()
    f.setBold(True)
    f.setPixelSize(size)
    p.setFont(f)
    p.setPen(QColor("white"))
    p.drawText(QRectF(3, 3, 18, 18), Qt.AlignCenter, text)


def _arrow(p, color, a: QPointF, b: QPointF, head=4.0, w=2.2):
    p.setPen(_pen(color, w))
    p.drawLine(a, b)
    ang = math.atan2(b.y() - a.y(), b.x() - a.x())
    for d in (2.6, -2.6):
        p.drawLine(b, QPointF(b.x() - head * math.cos(ang + d / 2.6 * 0.6), b.y() - head * math.sin(ang + d / 2.6 * 0.6)))


def _plus(p, color, cx, cy, r=4.0):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QPointF(cx, cy), r + 1.2, r + 1.2)
    p.setPen(_pen("white", 1.8))
    p.drawLine(QPointF(cx - r + 1.5, cy), QPointF(cx + r - 1.5, cy))
    p.drawLine(QPointF(cx, cy - r + 1.5), QPointF(cx, cy + r - 1.5))


def _curved(p, color, forward: bool):
    path = QPainterPath()
    if forward:
        path.moveTo(5, 17)
        path.cubicTo(5, 8, 15, 6, 19, 11)
        tip = QPointF(19, 11)
        wings = (QPointF(19, 5.5), QPointF(13.5, 11))
    else:
        path.moveTo(19, 17)
        path.cubicTo(19, 8, 9, 6, 5, 11)
        tip = QPointF(5, 11)
        wings = (QPointF(5, 5.5), QPointF(10.5, 11))
    p.setPen(_pen(color, 2.4))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    for w in wings:
        p.drawLine(tip, w)


def _magnifier(p, lens=BLUE):
    p.setPen(_pen(OUTLINE, 2))
    p.setBrush(QColor(lens).lighter(150))
    p.drawEllipse(QPointF(10, 10), 6, 6)
    p.setPen(_pen(BROWN, 3.2))
    p.drawLine(QPointF(14.5, 14.5), QPointF(20.5, 20.5))


def _draw(aid: str, p: QPainter) -> bool:
    ink = OUTLINE
    if aid == "file.print":
        _sheet(p, 7, 3, 10, 7)
        p.setPen(_pen(ink, 1.4))
        p.setBrush(QColor("slategray"))
        p.drawRoundedRect(QRectF(3, 9, 18, 8), 2, 2)
        _sheet(p, 7, 14, 10, 7)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(GREEN))
        p.drawEllipse(QPointF(18, 12), 1.2, 1.2)
    elif aid in ("edit.undo", "edit.redo"):
        _curved(p, BLUE, aid == "edit.redo")
    elif aid == "edit.copy":
        _sheet(p, 4, 3, 11, 13)
        _sheet(p, 9, 8, 11, 13)
    elif aid == "edit.paste":
        p.setPen(_pen(ink, 1.4))
        p.setBrush(QColor(BROWN))
        p.drawRoundedRect(QRectF(4, 4, 14, 17), 2, 2)
        p.setBrush(QColor("silver"))
        p.drawRect(QRectF(8, 2.5, 6, 3.5))
        _sheet(p, 10, 9, 10, 12)
    elif aid == "edit.find":
        _magnifier(p)
    elif aid == "edit.copy_to_file":
        _sheet(p, 4, 3, 13, 18)
        _arrow(p, GREEN, QPointF(9, 12), QPointF(21, 12))
    elif aid == "edit.to_excel":
        _letter_box(p, EXCEL, "X", 12)
        _arrow(p, ORANGE, QPointF(13, 20), QPointF(22, 20), 3, 2)
    elif aid == "edit.from_excel":
        _letter_box(p, EXCEL, "X", 12)
        _arrow(p, ORANGE, QPointF(22, 20), QPointF(13, 20), 3, 2)
    elif aid == "edit.to_word":
        _letter_box(p, WORD, "W", 12)
    elif aid == "edit.to_cad":
        p.setPen(_pen(ink, 1.6))
        p.setBrush(QColor(ORANGE))
        p.drawPolygon(QPolygonF([QPointF(3, 20), QPointF(20, 20), QPointF(3, 4)]))
        p.setBrush(_paper())
        p.drawPolygon(QPolygonF([QPointF(7, 16.5), QPointF(12, 16.5), QPointF(7, 11.5)]))
    elif aid == "scheme.edit_mode":
        p.save()
        p.translate(12, 12)
        p.rotate(45)
        p.setPen(_pen(ink, 1.2))
        p.setBrush(QColor(GOLD))
        p.drawRect(QRectF(-3, -10, 6, 14))
        p.setBrush(QColor("hotpink"))
        p.drawRect(QRectF(-3, -12, 6, 2.5))
        p.setBrush(QColor("tan"))
        p.drawPolygon(QPolygonF([QPointF(-3, 4), QPointF(3, 4), QPointF(0, 10)]))
        p.restore()
    elif aid == "edit.frame":
        pen = _pen(BLUE, 1.8)
        pen.setStyle(Qt.DashLine)
        p.setPen(pen)
        p.setBrush(QColor(30, 144, 255, 50))
        p.drawRect(QRectF(3.5, 5.5, 17, 13))
    elif aid == "edit.table_form":
        p.setPen(_pen(ink, 1.2))
        p.setBrush(_paper())
        p.drawRect(QRectF(3, 4, 18, 16))
        p.setBrush(QColor(BLUE))
        p.drawRect(QRectF(3, 4, 18, 4.5))
        for x in (9, 15):
            p.drawLine(QPointF(x, 8.5), QPointF(x, 20))
        for y in (12.5, 16.5):
            p.drawLine(QPointF(3, y), QPointF(21, y))
    elif aid == "scheme.results":
        p.setPen(_pen(LINE, 3))
        p.drawLine(QPointF(3, 18), QPointF(21, 18))
        p.setPen(_pen(ink, 1.2))
        p.setBrush(QColor(GOLD))
        p.drawRoundedRect(QRectF(4, 3, 16, 10), 2, 2)
        f = QFont()
        f.setBold(True)
        f.setPixelSize(8)
        p.setFont(f)
        p.setPen(QColor("black"))
        p.drawText(QRectF(4, 3, 16, 10), Qt.AlignCenter, "U, P")
    elif aid == "edit.delete":
        p.setPen(_pen(RED, 3.2))
        p.drawLine(QPointF(6, 6), QPointF(18, 18))
        p.drawLine(QPointF(18, 6), QPointF(6, 18))
    elif aid == "scheme.view":
        _magnifier(p, GREEN)
        p.setPen(_pen("darkgreen", 2.2))
        p.drawLine(QPointF(7, 10), QPointF(13, 10))
        p.drawLine(QPointF(10, 7), QPointF(10, 13))
    elif aid == "scheme.shown_params":
        for i, c in enumerate((RED, GREEN, BLUE)):
            y = 6 + i * 6
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(c))
            p.drawEllipse(QPointF(5, y), 2, 2)
            p.setPen(_pen(LINE, 2.2))
            p.drawLine(QPointF(10, y), QPointF(21, y))
    elif aid == "svc.options":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("slategray") if not theme.is_dark() else QColor("lightslategray"))
        path = QPainterPath()
        for i in range(16):
            r = 10 if i % 2 == 0 else 7.5
            a = math.pi * 2 * (i - 0.5 * (i % 2)) / 16
            pt = QPointF(12 + r * math.cos(a), 12 + r * math.sin(a))
            path.moveTo(pt) if i == 0 else path.lineTo(pt)
        path.closeSubpath()
        hole = QPainterPath()
        hole.addEllipse(QPointF(12, 12), 3.2, 3.2)
        p.drawPath(path.subtracted(hole))
    elif aid == "edit.coloring":
        p.setPen(_pen(ink, 1.2))
        p.setBrush(QColor("burlywood"))
        p.drawEllipse(QRectF(2.5, 4, 19, 16))
        p.setPen(Qt.NoPen)
        for (x, y), c in zip(((7, 9), (12, 7.5), (17, 9.5), (7.5, 15)), (RED, BLUE, GREEN, GOLD)):
            p.setBrush(QColor(c))
            p.drawEllipse(QPointF(x, y), 2.2, 2.2)
        p.setBrush(_paper())
        p.drawEllipse(QPointF(15, 15.5), 2.4, 2.4)
    elif aid == "cat.contents":
        p.setPen(_pen(ink, 1.2))
        p.setBrush(QColor("firebrick"))
        p.drawRoundedRect(QRectF(5, 3, 14, 18), 1.5, 1.5)
        p.setBrush(_paper())
        p.drawRect(QRectF(7, 17, 12, 2.5))
        p.setPen(_pen(GOLD, 1.5))
        p.drawLine(QPointF(9, 8), QPointF(16, 8))
        p.drawLine(QPointF(9, 11), QPointF(16, 11))
    elif aid == "win.layout":
        p.setPen(_pen(ink, 1.2))
        for r, c in ((QRectF(3, 4, 10, 16), BLUE), (QRectF(14, 4, 7, 7.5), GREEN), (QRectF(14, 12.5, 7, 7.5), ORANGE)):
            p.setBrush(QColor(c))
            p.drawRect(r)
    elif aid == "win.navigator":
        p.setPen(_pen(ink, 1.2))
        p.setBrush(_paper())
        p.drawRoundedRect(QRectF(3, 4, 18, 16), 2, 2)
        p.setBrush(QColor(BLUE))
        p.drawRect(QRectF(3, 4, 7, 16))
        p.setPen(_pen("white", 1.4))
        for y in (8, 12, 16):
            p.drawLine(QPointF(5, y), QPointF(8, y))
    elif aid == "data.general":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(BLUE))
        p.drawEllipse(QPointF(12, 12), 9.5, 9.5)
        f = QFont("Georgia")
        f.setBold(True)
        f.setPixelSize(14)
        p.setFont(f)
        p.setPen(QColor("white"))
        p.drawText(QRectF(2, 2, 20, 20), Qt.AlignCenter, "i")
    elif aid == "win.close":
        p.setPen(_pen(ink, 1.2))
        p.setBrush(_paper())
        p.drawRect(QRectF(3, 4, 18, 16))
        p.setBrush(QColor(BLUE))
        p.drawRect(QRectF(3, 4, 18, 4))
        p.setPen(_pen(RED, 2.4))
        p.drawLine(QPointF(8.5, 11), QPointF(15.5, 18))
        p.drawLine(QPointF(15.5, 11), QPointF(8.5, 18))
    elif aid == "scheme.add_node":
        p.setPen(_pen(LINE, 3.4))
        p.drawLine(QPointF(3, 16), QPointF(17, 16))
        p.setPen(_pen(LINE, 1.8))
        for x in (6, 14):
            p.drawLine(QPointF(x, 16), QPointF(x, 21))
        _plus(p, PLUS, 17, 7)
    elif aid == "scheme.add_branch":
        p.setPen(_pen(LINE, 2.2))
        p.drawLine(QPointF(4, 20), QPointF(16, 8))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(LINE))
        p.drawEllipse(QPointF(4, 20), 2.4, 2.4)
        p.drawEllipse(QPointF(16, 8), 2.4, 2.4)
        _plus(p, PLUS, 18, 18)
    elif aid == "calc.pf":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(GREEN))
        p.drawPolygon(QPolygonF([QPointF(5, 3), QPointF(21, 12), QPointF(5, 21)]))
        f = QFont()
        f.setBold(True)
        f.setPixelSize(8)
        p.setFont(f)
        p.setPen(QColor("black"))
        p.drawText(QRectF(4, 7, 12, 10), Qt.AlignCenter, "U")
    elif aid == "calc.dyn_run":
        p.setPen(_pen("gray", 1.4))
        p.drawLine(QPointF(3, 3), QPointF(3, 21))
        p.drawLine(QPointF(3, 12), QPointF(21, 12))
        path = QPainterPath(QPointF(3, 12))
        for i in range(1, 37):
            x = 3 + i * 0.5
            path.lineTo(x, 12 - 8 * math.exp(-i / 22) * math.sin(i / 3.0))
        p.setPen(_pen(PURPLE, 2.2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
    elif aid == "calc.sc":
        p.setPen(_pen("darkred" if not theme.is_dark() else "black", 1))
        p.setBrush(QColor(RED))
        p.drawPolygon(QPolygonF([QPointF(14, 1.5), QPointF(5, 13.5), QPointF(11, 13.5), QPointF(8, 22.5),
                                 QPointF(19.5, 9.5), QPointF(13, 9.5), QPointF(16.5, 1.5)]))
    elif aid == "calc.energy_losses":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ORANGE))
        flame = QPainterPath(QPointF(12, 2))
        flame.cubicTo(20, 9, 20, 21, 12, 22)
        flame.cubicTo(4, 21, 4, 12, 9, 7)
        flame.cubicTo(9, 11, 11, 12, 12, 2)
        p.drawPath(flame)
        p.setBrush(QColor(GOLD))
        p.drawEllipse(QRectF(9, 14, 6, 7.5))
    else:
        return False
    return True


def pixel_ratio() -> float:
    """Наибольший масштаб среди экранов, не меньше 1: значки рисуются в реальных пикселях."""
    from PySide6.QtGui import QGuiApplication
    screens = QGuiApplication.screens() if QGuiApplication.instance() else []
    return max([s.devicePixelRatio() for s in screens] + [1.0])


def icon(aid: str) -> QIcon | None:
    """Значок действия aid или None, если для него нет рисунка. Рисуется в размерах 1x, 2x и под масштаб экрана."""
    result = QIcon()
    for dpr in sorted({1.0, 2.0, pixel_ratio()}):
        pix = QPixmap(round(SIZE * dpr), round(SIZE * dpr))
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.scale(dpr, dpr)
        ok = _draw(aid, p)
        p.end()
        if not ok:
            return None
        pix.setDevicePixelRatio(dpr)
        result.addPixmap(pix)
    return result
