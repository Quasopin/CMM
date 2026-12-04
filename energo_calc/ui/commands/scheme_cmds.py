"""Меню Схема и печать: подсхемы, отображаемые параметры, слои заметок, настройка вида, таблицы схемы, штамп."""

from PySide6.QtCore import QMarginsF, QRectF, Qt
from PySide6.QtGui import QFont, QPageLayout, QPageSize, QPainter, QPen, QTextDocument
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox,
                               QInputDialog, QLineEdit, QMessageBox, QVBoxLayout)

from ..results.tables import Table
from ..schema import extras
from .widgets import ReportWindow

STAMP_FIELDS = [("org", "Организация"), ("object", "Объект"), ("title", "Наименование чертежа"),
                ("code", "Обозначение документа"), ("stage", "Стадия"), ("dev", "Разработал"),
                ("check", "Проверил"), ("norm", "Нормоконтроль"), ("approve", "Утвердил"), ("date", "Дата"),
                ("sheet", "Лист"), ("sheets", "Листов")]


def scheme_editor(app):
    sub = app.show_window("scheme")
    return sub.widget() if sub else None


def _buttons(dlg, form):
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    form.addWidget(bb) if isinstance(form, QVBoxLayout) else form.addRow(bb)


# ---------- подсхемы ----------

def show_subscheme(app, name: str) -> None:
    ed = scheme_editor(app)
    if ed is None:
        return
    extras.apply_subscheme(ed.scene, "" if name is None else name)
    rect = extras.visible_rect(ed.scene)
    if not rect.isEmpty():
        ed.view.fitInView(rect.adjusted(-40, -40, 40, 40), Qt.KeepAspectRatio)
        ed.view.set_zoom(ed.view.transform().m11())
    n = sum(1 for b in app.network.buses if extras.bus_subscheme(b) == name) if name else len(app.network.buses)
    ed.lbl_msg.setText(f"Подсхема «{name}», узлов {n}" if name else "Вся схема")
    app.status(f"Показана подсхема «{name}»" if name else "Показана вся схема")


def show_all(app) -> None:
    ed = scheme_editor(app)
    if ed is not None:
        extras.apply_subscheme(ed.scene, "")
        ed.view.fit_all()


def subscheme_list(app) -> None:
    names = extras.subschemes(app.network)
    counts = {n: 0 for n in names}
    for b in app.network.buses:
        counts[extras.bus_subscheme(b)] = counts.get(extras.bus_subscheme(b), 0) + 1
    items = [f"{n}: узлов {counts.get(n, 0)}" for n in names] + ["Вся схема", "Новая подсхема из выделенных узлов"]
    text, ok = QInputDialog.getItem(app.window, "Список подсхем", "Подсхема", items, 0, False)
    if not ok:
        return
    if text == "Вся схема":
        return show_all(app)
    if text.startswith("Новая подсхема"):
        return new_subscheme(app)
    show_subscheme(app, text.rsplit(":", 1)[0])


def new_subscheme(app) -> None:
    ed = scheme_editor(app)
    keys = [k for k in ed.scene.selected_keys() if k.startswith("bus:")] if ed else []
    if not keys:
        QMessageBox.information(app.window, "Подсхема", "Выделите на схеме узлы, которые войдут в подсхему")
        return
    name, ok = QInputDialog.getText(app.window, "Новая подсхема", f"Название подсхемы для узлов: {len(keys)}")
    if not ok or not name.strip():
        return
    ids = {int(k[4:]) for k in keys}
    for b in app.network.buses:
        if b.id in ids:
            b.extra["subscheme"] = "" if name.strip() == extras.MAIN else name.strip()
    app.mark_modified()
    show_subscheme(app, name.strip())


# ---------- вид ----------

def shown_params(app) -> None:
    """Отображаемые параметры: какие подписи видны у узлов, ветвей и объектов, результаты в мощностях или токах."""
    from ..schema.labels import RESULT_VIEWS, TEXT_LAYERS
    ed = scheme_editor(app)
    if ed is None:
        return
    dlg = QDialog(app.window)
    dlg.setWindowTitle("Отображаемые параметры")
    lay = QVBoxLayout(dlg)
    boxes = {}
    groups = {"bus": "Узлы", "branch": "Ветви", "gen": "Генераторы", "load": "Нагрузки", "text": "Прочее",
              "results": "Прочее"}
    frames: dict[str, QVBoxLayout] = {}
    for name, text in TEXT_LAYERS.items():
        g = groups[name.partition(".")[0]]
        if g not in frames:
            box = QGroupBox(g)
            frames[g] = QVBoxLayout(box)
            lay.addWidget(box)
        cb = QCheckBox(text)
        cb.setChecked(ed.scene.text_layers.get(name, True))
        frames[g].addWidget(cb)
        boxes[name] = cb
    view = QComboBox()
    view.addItems(list(RESULT_VIEWS.values()))
    view.setCurrentIndex(list(RESULT_VIEWS).index(ed.scene.result_view))
    form = QFormLayout()
    form.addRow("Результаты", view)
    lay.addLayout(form)
    _buttons(dlg, lay)
    if not dlg.exec():
        return
    for name, cb in boxes.items():
        if ed.text_layer_actions.get(name) is not None:
            ed.text_layer_actions[name].setChecked(cb.isChecked())  # действие кнопки «Текст» меняет слой сцены
        else:
            ed.scene.set_text_layer(name, cb.isChecked())
    v = list(RESULT_VIEWS)[view.currentIndex()]
    ed.result_view_actions[v].setChecked(True)
    ed.scene.set_result_view(v)


def note_layers(app) -> None:
    """Слои текстовых заметок: включить и выключить группы заметок на схеме."""
    net = app.network
    layers = extras.text_layers(net)
    off = set(net.extra.get("text_layers_off", []))
    dlg = QDialog(app.window)
    dlg.setWindowTitle("Слои текстовых заметок")
    lay = QVBoxLayout(dlg)
    boxes = {}
    for name in layers:
        n = sum((t.get("layer") or extras.DEFAULT_LAYER) == name for t in net.extra.get("scheme_texts", []))
        cb = QCheckBox(f"{name}, заметок {n}")
        cb.setChecked(name not in off)
        lay.addWidget(cb)
        boxes[name] = cb
    _buttons(dlg, lay)
    if dlg.exec():
        net.extra["text_layers_off"] = [n for n, cb in boxes.items() if not cb.isChecked()]
        if (sub := app.subwindow("scheme")) is not None:
            sub.widget().scene.rebuild()
        app.mark_modified()


def view_settings(app) -> None:
    """Настройка вида: раскраска, слои, прямые углы, калька."""
    from ..schema.coloring import MODES
    from ..schema.scene import LAYERS
    ed = scheme_editor(app)
    if ed is None:
        return
    dlg = QDialog(app.window)
    dlg.setWindowTitle("Настройка вида схемы")
    form = QFormLayout(dlg)
    color = QComboBox()
    color.addItems(list(MODES.values()))
    color.setCurrentIndex(list(MODES).index(ed.scene.color_mode) if ed.scene.color_mode in MODES else 0)
    form.addRow("Раскраска", color)
    layers = {}
    for key, text in LAYERS.items():
        cb = QCheckBox(text)
        cb.setChecked(ed.scene.layers.get(key, True))
        layers[key] = cb
        form.addRow("Слой", cb)
    ortho = QCheckBox("Линии только по горизонтали и вертикали")
    ortho.setChecked(ed.act_ortho.isChecked())
    form.addRow("Прямые углы", ortho)
    tracing = QCheckBox("Рисунок под схемой")
    tracing.setChecked(bool((app.network.extra.get("tracing") or {}).get("on")))
    form.addRow("Калька", tracing)
    _buttons(dlg, form)
    if not dlg.exec():
        return
    app.action(f"scheme.color_{list(MODES)[color.currentIndex()]}").trigger()
    for key, cb in layers.items():
        a = app.action(f"scheme.layer_{key}")
        if a.isChecked() != cb.isChecked():
            a.trigger()
    if ed.act_ortho.isChecked() != ortho.isChecked():
        ed.act_ortho.trigger()
    t = app.action("edit.tracing")
    if t.isChecked() != tracing.isChecked():
        t.trigger()


# ---------- таблицы схемы ----------

def tbl_nodes(app) -> Table:
    t = Table("Таблица узлов схемы", ["Узел", "Наименование", "Uном, кВ", "X", "Y", "Длина шины", "Вертикально",
                                      "Подсхема", "Надпись скрыта"])
    lay = app.network.layout
    for b in app.network.buses:
        g = lay.get(f"bus:{b.id}")
        if g is None:
            continue
        t.rows.append([b.id, b.name, b.u_nom, g.get("x"), g.get("y"), g.get("size"), "да" if g.get("vert") else "",
                       extras.bus_subscheme(b), "да" if (g.get("label") or {}).get("hidden") else ""])
        t.keys.append(f"bus:{b.id}")
        t.classes.append(b.u_nom)
    return t


def tbl_branches(app) -> Table:
    t = Table("Таблица ветвей схемы", ["Ветвь", "Узлы", "Вид", "Обозначение", "Изломов", "Условное обозначение",
                                       "На схеме"])
    lay = app.network.layout
    net = app.network
    for br in net.branches:
        g = lay.get(f"branch:{br.id}", {})
        on = f"bus:{br.from_bus}" in lay and f"bus:{br.to_bus}" in lay
        t.rows.append([br.id, f"{br.from_bus}-{br.to_bus}", br.kind, br.extra.get("label", ""),
                       len(g.get("points") or []), g.get("symbol") or br.extra.get("symbol", ""), "да" if on else "нет"])
        t.keys.append(f"branch:{br.id}")
        t.classes.append(max((b.u_nom for b in net.buses if b.id in (br.from_bus, br.to_bus)), default=None))
    return t


def tbl_pages(app) -> Table:
    t = Table("Таблица страниц, подсхемы", ["Подсхема", "Узлов", "Узлов на схеме", "Ветвей внутри", "Ветвей связи"])
    net = app.network
    sub = {b.id: extras.bus_subscheme(b) for b in net.buses}
    for name in extras.subschemes(net):
        ids = {i for i, s in sub.items() if s == name}
        inner = sum(br.from_bus in ids and br.to_bus in ids for br in net.branches)
        link = sum((br.from_bus in ids) != (br.to_bus in ids) for br in net.branches)
        t.rows.append([name, len(ids), sum(f"bus:{i}" in net.layout for i in ids), inner, link])
        t.keys.append(name)
        t.classes.append(0)
    return t


def tbl_notes(app) -> Table:
    t = Table("Таблица примечаний", ["Номер", "Текст", "Слой", "X", "Y", "Размер шрифта"])
    for i, n in enumerate(app.network.extra.get("scheme_texts", []), 1):
        t.rows.append([i, str(n.get("text", "")).replace("\n", " / "), n.get("layer") or extras.DEFAULT_LAYER,
                       n.get("x"), n.get("y"), n.get("size", 12)])
        t.classes.append(0)
    return t


def tbl_shapes(app) -> Table:
    """Фигуры схемы: значки генераторов и нагрузок с их смещением от шины и калька."""
    t = Table("Таблица фигур", ["Фигура", "Номер", "Узел", "Смещение X", "Смещение Y", "Поворот"])
    lay = app.network.layout
    for prefix, title, objs in (("gen", "генератор", app.network.generators), ("load", "нагрузка", app.network.loads)):
        for o in objs:
            g = lay.get(f"{prefix}:{o.id}")
            if g is not None:
                t.rows.append([title, o.id, o.bus, g.get("dx"), g.get("dy"), g.get("ax", 0)])
                t.keys.append(f"{prefix}:{o.id}")
                t.classes.append(0)
    tr = app.network.extra.get("tracing")
    if tr:
        t.rows.append(["калька " + str(tr.get("path", "")), "", "", tr.get("x"), tr.get("y"), ""])
        t.classes.append(0)
    return t


def table_window(app, key: str, title: str, build) -> None:
    if not app.has_window(key):
        app.register_window(key, title, lambda a: ReportWindow(a, title, build))
    sub = app.show_window(key)
    if sub is not None:
        sub.widget().refresh()


EXPORT_DEFAULTS = {"page": "A3", "orient": "по рисунку", "margin": 10, "stamp": True, "dxf_text": 2.5}


def export_params(app) -> None:
    """Параметры импорта-экспорта: лист печати и PDF, штамп, высота текста DXF."""
    p = {**EXPORT_DEFAULTS, **app.network.extra.get("export", {})}
    dlg = QDialog(app.window)
    dlg.setWindowTitle("Параметры импорта-экспорта")
    form = QFormLayout(dlg)
    page = QComboBox()
    page.addItems(["A4", "A3", "A2", "A1", "A0"])
    page.setCurrentText(p["page"])
    orient = QComboBox()
    orient.addItems(["по рисунку", "альбомная", "книжная"])
    orient.setCurrentText(p["orient"])
    margin = QLineEdit(str(p["margin"]))
    stamp = QCheckBox("Рисовать штамп")
    stamp.setChecked(bool(p["stamp"]))
    dxf_text = QLineEdit(str(p["dxf_text"]))
    for label, w in (("Формат листа", page), ("Ориентация", orient), ("Поля, мм", margin), ("Штамп", stamp),
                     ("Высота текста DXF, мм", dxf_text)):
        form.addRow(label, w)
    _buttons(dlg, form)
    if dlg.exec():
        try:
            m, h = float(margin.text().replace(",", ".")), float(dxf_text.text().replace(",", "."))
        except ValueError:
            QMessageBox.warning(app.window, "Параметры", "Поля и высота текста задаются числом")
            return
        app.network.extra["export"] = {"page": page.currentText(), "orient": orient.currentText(), "margin": m,
                                       "stamp": stamp.isChecked(), "dxf_text": h}
        app.mark_modified()


# ---------- штамп и печать ----------

def stamp_dialog(app) -> None:
    st = app.network.extra.get("stamp", {})
    dlg = QDialog(app.window)
    dlg.setWindowTitle("Параметры для штампа")
    form = QFormLayout(dlg)
    edits = {}
    for key, title in STAMP_FIELDS:
        e = QLineEdit(str(st.get(key, "")))
        edits[key] = e
        form.addRow(title, e)
    _buttons(dlg, form)
    if dlg.exec():
        app.network.extra["stamp"] = {k: e.text().strip() for k, e in edits.items() if e.text().strip()}
        app.mark_modified()


def draw_stamp(p: QPainter, page: QRectF, st: dict, mm: float) -> QRectF:
    """Упрощённый основной штамп 185 на 40 мм в правом нижнем углу листа. Возвращает его прямоугольник."""
    w, h = 185 * mm, 40 * mm
    r = QRectF(page.right() - w, page.bottom() - h, w, h)
    p.save()
    p.setPen(QPen(Qt.black, 0.5 * mm))
    p.setBrush(Qt.white)
    p.drawRect(r)
    f = QFont("Arial")
    f.setPixelSize(max(int(3 * mm), 6))
    p.setFont(f)
    left = QRectF(r.left(), r.top(), 65 * mm, h)
    p.drawRect(left)
    rows = [("Разраб.", "dev"), ("Пров.", "check"), ("Н. контр.", "norm"), ("Утв.", "approve"), ("Дата", "date")]
    rh = h / len(rows)
    for i, (t, k) in enumerate(rows):
        y = r.top() + i * rh
        p.drawLine(left.left(), y, left.right(), y)
        p.drawText(QRectF(left.left() + mm, y, 20 * mm, rh), Qt.AlignVCenter, t)
        p.drawText(QRectF(left.left() + 22 * mm, y, 42 * mm, rh), Qt.AlignVCenter, st.get(k, ""))
    mid = QRectF(left.right(), r.top(), 120 * mm, h)
    p.drawLine(mid.left(), r.top() + 10 * mm, r.right(), r.top() + 10 * mm)
    p.drawText(QRectF(mid.left(), r.top(), mid.width(), 10 * mm), Qt.AlignCenter, st.get("code", ""))
    p.drawLine(mid.left() + 70 * mm, r.top() + 10 * mm, mid.left() + 70 * mm, r.bottom())
    p.drawText(QRectF(mid.left() + mm, r.top() + 10 * mm, 68 * mm, 15 * mm), Qt.AlignCenter | Qt.TextWordWrap,
               st.get("object", ""))
    p.drawText(QRectF(mid.left() + mm, r.top() + 25 * mm, 68 * mm, 15 * mm), Qt.AlignCenter | Qt.TextWordWrap,
               st.get("title", ""))
    p.drawText(QRectF(mid.left() + 71 * mm, r.top() + 10 * mm, 48 * mm, 15 * mm), Qt.AlignCenter,
               f"Стадия {st.get('stage', '')}  Лист {st.get('sheet', '1')}  Листов {st.get('sheets', '1')}")
    p.drawText(QRectF(mid.left() + 71 * mm, r.top() + 25 * mm, 48 * mm, 15 * mm), Qt.AlignCenter | Qt.TextWordWrap,
               st.get("org", ""))
    p.restore()
    return r


def print_active(app) -> None:
    """Печать: таблица активного окна документом, иначе схема на листе с штампом."""
    from PySide6.QtPrintSupport import QPrintDialog, QPrinter
    from .edit_cmds import active_widget, any_view, editor, view_table
    from ..results.export import report_html
    printer = QPrinter(QPrinter.HighResolution)
    w = active_widget(app)
    view = None if editor(app) is not None else any_view(app)
    p = {**EXPORT_DEFAULTS, **app.network.extra.get("export", {})}
    printer.setPageSize(QPageSize(getattr(QPageSize, p["page"], QPageSize.A3)))
    dlg = QPrintDialog(printer, app.window)
    dlg.setWindowTitle("Печать")
    if dlg.exec() != QDialog.Accepted:
        return
    if view is not None:
        doc = QTextDocument()
        doc.setHtml(report_html(w.windowTitle(), [view_table(view, w.windowTitle())]))
        doc.print_(printer)
        app.status("Таблица отправлена на печать")
        return
    render_scheme(app, printer, p)
    app.status("Схема отправлена на печать")


def render_scheme(app, device, p: dict | None = None) -> None:
    from ..export import scheme_scene
    p = {**EXPORT_DEFAULTS, **(p or app.network.extra.get("export", {}))}
    sc = scheme_scene(app)
    src = sc.itemsBoundingRect().adjusted(-20, -20, 20, 20)
    if hasattr(device, "setPageLayout"):
        orient = {"альбомная": QPageLayout.Landscape, "книжная": QPageLayout.Portrait}.get(
            p["orient"], QPageLayout.Landscape if src.width() >= src.height() else QPageLayout.Portrait)
        device.setPageLayout(QPageLayout(device.pageLayout().pageSize(), orient,
                                         QMarginsF(*[float(p["margin"])] * 4)))
    painter = QPainter(device)
    page = QRectF(0, 0, device.width(), device.height())
    mm = device.width() / max(device.widthMM(), 1)
    target = page
    if p.get("stamp", True):
        st = draw_stamp(painter, page, app.network.extra.get("stamp", {}), mm)
        target = QRectF(page.left(), page.top(), page.width(), st.top() - page.top() - 2 * mm)
    sel = sc.selected_key()
    sc.clearSelection()
    sc.render(painter, target, src, Qt.KeepAspectRatio)
    if sel:
        sc.select_key(sel)
    painter.end()
