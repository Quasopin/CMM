"""Табличный виджет для Table: цвет значений по классу Uном, отключённые серые."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QAbstractItemView, QTableWidget, QTableWidgetItem

from .. import theme
from .export import fmt
from .tables import Table

# цвета классов напряжения по спецификации, названиями
CLASS_COLORS = [(330, "darkMagenta"), (220, "darkMagenta"), (110, "red"), (35, "blue"), (10, "green"), (6, "darkYellow")]


def class_color(u_nom) -> QColor:
    if u_nom is None:
        return theme.color("gray")
    for level, name in CLASS_COLORS:
        if u_nom >= level * 0.9:
            return theme.color(name)
    return theme.color("black")


def _two_lines(title: str) -> str:
    """Заголовок в две строки, чтобы столбец был узким: единица или второе слово вниз."""
    if ", " in title:
        return title.replace(", ", "\n", 1)
    if " " in title and len(title) > 7:
        return title.replace(" ", "\n", 1)
    return title


class SortItem(QTableWidgetItem):
    """Сортировка по значению: числа как числа, пустые в конце."""

    def __init__(self, v):
        super().__init__(fmt(v))
        if v is None or v == "":
            self.key = (2, 0.0, "")
        elif isinstance(v, (int, float)):
            self.key = (0, float(v), "")
        else:
            self.key = (1, 0.0, str(v).casefold())

    def __lt__(self, other):
        return self.key < getattr(other, "key", (1, 0.0, other.text()))


class ResultTable(QTableWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.table: Table | None = None
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setAlternatingRowColors(True)
        self.verticalHeader().setVisible(False)
        from ..compact import compact
        compact(self)
        self.horizontalHeader().setToolTip("Щелчок по заголовку сортирует столбец")

    def set_table(self, table: Table) -> None:
        self.table = table
        self.setSortingEnabled(False)
        self.clear()
        self.setColumnCount(len(table.columns))
        self.setRowCount(len(table.rows))
        self.setHorizontalHeaderLabels([_two_lines(c) for c in table.columns])
        for r, row in enumerate(table.rows):
            for c, v in enumerate(row):
                item = SortItem(v)
                if c == 0 and r < len(table.keys):
                    item.setData(Qt.UserRole, table.keys[r])
                align = Qt.AlignLeft if isinstance(v, str) else Qt.AlignRight
                item.setTextAlignment(align | Qt.AlignVCenter)
                self.setItem(r, c, item)
        self.resizeColumnsToContents()
        from ..compact import stretch_except_first
        self._base_widths = [self.columnWidth(c) for c in range(self.columnCount())]
        stretch_except_first(self)
        h = self.horizontalHeader()
        if h.sortIndicatorSection() >= self.columnCount() or not h.isSortIndicatorShown():
            h.setSortIndicator(-1, Qt.AscendingOrder)  # исходный порядок, пока не щёлкнули заголовок
        self.setSortingEnabled(True)
        h.setSortIndicatorShown(h.sortIndicatorSection() >= 0)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        from ..compact import stretch_except_first
        stretch_except_first(self)

    def current_key(self):
        r = self.currentRow()
        if self.table is None or r < 0 or self.item(r, 0) is None:
            return None
        return self.item(r, 0).data(Qt.UserRole)
