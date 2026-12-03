"""Панель заметок к проекту и объектам с отметкой важных моментов."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLineEdit, QPushButton, QTableWidget,
                               QTextEdit, QVBoxLayout, QWidget)

from ...db import PROJECT
from .context import ToolContext, ro_item

ALL = "Все объекты"


class NotesPanel(QWidget):
    object_selected = Signal(str)  # объект заметки, например bus:3, для перехода на схеме

    def __init__(self, ctx: ToolContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("Заметки")
        self.obj = QComboBox(editable=True)
        self.obj.currentTextChanged.connect(lambda _: self.refresh())
        self.only_imp = QCheckBox("Только важные")
        self.only_imp.toggled.connect(lambda _: self.refresh())
        self.search = QLineEdit(placeholderText="Поиск по тексту")
        self.search.textChanged.connect(lambda _: self.refresh())
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Важно", "Объект", "Текст", "Метка", "Дата"])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.currentCellChanged.connect(lambda *_: self._load())
        self.table.cellDoubleClicked.connect(self._go)
        self.text = QTextEdit()
        self.tag = QLineEdit(placeholderText="Метка")
        self.important = QCheckBox("Важный момент")
        row = QHBoxLayout()
        for text, slot in (("Новая", self.add), ("Сохранить", self.save), ("Удалить", self.delete)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        top = QHBoxLayout()
        top.addWidget(self.obj, 1)
        top.addWidget(self.only_imp)
        edit = QHBoxLayout()
        edit.addWidget(self.tag, 1)
        edit.addWidget(self.important)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.search)
        lay.addWidget(self.table, 2)
        lay.addWidget(self.text, 1)
        lay.addLayout(edit)
        lay.addLayout(row)
        self._fill_objects()
        self.refresh()

    def _fill_objects(self) -> None:
        cur = self.obj.currentText()
        self.obj.blockSignals(True)
        self.obj.clear()
        self.obj.addItems([ALL, PROJECT])
        if self.ctx.db is not None:
            self.obj.addItems([o for o in sorted(self.ctx.db.objects_with_notes(self.ctx.project)) if o != PROJECT])
        self.obj.setCurrentText(cur or ALL)
        self.obj.blockSignals(False)

    def set_object(self, obj: str) -> None:
        """Показать заметки объекта, выделенного на схеме или в таблице, например bus:3."""
        self.obj.setCurrentText(obj)

    def current_object(self) -> str:
        t = self.obj.currentText().strip()
        return PROJECT if t in ("", ALL) else t

    def refresh(self) -> None:
        if self.ctx.db is None:
            return
        t = self.obj.currentText().strip()
        notes = self.ctx.db.notes(self.ctx.project, None if t in ("", ALL) else t, self.only_imp.isChecked(),
                                  self.search.text())
        self.table.blockSignals(True)
        self.table.setRowCount(len(notes))
        for r, n in enumerate(notes):
            mark = ro_item("★" if n["important"] else "", "darkorange")
            mark.setData(Qt.UserRole, n["id"])
            self.table.setItem(r, 0, mark)
            self.table.setItem(r, 1, ro_item(n["object"]))
            self.table.setItem(r, 2, ro_item(n["text"].splitlines()[0] if n["text"] else ""))
            self.table.setItem(r, 3, ro_item(n["tag"]))
            self.table.setItem(r, 4, ro_item(n["updated"] or n["created"]))
        self.table.blockSignals(False)
        self.table.resizeColumnToContents(0)

    def _id(self) -> int | None:
        it = self.table.item(self.table.currentRow(), 0)
        return it.data(Qt.UserRole) if it else None

    def _load(self) -> None:
        nid = self._id()
        n = self.ctx.db.note(nid) if nid and self.ctx.db else None
        self.text.setPlainText(n["text"] if n else "")
        self.tag.setText(n["tag"] if n else "")
        self.important.setChecked(bool(n and n["important"]))

    def add(self) -> None:
        self.table.setCurrentCell(-1, -1)
        self.text.clear()
        self.tag.clear()
        self.important.setChecked(False)
        self.text.setFocus()

    def save(self) -> int | None:
        """Сохраняет текущую заметку или создаёт новую для выбранного объекта."""
        if self.ctx.db is None or not self.text.toPlainText().strip():
            return None
        nid = self._id()
        if nid:
            self.ctx.db.update_note(nid, self.text.toPlainText(), self.tag.text())
            self.ctx.db.mark_important(nid, self.important.isChecked())
        else:
            nid = self.ctx.db.add_note(self.ctx.project, self.current_object(), self.text.toPlainText(),
                                       self.important.isChecked(), self.tag.text())
        self._fill_objects()
        self.refresh()
        return nid

    def delete(self) -> None:
        nid = self._id()
        if nid and self.ctx.db:
            self.ctx.db.delete_note(nid)
            self._fill_objects()
            self.refresh()
            self._load()

    def _go(self, row: int, _col: int) -> None:
        it = self.table.item(row, 1)
        if it:
            self.object_selected.emit(it.text())
