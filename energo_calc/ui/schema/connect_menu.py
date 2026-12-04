"""Графическое меню «Подключить», как в EnergyCS: сетка значков, подсказка снизу, выбор кликом или клавишей.

Открывается кликом по пустому месту схемы в режиме редактирования, клавишей Ins или из контекстного меню.
Клавиши как в EnergyCS, рис. 73 справки: 1–6, W, R, Y, D, F, G, Z, V; узел, которого там нет, на клавише 0.
Значки стоят ровной сеткой по группам: узел и ветви, трансформаторы, объекты узла; клавиша подписана под значком.
"""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QToolButton, QVBoxLayout

from .. import theme
from . import symbols

# инструмент схемы, название, клавиша; порядок задаёт место в сетке по COLUMNS в ряд
ITEMS = [
    ("bus", "Узел", "0"),
    ("line", "Линия", "3"),
    ("switch", "Выключатель", "2"),
    ("rx", "Ветвь R+jX, G+jB, Кт", "1"),
    ("reactor", "Реактор токоограничивающий", "R"),
    ("trafo", "Трансформатор двухобмоточный", "4"),
    ("split", "Трансформатор с расщеплённой обмоткой", "5"),
    ("trafo3", "Трансформатор трёхобмоточный", "6"),
    ("auto", "Автотрансформатор", "W"),
    ("shunt_reactor", "Реактор шунтирующий", "Y"),
    ("gen", "Генератор", "D"),
    ("sd", "Синхронный двигатель", "F"),
    ("ad", "Асинхронный двигатель", "G"),
    ("bsk", "Батарея конденсаторов", "Z"),
    ("load", "Нагрузка", "V"),
]
COLUMNS = 5
LEAF = {"gen", "load", "sd", "ad", "shunt_reactor", "bsk"}
BRANCH_ICON = {"trafo": "trafo2", "rx": "none"}


def grid_pos(key: str) -> tuple[int, int]:
    i = next(n for n, it in enumerate(ITEMS) if it[2] == key)
    return divmod(i, COLUMNS)


ICON = 40


def _draw_symbol(p: QPainter, tool: str, c) -> None:
    """Значок в начале координат: ветвь по вертикали, объект узла вниз от точки подключения."""
    if tool in LEAF:
        symbols.draw_leaf_symbol(p, tool, 90.0, c)
    elif tool not in ("line", "bus"):
        symbols.draw_branch_symbol(p, BRANCH_ICON.get(tool, tool), QPointF(0, 0), 90.0, c, c)


def _symbol_box(tool: str, c) -> QRectF:
    """Рамка значка по закрашенным точкам: значок любого размера потом вписывается в клетку целиком."""
    import numpy as np
    n = 200
    img = QImage(n, n, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(n / 2, n / 2)
    _draw_symbol(p, tool, c)
    p.end()
    a = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(n, img.bytesPerLine() // 4, 4)[:, :n, 3]
    ys, xs = np.nonzero(a)
    if not len(xs):
        return QRectF()
    return QRectF(xs.min() - n / 2, ys.min() - n / 2, xs.max() - xs.min() + 1, ys.max() - ys.min() + 1)


def icon_for(tool: str) -> QIcon:
    pm = QPixmap(ICON, ICON)
    pm.fill(theme.canvas())
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    c = theme.color("black")
    p.setPen(QPen(c, 1.6))
    if tool == "bus":
        p.setPen(QPen(c, 4, Qt.SolidLine, Qt.FlatCap))
        p.drawLine(QPointF(5, ICON / 2), QPointF(ICON - 5, ICON / 2))
        p.end()
        return QIcon(pm)
    box = _symbol_box(tool, c) if tool != "line" else QRectF()
    room = ICON - 14  # поле вокруг значка, чтобы был виден провод
    f = min(1.0, room / max(box.width(), box.height(), 1.0))
    cx, cy = (box.center().x(), box.center().y()) if not box.isEmpty() else (0.0, 0.0)
    if tool in LEAF:  # провод от верха клетки до точки подключения
        cy = cy if box.top() < 0 else box.center().y()
    ox, oy = ICON / 2 - cx * f, ICON / 2 - cy * f  # куда попадает начало координат значка
    p.setPen(QPen(c, 1.6))
    if tool in LEAF:
        p.drawLine(QPointF(ox, 0), QPointF(ox, oy))
    else:
        p.drawLine(QPointF(ox, 0), QPointF(ox, ICON))
    p.translate(ox, oy)
    p.scale(f, f)
    _draw_symbol(p, tool, c)
    p.end()
    return QIcon(pm)


class ConnectMenu(QDialog):
    """Окно выбора элемента. Сигнал chosen отдаёт инструмент схемы."""

    chosen = Signal(str)

    def __init__(self, has_bus: bool = False, parent=None):
        super().__init__(parent, Qt.Tool)
        self.setWindowTitle("Подключить")
        self.setMinimumWidth(230)
        self._keys: dict[str, str] = {}
        grid = QGridLayout()
        grid.setSpacing(2)
        self.hint, self.key_hint = QLabel(), QLabel()
        self.buttons: dict[str, QToolButton] = {}
        for tool, name, key in ITEMS:
            b = QToolButton()
            b.setIcon(icon_for(tool))
            b.setIconSize(QSize(ICON, ICON))
            b.setText(key)
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setFixedSize(ICON + 12, ICON + 26)
            b.setAutoRaise(True)
            b.setToolTip(f"{name}  клавиша {key}")
            b.clicked.connect(lambda _=False, t=tool: self._pick(t))
            b.enterEvent = lambda e, n=name, k=key: self._show_hint(n, k)
            grid.addWidget(b, *grid_pos(key))
            self._keys[key] = tool
            self.buttons[tool] = b
        bottom = QHBoxLayout()
        bottom.addWidget(self.hint)
        bottom.addStretch()
        bottom.addWidget(self.key_hint)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 2)
        lay.addLayout(grid)
        lay.addLayout(bottom)
        self._show_hint("Выберите элемент: ветвь от выделенного узла" if has_bus
                        else "Выберите элемент, затем кликните узлы на схеме", "")

    def _show_hint(self, name: str, key: str) -> None:
        self.hint.setText(name)
        self.key_hint.setText(f"«{key}»" if key else "")

    def _pick(self, tool: str) -> None:
        self.chosen.emit(tool)
        self.accept()

    def keyPressEvent(self, e):
        vk = e.nativeVirtualKey()  # буква по месту клавиши, при русской раскладке тоже
        ch = chr(vk) if 48 <= vk <= 90 else e.text().upper()
        tool = self._keys.get(ch) or self._keys.get(e.text().upper())
        if tool:
            self._pick(tool)
            return
        super().keyPressEvent(e)
