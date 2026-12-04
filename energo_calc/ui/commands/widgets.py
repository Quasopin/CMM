"""Общие окна пунктов меню: отчёт таблицей или текстом и редактор списка записей модели."""

import os
import tempfile
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..results.export import fmt, report_html, table_to_csv
from ..results.table_view import ResultTable
from ..results.tables import Table


def open_file(path: str | Path) -> None:
    """Открыть файл программой, связанной с ним в системе: Excel, Word, САПР."""
    if hasattr(os, "startfile"):
        os.startfile(str(path))  # noqa: S606 — файл создан программой
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def temp_path(name: str) -> Path:
    d = Path(tempfile.gettempdir()) / "energo_calc"
    d.mkdir(exist_ok=True)
    return d / name


def table_to_word(table: Table) -> Path:
    """Отчёт HTML с расширением doc: Word открывает его как документ с таблицей."""
    path = temp_path(f"{_safe(table.title)}.doc")
    path.write_text(report_html(table.title, [table]), encoding="utf-8")
    return path


def table_to_excel(table: Table) -> Path:
    """Книга xlsx, без openpyxl файл CSV, который тоже открывает Excel."""
    try:
        from openpyxl import Workbook
    except ImportError:
        path = temp_path(f"{_safe(table.title)}.csv")
        table_to_csv(table, path)
        return path
    wb = Workbook()
    ws = wb.active
    ws.title = _safe(table.title)[:31] or "Лист1"
    ws.append(table.columns)
    for row in table.rows:
        ws.append([v if isinstance(v, (int, float)) or v is None else str(v) for v in row])
    path = temp_path(f"{_safe(table.title)}.xlsx")
    wb.save(path)
    return path


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in " _-" else "_" for c in name).strip() or "таблица"


class ReportWindow(QWidget):
    """Отчёт: build(app) возвращает Table или текст. Обновить, Копировать в файл, В Excel, В Word.
    Двойной щелчок по строке с ключом вида bus:3 выделяет объект на схеме и в таблицах."""

    def __init__(self, app, title: str, build: Callable, parent=None):
        super().__init__(parent)
        self.app, self.build, self.data = app, build, None
        self.setWindowTitle(title)
        self.setProperty("window_kind", "table")
        self.info = QLabel()
        self.table = ResultTable()
        self.table.cellDoubleClicked.connect(self._pick)
        self.text = QPlainTextEdit(readOnly=True)
        bar = QHBoxLayout()
        bar.addWidget(self.info, 1)
        for text, slot in (("Обновить", self.refresh), ("Копировать в файл", self.to_file),
                           ("В Excel", self.to_excel), ("В Word", self.to_word)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            bar.addWidget(b)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.addLayout(bar)
        lay.addWidget(self.table)
        lay.addWidget(self.text)
        self.refresh()

    def refresh(self) -> None:
        try:
            self.data = self.build(self.app)
        except Exception as e:  # noqa: BLE001 — сообщение в окне вместо падения
            self.data = f"Не удалось построить: {e}"
        is_table = isinstance(self.data, Table)
        self.table.setVisible(is_table)
        self.text.setVisible(not is_table)
        if is_table:
            self.table.set_table(self.data)
            self.info.setText(f"{self.data.title}. Строк: {len(self.data.rows)}")
        else:
            self.text.setPlainText(str(self.data or ""))
            self.info.setText("")

    def as_table(self) -> Table:
        if isinstance(self.data, Table):
            return self.data
        return Table(self.windowTitle(), ["Текст"], [[line] for line in str(self.data or "").splitlines()])

    def to_file(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(self, "Копировать в файл", f"{_safe(self.windowTitle())}.csv",
                                              "Таблица CSV *.csv;;Текст *.txt")
        if not path:
            return
        if path.endswith(".txt"):
            Path(path).write_text(self.text.toPlainText() if not isinstance(self.data, Table) else
                                  "\n".join("\t".join(fmt(v) for v in r) for r in [self.data.columns] + self.data.rows),
                                  encoding="utf-8")
        else:
            table_to_csv(self.as_table(), path)
        self.app.status(f"Записано: {path}")

    def to_excel(self) -> None:
        open_file(table_to_excel(self.as_table()))

    def to_word(self) -> None:
        open_file(table_to_word(self.as_table()))

    def _pick(self, row: int, _col: int) -> None:
        key = self.table.item(row, 0).data(Qt.UserRole) if self.table.item(row, 0) else None
        if isinstance(key, str) and ":" in key:
            self.app.select(key)


class RecordsEditor(QWidget):
    """Редактор списка словарей модели, например Network.extra["periods"].

    cols: ключ, заголовок, вид str, float, int или choice. get_rows() даёт список, который правится на месте.
    Для choice choices[key]() возвращает варианты. buttons: подпись и функция для своих команд окна."""

    def __init__(self, app, title: str, cols: list[tuple], get_rows: Callable[[], list], hint: str = "",
                 choices: dict | None = None, buttons: list | None = None, new_row: Callable[[], dict] | None = None):
        super().__init__()
        self.app, self.cols, self.get_rows = app, cols, get_rows
        self.choices = choices or {}
        self.new_row = new_row or (lambda: {})
        self.setWindowTitle(title)
        self.setProperty("window_kind", "table")
        self.grid = QTableWidget(0, len(cols))
        self.grid.setHorizontalHeaderLabels([c[1] for c in cols])
        self.grid.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.grid.itemChanged.connect(self._edited)
        from ..compact import compact
        compact(self.grid)
        bar = QHBoxLayout()
        if hint:
            lab = QLabel(hint)
            lab.setWordWrap(True)
            bar.addWidget(lab, 1)
        else:
            bar.addStretch()
        for text, slot in [("Добавить", self.add), ("Удалить", self.delete)] + list(buttons or []):
            b = QPushButton(text)
            b.clicked.connect(slot)
            bar.addWidget(b)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.addLayout(bar)
        lay.addWidget(self.grid)
        app.network_replaced.connect(self.reload)
        self.reload()

    def reload(self, *_) -> None:
        rows = self.get_rows()
        self.grid.blockSignals(True)
        self.grid.setRowCount(len(rows))
        for r, rec in enumerate(rows):
            for c, (key, _t, kind, *_x) in enumerate(self.cols):
                if kind == "choice":
                    box = QComboBox()
                    box.setEditable(True)
                    box.addItems([str(x) for x in self.choices.get(key, lambda: [])()])
                    box.setCurrentText(str(rec.get(key, "")))
                    box.currentTextChanged.connect(lambda v, r=r, k=key: self._set(r, k, v, "str"))
                    self.grid.setCellWidget(r, c, box)
                else:
                    v = rec.get(key, "")
                    it = QTableWidgetItem(fmt(v) if isinstance(v, float) else str(v))
                    if kind == "ro":
                        it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    self.grid.setItem(r, c, it)
        self.grid.blockSignals(False)
        self.grid.resizeColumnsToContents()

    def _set(self, r: int, key: str, text: str, kind: str) -> bool:
        rows = self.get_rows()
        if r >= len(rows):
            return False
        t = text.strip().replace(",", ".")
        try:
            v = float(t) if kind == "float" and t else int(float(t)) if kind == "int" and t else text.strip()
        except ValueError:
            QMessageBox.warning(self, self.windowTitle(), f"Нужно число: {text}")
            return False
        if kind in ("float", "int") and not t:
            v = 0 if kind == "int" else 0.0
        rows[r][key] = v
        self.app.mark_modified()
        return True

    def _edited(self, it: QTableWidgetItem) -> None:
        key, _t, kind, *_x = self.cols[it.column()]
        if not self._set(it.row(), key, it.text(), kind):
            self.reload()

    def add(self) -> None:
        self.get_rows().append(self.new_row())
        self.app.mark_modified()
        self.reload()
        self.grid.setCurrentCell(self.grid.rowCount() - 1, 0)

    def delete(self) -> None:
        rows = self.get_rows()
        sel = sorted({i.row() for i in self.grid.selectedIndexes()} | {self.grid.currentRow()}, reverse=True)
        for r in sel:
            if 0 <= r < len(rows):
                rows.pop(r)
        self.app.mark_modified()
        self.reload()

    def current_row(self) -> dict | None:
        r = self.grid.currentRow()
        rows = self.get_rows()
        return rows[r] if 0 <= r < len(rows) else None
