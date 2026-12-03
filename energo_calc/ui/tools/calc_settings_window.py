"""Окно «Параметры расчёта»: итерации установившегося режима, шаг утяжеления, шаг и время динамики.

Значения пишутся в Network.extra["calc"] через core.calc_settings.settings и сохраняются в файле проекта.
"""

from typing import Callable

from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton,
                               QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from ...core.calc_settings import DEFAULTS, METHODS, STARTS, settings
from ...core.model import Network


def _dspin(lo: float, hi: float, dec: int, step: float) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setDecimals(dec)
    s.setRange(lo, hi)
    s.setSingleStep(step)
    return s


class CalcSettingsWindow(QWidget):
    """get_network даёт текущую сеть, on_change вызывается после правки любого поля."""

    def __init__(self, get_network: Callable[[], Network | None], on_change: Callable[[], None] | None = None,
                 parent=None):
        super().__init__(parent)
        self.get_network = get_network
        self.on_change = on_change
        self._loading = False
        self.setWindowTitle("Параметры расчёта")
        self.tabs = QTabWidget()
        self.tabs.addTab(self._pf_tab(), "Установившийся режим")
        self.tabs.addTab(self._weighting_tab(), "Утяжеление")
        self.tabs.addTab(self._dyn_tab(), "Динамика")
        reset = QPushButton("По умолчанию")
        reset.clicked.connect(self.reset_defaults)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(reset)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs)
        lay.addLayout(row)
        # поле: раздел, ключ, виджет
        self.fields = [
            ("pf", "method", self.method), ("pf", "max_iter", self.max_iter), ("pf", "tol", self.tol),
            ("pf", "start", self.start), ("pf", "max_switch", self.max_switch), ("pf", "step_limit", self.step_limit),
            ("weighting", "step", self.w_step), ("weighting", "max_halvings", self.w_halvings),
            ("weighting", "safety_steps", self.w_safety),
            ("dynamics", "dt", self.dt), ("dynamics", "t_end", self.t_end),
        ]
        for _, _, w in self.fields:
            sig = w.currentIndexChanged if isinstance(w, QComboBox) else w.valueChanged
            sig.connect(self._save)
        self.reload()

    # --- вкладки ---

    def _pf_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        self.method = QComboBox()
        for key, text in METHODS.items():
            self.method.addItem(text, key)
        self.max_iter = QSpinBox(minimum=1, maximum=10000)
        self.tol = _dspin(1e-9, 1.0, 9, 1e-6)
        self.tol_mw = QLabel()
        self.start = QComboBox()
        for key, text in STARTS.items():
            self.start.addItem(text, key)
        self.max_switch = QSpinBox(minimum=1, maximum=1000)
        self.step_limit = _dspin(0.001, 10.0, 3, 0.05)
        f.addRow("1. Метод расчёта", self.method)
        f.addRow("2. Максимальное число итераций", self.max_iter)
        f.addRow("3. Точность по небалансу мощности, о.е.", self.tol)
        f.addRow("", self.tol_mw)
        f.addRow("4. Начальное приближение", self.start)
        f.addRow("5. Предел переводов PV-узлов в PQ", self.max_switch)
        f.addRow("6. Ограничение шага, о.е.", self.step_limit)
        f.addRow(QLabel("Поле 6 действует только для метода с ограничением шага."))
        return w

    def _weighting_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        self.w_step = _dspin(0.001, 1000.0, 3, 0.1)
        self.w_halvings = QSpinBox(minimum=0, maximum=60)
        self.w_safety = QSpinBox(minimum=1, maximum=1000000)
        f.addRow("1. Начальный шаг утяжеления", self.w_step)
        f.addRow("2. Предел делений шага пополам", self.w_halvings)
        f.addRow("3. Предел числа шагов", self.w_safety)
        f.addRow(QLabel("Поле 3 действует, если в общих данных утяжеления число шагов равно нулю."))
        return w

    def _dyn_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        self.dt = _dspin(0.001, 0.1, 3, 0.001)
        self.t_end = _dspin(0.1, 600.0, 2, 0.5)
        f.addRow("1. Шаг интегрирования, с", self.dt)
        f.addRow("2. Время расчёта, с", self.t_end)
        return w

    # --- данные ---

    def reload(self) -> None:
        """Перечитать значения из текущей сети."""
        net = self.get_network()
        if net is None:
            return
        s = settings(net)
        self._loading = True
        try:
            for sec, key, w in self.fields:
                v = s[sec][key]
                if isinstance(w, QComboBox):
                    i = w.findData(v)
                    w.setCurrentIndex(i if i >= 0 else 0)
                elif isinstance(w, QSpinBox):
                    w.setValue(int(v))
                else:
                    w.setValue(float(v))
        finally:
            self._loading = False
        self._show_tol_mw(net)

    def _save(self, *_) -> None:
        if self._loading:
            return
        net = self.get_network()
        if net is None:
            return
        s = settings(net)
        for sec, key, w in self.fields:
            s[sec][key] = w.currentData() if isinstance(w, QComboBox) else w.value()
        self._show_tol_mw(net)
        if self.on_change:
            self.on_change()

    def _show_tol_mw(self, net: Network) -> None:
        self.tol_mw.setText(f"что составляет {self.tol.value() * net.s_base:.6g} МВт при базе {net.s_base:g} МВА")

    def reset_defaults(self) -> None:
        net = self.get_network()
        if net is None:
            return
        net.extra.pop("calc", None)
        self.reload()
        if self.on_change:
            self.on_change()


__all__ = ["CalcSettingsWindow", "DEFAULTS"]
