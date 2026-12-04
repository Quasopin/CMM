"""Модель Qt над описанием таблицы: горизонтальный вид или карточка одной записи."""

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont

from . import grid, logic
from .logic import TableError

NEW_ROW = "*"


def sort_key(col, ctx, obj):
    """Числа по значению, текст по алфавиту, пустые в конце."""
    try:
        v = col.get(ctx, obj)
    except Exception:
        v = None
    if v is None or v == "":
        return (2, 0, "")
    if isinstance(v, (int, float)):
        return (0, float(v), "")
    text = str(v)
    try:
        return (0, float(text.replace(",", ".")), "")
    except ValueError:
        return (1, 0, text.casefold())


INFO_COL = logic.Col("_info", "", lambda c, o: "", None, "str")


class RecordModel(QAbstractTableModel):
    changed = Signal()  # сеть изменена правкой в таблице
    failed = Signal(str, str)  # заголовок и текст отказа

    def __init__(self, spec: logic.TableSpec, ctx: logic.Ctx, parent=None):
        super().__init__(parent)
        self.spec, self.ctx = spec, ctx
        self.vertical = spec.vertical
        self.record = 0  # запись карточки
        self.filter_text = ""
        self.info_top: list[tuple[str, str]] = []  # строки карточки только для показа: номера узлов
        self.info_bottom: list[tuple[str, str]] = []  # и результаты расчёта под исходными данными
        self.sort_col, self.sort_desc = None, False  # сортировка только вида, порядок в модели сети не меняется
        self._shape = (self.rowCount(), self.columnCount())

    # ---- записи ----
    def _cache_key(self) -> tuple:
        n = self.ctx.net
        return (id(n), len(n.buses), len(n.branches), len(n.generators), len(n.loads), self.vertical,
                self.filter_text, self.sort_col, self.sort_desc)

    def drop_cache(self) -> None:
        self._objs = None

    def objects(self) -> list:
        """Строки таблицы. Список запоминается до конца текущего прохода цикла событий Qt: отрисовка
        и подбор ширины столбцов спрашивают его на каждую ячейку, а фильтр по виду объекта перебирает всю сеть.
        Правка из таблицы и любое изменение числа объектов сбрасывают запомненный список."""
        key = self._cache_key()
        cached = getattr(self, "_objs", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        objs = self._objects()
        self._objs = (key, objs)
        QTimer.singleShot(0, self.drop_cache)
        return objs

    def _objects(self) -> list:
        objs = self.spec.rows(self.ctx.net)
        if self.vertical:
            return objs
        if self.filter_text:
            words = self.filter_text.lower().split()
            objs = [o for o in objs if all(any(w in t for t in self._texts(o)) for w in words)]
        if self.sort_col is None:
            return objs
        col = self.spec.cols[self.sort_col]
        return sorted(objs, key=lambda o: sort_key(col, self.ctx, o), reverse=self.sort_desc)

    def _texts(self, obj) -> list[str]:
        out = [str(self.spec.row_key(obj)).lower()]
        for col in self.spec.cols:
            try:
                out.append(str(logic.show(col, self.ctx, obj)).lower())
            except Exception:
                pass
        return out

    def set_filter(self, text: str) -> None:
        """Строки, где есть все слова фильтра, в любом столбце."""
        self.beginResetModel()
        self.filter_text = text.strip()
        self._shape = (self.rowCount(), self.columnCount())
        self.endResetModel()

    def sort_by(self, column: int) -> None:
        """Щелчок по заголовку: по возрастанию, по убыванию, без сортировки."""
        if self.sort_col != column:
            self.sort_col, self.sort_desc = column, False
        elif not self.sort_desc:
            self.sort_desc = True
        else:
            self.sort_col = None
        self.beginResetModel()
        self.endResetModel()

    def obj_at(self, index: QModelIndex):
        objs = self.objects()
        i = self.record if self.vertical else index.row()
        return objs[i] if 0 <= i < len(objs) else None

    def info_at(self, row: int):
        """Строка показа в карточке: пара название и значение, иначе None."""
        if not self.vertical:
            return None
        top, n = len(self.info_top), len(self.spec.cols)
        if row < top:
            return self.info_top[row]
        if row >= top + n:
            return self.info_bottom[row - top - n]
        return None

    def col_at(self, index: QModelIndex) -> logic.Col:
        if not self.vertical:
            return self.spec.cols[index.column()]
        if self.info_at(index.row()) is not None:
            return INFO_COL
        return self.spec.cols[index.row() - len(self.info_top)]

    def set_info(self, top: list, bottom: list) -> None:
        if (len(top), len(bottom)) == (len(self.info_top), len(self.info_bottom)):
            self.info_top, self.info_bottom = list(top), list(bottom)
            self.reload()  # без сброса: текущая ячейка при правке остаётся на месте
            return
        self.beginResetModel()
        self.info_top, self.info_bottom = list(top), list(bottom)
        self._shape = (self.rowCount(), self.columnCount())
        self.endResetModel()

    def reload(self) -> None:
        """При неизменном размере таблицы текущая ячейка и выделение сохраняются."""
        self.drop_cache()
        self.record = min(self.record, max(len(self.objects()) - 1, 0))
        shape = (self.rowCount(), self.columnCount())
        if shape == self._shape and all(shape):
            self.dataChanged.emit(self.index(0, 0), self.index(shape[0] - 1, shape[1] - 1))
            self.headerDataChanged.emit(Qt.Vertical, 0, shape[0] - 1)
            return
        self.beginResetModel()
        self._shape = shape
        self.endResetModel()

    # ---- блоки ячеек ----
    def _apply(self, title: str, result) -> bool:
        changed, errors = result
        self.reload()
        if changed:
            self.changed.emit()
        if errors:
            more = f"\nи ещё {len(errors) - 15}" if len(errors) > 15 else ""
            self.failed.emit(title, "\n".join(errors[:15]) + more)
        return changed

    def paste_block(self, row: int, col: int, block: list[list[str]]) -> bool:
        if self.vertical:
            row -= len(self.info_top)
        return self._apply("Вставка", grid.write_block(self.spec, self.ctx, row, col, block,
                                                       self.vertical, self.record, self.objects))

    def set_cells(self, cells: list[tuple[int, int, str]], title: str = "Вставка") -> bool:
        changed, errors = False, []
        for r, c, text in cells:
            if self.vertical:
                if self.info_at(r) is not None:
                    continue
                r -= len(self.info_top)
            ch, errs = grid.write_block(self.spec, self.ctx, r, c, [[text]], self.vertical, self.record,
                                       self.objects)
            changed |= ch
            errors += errs
        return self._apply(title, (changed, errors))

    def fill_down(self, cells: list[tuple[int, int]]) -> bool:
        if self.vertical:
            return False
        return self._apply("Заполнить вниз", grid.fill_down(self.spec, self.ctx, cells, self.objects))

    # ---- Qt ----
    def rowCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        if self.vertical:
            return len(self.info_top) + len(self.spec.cols) + len(self.info_bottom)
        return len(self.objects()) + 1

    def columnCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return 1 if self.vertical else len(self.spec.cols)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        cols_side = Qt.Vertical if self.vertical else Qt.Horizontal
        if orientation == cols_side:
            info = self.info_at(section)
            if info is not None:
                return info[0]
            if self.vertical:
                section -= len(self.info_top)
            text = logic.title_of(self.spec.cols[section], self.ctx)
            if self.vertical:
                return text.replace("\n", ", ").strip(", ")
            return text if "\n" in text else text.replace(", ", "\n", 1)
        if self.vertical:
            return ""
        objs = self.objects()
        return self.spec.row_key(objs[section]) if section < len(objs) else NEW_ROW

    def flags(self, index):
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        col = self.col_at(index)
        if col.editable and col.kind != "bool":
            f |= Qt.ItemIsEditable
        return f

    def data(self, index, role=Qt.DisplayRole):
        info = self.info_at(index.row()) if self.vertical else None
        if info is not None:
            if role in (Qt.DisplayRole, Qt.EditRole):
                return info[1]
            if role == Qt.TextAlignmentRole:
                return Qt.AlignCenter
            if role == Qt.FontRole and info[1] == "":
                f = QFont()
                f.setBold(True)
                return f
            if role == Qt.BackgroundRole:
                return QBrush(QColor(128, 128, 128, 45))
            if role == Qt.ToolTipRole:
                return "Расчётное значение" if index.row() >= len(self.info_top) else "Только чтение"
            return None
        obj = self.obj_at(index)
        if obj is None:
            return None
        col = self.col_at(index)
        if role in (Qt.DisplayRole, Qt.EditRole):
            return logic.show(col, self.ctx, obj)
        if role == Qt.TextAlignmentRole:
            return Qt.AlignCenter
        if role in (Qt.BackgroundRole, Qt.ToolTipRole):
            issue = logic.problem(col, self.ctx, obj)
            if role == Qt.ToolTipRole:
                return issue or (None if col.editable else "Только чтение")
            if issue:
                return QBrush(QColor(220, 50, 50, 90))
            if not col.editable:
                return QBrush(QColor(128, 128, 128, 45))
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole:
            return False
        obj = self.obj_at(index)
        if obj is None:
            obj = self.add()
            if obj is None:
                return False
        return self.write(self.col_at(index), obj, value)

    def write(self, col, obj, value) -> bool:
        self.drop_cache()
        try:
            logic.write(col, self.ctx, obj, value)
        except TableError as e:
            self.failed.emit(e.title, e.text)
            self.reload()
            return False
        self.reload()
        self.changed.emit()
        return True

    def toggle(self, index: QModelIndex) -> None:
        col = self.col_at(index)
        obj = self.obj_at(index)
        if col.kind == "bool" and col.editable and obj is not None:
            self.write(col, obj, None)

    def add(self):
        try:
            obj = self.spec.add(self.ctx)
        except TableError as e:
            self.failed.emit(e.title, e.text)
            return None
        if obj is not None:
            self.record = len(self.objects()) - 1
            self.reload()
            self.changed.emit()
        return obj

    def delete(self, obj) -> None:
        try:
            self.spec.delete(self.ctx, obj)
        except TableError as e:
            self.failed.emit(e.title, e.text)
            return
        self.reload()
        self.changed.emit()

    def set_vertical(self, on: bool) -> None:
        self.beginResetModel()
        self.vertical = on
        self._shape = (self.rowCount(), self.columnCount())
        self.endResetModel()
