"""Окно расчёта токов КЗ: место и вид КЗ, токи по ветвям, данные нулевой последовательности в Network.extra["sc"]."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from ...shortcircuit import DEFAULTS, KINDS, ScModel, earth_fault, sc_data

EARTH = "earth"
BRANCH_COLS = ["Элемент", "Uном, кВ", "I1, кА", "I2, кА", "3I0, кА", "Ia, кА", "Ib, кА", "Ic, кА", "Iмакс, кА"]
BUS_COLS = ["Узел", "Uном, кВ", "Iп0 трёхфазное, кА", "Iп0 однофазное, кА", "iуд, кА", "Ta, с", "Bк, кА²·с"]


def _item(text, editable: bool = False) -> QTableWidgetItem:
    it = QTableWidgetItem("" if text is None else str(text))
    if not editable:
        it.setFlags(it.flags() & ~Qt.ItemIsEditable)
    return it


def _f(v: float, d: int = 3) -> str:
    return f"{v:.{d}f}"


def _num(text: str):
    t = (text or "").strip().replace(",", ".")
    return float(t) if t else None


def _fill(table: QTableWidget, cols: list[str], rows: list[list]) -> None:
    table.clear()
    table.setColumnCount(len(cols))
    table.setHorizontalHeaderLabels(cols)
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            table.setItem(r, c, _item(v))
    table.resizeColumnsToContents()


class ShortCircuitWindow(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.setProperty("window_kind", "table")
        self._loading = False
        tabs = QTabWidget()
        tabs.addTab(self._calc_tab(), "Расчёт")
        tabs.addTab(self._buses_tab(), "Токи по узлам")
        tabs.addTab(self._data_tab(), "Исходные данные")
        self.tabs = tabs
        QVBoxLayout(self).addWidget(tabs)
        app.network_replaced.connect(self.reload)
        app.network_changed.connect(self._fill_buses)
        app.selection_changed.connect(self._on_select)
        self.reload()

    # --- вкладка Расчёт
    def _calc_tab(self) -> QWidget:
        w = QWidget()
        self.bus = QComboBox()
        self.kind = QComboBox()
        for k, t in KINDS.items():
            self.kind.addItem(t, k)
        self.kind.addItem("Замыкание на землю в сети с изолированной нейтралью", EARTH)
        self.spins = {}
        form = QFormLayout()
        form.addRow("Место КЗ, узел", self.bus)
        form.addRow("Вид КЗ", self.kind)
        for key, title, mx, dec in (("c", "Коэффициент напряжения c", 2.0, 3),
                                    ("t_off", "Время отключения, с", 10.0, 3),
                                    ("tau", "Момент расчёта апериодической составляющей, с", 10.0, 3),
                                    ("zf", "Сопротивление в месте КЗ, Ом", 1000.0, 2)):
            sp = QDoubleSpinBox(decimals=dec, maximum=mx, singleStep=0.01)
            sp.valueChanged.connect(self._save_settings)
            self.spins[key] = sp
            form.addRow(title, sp)
        btns = QHBoxLayout()
        for text, slot in (("Рассчитать", self.run), ("Все узлы", self.run_all), ("Сохранить в CSV", self.to_csv)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            btns.addWidget(b)
        btns.addStretch()
        self.summary = QTableWidget()
        self.summary.setMaximumHeight(260)
        self.branches = QTableWidget()
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        lay = QVBoxLayout(w)
        lay.addLayout(form)
        lay.addLayout(btns)
        lay.addWidget(self.summary)
        lay.addWidget(QLabel("Токи по ветвям и источникам, со стороны начала ветви"))
        lay.addWidget(self.branches, 1)
        lay.addWidget(self.msg)
        return w

    def _buses_tab(self) -> QWidget:
        w = QWidget()
        self.all_table = QTableWidget()
        QVBoxLayout(w).addWidget(self.all_table)
        return w

    # --- вкладка Исходные данные
    def _data_tab(self) -> QWidget:
        w = QWidget()
        self.t_br = QTableWidget()
        self.t_sys = QTableWidget()
        self.t_gen = QTableWidget()
        for t in (self.t_br, self.t_sys, self.t_gen):
            t.itemChanged.connect(self._data_edited)
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Ветви, нулевая последовательность. Пусто: линия X0 = 3·X1, R0 = R1, B0 = B; "
                             "трансформатор как в прямой, схема YNd"))
        lay.addWidget(self.t_br, 2)
        lay.addWidget(QLabel("Системы, эквивалентные источники в узлах"))
        lay.addWidget(self.t_sys, 1)
        add = QPushButton("Добавить систему в выделенный узел")
        add.clicked.connect(self._add_system)
        lay.addWidget(add)
        lay.addWidget(QLabel("Генераторы. Пусто: X2 = Xd'', нейтраль изолирована"))
        lay.addWidget(self.t_gen, 1)
        return w

    def reload(self) -> None:
        net = self.app.network
        self.bus.clear()
        for b in net.buses:
            self.bus.addItem(f"{b.id} {b.name}".strip(), b.id)
        st = {**DEFAULTS, **net.extra.get("sc", {}).get("settings", {})}
        self._loading = True
        for k, sp in self.spins.items():
            sp.setValue(st[k])
        self._loading = False
        self._fill_data()
        self._on_select(self.app.selection)

    def _on_select(self, obj: str) -> None:
        if obj and obj.startswith("bus:"):
            i = self.bus.findData(int(obj[4:]))
            if i >= 0:
                self.bus.setCurrentIndex(i)

    def _save_settings(self) -> None:
        if self._loading:
            return
        sc_data(self.app.network)["settings"] = {k: sp.value() for k, sp in self.spins.items()}
        self.app.mark_modified()

    def _fill_data(self) -> None:
        net = self.app.network
        d = net.extra.get("sc", {})
        self._loading = True
        rows = []
        for br in net.branches:
            e = d.get("branches", {}).get(str(br.id), {})
            rows.append([br.id, f"{br.from_bus} - {br.to_bus}", "Трансформатор" if br.kind == "trafo" else "Линия",
                         e.get("r0", ""), e.get("x0", ""), e.get("b0", ""), e.get("conn", "")])
        self._fill_edit(self.t_br, ["Ветвь", "Узлы", "Вид", "R0, Ом", "X0, Ом", "B0, мкСм", "Схема обмоток"], rows, 3)
        rows = [[k, v.get("sk", ""), v.get("x_r", ""), v.get("x0_x1", "")] for k, v in d.get("systems", {}).items()]
        self._fill_edit(self.t_sys, ["Узел", "Sк, МВА", "X/R", "X0/X1"], rows, 1)
        rows = [[g.id, g.bus, g.extra.get("xd2", ""), d.get("gens", {}).get(str(g.id), {}).get("x2", ""),
                 d.get("gens", {}).get(str(g.id), {}).get("x0", "")] for g in net.generators]
        self._fill_edit(self.t_gen, ["Генератор", "Узел", "Xd'', о.е.", "X2, о.е.", "X0, о.е."], rows, 2)
        self._loading = False

    @staticmethod
    def _fill_edit(table, cols, rows, first_edit) -> None:
        table.clear()
        table.setColumnCount(len(cols))
        table.setHorizontalHeaderLabels(cols)
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, v in enumerate(row):
                table.setItem(r, c, _item(v, c >= first_edit))

    def _data_edited(self, it: QTableWidgetItem) -> None:
        if self._loading:
            return
        net = self.app.network
        d = sc_data(net)
        t, r = it.tableWidget(), it.row()
        key = t.item(r, 0).text()
        try:
            if t is self.t_br:
                names = [None, None, None, "r0", "x0", "b0", "conn"]
                rec = d["branches"].setdefault(key, {})
                val = it.text().strip() if names[it.column()] == "conn" else _num(it.text())
                section = "branches"
            elif t is self.t_sys:
                names = [None, "sk", "x_r", "x0_x1"]
                rec, val, section = d["systems"].setdefault(key, {}), _num(it.text()), "systems"
            else:
                names = [None, None, "xd2", "x2", "x0"]
                val = _num(it.text())
                if names[it.column()] == "xd2":
                    g = next(g for g in net.generators if str(g.id) == key)
                    if val is None:
                        g.extra.pop("xd2", None)
                    else:
                        g.extra["xd2"] = val
                    self.app.mark_modified()
                    return
                rec, section = d["gens"].setdefault(key, {}), "gens"
        except ValueError:
            self.app.status("Нужно число")
            return
        name = names[it.column()]
        if val in (None, ""):
            rec.pop(name, None)
        else:
            rec[name] = val
        if not rec:
            d[section].pop(key, None)
        self.app.mark_modified()

    def _add_system(self) -> None:
        bid = self.bus.currentData()
        if bid is None:
            return
        sc_data(self.app.network)["systems"].setdefault(str(bid), {"sk": DEFAULTS["sk_default"], "x_r": 10.0})
        self.app.mark_modified()
        self._fill_data()

    # --- расчёт
    def _model(self) -> ScModel:
        return ScModel(self.app.network, **{k: sp.value() for k, sp in self.spins.items()})

    def run(self) -> None:
        bid, kind = self.bus.currentData(), self.kind.currentData()
        if bid is None:
            return
        try:
            if kind == EARTH:
                e = earth_fault(self.app.network, bid)
                rows = [["Ёмкостный ток замыкания на землю, А", _f(e.ic, 2)],
                        ["Суммарная проводимость B0 сети, мкСм", _f(e.b_total, 1)],
                        ["Узлы электрически связанной сети", " ".join(map(str, e.buses))],
                        ["Допустимый ток без компенсации по ПУЭ, А", "" if e.limit is None else _f(e.limit, 0)],
                        ["Нужна компенсация ёмкостного тока", "да" if e.need_compensation else "нет"]]
                _fill(self.summary, ["Параметр", "Значение"], rows)
                _fill(self.branches, BRANCH_COLS, [])
                self.msg.setText("")
                return
            r = self._model().fault(bid, kind)
        except (ValueError, KeyError) as ex:
            QMessageBox.warning(self, "Расчёт токов КЗ", str(ex))
            return
        z0 = "нет пути" if r.z0 is None else f"{r.z0.real:.3f} + j{r.z0.imag:.3f}"
        rows = [["Вид КЗ", KINDS[kind]], ["Uном, кВ", _f(r.u_nom, 1)],
                ["Iп0 в месте КЗ, кА", _f(r.ik)], ["I1, кА", _f(r.i1)], ["I2, кА", _f(r.i2)], ["3I0, кА", _f(r.i3i0)],
                ["Ia, Ib, Ic, кА", "  ".join(_f(r.phases[p]) for p in "abc")],
                ["Z1, Ом", f"{r.z1.real:.3f} + j{r.z1.imag:.3f}"], ["Z2, Ом", f"{r.z2.real:.3f} + j{r.z2.imag:.3f}"],
                ["Z0, Ом", z0], ["Постоянная времени Ta, с", _f(r.ta, 4)], ["Ударный коэффициент Kуд", _f(r.kud)],
                ["Ударный ток iуд, кА", _f(r.ip)], ["Апериодическая составляющая iа,τ, кА", _f(r.ia_tau)],
                ["Тепловой импульс Bк, кА²·с", _f(r.bk)]]
        _fill(self.summary, ["Параметр", "Значение"], rows)
        _fill(self.branches, BRANCH_COLS, [[b["name"], _f(b["u_nom"], 1)] + [_f(b[k]) for k in
                                           ("i1", "i2", "i3i0", "ia", "ib", "ic", "imax")] for b in r.branches])
        self.msg.setText("\n".join(r.warnings))
        self.app.status(f"КЗ в узле {bid}: Iп0 = {r.ik:.3f} кА")

    def run_all(self) -> None:
        try:
            m = self._model()
            rows = []
            for b in self.app.network.buses:
                r3, r1 = m.fault(b.id, "3"), m.fault(b.id, "1")
                rows.append([f"{b.id} {b.name}".strip(), _f(b.u_nom, 1), _f(r3.ik), _f(r1.ik), _f(r3.ip),
                             _f(r3.ta, 4), _f(r3.bk)])
        except (ValueError, KeyError) as ex:
            QMessageBox.warning(self, "Расчёт токов КЗ", str(ex))
            return
        _fill(self.all_table, BUS_COLS, rows)
        self.tabs.setCurrentIndex(1)

    def _fill_buses(self) -> None:
        if self.bus.count() != len(self.app.network.buses):
            self.reload()

    def to_csv(self) -> None:
        table = self.all_table if self.tabs.currentIndex() == 1 else self.branches
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить в CSV", "tkz.csv", "CSV *.csv")
        if not path:
            return
        import csv
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow([table.horizontalHeaderItem(c).text() for c in range(table.columnCount())])
            for r in range(table.rowCount()):
                w.writerow([table.item(r, c).text() if table.item(r, c) else "" for c in range(table.columnCount())])


def register(app) -> None:
    """Пункты меню Расчёт: токи КЗ."""
    app.register_window("short_circuit", "Расчёт токов КЗ", ShortCircuitWindow)
    app.add_action("calc", "calc.sc", "Токи короткого замыкания", "", lambda: app.show_window("short_circuit"))
