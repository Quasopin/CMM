"""Окно импорта из Excel: лист, строка заголовков и сопоставление столбцов файла со столбцами таблицы."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QSpinBox,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from . import grid

PREVIEW = 6


class ImportDialog(QDialog):
    def __init__(self, spec, ctx, book: dict, path: str, parent=None):
        super().__init__(parent)
        self.spec, self.ctx, self.book = spec, ctx, book
        self.setWindowTitle(f"Импорт из Excel: {spec.title}")
        self.resize(1000, 520)
        self.sheet = QComboBox()
        self.sheet.addItems(list(book))
        self.sheet.setCurrentText(grid.best_sheet(book, spec, ctx))
        self.row = QSpinBox()
        self.row.setRange(1, 10000)
        self.depth = QSpinBox()
        self.depth.setRange(1, 3)
        form = QFormLayout()
        form.addRow("Файл", QLabel(path))
        line = QHBoxLayout()
        line.addWidget(self.sheet, 1)
        line.addWidget(QLabel("Строка заголовков"))
        line.addWidget(self.row)
        line.addWidget(QLabel("Строк в шапке"))
        line.addWidget(self.depth)
        form.addRow("Лист", line)
        self.hint = QLabel("В первой строке выберите, куда загружать каждый столбец файла. "
                           "Столбец Номер сопоставляет строки с уже введёнными, без него строки добавляются.")
        self.hint.setWordWrap(True)
        self.table = QTableWidget()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Загрузить")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.hint)
        lay.addWidget(self.table, 1)
        lay.addWidget(buttons)
        self.sheet.currentTextChanged.connect(self._detect)
        self.row.valueChanged.connect(self._fill)
        self.depth.valueChanged.connect(self._fill)
        self.choices = [("Не загружать", grid.SKIP), ("Номер строки", grid.KEY)] + \
            [(grid.header(c, ctx), i) for i, c in enumerate(spec.cols) if c.editable]
        self._detect()

    def rows(self) -> list[list]:
        return self.book.get(self.sheet.currentText(), [])

    def _detect(self, *_):
        rows = self.rows()
        r, d = grid.find_header(rows, self.spec, self.ctx) if rows else (0, 1)
        for w, v in ((self.row, r + 1), (self.depth, d)):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)
        self._fill()

    def heads(self) -> list[str]:
        return grid.headers(self.rows(), self.row.value() - 1, self.depth.value())

    def _fill(self, *_):
        rows, heads = self.rows(), self.heads()
        auto = grid.auto_map(self.spec, self.ctx, heads)
        first = self.row.value() - 1 + self.depth.value()
        data = rows[first:first + PREVIEW]
        self.table.clear()
        self.table.setColumnCount(len(heads))
        self.table.setRowCount(1 + len(data))
        self.table.setHorizontalHeaderLabels([h or f"Столбец {j + 1}" for j, h in enumerate(heads)])
        self.table.setVerticalHeaderLabels(["Загрузить в"] + [str(first + 1 + i) for i in range(len(data))])
        for j in range(len(heads)):
            box = QComboBox()
            box.addItems([t for t, _ in self.choices])
            target = auto.get(j, grid.SKIP)
            box.setCurrentIndex(next((k for k, (_, m) in enumerate(self.choices) if m == target), 0))
            self.table.setCellWidget(0, j, box)
            for i, line in enumerate(data, 1):
                v = line[j] if j < len(line) else None
                item = QTableWidgetItem("" if v is None else str(v))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(i, j, item)
        self.table.resizeColumnsToContents()

    def mapping(self) -> dict[int, int]:
        out = {}
        for j in range(self.table.columnCount()):
            box = self.table.cellWidget(0, j)
            m = self.choices[box.currentIndex()][1] if box else grid.SKIP
            if m is not grid.SKIP:
                out[j] = m
        return out

    def run(self) -> tuple[int, list[str]]:
        first = self.row.value() - 1 + self.depth.value()
        return grid.import_rows(self.spec, self.ctx, self.rows(), first, self.heads(), self.mapping())
