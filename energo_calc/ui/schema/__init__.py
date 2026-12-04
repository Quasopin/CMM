"""Графический редактор схемы. Подключение: SchemaEditor(net), сигналы element_selected, network_changed, note_requested."""

from .editor import SchemaEditor, SchemaView
from .coloring import MODES
from .scene import LAYERS, SchemaScene

__all__ = ["SchemaEditor", "SchemaScene", "SchemaView"]


def register(app):
    """Подключение к оболочке energo_calc.ui.shell, контракт в ui/README.md."""
    state = {}

    def editor():
        sub = app.show_window("scheme")
        return sub.widget() if sub else None

    def factory(app_):
        ed = SchemaEditor(app_.network, shortcuts=False)
        ed.set_notes(app_.database, app_.project_key)
        ed.set_result(app_.pf_result, show=False)
        state["ed"] = ed
        ed.destroyed.connect(lambda *_: state.pop("ed", None))

        def replaced():
            ed.set_network(app_.network)
            ed.set_notes(app_.database, app_.project_key)

        def selected(key):
            if key != ed.scene.selected_key():
                ed.select(key)

        def notes(key):
            app_.select(key)
            app_.action("svc.notes").trigger()

        app_.network_replaced.connect(replaced)
        app_.results_changed.connect(lambda: ed.set_result(app_.pf_result, show=False))
        app_.selection_changed.connect(selected)
        ed.element_selected.connect(app_.select)
        ed.network_changed.connect(app_.mark_modified)
        ed.note_requested.connect(notes)
        ed.act_edit.toggled.connect(lambda on: app_.action("scheme.edit_mode").setChecked(on))
        ed.act_results.toggled.connect(lambda on: app_.action("scheme.results").setChecked(on))
        ed.act_color.toggled.connect(lambda on: app_.action(f"scheme.color_{'voltage' if on else 'none'}").setChecked(True))
        for layer in LAYERS:  # состояние слоёв и раскраски из меню
            ed.scene.layers[layer] = app_.action(f"scheme.layer_{layer}").isChecked()
        mode = next((m for m in MODES if app_.action(f"scheme.color_{m}").isChecked()), "voltage")
        ed.act_color.blockSignals(True)
        ed.act_color.setChecked(mode == "voltage")
        ed.act_color.blockSignals(False)
        ed.scene.set_color_mode(mode)
        return ed

    def toggle(attr, action_id):
        ed = editor()
        if ed:
            a = getattr(ed, attr)
            if a.isChecked() != app.action(action_id).isChecked():
                a.trigger()

    app.register_window("scheme", "Схема", factory)
    app.set_handler("scheme.add_node", lambda: (ed := editor()) and ed.set_tool("bus"))
    app.set_handler("scheme.add_branch", lambda: (ed := editor()) and ed.open_connect())

    # команды Правки для активного окна схемы; в другом окне прежний обработчик
    def active_editor():
        sub = app.area.activeSubWindow()
        w = sub.widget() if sub else None
        return w if isinstance(w, SchemaEditor) else None

    for action_id, cmd in (("edit.undo", "undo"), ("edit.redo", "redo"), ("edit.delete", "delete"),
                           ("edit.change", "properties"), ("edit.copy", "copy"), ("edit.paste", "paste"),
                           ("edit.duplicate", "duplicate"), ("edit.select_all", "select_all"),
                           ("edit.frame", "frame"), ("edit.refresh", "escape"), ("edit.rotate_cw", "rotate_cw"),
                           ("edit.rotate_ccw", "rotate_ccw"), ("edit.flip_h", "flip_h"), ("edit.flip_v", "flip_v")):
        prev = app._handlers.get(action_id)

        def run(cmd=cmd, prev=prev):
            if ed := active_editor():
                ed.run_command(cmd)
            elif prev:
                prev()
        app.set_handler(action_id, run)
    app.set_handler("scheme.show_all", lambda: (ed := editor()) and ed.view.fit_all())
    app.set_handler("scheme.edit_mode", lambda: toggle("act_edit", "scheme.edit_mode"))
    app.set_handler("scheme.results", lambda: toggle("act_results", "scheme.results"))
    app.action("scheme.edit_mode").setChecked(True)

    # раскраска и слои
    from PySide6.QtGui import QActionGroup, QCursor
    from PySide6.QtWidgets import QMenu

    group = QActionGroup(app.window)

    def set_mode(mode):
        app.action(f"scheme.color_{mode}").setChecked(True)
        if ed := editor():
            ed.scene.set_color_mode(mode)
            ed.act_color.blockSignals(True)
            ed.act_color.setChecked(mode == "voltage")
            ed.act_color.blockSignals(False)

    for mode, text in MODES.items():
        a = app.add_action("scheme", f"scheme.color_{mode}", f"Раскраска {text.lower()}",
                           fn=lambda m=mode: set_mode(m), checkable=True)
        group.addAction(a)
    app.action("scheme.color_voltage").setChecked(True)

    def coloring_menu():
        m = QMenu(app.window)
        for mode in MODES:
            m.addAction(app.action(f"scheme.color_{mode}"))
        m.exec(QCursor.pos())

    app.set_handler("edit.coloring", coloring_menu)

    def set_layer(layer):
        if ed := editor():
            ed.scene.set_layer(layer, app.action(f"scheme.layer_{layer}").isChecked())

    for layer, text in LAYERS.items():
        a = app.add_action("scheme", f"scheme.layer_{layer}", f"Слой {text.lower()}",
                           fn=lambda l=layer: set_layer(l), checkable=True)
        a.setChecked(True)
