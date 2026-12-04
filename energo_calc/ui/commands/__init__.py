"""Обработчики пунктов меню, которых нет в других блоках. Оболочка загружает этот блок последним,
поэтому он только дополняет: обработчик ставится там, где его ещё нет, а команды Правки
для таблиц и схемы передают управление прежнему обработчику, если активное окно не их."""


def register(app) -> None:
    from PySide6.QtCore import QTimer

    from . import data_specs, edit_cmds as ed, menu_cmds as mc, scheme_cmds as sc

    def put(aid, fn):
        if aid in app._actions and not app.has_handler(aid):
            app.set_handler(aid, fn)

    mc.install_journal(app)

    # Правка: таблицы и схема
    for aid, fn in (("edit.copy_to_file", ed.copy_to_file), ("edit.load_from_file", ed.load_from_file),
                    ("edit.to_word", ed.to_word), ("edit.to_excel", ed.to_excel), ("edit.from_excel", ed.from_excel),
                    ("edit.select_row", ed.select_row), ("edit.find_next", lambda a: ed.find(a, True)),
                    ("edit.freeze", lambda a: ed.freeze(a, True)), ("edit.unfreeze", lambda a: ed.freeze(a, False)),
                    ("edit.paste_file", ed.paste_file), ("edit.add_text", ed.add_text), ("edit.to_cad", ed.to_cad),
                    ("edit.tracing", ed.tracing)):
        put(aid, lambda f=fn: f(app))
    # поиск в таблице по всем столбцам, на схеме по номеру и названию; поиск узла таблицы узлов остаётся в её меню
    app.set_handler("edit.find", lambda: ed.find(app))
    app.add_action("scheme", "scheme.tracing_settings", "Калька, положение и прозрачность", "",
                   lambda: ed.tracing_settings(app))

    # Файл
    put("file.compare", lambda: mc.compare(app))
    put("file.import", lambda: mc.import_menu(app))
    put("file.restore", lambda: mc.restore(app))
    put("file.save_template", lambda: mc.save_template(app))
    put("file.print", lambda: sc.print_active(app))
    put("file.stamp", lambda: sc.stamp_dialog(app))
    app.add_action("file", "file.new_template", "Создать по шаблону...", "", lambda: mc.new_from_template(app))

    # Схема
    app.set_handler("scheme.show_all", lambda: sc.show_all(app))  # и снимает показ одной подсхемы
    put("scheme.show_sub", lambda: sc.show_subscheme(app, sc.extras.MAIN))
    put("scheme.sub_list", lambda: sc.subscheme_list(app))
    put("scheme.shown_params", lambda: sc.shown_params(app))
    put("scheme.note_layers", lambda: sc.note_layers(app))
    put("scheme.view", lambda: sc.view_settings(app))
    for aid, key, title, fn in (("scheme.tbl_nodes", "sch_nodes", "Таблица узлов схемы", sc.tbl_nodes),
                                ("scheme.tbl_branches", "sch_branches", "Таблица ветвей схемы", sc.tbl_branches),
                                ("scheme.tbl_pages", "sch_pages", "Таблица страниц", sc.tbl_pages),
                                ("scheme.tbl_notes", "sch_notes", "Таблица примечаний", sc.tbl_notes),
                                ("scheme.tbl_shapes", "sch_shapes", "Таблица фигур", sc.tbl_shapes)):
        put(aid, lambda k=key, t=title, f=fn: sc.table_window(app, k, t, f))
    put("scheme.tbl_io", lambda: sc.export_params(app))

    # Данные: таблицы на общем механизме таблиц
    from ..tables import open_form
    keys = data_specs.install()

    def make(key):
        def factory(a):
            w = open_form(key, a.network, a.database, shortcuts=False)
            w.setProperty("window_kind", "table")
            w.app = a
            w.changed.connect(a.mark_modified)
            a.network_replaced.connect(w.reload_from_app)
            a.network_changed.connect(w.refresh)
            w.selected.connect(a.select)
            w.find_on_schema.connect(a.select)
            return w
        return factory
    for key, aid in zip(keys, ("data.switches", "data.slack", "data.sources", "data.taps")):
        app.register_window(key, data_specs.logic.TABLES[key].title, make(key))
        put(aid, lambda k=key: app.show_window(k))
    put("data.areas", lambda: mc.areas_window(app))
    put("data.area_tree", lambda: mc.area_tree(app))
    put("data.periods", lambda: mc.periods_window(app))
    put("data.trends", lambda: mc.trends_window(app))
    put("data.hourly", lambda: app.run("cat.load_curves"))
    put("data.line_sections", lambda: mc.sections_window(app))

    # Результаты
    for aid, key, title, fn in (("res.objects", "res_objects", "Результаты по объектам", mc.model_ops.objects_results),
                                ("res.losses", "res_losses", "Структура потерь мощности", mc.model_ops.losses_structure),
                                ("res.area_levels", "res_levels", "Уровни напряжений районов", mc.model_ops.area_levels),
                                ("res.area_flows", "res_flows", "Межрайонные перетоки мощности", mc.model_ops.area_flows)):
        put(aid, lambda k=key, t=title, f=fn: mc.report(app, k, t, lambda a: f(a.network, mc.ensure_pf(a))))

    # Фидеры
    put("feed.settings", lambda: mc.feeder_settings(app))
    put("feed.umin_umax", lambda: mc.feeder_umin_umax(app))
    put("feed.umax_umin", lambda: mc.feeder_umin_umax(app))
    put("feed.kt", lambda: mc.feeder_kt(app))
    put("feed.main_branches", lambda: mc.feeder_main_branches(app))
    put("feed.plots", lambda: mc.feeder_plots(app))

    # Замеры
    put("meas.date", lambda: mc.meas_date(app))
    put("meas.edit", lambda: mc.meas_edit(app))
    put("meas.apply", lambda: mc.meas_apply(app))
    put("meas.import", lambda: mc.meas_import(app))
    put("meas.export", lambda: mc.meas_export(app))
    put("meas.assign", lambda: mc.meas_assign(app))

    # Сервис
    put("svc.protocol", lambda: mc.protocol_window(app))
    put("svc.options", lambda: mc.options_dialog(app))
    put("svc.db_restore", lambda: mc.db_restore(app))
    put("svc.journal", lambda: mc.journal_window(app))
    put("svc.model_info", lambda: mc.report(app, "model_info", "Информация о модели",
                                            lambda a: mc.model_ops.model_info(a.network, a.path)))
    put("svc.renumber", lambda: mc.renumber_dialog(app))
    put("svc.anonymize", lambda: mc.anonymize_dialog(app))
    put("svc.check", lambda: mc.check_window(app))

    # Справочник
    put("cat.external", lambda: mc.toggle_external(app))
    put("cat.copy_selected", lambda: mc.copy_selected(app))
    put("cat.merge", lambda: mc.merge_catalogs(app))
    put("cat.update", lambda: mc.update_catalog(app))
    put("cat.clear", lambda: mc.clear_catalog(app))
    put("cat.import", lambda: mc.catalog_import(app))
    put("cat.export", lambda: mc.catalog_export(app))
    put("cat.open", lambda: mc.open_external(app))
    put("cat.save_as", lambda: mc.catalog_save_as(app))
    put("cat.xlsx_export", lambda: mc.catalog_xlsx_export(app))
    put("cat.xlsx_import", lambda: mc.catalog_xlsx_import(app))
    put("cat.xlsx_auto", lambda: mc.catalog_xlsx_auto(app))
    QTimer.singleShot(0, lambda: mc.catalog_xlsx_startup(app))  # после показа окна: сообщения в строке состояния

    # Справка
    put("help.manual", lambda: mc.help_window(app, "help_manual", "Справка", mc.manual_html(app)))
    put("help.norms", lambda: mc.help_window(app, "help_norms", "Нормативная документация", mc.norms_html()))
    put("help.changes", lambda: mc.help_window(app, "help_changes", "Изменения, заметки", mc.changes_html(app)))
