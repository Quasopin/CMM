"""Графическое меню «Подключить», как в EnergyCS: сетка значков, подсказка снизу, выбор кликом или клавишей.

Открывается кликом по пустому месту схемы в режиме редактирования или из контекстного меню узла.
Сейчас в сетке те элементы, которые умеет создавать схема; клавиши совпадают с раскладкой EnergyCS.
"""

from PySide6.QtCore import QPointF, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QToolButton, QVBoxLayout

from .. import theme
from . import symbols

# инструмент схемы, название, клавиша, ряд, столбец, нужен ли выделенный узел начала
ITEMS = [
    ("bus", "Узел", "0", 0, 0, False),
    ("switch", "Выключатель", "2", 0, 1, True),
    ("line", "Линия", "3", 0, 2, True),
    ("trafo", "Трансформатор", "4", 0, 3, True),
    ("gen", "Генератор", "D", 1, 0, True),
    ("load", "Нагрузка", "V", 1, 1, True),
]
ICON = 40


def icon_for(tool: str) -> QIcon:
    pm = QPixmap(ICON, ICON)
    pm.fill(theme.canvas())
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    c = theme.color("black")
    p.setPen(QPen(c, 1.6))
    mid = QPointF(ICON / 2, ICON / 2)
    if tool == "bus":
        p.setPen(QPen(c, 4, Qt.SolidLine, Qt.FlatCap))
        p.drawLine(QPointF(5, ICON / 2), QPointF(ICON - 5, ICON / 2))
    elif tool in ("gen", "load"):
        p.drawLine(QPointF(ICON / 2, 2), mid if tool == "gen" else QPointF(ICON / 2, ICON - 6))
        p.translate(QPointF(ICON / 2, ICON / 2 + (2 if tool == "gen" else 12)))
        symbols.draw_leaf_symbol(p, tool, 90.0, c)
    else:
        p.drawLine(QPointF(ICON / 2, 2), QPointF(ICON / 2, ICON - 2))
        if tool != "line":
            symbols.draw_branch_symbol(p, "trafo2" if tool == "trafo" else tool, mid, 90.0, c, c)
    p.end()
    return QIcon(pm)


class ConnectMenu(QDialog):
    """Окно выбора элемента. Сигнал chosen отдаёт инструмент схемы."""

    chosen = Signal(str)

    def __init__(self, has_bus: bool, parent=None):
        super().__init__(parent, Qt.Tool)
        self.setWindowTitle("Подключить")
        self.setMinimumWidth(230)
        self._keys: dict[str, str] = {}
        grid = QGridLayout()
        grid.setSpacing(2)
        self.hint, self.key_hint = QLabel(), QLabel()
        for tool, name, key, row, col, need_bus in ITEMS:
            b = QToolButton()
            b.setIcon(icon_for(tool))
            b.setIconSize(QSize(ICON, ICON))
            b.setAutoRaise(True)
            ok = has_bus or not need_bus
            b.setEnabled(ok)
            b.setToolTip(name if ok else f"{name}: сначала выделите узел начала")
            b.clicked.connect(lambda _=False, t=tool: self._pick(t))
            b.enterEvent = lambda e, n=name, k=key, ok=ok: self._show_hint(n if ok else f"{n}: выделите узел", k)
            grid.addWidget(b, row, col)
            if ok:
                self._keys[key] = tool
        bottom = QHBoxLayout()
        bottom.addWidget(self.hint)
        bottom.addStretch()
        bottom.addWidget(self.key_hint)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 2)
        lay.addLayout(grid)
        lay.addLayout(bottom)
        self._show_hint("Узел" if not has_bus else "Выберите элемент", "")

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
