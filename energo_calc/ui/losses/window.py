"""Окно «Потери электроэнергии». Исходные данные пишутся в Network.extra["losses"] и Branch.extra."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel,
                               QMessageBox, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget,
                               QVBoxLayout, QWidget)

from ...losses import CORONA, HOURS, branch_class, bus_curve, calc_losses, set_bus_curve, settings, structure, tech_losses
from ...losses.settings import WEATHER, WEATHER_NAMES
from .chart import CurveChart

METHODS = [("curves", "По суточным графикам"), ("tau", "По времени наибольших потерь")]
METER = [("tt", "Класс ТТ, %"), ("tn", "Класс ТН, %"), ("line", "Потери напряжения в цепях ТН, %"),
         ("meter", "Класс счётчика, %")]
BRANCH_COLS = ["Ветвь", "Начало", "Конец", "Тип", "Uном, кВ", "Нагрузочные, МВт·ч", "Холостой ход, МВт·ч",
               "Корона и проводимость, МВт·ч", "Утечки, МВт·ч", "Всего, МВт·ч"]
BAL_COLS = ["Вид", "Имя", "Выработка, МВт·ч", "Из смежных сетей, МВт·ч", "Поступление, МВт·ч",
            "Потребителям, МВт·ч", "В смежные сети, МВт·ч", "Отпуск, МВт·ч", "Нагрузочные, МВт·ч",
            "Условно-постоянные, МВт·ч", "Потери, МВт·ч", "Потери, %", "Небаланс, МВт·ч"]


def num(v, d=2) -> str:
    text = f"{v:.{d}f}"
    text = text.rstrip("0").rstrip(".") if "." in text else text  # 8760 без точки не режется
    return "0" if text in ("-0", "") else text.replace(".", ",")


def to_float(text: str) -> float:
    return float(str(text).replace(",", ".").strip() or 0)


def ro(text) -> QTableWidgetItem:
    it = QTableWidgetItem(str(text))
    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
    return it


def table(cols: list[str], editable: bool = False) -> QTableWidget:
    t = QTableWidget(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().setVisible(False)
    t.setAlternatingRowColors(True)
    if not editable:
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
    return t


def fill(t: QTableWidget, rows: list[list]) -> None:
    t.blockSignals(True)
    t.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            t.setItem(r, c, v if isinstance(v, QTableWidgetItem) else ro(v))
    t.resizeColumnsToContents()
    t.blockSignals(False)


class LossesWindow(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.result = None
        self._loading = False
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_input(), "Исходные данные")
        self.tabs.addTab(self._build_curves(), "Графики нагрузки")
        self.branches = table(BRANCH_COLS)
        self.branches.itemSelectionChanged.connect(self._select_branch)
        self.info = QLabel("Расчёт не выполнен")
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(self.info)
        lay.addWidget(self.branches)
        self.tabs.addTab(w, "Потери по ветвям")
        self.structure = table(["Класс, кВ", "Составляющая", "Потери, МВт·ч", "Доля, %"])
        self.tabs.addTab(self.structure, "Структура потерь")
        self.balances = table(BAL_COLS)
        self.tabs.addTab(self.balances, "Балансы")
        self.tech = table(["Составляющая", "МВт·ч", "От поступления, %"])
        self.tech_info = QLabel("")
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(self.tech_info)
        lay.addWidget(self.tech)
        self.tabs.addTab(w, "Технологические потери")
        run = QPushButton("Рассчитать")
        run.setFixedHeight(28)
        run.clicked.connect(self.calculate)
        top = QHBoxLayout()
        top.addWidget(run)
        top.addStretch(1)
        main = QVBoxLayout(self)
        main.addLayout(top)
        main.addWidget(self.tabs)
        app.network_replaced.connect(self.reload)
        self.reload()

    @property
    def net(self):
        return self.app.network

    # исходные данные
    def _build_input(self) -> QWidget:
        self.days = QSpinBox()
        self.days.setRange(1, 366)
        self.method = QComboBox()
        for _, text in METHODS:
            self.method.addItem(text)
        self.t_max = QDoubleSpinBox()
        self.t_max.setRange(0, 8760)
        self.t_max.setDecimals(0)
        self.weather = {}
        self.meter = {}
        form = QFormLayout()
        form.addRow("Период, суток", self.days)
        form.addRow("Метод расчёта", self.method)
        form.addRow("Тнб за год без графиков, ч", self.t_max)
        for w in WEATHER:
            sb = QDoubleSpinBox()
            sb.setRange(0, 8784)
            sb.setDecimals(0)
            self.weather[w] = sb
            form.addRow(f"Погода «{WEATHER_NAMES[w]}», ч в год", sb)
        for k, text in METER:
            sb = QDoubleSpinBox()
            sb.setRange(0, 10)
            sb.setSingleStep(0.1)
            self.meter[k] = sb
            form.addRow(text, sb)
        for wdg in [self.days, self.t_max, *self.weather.values(), *self.meter.values()]:
            wdg.valueChanged.connect(self._form_changed)
        self.method.currentIndexChanged.connect(self._form_changed)

        self.feeders = table(["Головная ветвь", "Имя фидера"], editable=True)
        self.feeders.itemChanged.connect(self._feeders_changed)
        self.lines = table(["Ветвь", "Начало", "Конец", "Длина, км", "Марка для короны"], editable=True)
        self.lines.itemChanged.connect(self._lines_changed)
        self.leak = table(["Класс, кВ", "Утечки по изоляторам, тыс кВт·ч на км в год"], editable=True)
        self.leak.itemChanged.connect(self._leak_changed)
        self.own = table(["Узел", "Название", "Собственные нужды ПС, МВт·ч за период"], editable=True)
        self.own.itemChanged.connect(self._own_changed)
        sub = QTabWidget()
        sub.addTab(self.feeders, "Фидеры")
        sub.addTab(self.lines, "ВЛ")
        sub.addTab(self.leak, "Утечки")
        sub.addTab(self.own, "Собственные нужды")
        left = QWidget()
        left.setLayout(form)
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.addWidget(left)
        lay.addWidget(sub, 1)
        return w

    def _form_changed(self, *_):
        if self._loading:
            return
        s = settings(self.net)
        s["period_days"] = self.days.value()
        s["method"] = METHODS[self.method.currentIndex()][0]
        s["t_max"] = self.t_max.value()
        s["weather_hours"] = {w: sb.value() for w, sb in self.weather.items()}
        s["meter"] = {k: sb.value() for k, sb in self.meter.items()}
        self.app.mark_modified()

    def _feeders_changed(self, _):
        if self._loading:
            return
        out = {}
        for r in range(self.feeders.rowCount()):
            head, name = (self.feeders.item(r, c) for c in (0, 1))
            if head and head.text().strip():
                out[head.text().strip()] = name.text().strip() if name else ""
        settings(self.net)["feeders"] = out
        if self.feeders.item(self.feeders.rowCount() - 1, 0) and self.feeders.item(self.feeders.rowCount() - 1, 0).text():
            self.feeders.blockSignals(True)
            self.feeders.insertRow(self.feeders.rowCount())
            self.feeders.blockSignals(False)
        self.app.mark_modified()

    def _lines_changed(self, item):
        if self._loading or item.column() != 3:
            return
        br = next(b for b in self.net.branches if b.id == item.data(Qt.UserRole))
        br.extra["length"] = to_float(item.text())
        self.app.mark_modified()

    def _corona_changed(self, br, text):
        if self._loading:
            return
        if text:
            br.extra["corona_type"] = text
        else:
            br.extra.pop("corona_type", None)
        self.app.mark_modified()

    def _leak_changed(self, item):
        if self._loading or item.column() != 1:
            return
        key = self.leak.item(item.row(), 0).text().replace(",", ".")
        settings(self.net)["leak"][key] = to_float(item.text())
        self.app.mark_modified()

    def _own_changed(self, item):
        if self._loading or item.column() != 2:
            return
        settings(self.net)["own_needs"][self.own.item(item.row(), 0).text()] = to_float(item.text())
        self.app.mark_modified()

    # графики нагрузки
    def _build_curves(self) -> QWidget:
        self.curve_bus = QComboBox()
        self.curve_bus.currentIndexChanged.connect(lambda _: self._show_curve())
        self.curve = table(["Час", "Кp", "Кq"], editable=True)
        self.curve.itemChanged.connect(self._curve_changed)
        self.chart = CurveChart()
        left = QVBoxLayout()
        row = QHBoxLayout()
        row.addWidget(QLabel("Узел"))
        row.addWidget(self.curve_bus, 1)
        left.addLayout(row)
        left.addWidget(self.curve)
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.addLayout(left)
        lay.addWidget(self.chart, 1)
        return w

    def _curve_key(self) -> str:
        return self.curve_bus.currentData() or "default"

    def _show_curve(self):
        if self.curve_bus.count() == 0:
            return
        key = self._curve_key()
        c = settings(self.net)["curves"].get(key)
        if c is None and key != "default":
            p, q = bus_curve(self.net, int(key))
        else:
            p = list((c or {}).get("p") or [1.0] * HOURS)
            q = list((c or {}).get("q") or p)
        rows = []
        for h in range(HOURS):
            items = [ro(h + 1), QTableWidgetItem(num(p[h], 3)), QTableWidgetItem(num(q[h], 3))]
            rows.append(items)
        fill(self.curve, rows)
        self._update_chart(p)

    def _curve_changed(self, _):
        try:
            p = [to_float(self.curve.item(h, 1).text()) for h in range(HOURS)]
            q = [to_float(self.curve.item(h, 2).text()) for h in range(HOURS)]
        except (ValueError, AttributeError):
            self.app.status("Коэффициент графика должен быть числом")
            return
        set_bus_curve(self.net, self._curve_key(), p, q)
        self.app.mark_modified()
        self._update_chart(p)

    def _update_chart(self, p):
        lines = []
        if self.result is not None:
            lines = [("Нагрузка сети, МВт", "blue", self.result.hourly_p),
                     ("Нагрузочные потери, МВт", "red", self.result.hourly_dp)]
        self.chart.set_data(p, lines)

    # загрузка и расчёт
    def reload(self):
        self._loading = True
        net = self.net
        s = settings(net)
        self.result = None
        self.days.setValue(int(s["period_days"]))
        self.method.setCurrentIndex(next((i for i, (k, _) in enumerate(METHODS) if k == s["method"]), 0))
        self.t_max.setValue(float(s["t_max"]))
        for w, sb in self.weather.items():
            sb.setValue(float(s["weather_hours"].get(w, 0.0)))
        for k, sb in self.meter.items():
            sb.setValue(float(s["meter"].get(k, 0.0)))
        names = {b.id: b.name or str(b.id) for b in net.buses}
        fill(self.feeders, [[QTableWidgetItem(h), QTableWidgetItem(n)] for h, n in s["feeders"].items()] + [["", ""]])
        for r in range(self.feeders.rowCount()):
            for c in range(2):
                it = self.feeders.item(r, c)
                it.setFlags(it.flags() | Qt.ItemIsEditable)
        lines = [br for br in net.branches if br.kind == "line"]
        rows = []
        for br in lines:
            length = QTableWidgetItem(num(float(br.extra.get("length", 0.0) or 0.0), 3))
            length.setData(Qt.UserRole, br.id)
            rows.append([ro(br.id), ro(names[br.from_bus]), ro(names[br.to_bus]), length, ""])
        fill(self.lines, rows)
        for r, br in enumerate(lines):
            cb = QComboBox()
            cb.addItems([""] + list(CORONA))
            cb.setCurrentText(br.extra.get("corona_type", ""))
            cb.currentTextChanged.connect(lambda t, b=br: self._corona_changed(b, t))
            self.lines.setCellWidget(r, 4, cb)
        classes = sorted({branch_class(net, br) for br in lines}, reverse=True)
        fill(self.leak, [[ro(num(u, 3)), QTableWidgetItem(num(float(s["leak"].get(
            num(u, 3).replace(",", "."), 0.0)), 3))] for u in classes])
        fill(self.own, [[ro(b.id), ro(names[b.id]), QTableWidgetItem(num(float(s["own_needs"].get(str(b.id), 0.0)), 3))]
                        for b in net.buses])
        self.curve_bus.blockSignals(True)
        self.curve_bus.clear()
        self.curve_bus.addItem("Общий график", "default")
        for bid in sorted({ld.bus for ld in net.loads}):
            self.curve_bus.addItem(f"{bid} {names.get(bid, '')}".strip(), str(bid))
        self.curve_bus.blockSignals(False)
        self._loading = False
        self._show_curve()
        for t in (self.branches, self.structure, self.balances, self.tech):
            t.setRowCount(0)
        self.info.setText("Расчёт не выполнен")
        self.tech_info.setText("")

    def calculate(self):
        try:
            res = calc_losses(self.net)
        except Exception as e:  # ошибка данных не роняет окно
            QMessageBox.warning(self, "Потери электроэнергии", str(e))
            return
        self.result = res
        net = self.net
        names = {b.id: b.name or str(b.id) for b in net.buses}
        rows = []
        for br in net.branches:
            bl = res.branches[br.id]
            rows.append([br.id, names[br.from_bus], names[br.to_bus], "Тр-р" if br.kind == "trafo" else "Линия",
                         num(branch_class(net, br), 1), num(bl.w_load), num(bl.w_xx), num(bl.w_shunt),
                         num(bl.w_leak), num(bl.total)])
        fill(self.branches, rows)
        method = dict(METHODS)[res.method]
        text = f"{method}, период {num(res.period_h, 0)} ч"
        if res.method == "tau":
            text += f", Тнб {num(res.t_max, 0)} ч, τ {num(res.tau, 0)} ч"
        if res.warnings:
            text += ". " + "; ".join(res.warnings)
        self.info.setText(text)
        st = structure(net, res)
        total = sum(w for _, _, w in st) or 1.0
        fill(self.structure, [[num(u, 1), n, num(w), num(100 * w / total)] for u, n, w in st]
             + [["", "Итого", num(sum(w for _, _, w in st)), num(100.0 if st else 0.0)]])
        fill(self.balances, [[b.kind, b.name, num(b.w_gen), num(b.w_import), num(b.w_in), num(b.w_load),
                              num(b.w_export), num(b.w_out), num(b.w_loss_load), num(b.w_loss_const),
                              num(b.w_loss), num(b.loss_pct), num(b.unbalance)] for b in res.balances])
        t = tech_losses(net, res)
        fill(self.tech, [[n, num(w), num(p)] for n, w, p in t.rows()])
        self.tech_info.setText(f"Погрешность измерительного комплекса δ = {num(t.delta, 3)} %")
        self._show_curve()
        self.app.status("Расчёт потерь электроэнергии выполнен")

    def _select_branch(self):
        r = self.branches.currentRow()
        it = self.branches.item(r, 0) if r >= 0 else None
        if it is not None:
            self.app.select(f"branch:{it.text()}")
