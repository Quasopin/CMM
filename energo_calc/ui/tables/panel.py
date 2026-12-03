"""Панель справа «Параметры элемента»: карточка выделенного на схеме узла, ветви или объекта и его результаты."""

import math

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDockWidget, QLabel, QStackedWidget, QVBoxLayout, QWidget)

from . import logic
from .forms import TableForm

SINGULAR = {"buses": "Узел", "branches": "Ветвь", "lines": "Линия", "trafos": "Трансформатор",
            "generators": "Генератор", "loads": "Нагрузка", "sync_motors": "Синхронный двигатель",
            "async_motors": "Асинхронный двигатель", "current_reactors": "Реактор", "shunt_reactors": "Шунтирующий реактор"}
_KIND_TABLE = {"load": "loads", "sd": "sync_motors", "ad": "async_motors", "shunt_reactor": "shunt_reactors"}


def table_of(net, ref: str):
    """Ключ таблицы и объект по ссылке bus:3, branch:7, gen:2, load:5."""
    kind, _, num = (ref or "").partition(":")
    if not num.lstrip("-").isdigit():
        return None, None
    i = int(num)
    if kind == "bus":
        return "buses", next((b for b in net.buses if b.id == i), None)
    if kind == "branch":
        br = next((b for b in net.branches if b.id == i), None)
        if br is None:
            return None, None
        if br.extra.get("object") == "reactor":
            return "current_reactors", br
        if not br.extra.get("object") and br.kind in ("line", "trafo"):
            return ("lines" if br.kind == "line" else "trafos"), br
        return "branches", br
    if kind == "gen":
        return "generators", next((g for g in net.generators if g.id == i), None)
    if kind == "load":
        ld = next((x for x in net.loads if x.id == i), None)
        return (_KIND_TABLE.get(logic.obj_kind(ld), "loads") if ld else None), ld
    return None, None


def result_rows(net, pf, key: str, obj) -> list[tuple[str, str]]:
    """Результаты расчёта режима по элементу, пары название и значение."""
    if pf is None or not pf.converged or obj is None:
        return []
    f = logic.fmt
    if key == "buses":
        st = pf.buses.get(obj.id)
        if st is None:
            return []
        du = (st.u / obj.u_nom - 1) * 100 if obj.u_nom else 0.0
        return [("U, кВ", f(st.u)), ("Угол U, град", f(st.angle)), ("dU, %", f(du, 2))]
    if key in ("branches", "current_reactors", "lines", "trafos"):
        flows = pf.branch_flows.get(obj.id)
        if flows is None:
            return []
        s1, s2 = flows
        u1, u2 = pf.buses.get(obj.from_bus), pf.buses.get(obj.to_bus)
        i = abs(s1) / (math.sqrt(3) * u1.u) * 1000 if u1 and u1.u else 0.0
        ends = ("Uрв, кВ", "Uрн, кВ") if key == "trafos" else ("Uнач, кВ", "Uкон, кВ")
        rows = [(ends[0], f(u1.u) if u1 else ""), (ends[1], f(u2.u) if u2 else ""),
                ("P, МВт", f(s1.real)), ("Q, Мвар", f(s1.imag)),
                ("dP, МВт", f(s1.real + s2.real)), ("dQ, Мвар", f(s1.imag + s2.imag)), ("Iрас, А", f(i, 1))]
        i_dop = obj.extra.get("i_dop")
        if i_dop:
            rows.append(("kз, %", f(i / float(i_dop) * 100, 1)))
        return rows
    if key == "generators":
        return [("Q ген, Мвар", f(pf.gen_q.get(obj.id, 0.0)))]
    return []


class ParamsPanel(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.forms: dict[str, TableForm] = {}
        self.ref = ""
        self.stack = QStackedWidget()
        self.empty = QLabel("Щелчок по узлу, линии, трансформатору или нагрузке показывает их параметры")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.stack.addWidget(self.empty)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.addWidget(self.stack, 1)
        app.selection_changed.connect(self.show_ref)
        app.network_replaced.connect(self._replaced)
        app.network_changed.connect(self.refresh)
        app.results_changed.connect(self.refresh)

    def _form(self, key: str) -> TableForm:
        f = self.forms.get(key)
        if f is None:
            from . import open_form
            f = open_form(key, self.app.network, self.app.database, shortcuts=False)
            f.tools.hide()
            f.bar.hide()
            f.changed.connect(self.app.mark_modified)
            if not f.model.vertical:
                f.model.set_vertical(True)
            self.forms[key] = f
            self.stack.addWidget(f)
        return f

    def _replaced(self):
        for f in self.forms.values():
            f.set_network(self.app.network, self.app.database)
        self.show_ref("")

    def show_ref(self, ref: str) -> None:
        self.ref = ref
        key, obj = table_of(self.app.network, ref)
        if obj is None:
            self.stack.setCurrentWidget(self.empty)
            return
        f = self._form(key)
        objs = f.model.objects()
        f.model.record = next((i for i, o in enumerate(objs) if o is obj), 0)
        f.model.set_info(*self._info(key, f, obj))
        f._layout()
        f.bar.hide()
        self.stack.setCurrentWidget(f)

    def _info(self, key: str, f: TableForm, obj):
        """Строки сведений над параметрами и результаты расчёта под ними в той же таблице."""
        if hasattr(obj, "from_bus"):
            top = [("Номера узлов", f"{obj.from_bus}-{obj.to_bus}")]
        else:
            top = [("Номер узла", str(getattr(obj, "bus", getattr(obj, "id", ""))))]
        rows = result_rows(self.app.network, getattr(self.app, "pf_result", None), key, obj)
        bottom = [("Результаты расчёта", "")] + rows if rows else []
        return top, bottom

    def refresh(self, *_):
        self.show_ref(self.ref)


def register_panel(app) -> None:
    dock = QDockWidget("Параметры элемента", app.window)
    dock.setObjectName("params_panel")
    dock.setWidget(ParamsPanel(app, dock))
    dock.setMinimumWidth(300)
    app.window.addDockWidget(Qt.RightDockWidgetArea, dock)
    act = app.add_action("win", "win.params", "Параметры элемента", "F10", checkable=True)
    act.setToolTip("Скрыть или показать панель параметров справа, клавиша F10")
    shown = app.settings.value("params_panel/visible", True, type=bool)
    act.setChecked(shown)
    dock.setVisible(shown)

    def toggled(on):
        act.setChecked(on)
        try:
            if app.window.isVisible() and not app.window.isMinimized():
                app.settings.setValue("params_panel/visible", on)
        except RuntimeError:  # окно уже закрыто
            pass
    dock.visibilityChanged.connect(toggled)
    app.set_handler("win.params", lambda: dock.setVisible(act.isChecked()))
    app.params_panel = dock

    def on_window(sub):
        """Панель видна только рядом со схемой, если её не выключили клавишей F10."""
        scheme = sub is not None and hasattr(sub.widget(), "place_all")  # окно редактора схемы
        want = scheme and app.settings.value("params_panel/visible", True, type=bool)
        dock.blockSignals(True)
        dock.setVisible(want)
        dock.blockSignals(False)
        act.setChecked(want)
    area = getattr(app.window, "area", None)
    if area is not None:
        from PySide6.QtCore import QTimer
        area.subWindowActivated.connect(lambda sub: QTimer.singleShot(0, lambda: on_window(area.activeSubWindow())))
        on_window(area.activeSubWindow())
