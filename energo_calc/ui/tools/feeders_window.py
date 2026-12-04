"""Фидеры по спецификации 5, раздел 12: схемные параметры, установившийся режим, дерево фидера.

Описание фидеров хранится в self.feeders: id головной ветви → {"name", "color", "u", "p", "q"};
это тот же словарь, что Network.extra["feeders"], поэтому фидеры сохраняются вместе с моделью.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QMessageBox, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

from ...statics.feeders import FeederRingError, feeder_regime, feeder_summary, feeder_tree
from .context import ToolContext, fmt, num, ro_item

SCHEME_COLS = ["Номера узлов", "Имена узлов", "Обозначение фидера", "Цвет", "Lвл, км", "Lкл, км", "Nтр",
               "Sтр, МВА"]
REGIME_COLS = ["Номера узлов", "Имена узлов", "Обозначение фидера", "Uр, кВ", "Pр, МВт", "Qр, Мвар", "Iр, А",
               "cos Ф", "dP, МВт", "dQ, Мвар", "dPп, МВт", "dQп, Мвар", "dPн, МВт", "dQн, Мвар", "dUmax, %"]
TREE_COLS = ["№", "Номера узлов", "Вид объекта", "Тип", "Pр, МВт", "Qр, Мвар", "R, Ом", "X, Ом", "dP, МВт",
             "dQ, Мвар", "Iр, А", "Uр, кВ", "Потери U, %"]


def feeders_of(net) -> dict[int, dict]:
    """Фидеры модели в Network.extra["feeders"]; ключи из файла JSON строками приводятся к числам."""
    raw = net.extra.get("feeders")
    if not isinstance(raw, dict):
        raw = net.extra["feeders"] = {}
    if any(not isinstance(k, int) for k in raw):
        fixed = {int(k): v for k, v in raw.items()}
        raw.clear()
        raw.update(fixed)
    return raw


class FeedersWindow(QWidget):
    def __init__(self, ctx: ToolContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.feeders: dict[int, dict] = {}
        self.branch_info: dict[int, dict] = {}  # длина, кабель, Sном ТП по id ветви
        self.setWindowTitle("Фидеры")
        self.scheme = QTableWidget(0, len(SCHEME_COLS))
        self.scheme.setHorizontalHeaderLabels(SCHEME_COLS)
        self.scheme.itemChanged.connect(self._scheme_edited)
        self.regime = QTableWidget(0, len(REGIME_COLS))
        self.regime.setHorizontalHeaderLabels(REGIME_COLS)
        self.regime.itemChanged.connect(self._regime_edited)
        self.tree_sel = QComboBox()
        self.tree_sel.currentIndexChanged.connect(lambda _: self.show_tree())
        self.tree_title = QLabel("")
        self.tree = QTableWidget(0, len(TREE_COLS))
        self.tree.setHorizontalHeaderLabels(TREE_COLS)
        tree_w = QWidget()
        tl = QVBoxLayout(tree_w)
        row = QHBoxLayout()
        row.addWidget(QLabel("Фидер"))
        row.addWidget(self.tree_sel, 1)
        tl.addLayout(row)
        tl.addWidget(self.tree_title)
        tl.addWidget(self.tree)
        tabs = QTabWidget()
        tabs.addTab(self.scheme, "Схемные параметры")
        tabs.addTab(self.regime, "Установившийся режим")
        tabs.addTab(tree_w, "Дерево фидера")
        QVBoxLayout(self).addWidget(tabs)
        ctx.listeners.append(self.reload)
        self.results: dict[int, object] = {}
        self.reload()

    def _names(self) -> dict[int, str]:
        return {b.id: b.name or str(b.id) for b in self.ctx.get_network().buses}

    def reload(self) -> None:
        net = self.ctx.get_network()
        if self.feeders is not net.extra.get("feeders"):
            self.feeders = feeders_of(net)
            self.results = {}
        names = self._names()
        self.scheme.blockSignals(True)
        self.scheme.setRowCount(len(net.branches))
        for r, br in enumerate(net.branches):
            f = self.feeders.get(br.id, {})
            head = ro_item(f"{br.from_bus}-{br.to_bus}")
            head.setData(Qt.UserRole, br.id)
            self.scheme.setItem(r, 0, head)
            self.scheme.setItem(r, 1, ro_item(f"{names.get(br.from_bus)}-{names.get(br.to_bus)}"))
            self.scheme.setItem(r, 2, QTableWidgetItem(f.get("name", "")))
            self.scheme.setItem(r, 3, QTableWidgetItem(f.get("color", "")))
            for c in range(4, 8):
                self.scheme.setItem(r, c, ro_item(""))
            if f:
                self._fill_summary(r, br.id)
        self.scheme.blockSignals(False)
        self._fill_regime()

    def _fill_summary(self, row: int, head_id: int) -> bool:
        f = self.feeders[head_id]
        try:
            s = feeder_summary(feeder_tree(self.ctx.get_network(), head_id, name=f["name"]), self.branch_info)
        except FeederRingError as e:
            QMessageBox.warning(self, "Фидеры", str(e))
            return False
        for c, v in zip(range(4, 8), (s["l_overhead"], s["l_cable"], s["n_trafo"], s["s_trafo"])):
            self.scheme.item(row, c).setText(fmt(v, 2) if isinstance(v, float) else str(v))
        return True

    def _scheme_edited(self, it: QTableWidgetItem) -> None:
        r, c = it.row(), it.column()
        bid = self.scheme.item(r, 0).data(Qt.UserRole)
        text = it.text().strip()
        self.scheme.blockSignals(True)
        if c == 2:
            if not text:  # пустое имя: фидер удаляется из описания модели
                self.feeders.pop(bid, None)
                for cc in range(4, 8):
                    self.scheme.item(r, cc).setText("")
            else:
                self.feeders.setdefault(bid, {"color": "red"})["name"] = text
                if not self._fill_summary(r, bid):
                    self.feeders.pop(bid)
                    it.setText("")
        elif c == 3 and bid in self.feeders:
            self.feeders[bid]["color"] = text or "red"
        self.scheme.blockSignals(False)
        self._fill_regime()

    def _fill_regime(self) -> None:
        net = self.ctx.get_network()
        names = self._names()
        heads = [br for br in net.branches if br.id in self.feeders]
        self.regime.blockSignals(True)
        self.regime.setRowCount(len(heads))
        self.tree_sel.blockSignals(True)
        self.tree_sel.clear()
        for r, br in enumerate(heads):
            f = self.feeders[br.id]
            color = f.get("color", "red")
            f.setdefault("u", net.bus(br.from_bus).u_set or net.bus(br.from_bus).u_nom)
            head = ro_item(f"{br.from_bus}-{br.to_bus}", color)
            head.setData(Qt.UserRole, br.id)
            self.regime.setItem(r, 0, head)
            self.regime.setItem(r, 1, ro_item(f"{names.get(br.from_bus)}-{names.get(br.to_bus)}", color))
            self.regime.setItem(r, 2, ro_item(f["name"], color))
            for c, k in ((3, "u"), (4, "p"), (5, "q")):
                self.regime.setItem(r, c, QTableWidgetItem(fmt(f[k]) if k in f else ""))
            for c in range(6, len(REGIME_COLS)):
                self.regime.setItem(r, c, ro_item("", color))
            self.tree_sel.addItem(f"{f['name']} {br.from_bus}-{br.to_bus}", br.id)
            if br.id in self.results:
                self._show_regime(r, self.results[br.id])
        self.regime.blockSignals(False)
        self.tree_sel.blockSignals(False)
        self.show_tree()

    def _regime_edited(self, it: QTableWidgetItem) -> None:
        r = it.row()
        bid = self.regime.item(r, 0).data(Qt.UserRole)
        f = self.feeders[bid]
        cells = {k: self.regime.item(r, c).text().strip() for c, k in ((3, "u"), (4, "p"), (5, "q"))}
        try:
            f.update({k: num(v) for k, v in cells.items() if v})
        except ValueError:
            return
        if all(cells.values()) and f["u"] > 0:
            self.calculate(bid)

    def calculate(self, head_id: int, ask: bool = True):
        """Расчёт режима фидера по отпуску; при нехватке отпуска на потери — предложение задать мощность."""
        f = self.feeders[head_id]
        try:
            res = feeder_regime(self.ctx.get_network(), head_id, f["u"], f["p"], f["q"], name=f["name"])
        except FeederRingError as e:
            QMessageBox.warning(self, "Фидеры", str(e))
            return None
        if res.shortage is not None and ask:
            ds = res.shortage
            if QMessageBox.question(self, "Установившийся режим фидеров",
                                    f"Фидер {f['name']}\nОтпуск меньше суммарных потерь!\n"
                                    f"dS = {ds.real:.3f}{'+' if ds.imag >= 0 else '-'}j{abs(ds.imag):.3f}\nЗадать эту мощность?",
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) == QMessageBox.Yes:
                f["p"], f["q"] = f["p"] + 1.05 * ds.real, f["q"] + 1.05 * ds.imag  # запас на рост потерь
                return self.calculate(head_id, ask=False)
        self.results[head_id] = res
        self._fill_regime()
        return res

    def _show_regime(self, r: int, res) -> None:
        head = res.elements[0]
        s = abs(complex(head.p, head.q))
        vals = [head.i, head.p / s if s else 1.0, res.dp, res.dq, res.dp_const, res.dq_const, res.dp_var,
                res.dq_var, res.du_max_pct]
        for c, v in zip(range(6, len(REGIME_COLS)), vals):
            self.regime.item(r, c).setText(fmt(v))

    def show_tree(self) -> None:
        bid = self.tree_sel.currentData()
        self.tree.setRowCount(0)
        if bid is None:
            self.tree_title.setText("")
            return
        br = next(b for b in self.ctx.get_network().branches if b.id == bid)
        self.tree_title.setText(f"Таблица фидера {self.feeders[bid]['name']} {br.from_bus}-{br.to_bus}")
        res = self.results.get(bid)
        try:
            elems = res.elements if res else feeder_tree(self.ctx.get_network(), bid)
        except FeederRingError:
            return
        self.tree.setRowCount(len(elems))
        for r, e in enumerate(elems):
            b = e.branch
            vals = [r + 1, "  " * e.depth + f"{e.parent}-{e.child}", "Трансформатор" if b.kind == "trafo" else "Линия",
                    b.catalog_ref or ""]
            vals += [fmt(v) for v in (e.p, e.q, b.r, b.x, e.dp, e.dq, e.i, e.u_end, e.du_pct)] if res else [""] * 9
            for c, v in enumerate(vals):
                self.tree.setItem(r, c, ro_item(v))
