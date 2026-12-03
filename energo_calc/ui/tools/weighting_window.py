"""Окно утяжеления по спецификации 6: общие данные, список воздействий, контролируемые параметры, траектория."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QMessageBox, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

from ...statics.weighting import Action, WeightingSettings, run_weighting
from .context import ToolContext, fmt, num, ro_item, save_csv

ACTION_COLS = ["Номер узла", "Наименование", "dPн, МВт", "dQн, Мвар", "dPг, МВт", "dQг, Мвар", "dUр, кВ",
               "dDelta, град"]
BUS_CTRL = [("p_load", "Pн, МВт"), ("q_load", "Qн, Мвар"), ("p_gen", "Pг, МВт"), ("q_gen", "Qг, Мвар"),
            ("u", "Up, кВ"), ("delta", "Delta, град")]
BRANCH_CTRL = [("p", "Pв, МВт"), ("q", "Qв, Мвар"), ("dp", "dP, МВт"), ("dq", "dQ, Мвар"), ("i", "Ip, А"),
               ("delta", "Delta, град")]
MSG_U = "Утяжеление по напряжению возможно только для балансирующих узлов и узлов с заданным модулем напряжения"
MSG_D = "Утяжеление по углу напряжения возможно только для балансирующих узлов"


class WeightingWindow(QWidget):
    finished = Signal(object)  # WeightingResult, для таблиц результатов и схемы

    def __init__(self, ctx: ToolContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.result = None
        self.setWindowTitle("Утяжеление")
        self.tabs = QTabWidget()
        self.tabs.addTab(self._general_tab(), "Общие данные")
        self.actions_tbl = QTableWidget(0, len(ACTION_COLS))
        self.actions_tbl.setHorizontalHeaderLabels(ACTION_COLS)
        self.actions_tbl.itemChanged.connect(self._action_edited)
        self.tabs.addTab(self.actions_tbl, "Список воздействий")
        self.ctrl_bus = QTableWidget(0, 2 + len(BUS_CTRL))
        self.ctrl_bus.setHorizontalHeaderLabels(["Номер узла", "Наименование"] + [t for _, t in BUS_CTRL])
        self.ctrl_br = QTableWidget(0, 3 + len(BRANCH_CTRL))
        self.ctrl_br.setHorizontalHeaderLabels(["Номера узлов", "Имя узла начала", "Имя узла конца"]
                                               + [t for _, t in BRANCH_CTRL])
        ctrl = QTabWidget()
        ctrl.addTab(self.ctrl_bus, "Узлы")
        ctrl.addTab(self.ctrl_br, "Ветви")
        self.tabs.addTab(ctrl, "Контролируемые параметры")
        self.tabs.addTab(self._trajectory_tab(), "Траектория утяжеления")

        run = QPushButton("Расчёт")
        run.clicked.connect(self.run)
        reload_btn = QPushButton("Обновить списки")
        reload_btn.clicked.connect(self.reload)
        self.status = QLabel("")
        top = QHBoxLayout()
        for w in (run, reload_btn, self.status):
            top.addWidget(w)
        top.addStretch()
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.tabs)
        ctx.listeners.append(self._refresh_names)
        self.reload()

    # --- вкладки ---

    def _general_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        self.max_steps = QSpinBox(maximum=100000)
        self.u_min = QDoubleSpinBox(decimals=3, maximum=2.0, singleStep=0.01)
        self.u_max = QDoubleSpinBox(decimals=3, maximum=2.0, singleStep=0.01)
        self.tg_phi = QDoubleSpinBox(decimals=3, minimum=-10, maximum=10, singleStep=0.1)
        self.check_i = QComboBox()
        self.check_i.addItems(["Нет", "Да"])
        self.traj = QComboBox()
        self.traj.addItems(["Нет", "Да"])
        f.addRow("1. Максимальное число шагов", self.max_steps)
        f.addRow("2. Критическое напряжение min, о.е.", self.u_min)
        f.addRow("3. Критическое напряжение max, о.е.", self.u_max)
        f.addRow("4. Тангенс мощности", self.tg_phi)
        f.addRow("5. Контроль допустимых токов", self.check_i)
        f.addRow("6. Расчет траектории утяжеления", self.traj)
        f.addRow(QLabel("Ноль в полях 1–3 означает: не контролировать."))
        return w

    def _trajectory_tab(self) -> QWidget:
        w = QWidget()
        self.traj_obj = QComboBox()
        self.traj_obj.currentIndexChanged.connect(self._show_trajectory)
        self.traj_tbl = QTableWidget()
        exp = QPushButton("Сохранить в CSV")
        exp.clicked.connect(self._export)
        row = QHBoxLayout()
        row.addWidget(QLabel("Объект"))
        row.addWidget(self.traj_obj, 1)
        row.addWidget(exp)
        lay = QVBoxLayout(w)
        lay.addLayout(row)
        lay.addWidget(self.traj_tbl)
        return w

    def reload(self) -> None:
        """Заполняет таблицы всеми узлами и ветвями модели, сохраняя введённые значения."""
        net = self.ctx.get_network()
        old = {a.bus: a for a in self.actions()}
        old_b, old_br = self._checked(self.ctrl_bus, 2, BUS_CTRL), self._checked(self.ctrl_br, 3, BRANCH_CTRL)
        self.actions_tbl.blockSignals(True)
        self.actions_tbl.setRowCount(len(net.buses))
        self.ctrl_bus.setRowCount(len(net.buses))
        for r, b in enumerate(net.buses):
            a = old.get(b.id)
            vals = [a.dp_load, a.dq_load, a.dp_gen, a.dq_gen, a.du, a.ddelta] if a else [0.0] * 6
            self.actions_tbl.setItem(r, 0, ro_item(b.id))
            self.actions_tbl.setItem(r, 1, ro_item(b.name, "purple" if b.kind.upper() != "PQ" else "darkgreen"))
            for c, v in enumerate(vals):
                self.actions_tbl.setItem(r, 2 + c, QTableWidgetItem(fmt(v) if v else ""))
            self.ctrl_bus.setItem(r, 0, ro_item(b.id))
            self.ctrl_bus.setItem(r, 1, ro_item(b.name))
            for c, (key, _) in enumerate(BUS_CTRL):
                self.ctrl_bus.setItem(r, 2 + c, self._check(key in old_b.get(b.id, ())))
        self.actions_tbl.blockSignals(False)
        names = {b.id: b.name for b in net.buses}
        self.ctrl_br.setRowCount(len(net.branches))
        for r, br in enumerate(net.branches):
            self.ctrl_br.setItem(r, 0, ro_item(f"{br.from_bus}-{br.to_bus}"))
            self.ctrl_br.item(r, 0).setData(Qt.UserRole, br.id)
            self.ctrl_br.setItem(r, 1, ro_item(names.get(br.from_bus, "")))
            self.ctrl_br.setItem(r, 2, ro_item(names.get(br.to_bus, "")))
            for c, (key, _) in enumerate(BRANCH_CTRL):
                self.ctrl_br.setItem(r, 3 + c, self._check(key in old_br.get(br.id, ())))

    def _refresh_names(self) -> None:
        self.reload()

    @staticmethod
    def _check(on: bool) -> QTableWidgetItem:
        it = QTableWidgetItem()
        it.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
        it.setCheckState(Qt.Checked if on else Qt.Unchecked)
        return it

    def _checked(self, tbl: QTableWidget, first: int, cols) -> dict[int, set[str]]:
        out = {}
        for r in range(tbl.rowCount()):
            head = tbl.item(r, 0)
            if head is None:
                continue
            oid = head.data(Qt.UserRole) if head.data(Qt.UserRole) is not None else int(head.text())
            keys = {k for c, (k, _) in enumerate(cols) if tbl.item(r, first + c).checkState() == Qt.Checked}
            if keys:
                out[oid] = keys
        return out

    # --- воздействия ---

    def _action_edited(self, it: QTableWidgetItem) -> None:
        net = self.ctx.get_network()
        r, c = it.row(), it.column()
        bus = net.bus(int(self.actions_tbl.item(r, 0).text()))
        try:
            v = num(it.text())
        except ValueError:
            self._set(it, "")
            return
        kind = bus.kind.upper()
        if c == 6 and v and kind not in ("SLACK", "PV"):
            QMessageBox.warning(self, "Утяжеление", MSG_U)
            self._set(it, "")
        elif c == 7 and v and kind != "SLACK":
            QMessageBox.warning(self, "Утяжеление", MSG_D)
            self._set(it, "")
        elif c == 2 and self.tg_phi.value():
            self._set(self.actions_tbl.item(r, 3), fmt(v * self.tg_phi.value()) if v else "")

    def _set(self, it: QTableWidgetItem, text: str) -> None:
        self.actions_tbl.blockSignals(True)
        it.setText(text)
        self.actions_tbl.blockSignals(False)

    def actions(self) -> list[Action]:
        out = []
        for r in range(self.actions_tbl.rowCount()):
            try:
                vals = [num(self.actions_tbl.item(r, c).text()) for c in range(2, 8)]
            except (ValueError, AttributeError):
                continue
            if any(vals):
                out.append(Action(int(self.actions_tbl.item(r, 0).text()), *vals))
        return out

    def settings(self) -> WeightingSettings:
        return WeightingSettings(self.max_steps.value(), self.u_min.value(), self.u_max.value(), self.tg_phi.value(),
                                 self.check_i.currentIndex() == 1, self.traj.currentIndex() == 1)

    def _i_dop(self) -> dict[int, float]:
        """Допустимые токи ветвей из справочника по catalog_ref."""
        out = {}
        if self.ctx.db is None:
            return out
        for br in self.ctx.get_network().branches:
            if br.catalog_ref:
                e = self.ctx.db.catalog_get(br.catalog_ref)
                if e and e["params"].get("i_dop"):
                    out[br.id] = float(e["params"]["i_dop"])
        return out

    # --- запуск ---

    def run(self, confirm: bool = True):
        acts = self.actions()
        if not acts:
            QMessageBox.information(self, "Утяжеление", "Список воздействий пуст")
            return None
        if confirm and QMessageBox.question(
                self, "Утяжеление", "Внимание! При утяжелении исходные данные могут измениться!\n\n"
                "Продолжить утяжеление?", QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
            return None
        s = self.settings()
        self.ctrl_b, self.ctrl_r = self._checked(self.ctrl_bus, 2, BUS_CTRL), self._checked(self.ctrl_br, 3,
                                                                                               BRANCH_CTRL)
        try:
            res = run_weighting(self.ctx.get_network(), acts, s, self._i_dop() if s.check_current else None,
                                list(self.ctrl_b), list(self.ctrl_r))
        except ValueError as e:
            QMessageBox.warning(self, "Утяжеление", str(e))
            return None
        self.result = res
        self.status.setText(f"Шагов: {res.steps}, параметр утяжеления {res.k:.4g}. {res.stop_reason}")
        if res.result is not None:
            self.ctx.replace_network(res.limit_network)  # исходные данные остаются изменёнными, п. 6.0.9
        self._fill_trajectory_objects()
        self.finished.emit(res)
        return res

    def _fill_trajectory_objects(self) -> None:
        self.traj_obj.blockSignals(True)
        self.traj_obj.clear()
        if self.result and self.result.trajectory:
            for bid in self.ctrl_b:
                self.traj_obj.addItem(f"Узел {bid}", ("bus", bid))
            for brid in self.ctrl_r:
                self.traj_obj.addItem(f"Ветвь {brid}", ("branch", brid))
        self.traj_obj.blockSignals(False)
        self._show_trajectory()

    def _show_trajectory(self) -> None:
        data = self.traj_obj.currentData()
        self.traj_tbl.clear()
        self.traj_tbl.setRowCount(0)
        if not data or not self.result:
            return
        kind, oid = data
        cols = [(k, t) for k, t in (BUS_CTRL if kind == "bus" else BRANCH_CTRL)
                if k in (self.ctrl_b if kind == "bus" else self.ctrl_r)[oid]]
        self.traj_tbl.setColumnCount(2 + len(cols))
        self.traj_tbl.setHorizontalHeaderLabels(["Шаг", "Параметр утяжеления"] + [t for _, t in cols])
        rows = [t for t in self.result.trajectory if oid in t["buses" if kind == "bus" else "branches"]]
        self.traj_tbl.setRowCount(len(rows))
        for r, t in enumerate(rows):
            vals = t["buses" if kind == "bus" else "branches"][oid]
            self.traj_tbl.setItem(r, 0, ro_item(t["step"]))
            self.traj_tbl.setItem(r, 1, ro_item(fmt(t["k"], 4)))
            for c, (k, _) in enumerate(cols):
                self.traj_tbl.setItem(r, 2 + c, ro_item(fmt(vals[k])))

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить траекторию", "траектория.csv", "CSV *.csv")
        if path:
            save_csv(self.traj_tbl, path)
