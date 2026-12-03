"""График нагрузки за сутки без QtCharts: столбцы коэффициента и линии мощности и потерь."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .. import theme


class CurveChart(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.bars: list[float] = []  # коэффициенты графика
        self.lines: list[tuple[str, str, list[float]]] = []  # подпись, цвет словом, значения
        self.setMinimumHeight(180)

    def set_data(self, bars: list[float], lines: list[tuple[str, str, list[float]]] | None = None) -> None:
        self.bars = list(bars)
        self.lines = lines or []
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), theme.canvas())
        r = QRectF(self.rect()).adjusted(40, 10, -10, -24)
        p.setPen(QPen(theme.color("gray")))
        p.drawRect(r)
        n = max(len(self.bars), 24)
        w = r.width() / n
        top = max(self.bars + [1.0])
        p.setPen(Qt.NoPen)
        p.setBrush(theme.color("lightsteelblue"))
        for i, k in enumerate(self.bars):
            h = r.height() * k / top
            p.drawRect(QRectF(r.left() + i * w + 1, r.bottom() - h, w - 2, h))
        p.setPen(theme.color("black"))
        for i in range(0, n, 3):
            p.drawText(QPointF(r.left() + i * w + 2, r.bottom() + 16), str(i + 1))
        p.drawText(QPointF(2, r.top() + 10), f"{top:.2f}".replace(".", ","))
        y_text = r.top() + 14
        for name, color, vals in self.lines:
            vmax = max(vals + [1e-9])
            pen = QPen(theme.color(color), 2)
            p.setPen(pen)
            pts = [QPointF(r.left() + (i + 0.5) * w, r.bottom() - r.height() * v / vmax) for i, v in enumerate(vals)]
            for a, b in zip(pts, pts[1:]):
                p.drawLine(a, b)
            p.drawText(QPointF(r.left() + 6, r.bottom() - 8 - 16 * (len(self.lines) - 1) + y_text - r.top() - 14), f"{name}, наибольшее {vmax:.2f}".replace(".", ","))
            y_text += 16
        p.end()
