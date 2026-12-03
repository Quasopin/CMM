"""Окно «Динамика»: сценарий возмущений, запуск simulate от режима статики, графики углов, скольжения и напряжений."""

from typing import Callable

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QMessageBox, QPlainTextEdit, QPushButton, QSplitter,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from energo_calc.core import DynamicResult, Network, PowerFlowResult
from energo_calc.core.calc_settings import params, settings
from energo_calc.dynamics import simulate
from energo_calc.statics import solve_power_flow

from .. import theme
from . import export
from .scenario import EVENT_KINDS, KIND_BY_LABEL, default_scenario, make_event, summary

COLUMNS = ["Время, с", "Возмущение", "Объект номер", "R, Ом", "X, Ом", "dP, МВт", "dQ, Мвар"]


class DynamicsWindow(QWidget):
    """get_network даёт текущую сеть. Начальный режим берётся из set_power_flow или считается заново, без переноса данных."""

    simulated = Signal(object, object)  # PowerFlowResult, DynamicResult

    def __init__(self, get_network: Callable[[], Network | None], parent=None,
                 get_power_flow: Callable[[], PowerFlowResult | None] | None = None):
        super().__init__(parent)
        self.get_network = get_network
        self.get_power_flow = get_power_flow
        self.pf: PowerFlowResult | None = None
        self.result: DynamicResult | None = None
        self.setWindowTitle("Динамика")
        self.setProperty("window_kind", "table")

        self.events = QTableWidget(0, len(COLUMNS), self)
        self.events.setHorizontalHeaderLabels(COLUMNS)
        self.events.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.t_end = self._spin(5.0, 0.1, 600, 2)
        self.dt = self._spin(0.01, 0.001, 0.1, 3)
        self._load_params()  # шаг и время из параметров расчёта модели, правка пишется обратно
        self.t_end.valueChanged.connect(self._save_params)
        self.dt.valueChanged.connect(self._save_params)

        add = QPushButton("Добавить возмущение")
        add.clicked.connect(lambda: self.add_event_row())
        rem = QPushButton("Удалить возмущение")
        rem.clicked.connect(lambda: self.events.removeRow(self.events.currentRow()))
        typ = QPushButton("Типовой сценарий")
        typ.clicked.connect(self.fill_default)
        run = QPushButton("Рассчитать динамику")
        run.clicked.connect(self.run)
        exp = QPushButton("Экспорт рядов в CSV")
        exp.clicked.connect(self.export_csv)

        form = QFormLayout()
        form.addRow("Время расчёта, с", self.t_end)
        form.addRow("Шаг интегрирования, с", self.dt)
        buttons = QHBoxLayout()
        for b in (add, rem, typ, run, exp):
            buttons.addWidget(b)
        self.log = QPlainTextEdit(self)
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(110)

        left = QWidget(self)
        ll = QVBoxLayout(left)
        ll.addLayout(form)
        ll.addWidget(self.events)
        ll.addLayout(buttons)
        ll.addWidget(self.log)

        self.figure = Figure(figsize=(6, 7), tight_layout=True)
        self.canvas = FigureCanvasQTAgg(self.figure)
        right = QWidget(self)
        rl = QVBoxLayout(right)
        rl.addWidget(NavigationToolbar2QT(self.canvas, right))
        rl.addWidget(self.canvas)

        split = QSplitter(Qt.Horizontal, self)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([450, 750])
        QVBoxLayout(self).addWidget(split)
        self.resize(1250, 750)

    @staticmethod
    def _spin(value, lo, hi, dec):
        s = QDoubleSpinBox()
        s.setDecimals(dec)
        s.setRange(lo, hi)
        s.setSingleStep(10 ** -dec * 10)
        s.setValue(value)
        return s

    def _load_params(self) -> None:
        net = self.get_network()
        if net is None:
            return
        p = params(net, "dynamics")
        for w, v in ((self.t_end, p["t_end"]), (self.dt, p["dt"])):
            w.blockSignals(True)
            w.setValue(float(v))
            w.blockSignals(False)

    def _save_params(self, *_) -> None:
        net = self.get_network()
        if net is not None:
            d = settings(net)["dynamics"]
            d["t_end"], d["dt"] = self.t_end.value(), self.dt.value()

    def showEvent(self, e) -> None:
        self._load_params()
        super().showEvent(e)

    def set_power_flow(self, pf: PowerFlowResult) -> None:
        """Принимает результат статики, например из сигнала ResultsWindow.calculated."""
        self.pf = pf

    def add_event_row(self, t=0.1, kind="short_circuit", target=1, r=0.0, x=0.0, dp=0.0, dq=0.0):
        row = self.events.rowCount()
        self.events.insertRow(row)
        combo = QComboBox()
        combo.addItems(list(EVENT_KINDS.values()))
        combo.setCurrentText(EVENT_KINDS[kind])
        self.events.setCellWidget(row, 1, combo)
        for col, v in zip((0, 2, 3, 4, 5, 6), (t, target, r, x, dp, dq)):
            self.events.setItem(row, col, QTableWidgetItem(str(v)))

    def load_events(self, events) -> None:
        self.events.setRowCount(0)
        for ev in events:
            self.add_event_row(ev.t, ev.kind, ev.target, **ev.params)

    def fill_default(self):
        net = self.get_network()
        if net is not None:
            self.load_events(default_scenario(net))

    def scenario(self):
        out = []
        for row in range(self.events.rowCount()):
            def num(col, cast=float):
                item = self.events.item(row, col)
                text = (item.text() if item else "").replace(",", ".").strip()
                return cast(text) if text else cast(0)
            kind = KIND_BY_LABEL[self.events.cellWidget(row, 1).currentText()]
            out.append(make_event(num(0), kind, num(2, int), num(3), num(4), num(5), num(6)))
        return out

    def run(self):
        net = self.get_network()
        if net is None or not net.generators:
            QMessageBox.warning(self, "Динамика", "В схеме нет генераторов")
            return
        try:
            self._load_params()
            events = self.scenario()
        except (ValueError, KeyError) as e:
            QMessageBox.warning(self, "Динамика", f"Ошибка в сценарии: {e}")
            return
        # общий режим статики приложения главный: после правки схемы он сбрасывается и считается заново,
        # своя копия окна используется только без приложения, иначе динамика стартовала бы от устаревшего режима
        pf = self.get_power_flow() if self.get_power_flow else self.pf
        if pf is None or set(pf.buses) != {b.id for b in net.buses}:
            pf = solve_power_flow(net)
            self.pf = pf
        if not pf.converged:
            self.log.setPlainText("Начальный режим не сошёлся, динамика не рассчитана")
            return
        try:
            self.result = simulate(net, pf, events, t_end=self.t_end.value(), dt=self.dt.value())
        except Exception as e:  # неверный объект в сценарии и прочие ошибки данных
            self.log.setPlainText(f"Ошибка расчёта динамики: {e}")
            return
        self.log.setPlainText(summary(self.result))
        self.plot(net)
        self.simulated.emit(pf, self.result)

    def plot(self, net: Network):
        res = self.result
        self.figure.clear()
        theme.style_figure(self.figure)
        axes = self.figure.subplots(3, 1, sharex=True)
        groups = [("delta", "Угол ротора, град", "gen"), ("slip", "Скольжение, о.е.", "gen"), ("u", "Напряжение, кВ", "bus")]
        for ax, (key, title, prefix) in zip(axes, groups):
            names = {g.id: f"Г{g.id}" for g in net.generators} if prefix == "gen" else {b.id: f"{b.id} {b.name}".strip() for b in net.buses}
            for k, v in res.series.items():
                p, oid, kk = k.split(":")
                if p == prefix and kk == key:
                    ax.plot(res.t, v, label=names.get(int(oid), oid), linewidth=1)
            ax.set_ylabel(title)
            ax.grid(True, alpha=0.3)
            if len(ax.lines) <= 12:
                ax.legend(fontsize=7, loc="best")
        axes[-1].set_xlabel("Время, с")
        self.canvas.draw_idle()

    def export_csv(self):
        if self.result is None:
            QMessageBox.information(self, "Экспорт", "Сначала рассчитайте динамику")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт рядов", "Динамика.csv", "CSV файлы *.csv")
        if path:
            export.series_to_csv(self.result.t, self.result.series, path)
