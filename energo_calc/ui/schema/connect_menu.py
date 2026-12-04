"""Графическое меню «Подключить», как в EnergyCS: сетка значков, подсказка снизу, выбор кликом или клавишей.

Открывается кликом по пустому месту схемы в режиме редактирования, клавишей Ins или из контекстного меню.
Клавиши как в EnergyCS, рис. 73 справки: 1–6, W, R, Y, D, F, G, Z, V; узел, которого там нет, на клавише 0.
Значки стоят ровной сеткой по группам: узел и ветви, трансформаторы, объекты узла; клавиша подписана под значком.
"""

from PySide6.QtCore import QPointF, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter, QPen, QPixmap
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
    elif tool in LEAF:
        machine = tool in ("gen", "sd", "ad")
        stop = ICON / 2 + (2 if machine else 12 if tool == "load" else -8)
        p.drawLine(QPointF(ICON / 2, 2), QPointF(ICON / 2, stop))
        p.translate(QPointF(ICON / 2, stop))
        symbols.draw_leaf_symbol(p, tool, 90.0, c)
    else:
        p.drawLine(QPointF(ICON / 2, 2), QPointF(ICON / 2, ICON - 2))
        if tool != "line":
            if tool in ("split", "trafo3", "auto"):
                p.translate(mid)
                p.scale(0.62, 0.62)
                p.translate(-mid)
            symbols.draw_branch_symbol(p, BRANCH_ICON.get(tool, tool), mid, 90.0, c, c)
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
