"""Окно результатов расчёта режима: запуск, таблицы узлов, ветвей, баланса, уровней напряжений, протокол, экспорт."""

import time
from typing import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QDialog, QFileDialog, QLabel, QMessageBox, QPlainTextEdit, QTabWidget,
                               QToolBar, QVBoxLayout, QWidget)

from energo_calc.core import Network, PowerFlowResult
from energo_calc.statics import solve_power_flow

from . import export, tables
from .table_view import ResultTable


class NodeBranchesDialog(QDialog):
    """Ветви, связанные с узлом, открывается двойным щелчком или Enter по узлу."""

    def __init__(self, net: Network, pf: PowerFlowResult, bus_id: int, parent=None):
        super().__init__(parent)
        t = tables.node_branches_table(net, pf, bus_id)
        self.setWindowTitle("Установившийся режим по узлам")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(t.title))
        view = ResultTable(self)
        view.set_table(t)
        lay.addWidget(view)
        self.resize(820, 300)


class ResultsWindow(QWidget):
    """get_network возвращает текущую сеть главного окна. Сигнал calculated отдаёт результат статики, например окну динамики."""

    calculated = Signal(object)

    def __init__(self, get_network: Callable[[], Network | None], parent=None):
        super().__init__(parent)
        self.get_network = get_network
        self.net: Network | None = None
        self.pf: PowerFlowResult | None = None
        self.last_pf: PowerFlowResult | None = None
        self.setWindowTitle("Результаты расчёта режима")
        self.setProperty("window_kind", "table")

        bar = QToolBar(self)
        bar.addAction("Рассчитать режим", self.run)
        bar.addSeparator()
        bar.addAction("Экспорт таблицы в CSV", self.export_csv)
        bar.addAction("Отчёт", self.export_report)
        self.status = QLabel("")  # видна только при ошибке или если расчёт не сошёлся
        self.status.setStyleSheet("color: palette(text); font-weight: bold;")

        self.tabs = QTabWidget(self)
        self.views: list[ResultTable] = []
        for name in ("Узлы", "Ветви", "Баланс мощности", "Уровни напряжений"):
            v = ResultTable(self)
            self.views.append(v)
            self.tabs.addTab(v, name)
        self.views[0].cellDoubleClicked.connect(lambda *_: self.show_node_branches())
        self.views[0].cellActivated.connect(lambda *_: self.show_node_branches())
        self.protocol = QPlainTextEdit(self)
        self.protocol.setReadOnly(True)
        self.tabs.addTab(self.protocol, "Протокол")

        lay = QVBoxLayout(self)
        lay.addWidget(bar)
        lay.addWidget(self.status)
        self.status.setVisible(False)
        lay.addWidget(self.tabs)
        self.resize(1100, 600)

    def run(self) -> PowerFlowResult | None:
        net = self.get_network()
        if net is None or not net.buses:
            QMessageBox.warning(self, "Расчёт режима", "Нет схемы для расчёта")
            return None
        t0 = time.perf_counter()
        try:
            pf = solve_power_flow(net, prev=self.last_pf)
        except Exception as e:  # ошибка данных показывается пользователю, а не роняет окно
            self.protocol.setPlainText(f"Ошибка расчёта: {e}")
            self._status("Ошибка расчёта")
            self.tabs.setCurrentWidget(self.protocol)
            return None
        self.net, self.pf = net, pf
        if pf.converged:
            self.last_pf = pf  # начальное приближение «По предыдущему расчёту», сбросом не стирается
        self.protocol.setPlainText(tables.protocol(net, pf, time.perf_counter() - t0))
        if not pf.converged:
            self._status(f"Расчёт не сошёлся за {pf.iterations} итераций")
            for v in self.views:
                v.setRowCount(0)
            self.tabs.setCurrentWidget(self.protocol)
            return pf
        for v, t in zip(self.views, tables.all_tables(net, pf)):
            v.set_table(t)
        self._status("")  # успешный расчёт виден по таблицам и строке состояния окна, строка не нужна
        self.calculated.emit(pf)
        return pf

    def _status(self, text: str) -> None:
        self.status.setText(text)
        self.status.setVisible(bool(text))

    def reset(self) -> None:
        """Сброс после замены или правки сети: старые результаты больше не относятся к ней."""
        self.net = self.pf = None
        for v in self.views:
            v.table = None
            v.setRowCount(0)
        self.protocol.clear()
        self._status("")

    def show_node_branches(self):
        bus_id = self.views[0].current_key()
        if bus_id is None or self.pf is None:
            return
        NodeBranchesDialog(self.net, self.pf, bus_id, self).exec()

    def _ready(self) -> bool:
        if self.pf is None or not self.pf.converged:
            QMessageBox.information(self, "Экспорт", "Сначала рассчитайте режим")
            return False
        return True

    def export_csv(self):
        w = self.tabs.currentWidget()
        if not self._ready() or not isinstance(w, ResultTable) or w.table is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт таблицы", w.table.title + ".csv", "CSV файлы *.csv")
        if path:
            export.table_to_csv(w.table, path)

    def export_report(self):
        if not self._ready():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Отчёт", "Отчёт по режиму.html",
                                              "Отчёт HTML *.html;;Документ Word *.doc")
        if path:
            export.save_report(path, f"Результаты расчёта режима {self.net.name}".strip(),
                               [v.table for v in self.views if v.table], self.protocol.toPlainText())
