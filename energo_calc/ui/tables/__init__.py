"""Таблицы исходных данных: узлы, ветви, общие данные, генераторы, нагрузки, двигатели, реакторы.

Подключение в главном окне:
    from energo_calc.ui.tables import FORMS, open_form, hub
    w = open_form("buses", net, db)  # QWidget, кладётся во вкладку окна
    hub.changed.connect(...)  # любая правка сети из таблиц
Ключи FORMS: common, buses, branches, generators, loads, sync_motors, async_motors,
current_reactors, shunt_reactors. Сигналы формы: changed, selected(ref), find_on_schema(ref), show_results(key),\nopen_notes(ref). В оболочке подключается через register(app).
"""

from .logic import TABLES

FORMS = {"common": "Общие данные", **{k: t.title for k, t in TABLES.items()}}


def open_form(key: str, net, db=None, parent=None, shortcuts: bool = True):
    """shortcuts=False, когда клавиши Правки даёт главное окно."""
    from .forms import CommonDataForm, TableForm
    if key == "common":
        return CommonDataForm(net, parent)
    return TableForm(key, net, db, parent, shortcuts)


_OBJECTS = ["lines", "trafos", "generators", "loads", "sync_motors", "async_motors", "current_reactors", "shunt_reactors"]
_WINDOW_KEYS = {"buses": "nodes", "branches": "branches", "common": "general"}
_RESULTS = {"buses": "res.nodes", "branches": "res.branches"}


def register(app):
    """Подключение к оболочке energo_calc.ui.shell, контракт в ui/README.md."""
    from PySide6.QtWidgets import QInputDialog
    from .forms import TableForm
    from ..compact import install
    install()

    def make(key):
        def factory(app):
            w = open_form(key, app.network, app.database, shortcuts=False)
            w.setProperty("window_kind", "table")
            w.changed.connect(app.mark_modified)
            w.app = app
            app.network_replaced.connect(w.reload_from_app)
            if key != "common":
                app.network_changed.connect(w.refresh)
                w.find_on_schema.connect(app.select)
                w.selected.connect(app.select)
                w.open_notes.connect(lambda ref: (app.select(ref), app.action("svc.notes").trigger()))
                w.show_results.connect(lambda k: app.action(_RESULTS.get(k, "res.objects")).trigger())
            return w
        return factory

    app.register_window("general", FORMS["common"], make("common"), action_id="data.general")
    app.register_window("nodes", FORMS["buses"], make("buses"), action_id="data.nodes")
    app.register_window("branches", FORMS["branches"], make("branches"), action_id="data.branches")
    for key in _OBJECTS:
        app.register_window(key, FORMS[key], make(key))

    def choose_object():
        names = [FORMS[k] for k in _OBJECTS]
        text, ok = QInputDialog.getItem(app.window, "Объекты", "Таблица объектов", names, 0, False)
        if ok:
            app.show_window(_OBJECTS[names.index(text)])

    from .panel import register_panel
    register_panel(app)

    def import_all():
        """Один файл Excel со всеми данными: листы сами раскладываются по таблицам."""
        from PySide6.QtWidgets import QFileDialog
        from . import grid, logic
        from .forms import report_import
        path, _ = QFileDialog.getOpenFileName(app.window, "Импорт всех таблиц из Excel", "",
                                              "Excel и CSV *.xlsx *.xlsm *.xls *.csv")
        if not path:
            return
        ctx = logic.Ctx(net=app.network, db=app.database, ask=lambda *a: True)
        try:
            counts, errors = grid.import_book(ctx, path)
        except Exception as e:  # повреждённый или чужой файл
            counts, errors = {}, [f"Файл не прочитан: {e}"]
        if counts:
            app.mark_modified()
        text = "Загружено: " + ", ".join(f"{k} {v}" for k, v in counts.items()) if counts else "Ничего не загружено"
        if errors:
            report_import(app.window, text, errors)
        else:
            app.status(text, 8000)

    def open_excel():
        from PySide6.QtWidgets import QMessageBox
        from . import excel_link, logic
        from .forms import report_import
        ctx = logic.Ctx(net=app.network, db=app.database, ask=lambda *a: True)

        def loaded(n, errors):
            app.mark_modified()
            if errors:
                report_import(app.window, f"Из Excel загружено строк: {n}", errors)
            else:
                app.status(f"Из Excel загружено строк: {n}", 8000)
        try:
            excel_link.open_in_excel(ctx, loaded, app.window)
        except Exception as e:  # нет openpyxl или Excel
            QMessageBox.warning(app.window, "Открыть в Excel", str(e))

    app.add_action("data", "data.open_excel", "Открыть узлы и ветви в Excel", "", fn=open_excel)
    app.add_action("data", "data.import_excel", "Импорт всех таблиц из Excel", "Ctrl+Shift+I", fn=import_all)

    if not app.has_handler("data.objects"):
        app.set_handler("data.objects", choose_object)

    # команды Правки для активной таблицы; иначе прежний обработчик
    for action_id, method in (("edit.table_form", "turn"), ("edit.copy", "copy_row"), ("edit.paste", "paste_row"),
                              ("edit.delete", "delete_row"), ("edit.find", "find_bus")):
        prev = app._handlers.get(action_id)

        def run(method=method, prev=prev):
            sub = app.area.activeSubWindow()
            w = sub.widget() if sub else None
            if isinstance(w, TableForm):
                getattr(w, method)()
            elif prev:
                prev()
        app.set_handler(action_id, run)


def __getattr__(name):
    if name in ("hub", "TableForm", "CommonDataForm"):
        from . import forms
        return getattr(forms, name)
    raise AttributeError(name)
