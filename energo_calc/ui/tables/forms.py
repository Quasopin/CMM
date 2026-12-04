"""Окна таблиц исходных данных и окно «Общие данные». Правка пишет прямо в Network."""

from PySide6.QtCore import QEvent, QItemSelection, QItemSelectionModel, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (QAbstractItemDelegate, QAbstractItemView, QCheckBox, QComboBox, QFileDialog,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMenu, QMenuBar,
                               QMessageBox, QStyledItemDelegate, QTableView, QTableWidget, QTableWidgetItem,
                               QToolBar, QVBoxLayout, QWidget)

from . import grid, logic
from .qt_model import RecordModel

# вид как в Excel: тонкая сетка, плоские заголовки, выделение зелёной заливкой с рамкой у текущей ячейки
STYLE = """
QTableView { gridline-color: palette(midlight); background: palette(base); alternate-background-color: palette(base);
             selection-background-color: rgba(33, 115, 70, 55); selection-color: palette(text); border: 1px solid palette(mid); }
QTableView::item:focus { border: 2px solid rgb(33, 115, 70); }
QHeaderView::section { background: palette(window); color: palette(text); border: none;
                       border-right: 1px solid palette(midlight); border-bottom: 1px solid palette(mid); padding: 1px 4px; }
QHeaderView::section:checked { background: rgba(33, 115, 70, 45); border-bottom: 2px solid rgb(33, 115, 70); }
QTableCornerButton::section { background: palette(window); border: none; border-right: 1px solid palette(midlight);
                              border-bottom: 1px solid palette(mid); }
"""


class ChangeHub(QObject):
    """Общий сигнал правки сети: все открытые таблицы и главное окно обновляются по нему."""

    changed = Signal()


hub = ChangeHub()


class _ThemeWatch(QObject):
    """Таблицы со своим стилем не получают новую палитру сами: при смене темы стиль задаётся заново."""

    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QApplication
        if event.type() == QEvent.ApplicationPaletteChange and obj is QApplication.instance():
            for w in QApplication.allWidgets():
                if isinstance(w, TableForm):
                    w.restyle()
        return False


_theme_watch = None


def _watch_theme() -> None:
    global _theme_watch
    from PySide6.QtWidgets import QApplication
    if _theme_watch is None and QApplication.instance() is not None:
        _theme_watch = _ThemeWatch()
        QApplication.instance().installEventFilter(_theme_watch)


class CellDelegate(QStyledItemDelegate):
    def __init__(self, model: RecordModel, parent=None):
        super().__init__(parent)
        self.m = model

    def createEditor(self, parent, option, index):
        col = self.m.col_at(index)
        obj = self.m.obj_at(index)
        if col.kind == "choice":
            box = QComboBox(parent)
            items = col.choices(self.m.ctx, obj) if col.choices else []
            box.addItems([full for _, full in items])
            box.setEditable(col.free or not items)
            box.setMaxVisibleItems(20)
            if not box.isEditable():
                QTimer.singleShot(0, box.showPopup)
            return box
        ed = QLineEdit(parent)
        if col.maxlen:
            ed.setMaxLength(col.maxlen)
        return ed

    def setEditorData(self, editor, index):
        text = index.data(Qt.EditRole) or ""
        if isinstance(editor, QComboBox):
            col = self.m.col_at(index)
            items = col.choices(self.m.ctx, self.m.obj_at(index)) if col.choices else []
            full = dict(items).get(text, text)
            i = editor.findText(full)
            if i >= 0:
                editor.setCurrentIndex(i)
            else:
                editor.setEditText(text)
        else:
            editor.setText(text)

    def setModelData(self, editor, model, index):
        value = editor.currentText() if isinstance(editor, QComboBox) else editor.text()
        model.setData(index, value, Qt.EditRole)


class GridView(QTableView):
    """Клавиши как в Excel: Enter вниз, Tab вправо, Ctrl+C и Ctrl+V блоком, Del очищает, Ctrl+D заполняет вниз."""

    def __init__(self, form, parent=None):
        super().__init__(parent)
        self.form = form
        self._edit_pos = None
        self.frozen = None
        self.n_frozen = 0

    # ---- закреплённые левые столбцы, как Закрепить области в Excel ----
    def freeze(self, n: int) -> None:
        f = self.frozen = QTableView(self)
        self.n_frozen = n
        f.setModel(self.model())
        f.setSelectionModel(self.selectionModel())
        f.setItemDelegate(self.itemDelegate())
        f.setEditTriggers(self.editTriggers())
        f.setFocusPolicy(Qt.NoFocus)
        f.verticalHeader().setMinimumSectionSize(self.verticalHeader().minimumSectionSize())
        f.verticalHeader().setDefaultSectionSize(self.verticalHeader().defaultSectionSize())
        f.verticalHeader().hide()
        f.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        f.horizontalHeader().setDefaultAlignment(Qt.AlignCenter)
        f.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        f.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        f.setWordWrap(False)
        f.setStyleSheet("QTableView { border: none; border-right: 2px solid palette(dark); }")
        f.setContextMenuPolicy(Qt.CustomContextMenu)
        f.customContextMenuRequested.connect(lambda pos: self.form._menu(f.viewport().mapTo(self.viewport(), pos)))
        f.clicked.connect(self.model().toggle)
        f.horizontalHeader().setSectionsClickable(True)
        f.horizontalHeader().sectionClicked.connect(self.form.sort_by)
        self.viewport().stackUnder(f)
        self.horizontalHeader().sectionResized.connect(self._sync_width)
        self.verticalHeader().sectionResized.connect(lambda i, _o, h: f.setRowHeight(i, h))
        f.verticalScrollBar().valueChanged.connect(self.verticalScrollBar().setValue)
        self.verticalScrollBar().valueChanged.connect(f.verticalScrollBar().setValue)
        self.model().modelReset.connect(self.sync_frozen)
        self.sync_frozen()

    def sync_frozen(self) -> None:
        f = self.frozen
        if f is None:
            return
        if getattr(self.model(), "vertical", False):
            f.hide()
            return
        for c in range(self.model().columnCount()):
            f.setColumnHidden(c, c >= self.n_frozen)
            if c < self.n_frozen:
                f.setColumnWidth(c, self.columnWidth(c))
        for r in range(self.model().rowCount()):
            f.setRowHeight(r, self.rowHeight(r))
        f.show()
        self._frozen_geometry()

    def _sync_width(self, col, _old, size):
        if self.frozen is not None and col < self.n_frozen:
            self.frozen.setColumnWidth(col, size)
            self._frozen_geometry()

    def _frozen_left(self) -> int:
        return sum(self.columnWidth(c) for c in range(min(self.n_frozen, self.model().columnCount())))

    def _frozen_geometry(self) -> None:
        f = self.frozen
        if f is None or f.isHidden():
            return
        f.horizontalHeader().setFixedHeight(self.horizontalHeader().height())
        fw = self.frameWidth()
        f.setGeometry(self.verticalHeader().width() + fw, fw, self._frozen_left(),
                      self.viewport().height() + self.horizontalHeader().height())
        f.verticalScrollBar().setValue(self.verticalScrollBar().value())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._frozen_geometry()

    def updateGeometries(self):
        super().updateGeometries()
        self._frozen_geometry()

    def scrollTo(self, index, hint=QAbstractItemView.EnsureVisible):
        if self.frozen is None or self.frozen.isHidden() or index.column() >= self.n_frozen:
            super().scrollTo(index, hint)
        if self.frozen is not None and not self.frozen.isHidden() and index.column() >= self.n_frozen:
            left = self._frozen_left()
            x = self.visualRect(index).left()
            if x < left:
                bar = self.horizontalScrollBar()
                bar.setValue(bar.value() - (left - x))

    def _command(self, e):
        if self.state() == QAbstractItemView.EditingState:
            return None
        mods = e.modifiers() & ~Qt.KeypadModifier
        if e.matches(QKeySequence.Copy):
            return self.form.copy_row
        if e.matches(QKeySequence.Paste):
            return self.form.paste_row
        if e.key() == Qt.Key_Delete and mods == Qt.ControlModifier:
            return self.form.delete_row
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace) and mods == Qt.NoModifier:
            return self.form.clear_cells
        if e.key() == Qt.Key_D and mods == Qt.ControlModifier:
            return self.form.fill_down
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and mods in (Qt.NoModifier, Qt.ShiftModifier):
            return lambda: self.step(-1 if mods == Qt.ShiftModifier else 1, 0)
        return None

    def event(self, e):
        if e.type() == QEvent.ShortcutOverride and self._command(e):
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        cmd = self._command(e)
        if cmd:
            cmd()
            return
        super().keyPressEvent(e)

    def step(self, dr: int, dc: int, pos=None) -> None:
        cur = self.currentIndex()
        r, c = pos or ((cur.row(), cur.column()) if cur.isValid() else (0, 0))
        m = self.model()
        r = max(0, min(r + dr, m.rowCount() - 1))
        c = max(0, min(c + dc, m.columnCount() - 1))
        self.setCurrentIndex(m.index(r, c))

    def edit(self, index, trigger=None, event=None):
        if trigger is None:
            return super().edit(index)
        ok = super().edit(index, trigger, event)
        if ok:
            self._edit_pos = (index.row(), index.column())
        return ok

    def closeEditor(self, editor, hint):
        pos, self._edit_pos = self._edit_pos, None
        moves = {QAbstractItemDelegate.SubmitModelCache: (1, 0), QAbstractItemDelegate.EditNextItem: (0, 1),
                 QAbstractItemDelegate.EditPreviousItem: (0, -1)}
        super().closeEditor(editor, QAbstractItemDelegate.NoHint)
        if pos and hint in moves:
            self.step(*moves[hint], pos=pos)

    def cells(self) -> list[tuple[int, int]]:
        idx = self.selectionModel().selectedIndexes() or ([self.currentIndex()] if self.currentIndex().isValid()
                                                          else [])
        return sorted((i.row(), i.column()) for i in idx)

    def select_block(self, r0, c0, r1, c1) -> None:
        m = self.model()
        r1, c1 = min(r1, m.rowCount() - 1), min(c1, m.columnCount() - 1)
        if r1 < r0 or c1 < c0:
            return
        self.setCurrentIndex(m.index(r0, c0))
        self.selectionModel().select(QItemSelection(m.index(r0, c0), m.index(r1, c1)),
                                     QItemSelectionModel.ClearAndSelect)


def report_import(parent, text: str, errors: list[str]) -> None:
    """Без ошибок итог уходит в строку состояния, окно появляется только при ошибках."""
    app = getattr(parent, "app", None)
    if not errors and app is not None and hasattr(app, "status"):
        app.status(text, 8000)
        return
    if errors:
        text += "\n\nОшибки:\n" + "\n".join(errors[:20]) + (f"\nи ещё {len(errors) - 20}" if len(errors) > 20 else "")
    QMessageBox.information(parent, "Импорт из Excel", text)


class TableForm(QWidget):
    """Таблица одного вида данных. Ctrl+T переключает таблицу и карточку записи."""

    changed = Signal()
    find_on_schema = Signal(str)  # ссылка вида bus:3, branch:7
    show_results = Signal(str)  # ключ таблицы
    open_notes = Signal(str)
    selected = Signal(str)  # текущая запись, ссылка вида bus:3

    def __init__(self, key: str, net, db=None, parent=None, shortcuts: bool = True):
        super().__init__(parent)
        self.spec = logic.TABLES[key]
        self.ctx = logic.Ctx(net=net, db=db, ask=self._ask, warn=self._warn, pick_bus=self._pick_bus)
        self.setWindowTitle(self.spec.title)
        self.setStyleSheet(STYLE)
        _watch_theme()
        self.model = RecordModel(self.spec, self.ctx, self)
        self.model.failed.connect(lambda t, s: QMessageBox.warning(self, t, s))
        self.model.changed.connect(self._on_changed)
        hub.changed.connect(self.refresh)

        self.picker = QComboBox()
        self.picker.activated.connect(self._pick_record)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Запись"))
        bar.addWidget(self.picker, 1)
        self.bar = QWidget()
        self.bar.setLayout(bar)

        self.view = GridView(self)
        self.view.setModel(self.model)
        self.view.setItemDelegate(CellDelegate(self.model, self.view))
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.view.setTabKeyNavigation(True)
        self.view.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                                  | QAbstractItemView.AnyKeyPressed)
        self.view.clicked.connect(self.model.toggle)
        self.view.selectionModel().currentChanged.connect(lambda *_: self._emit_ref(self.selected))
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._menu)
        self.view.verticalHeader().setDefaultAlignment(Qt.AlignCenter)
        self.view.setWordWrap(False)
        self.view.horizontalHeader().setDefaultAlignment(Qt.AlignCenter)
        self.view.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.view.horizontalHeader().setHighlightSections(True)
        self.view.verticalHeader().setHighlightSections(True)
        from ..compact import compact
        compact(self.view)
        hh = self.view.horizontalHeader()
        hh.setSectionsClickable(True)
        hh.sectionClicked.connect(self.sort_by)
        hh.setToolTip("Щелчок по заголовку сортирует: по возрастанию, по убыванию, исходный порядок")
        self.view.freeze(logic.frozen_count(self.spec))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self._shortcuts = shortcuts
        self._actions()
        self.tools = QToolBar()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Фильтр строк")
        self.filter.setClearButtonEnabled(True)
        self.filter.setMaximumWidth(220)
        self.filter.setToolTip("Показать строки, где есть все введённые слова, в любом столбце")
        self.filter.textChanged.connect(self._filter)
        self.tools.addWidget(self.filter)
        self.tools.addSeparator()
        self.tools.addActions([self.a_new, self.a_del])
        self.tools.addSeparator()
        self.tools.addActions([self.a_copy, self.a_paste, self.a_fill, self.a_clear])
        self.tools.addSeparator()
        self.tools.addActions([self.a_import, self.a_export, self.a_excel])
        self.tools.addSeparator()
        self.tools.addAction(self.a_turn)
        lay.addWidget(self.tools)
        lay.addWidget(self.bar)
        lay.addWidget(self.view)
        self._layout()

    def restyle(self) -> None:
        """Смена темы: таблица перечитывает цвета палитры."""
        self.setStyleSheet("")
        self.setStyleSheet(STYLE)

    # ---- окружение для логики ----
    def _ask(self, title, text) -> bool:
        return QMessageBox.question(self, title, text) == QMessageBox.Yes

    def _warn(self, title, text) -> None:
        QMessageBox.warning(self, title, text)

    def _pick_bus(self, title):
        items = [full for _, full in logic.bus_choices(self.ctx)]
        if not items:
            QMessageBox.warning(self, title, "В модели нет узлов")
            return None
        text, ok = QInputDialog.getItem(self, title, "Узел", items, 0, False)
        return int(text.split(" ")[0]) if ok else None

    # ---- обновление ----
    def set_network(self, net, db=None) -> None:
        self.ctx.net = net
        if db is not None:
            self.ctx.db = db
        self.refresh()

    def reload_from_app(self, *_):
        self.set_network(self.app.network, self.app.database)

    def refresh(self, *_) -> None:
        self.model.reload()
        self._layout()

    def _on_changed(self):
        self._layout()
        self.changed.emit()
        hub.changed.emit()

    def _layout(self) -> None:
        vert = self.model.vertical
        self.bar.setVisible(vert)
        if vert:
            self.picker.clear()
            objs = self.model.objects()
            self.picker.addItems([f"{i + 1}. узел {o.bus}" if hasattr(o, "bus") else f"{i + 1}. {self.spec.row_key(o)}"
                                  for i, o in enumerate(objs)] + ["Новая строка"])
            self.picker.setCurrentIndex(min(self.model.record, len(objs)))
            self.view.horizontalHeader().hide()
            self.view.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
            self.view.verticalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        else:
            self.view.horizontalHeader().show()
            self.view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
            self.view.verticalHeader().setDefaultAlignment(Qt.AlignCenter)
            # ширина по первым 200 строкам: на сети в 2000 узлов полный перебор ячеек занимал 5–10 с
            self.view.horizontalHeader().setResizeContentsPrecision(200)
            self.view.resizeColumnsToContents()
            for c in range(self.model.columnCount()):
                self.view.setColumnWidth(c, max(40, min(170, self.view.columnWidth(c) + 4)))
        self.view.sync_frozen()

    def _pick_record(self, i: int) -> None:
        if i >= len(self.model.objects()):
            self.model.add()
        else:
            self.model.record = i
            self.model.reload()
        self._layout()

    # ---- команды ----
    def current_obj(self):
        idx = self.view.currentIndex()
        return self.model.obj_at(idx) if idx.isValid() or self.model.vertical else None

    def _act(self, text, slot, shortcut=None):
        a = QAction(text, self)
        a.triggered.connect(slot)
        if shortcut and self._shortcuts:
            a.setShortcut(QKeySequence(shortcut))
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            self.addAction(a)
        return a

    def _actions(self):
        self.a_new = self._act("Новая строка", self.add_row, "Ctrl+Insert")
        self.a_del = self._act("Удалить строки", self.delete_row, "Ctrl+Delete")
        self.a_copy = self._act("Копировать", self.copy_row, "Ctrl+C")
        self.a_paste = self._act("Вставить", self.paste_row, "Ctrl+V")
        self.a_fill = self._act("Заполнить вниз", self.fill_down, "Ctrl+D")
        self.a_clear = self._act("Очистить ячейки", self.clear_cells)
        self.a_import = self._act("Импорт из Excel", self.import_excel)
        self.a_export = self._act("Экспорт в Excel", self.export_excel)
        self.a_excel = self._act("Открыть в Excel", self.open_in_excel)
        self.a_excel.setToolTip("Узлы и ветви открываются в Excel, после сохранения и закрытия файла правки возвращаются в программу")
        for a, tip in ((self.a_copy, "Выделенные ячейки в буфер, вставляются в Excel"),
                       (self.a_paste, "Блок из Excel с текущей ячейки, лишние строки добавляются"),
                       (self.a_fill, "Значение верхней ячейки в выделенные ниже"),
                       (self.a_clear, "Клавиша Del")):
            a.setToolTip(tip)
        self.a_all = self._act("Копия для всех", self.copy_to_all)
        self.a_catalog = self._act("Найти в справочнике", self.find_in_catalog)
        self.a_schema = self._act("Найти на схеме", self._emit_schema)
        self.a_notes = self._act("Заметки", lambda: self._emit_ref(self.open_notes))
        self.a_results = self._act("Результаты расчета", lambda: self.show_results.emit(self.spec.key))
        self.a_turn = self._act("Вертикальный вид или таблица", self.turn, "Ctrl+T")
        self.a_renum = self._act("Изменить номер узла", self.renumber)
        self.a_find = self._act("Поиск узла", self.find_bus, "Ctrl+F")

    def _menu(self, pos):
        m = QMenu(self)
        m.addActions([self.a_new, self.a_del, self.a_copy, self.a_paste, self.a_fill, self.a_clear, self.a_all])
        if any(c.key == "type" and c.choices for c in self.spec.cols):
            m.addAction(self.a_catalog)
        m.addSeparator()
        m.addActions([self.a_schema, self.a_notes])
        if self.spec.key == "buses":
            m.addActions([self.a_renum, self.a_find])
        m.addSeparator()
        m.addActions([self.a_import, self.a_export])
        m.addSeparator()
        m.addActions([self.a_results, self.a_turn])
        m.exec(self.view.viewport().mapToGlobal(pos))

    def add_row(self):
        if self.model.add() is not None and not self.model.vertical:
            self.view.selectRow(len(self.model.objects()) - 1)
        self._layout()

    def delete_row(self):
        """Удаляются все строки, задетые выделением; в карточке текущая запись."""
        if self.model.vertical:
            objs = [self.current_obj()]
        else:
            all_objs = self.model.objects()
            objs = [all_objs[r] for r in sorted({r for r, _ in self.view.cells()}) if r < len(all_objs)]
        objs = [o for o in objs if o is not None]
        if len(objs) > 1 and not self._ask("Удаление", f"Удалить строк: {len(objs)}?"):
            return
        for obj in objs:
            self.model.delete(obj)
        self._layout()

    def copy_row(self):
        """Выделенный блок в буфер обмена текстом с табуляцией, как копирует Excel."""
        cells = self.view.cells()
        if not cells:
            return
        r0, r1 = min(r for r, _ in cells), max(r for r, _ in cells)
        c0, c1 = min(c for _, c in cells), max(c for _, c in cells)
        chosen = set(cells)
        rows = [[(self.model.index(r, c).data(Qt.DisplayRole) or "") if (r, c) in chosen else ""
                 for c in range(c0, c1 + 1)] for r in range(r0, r1 + 1)]
        QGuiApplication.clipboard().setText(grid.to_tsv(rows))

    def paste_row(self):
        """Блок из буфера с левой верхней ячейки выделения; одно значение заполняет все выделенные ячейки."""
        block = grid.parse_tsv(QGuiApplication.clipboard().text())
        cells = self.view.cells()
        if not block or not cells:
            return
        if len(block) == 1 and len(block[0]) == 1 and len(cells) > 1:
            self.model.set_cells([(r, c, block[0][0]) for r, c in cells])
            self._layout()
            return
        r0, c0 = min(r for r, _ in cells), min(c for _, c in cells)
        self.model.paste_block(r0, c0, block)
        self._layout()
        self.view.select_block(r0, c0, r0 + len(block) - 1, c0 + max(len(x) for x in block) - 1)

    def sort_by(self, column: int) -> None:
        if self.model.vertical:
            return
        self.model.sort_by(column)
        for h in (self.view.horizontalHeader(), self.view.frozen.horizontalHeader() if self.view.frozen else None):
            if h is None:
                continue
            h.setSortIndicatorShown(self.model.sort_col is not None)
            if self.model.sort_col is not None:
                h.setSortIndicator(column, Qt.DescendingOrder if self.model.sort_desc else Qt.AscendingOrder)
        self._layout()

    def clear_cells(self):
        cells = [(r, c) for r, c in self.view.cells() if self.model.col_at(self.model.index(r, c)).editable]
        if cells:
            self.model.set_cells([(r, c, "") for r, c in cells], "Очистка")
            self._layout()

    def fill_down(self):
        cells = self.view.cells()
        if len(cells) > 1:
            self.model.fill_down(cells)
            self._layout()

    def export_excel(self):
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт в Excel", f"{self.spec.title}.xlsx", "Excel *.xlsx")
        if not path:
            return
        try:
            n = grid.export_xlsx(self.spec, self.ctx, path, self.model.objects)
        except ImportError:
            QMessageBox.warning(self, "Экспорт в Excel", "Не установлен пакет openpyxl: pip install openpyxl")
            return
        except OSError as e:
            QMessageBox.warning(self, "Экспорт в Excel", f"Файл не записан: {e}")
            return
        QMessageBox.information(self, "Экспорт в Excel", f"Записано строк: {n}")

    def import_excel(self):
        path, _ = QFileDialog.getOpenFileName(self, "Импорт из Excel", "", "Excel и CSV *.xlsx *.xlsm *.xls *.csv")
        if not path:
            return
        try:
            book = grid.load_book(path)
        except ImportError as e:
            QMessageBox.warning(self, "Импорт из Excel", str(e) if "xls" in str(e) else
                                "Не установлен пакет openpyxl: pip install openpyxl")
            return
        except Exception as e:  # повреждённый или чужой файл
            QMessageBox.warning(self, "Импорт из Excel", f"Файл не прочитан: {e}")
            return
        if not any(book.values()):
            QMessageBox.information(self, "Импорт из Excel", "В файле нет данных")
            return
        # узнанные заголовки загружаются сразу, окно сопоставления только для непонятного файла
        rows = book[grid.best_sheet(book, self.spec, self.ctx)]
        r, d = grid.find_header(rows, self.spec, self.ctx)
        heads = grid.headers(rows, r, d)
        mapping = grid.auto_map(self.spec, self.ctx, heads)
        if len([m for m in mapping.values() if m != grid.KEY]) >= 2:
            n, errors = grid.import_rows(self.spec, self.ctx, rows, r + d, heads, mapping)
        else:
            from .import_dialog import ImportDialog
            dlg = ImportDialog(self.spec, self.ctx, book, path, self)
            if dlg.exec() != ImportDialog.Accepted:
                return
            n, errors = dlg.run()
        self.model.reload()
        self._on_changed()
        report_import(self, f"Загружено строк: {n}", errors)

    def _filter(self, text: str) -> None:
        self.model.set_filter(text)
        self._layout()

    def open_in_excel(self):
        from . import excel_link

        def loaded(n, errors):
            self.model.reload()
            self._on_changed()
            report_import(self, f"Из Excel загружено строк: {n}", errors)
        try:
            self._excel = excel_link.open_in_excel(self.ctx, loaded, self)
        except ImportError:
            QMessageBox.warning(self, "Открыть в Excel", "Не установлен пакет openpyxl: pip install openpyxl")
        except OSError as e:
            QMessageBox.warning(self, "Открыть в Excel", f"Excel не открыт: {e}")

    def copy_to_all(self):
        idx = self.view.currentIndex()
        obj = self.model.obj_at(idx)
        if obj is None:
            return
        col = self.model.col_at(idx)
        if not col.editable or col.kind == "bool":
            return
        value = logic.show(col, self.ctx, obj)
        for o in self.model.objects():
            if o is not obj:
                try:
                    logic.write(col, self.ctx, o, value)
                except logic.TableError:
                    pass
        self.model.reload()
        self._on_changed()

    def find_in_catalog(self):
        obj = self.current_obj()
        col = next((c for c in self.spec.cols if c.key == "type"), None)
        if obj is None or col is None or not col.choices:
            return
        items = [full for _, full in col.choices(self.ctx, obj)]
        if not items:
            QMessageBox.information(self, "Справочник", "Справочник не подключён или пуст")
            return
        text, ok = QInputDialog.getItem(self, "Справочник", "Тип", items, 0, False)
        if ok:
            self.model.write(col, obj, text)

    def _emit_ref(self, signal):
        obj = self.current_obj()
        if obj is not None:
            signal.emit(self.spec.note_ref(obj))

    def _emit_schema(self):
        self._emit_ref(self.find_on_schema)

    def turn(self):
        idx = self.view.currentIndex()
        if not self.model.vertical and idx.isValid() and idx.row() < len(self.model.objects()):
            self.model.record = idx.row()
        self.model.set_vertical(not self.model.vertical)
        self._layout()

    def renumber(self):
        b = self.current_obj()
        if b is None:
            return
        new, ok = QInputDialog.getInt(self, "Номер узла", "Новый номер", b.id, 1, 2**20)
        if not ok:
            return
        try:
            logic.renumber_bus(self.ctx.net, b.id, new)
        except logic.TableError as e:
            QMessageBox.warning(self, e.title, e.text)
            return
        self.model.reload()
        self._on_changed()

    def find_bus(self):
        text, ok = QInputDialog.getText(self, "Поиск узла", "Номер или наименование")
        if not ok or not text.strip():
            return
        for i, b in enumerate(self.model.objects()):
            if str(b.id) == text.strip() or text.strip().casefold() in b.name.casefold():
                if self.model.vertical:
                    self.model.record = i
                    self.model.reload()
                else:
                    self.view.selectRow(i)
                return
        QMessageBox.information(self, "Поиск узла", "Узел не найден")


class CommonDataForm(QWidget):
    """Окно «Общие данные»: значения применяются к модели командой «Применить»."""

    changed = Signal()

    def __init__(self, net, parent=None):
        super().__init__(parent)
        self.net = net
        self.setWindowTitle("Общие данные")
        self.setStyleSheet(STYLE)
        menu = QMenuBar()
        apply = QAction("Применить", self)
        apply.triggered.connect(self.apply)
        menu.addAction(apply)
        self.table = QTableWidget(len(logic.COMMON), 1)
        self.table.horizontalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setVerticalHeaderLabels([f"{i + 1}. {t}" for i, (_, t, *_r) in enumerate(logic.COMMON)])
        self.table.verticalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setMenuBar(menu)
        lay.addWidget(self.table)
        self.load()

    def set_network(self, net) -> None:
        self.net = net
        self.load()

    def reload_from_app(self, *_):
        self.set_network(self.app.network)

    def load(self) -> None:
        data = logic.common(self.net)
        for row, (key, _t, kind, _d, choices) in enumerate(logic.COMMON):
            v = data[key]
            if kind == "bool":
                w = QCheckBox()
                w.setChecked(bool(v))
            elif kind == "choice":
                w = QComboBox()
                w.addItems(choices)
                w.setCurrentText(str(v))
            else:
                w = QLineEdit(logic.fmt(v) if kind != "str" else str(v))
            self.table.setCellWidget(row, 0, w)

    def values(self) -> dict:
        out = {}
        for row, (key, title, kind, _d, _c) in enumerate(logic.COMMON):
            w = self.table.cellWidget(row, 0)
            if kind == "bool":
                out[key] = w.isChecked()
            elif kind == "choice":
                out[key] = w.currentText()
            elif kind == "str":
                out[key] = w.text()
            else:
                v = logic.num(w.text())
                out[key] = int(v) if kind == "int" else v
        return out

    def apply(self) -> None:
        try:
            logic.apply_common(self.net, self.values())
        except logic.TableError as e:
            QMessageBox.warning(self, e.title, e.text)
            return
        self.load()
        self.changed.emit()
        hub.changed.emit()
