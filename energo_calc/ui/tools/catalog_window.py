"""Справочник оборудования по спецификации 7: содержание слева, таблица записей выбранного вида справа."""

import json

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QInputDialog, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .context import ToolContext, num, ro_item

KIND_TITLES = {"line": "Провода", "trafo": "Трансформаторы двухобмоточные", "gen": "Генераторы",
               "exc": "Возбуждение и АРВ", "gov": "Регуляторы турбин", "load": "Модели нагрузки",
               "motor": "Двигатели и подпитка", "norm": "Нормативы устойчивости",
               "reactor": "Реакторы", "bsk": "БСК"}
PARAM_TITLES = {
    "u_nom": "Uном, кВ", "r0": "r0, Ом/км", "x0": "x0, Ом/км", "b0": "b0, мкСм/км", "i_dop": "Iдоп, А",
    "s_nom": "Sном, МВА", "u_hv": "Uвн, кВ", "u_lv": "Uнн, кВ", "uk": "Uк, %", "pk": "Pк, кВт", "px": "Pх, кВт",
    "ix": "Iх, %", "p_nom": "Pном, МВт", "xd": "Xd, о.е.", "xd1": "Xd', о.е.", "xd2": "Xd'', о.е.",
    "td01": "T'd0, с", "h": "H, с", "cos_phi": "cos Ф",
}


class CatalogWindow(QWidget):
    chosen = Signal(str)  # ref записи, двойной щелчок: применить к выделенному объекту

    def __init__(self, ctx: ToolContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.keys: list[str] = []
        self.setWindowTitle("Справочник")
        self.kinds = QListWidget()
        self.kinds.currentRowChanged.connect(lambda _: self.refresh())
        self.search = QLineEdit(placeholderText="Поиск по названию")
        self.search.textChanged.connect(lambda _: self.refresh())
        self.table = QTableWidget()
        self.table.cellDoubleClicked.connect(self._choose)
        btns = QHBoxLayout()
        for text, slot in (("Добавить", self.add), ("Сохранить", self.save), ("Удалить", self.delete),
                           ("Восстановить типовые", self.reseed)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            btns.addWidget(b)
        btns.addStretch()
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.addWidget(self.search)
        rl.addWidget(self.table)
        rl.addLayout(btns)
        split = QSplitter()
        split.addWidget(self.kinds)
        split.addWidget(right)
        split.setStretchFactor(1, 3)
        QVBoxLayout(self).addWidget(split)
        self._fill_kinds()

    def _fill_kinds(self) -> None:
        kinds = list(KIND_TITLES)
        if self.ctx.db is not None:
            kinds += sorted({r[0] for r in self.ctx.db.con.execute("SELECT DISTINCT kind FROM catalog")} - set(kinds))
        for k in kinds:
            it = QListWidgetItem(KIND_TITLES.get(k, k))
            it.setData(Qt.UserRole, k)
            self.kinds.addItem(it)
        self.kinds.setCurrentRow(0)

    def kind(self) -> str:
        it = self.kinds.currentItem()
        return it.data(Qt.UserRole) if it else "line"

    def refresh(self) -> None:
        if self.ctx.db is None:
            return
        rows = self.ctx.db.catalog_find(self.kind(), self.search.text())
        keys: list[str] = []
        for e in rows:
            keys += [k for k in e["params"] if k not in keys]
        self.keys = keys
        self.table.clear()
        self.table.setColumnCount(2 + len(keys))
        self.table.setHorizontalHeaderLabels(["Название"] + [PARAM_TITLES.get(k, k) for k in keys] + ["Код изделия"])
        self.table.setRowCount(len(rows))
        for r, e in enumerate(rows):
            name = ro_item(e["name"])
            name.setData(Qt.UserRole, e["ref"])
            self.table.setItem(r, 0, name)
            self.table.setItem(r, 1 + len(keys), ro_item(e.get("code", "")))
            for c, k in enumerate(keys):
                v = e["params"].get(k, "")
                self.table.setItem(r, 1 + c, QTableWidgetItem(v if isinstance(v, str) else json.dumps(v)))
        self.table.resizeColumnsToContents()

    def _ref(self, row: int) -> str | None:
        it = self.table.item(row, 0)
        return it.data(Qt.UserRole) if it else None

    def _choose(self, row: int, _col: int) -> None:
        ref = self._ref(row)
        if ref:
            self.chosen.emit(ref)

    def add(self) -> None:
        name, ok = QInputDialog.getText(self, "Справочник", "Название новой записи")
        if not ok or not name.strip() or self.ctx.db is None:
            return
        ref = f"{self.kind()}:{name.strip()}"
        if self.ctx.db.catalog_get(ref):
            QMessageBox.warning(self, "Справочник", "Запись с таким названием уже есть")
            return
        self.ctx.db.catalog_put(ref, self.kind(), name.strip(), {k: 0.0 for k in self.keys})
        self.refresh()

    def save(self) -> None:
        """Сохраняет правки всех строк таблицы."""
        if self.ctx.db is None:
            return
        for r in range(self.table.rowCount()):
            ref = self._ref(r)
            e = self.ctx.db.catalog_get(ref)
            params = dict(e["params"])
            for c, k in enumerate(self.keys):
                text = self.table.item(r, 1 + c).text() if self.table.item(r, 1 + c) else ""
                if text == "":
                    params.pop(k, None)
                    continue
                try:
                    params[k] = num(text)
                except ValueError:
                    params[k] = text
            self.ctx.db.catalog_put(ref, e["kind"], e["name"], params)
        self.refresh()

    def delete(self) -> None:
        ref = self._ref(self.table.currentRow())
        if ref and self.ctx.db and QMessageBox.question(self, "Справочник", "Удалить запись?") == QMessageBox.Yes:
            self.ctx.db.catalog_delete(ref)
            self.refresh()

    def reseed(self) -> None:
        if self.ctx.db is not None:
            n = self.ctx.db.seed_catalog()
            QMessageBox.information(self, "Справочник", f"Добавлено типовых записей: {n}")
            self.refresh()
