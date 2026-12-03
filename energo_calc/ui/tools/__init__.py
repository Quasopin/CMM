"""Инструменты: утяжеление, справочник оборудования, заметки, фидеры, параметры расчёта.

Каждое окно — независимый QWidget, получает ToolContext. Главное окно создаёт контекст и
встраивает окна через make_tools; до появления контракта ui/README.md подключение в конце.
"""

from .context import ToolContext


def make_tools(ctx: ToolContext) -> dict:
    """Создаёт окна инструментов: ключ — пункт меню, значение — виджет."""
    from .catalog_window import CatalogWindow
    from .feeders_window import FeedersWindow
    from .notes_panel import NotesPanel
    from .weighting_window import WeightingWindow

    return {
        "Утяжеление": WeightingWindow(ctx),
        "Справочник": CatalogWindow(ctx),
        "Заметки": NotesPanel(ctx),
        "Фидеры": FeedersWindow(ctx),
    }


__all__ = ["ToolContext", "make_tools"]


def register(app) -> None:
    """Подключение к оболочке по контракту ui/README.md."""
    from .catalog_window import CatalogWindow
    from .feeders_window import FeedersWindow
    from .notes_panel import NotesPanel
    from .weighting_window import WeightingWindow

    def set_net(net):
        app.set_network(net, app.path)  # окна перечитают сеть по network_replaced
        app.mark_modified()

    ctx = ToolContext(lambda: app.network, set_net, app.database, app.project_key)
    ctx.replace_network = set_net  # оповещение идёт через сигнал оболочки

    def on_replaced():
        ctx.project = app.project_key
        ctx.notify()

    app.network_replaced.connect(on_replaced)

    def factory(cls):
        def make(_app):
            w = cls(ctx)
            w.setProperty("window_kind", "table")
            return w
        return make

    def weighting():
        return app.show_window("weighting").widget()

    app.register_window("weighting", "Утяжеление", factory(WeightingWindow))
    for aid, tab in (("data.weight_general", 0), ("data.weight_actions", 1), ("data.weight_control", 2)):
        app.set_handler(aid, lambda t=tab: weighting().tabs.setCurrentIndex(t))
    app.add_action("calc", "calc.weighting", "Утяжеление", "", lambda: weighting().run())
    app.add_action("res", "res.weight_nodes", "Траектория утяжеления в контролируемых узлах", "",
                   lambda: weighting().tabs.setCurrentIndex(3))
    app.add_action("res", "res.weight_branches", "Траектория утяжеления в контролируемых ветвях", "",
                   lambda: weighting().tabs.setCurrentIndex(3))

    from .calc_settings_window import CalcSettingsWindow

    def make_calc_settings(_app):
        w = CalcSettingsWindow(lambda: app.network, app.mark_modified)
        w.setProperty("window_kind", "table")
        app.network_replaced.connect(w.reload)
        return w

    def calc_settings(tab: int):
        sub = app.show_window("calc_settings")
        if sub is not None:
            sub.widget().reload()
            sub.widget().tabs.setCurrentIndex(tab)

    app.register_window("calc_settings", "Параметры расчёта", make_calc_settings)
    app.set_handler("calc.pf_settings", lambda: calc_settings(0))
    app.add_action("calc", "calc.weight_settings", "Параметры утяжеления", "", lambda: calc_settings(1))
    app.set_handler("calc.dyn_settings", lambda: calc_settings(2))

    app.register_window("catalog", "Содержание справочника", factory(CatalogWindow))
    app.set_handler("cat.contents", lambda: app.show_window("catalog"))

    def notes(important: bool = False):
        sub = app.show_window("notes")
        if sub is not None:
            panel = sub.widget()
            panel.only_imp.setChecked(important)
            if app.selection and not important:
                panel.set_object(app.selection)

    def make_notes(_app):
        p = NotesPanel(ctx)
        p.setProperty("window_kind", "table")
        p.object_selected.connect(app.select)
        ctx.listeners.append(lambda: (p._fill_objects(), p.refresh()))
        return p

    app.register_window("notes", "Заметки", make_notes)
    app.set_handler("svc.notes", notes)
    app.set_handler("svc.important", lambda: notes(True))

    def feeders(tab: int):
        sub = app.show_window("feeders")
        if sub is not None:
            sub.widget().findChild(QTabWidget).setCurrentIndex(tab)

    from PySide6.QtWidgets import QTabWidget
    app.register_window("feeders", "Фидеры", factory(FeedersWindow))
    for aid, tab in (("feed.scheme_params", 0), ("feed.detect", 0), ("feed.steady", 1), ("feed.tree", 2)):
        app.set_handler(aid, lambda t=tab: feeders(t))


__all__.append("register")
