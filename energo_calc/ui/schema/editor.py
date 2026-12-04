"""Окно «Схема»: панель инструментов, холст с масштабом и строка состояния."""

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QAction, QActionGroup, QBrush, QCursor, QGuiApplication, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (QGraphicsView, QHBoxLayout, QLabel, QMenu, QMessageBox, QToolBar, QToolButton,
                               QVBoxLayout, QWidget)

from energo_calc.core import Network, PowerFlowResult

from .. import theme
from .connect_menu import ITEMS as CONNECT_ITEMS, ConnectMenu
from .labels import RESULT_VIEWS, TEXT_LAYERS, LabelDialog
from .items import GRID, BranchItem, ortho_enabled, set_ortho
from .props import PropertiesDialog
from .scene import SchemaScene

ZOOM_MIN, ZOOM_MAX = 0.05, 3.0

# горячие клавиши окна схемы: клавиша → команда редактора. Буквы по месту клавиши, при русской раскладке тоже.
HOTKEYS = {
    "R": "rotate_cw", "Shift+R": "rotate_ccw", "H": "flip_h", "V": "flip_v",
    "Del": "delete", "Ins": "connect", "Esc": "escape",
    "Ctrl+Z": "undo", "Ctrl+Y": "redo", "Ctrl+Shift+Z": "redo",
    "Ctrl+C": "copy", "Ctrl+V": "paste", "Ctrl+D": "duplicate", "Ctrl+A": "select_all", "Ctrl+E": "properties",
    "Ctrl+R": "rotate_cw", "Ctrl+=": "zoom_in", "Ctrl++": "zoom_in", "Ctrl+-": "zoom_out", "Alt+Z": "fit",
    "Ctrl+Space": "add_bus",
}
# подписи клавиш для меню
KEY_HINT = {cmd: key for key, cmd in reversed(list(HOTKEYS.items()))}
_clipboard: dict = {}  # общий буфер фрагмента для всех окон схемы


def key_name(e) -> str:
    """Клавиша события как в HOTKEYS: модификаторы и латинская буква по месту клавиши."""
    k = e.key()
    vk = e.nativeVirtualKey()
    names = {Qt.Key_Delete: "Del", Qt.Key_Insert: "Ins", Qt.Key_Escape: "Esc", Qt.Key_Space: "Space",
             Qt.Key_Plus: "+", Qt.Key_Equal: "=", Qt.Key_Minus: "-"}
    if k in names:
        base = names[k]
    elif 65 <= vk <= 90:  # Windows: код клавиши латинской буквы независимо от раскладки
        base = chr(vk)
    elif Qt.Key_A <= k <= Qt.Key_Z:
        base = chr(k)
    else:
        base = e.text().upper() if e.text().isprintable() else ""
    m = e.modifiers()
    mods = "".join(n + "+" for flag, n in ((Qt.ControlModifier, "Ctrl"), (Qt.AltModifier, "Alt"),
                                          (Qt.ShiftModifier, "Shift")) if m & flag)
    if base == "+" and mods.endswith("Shift+"):  # Ctrl+Shift+= на основной клавиатуре
        mods = mods[:-6]
    return mods + base if base else ""
ZOOM_ANIM_MS = 120  # длительность плавного масштаба колесом, мс
STATUS_HEIGHT = 18  # высота строки состояния под схемой, пикселей


class SchemaView(QGraphicsView):
    zoom_changed = Signal(float)
    cursor_moved = Signal(QPointF)

    def __init__(self, scene, parent=None):
        super().__init__(scene, parent)
        self._use_gpu()
        # вся картинка перерисовывается целиком за кадр: без рваных следов при прокрутке и переносе
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setMouseTracking(True)
        self.zoom = 1.0
        # плавный масштаб: колесо задаёт цель, анимация доводит до неё кадрами по 60 Гц
        self._zoom_target = 1.0
        self._zoom_anim = QVariantAnimation(self)
        self._zoom_anim.setDuration(ZOOM_ANIM_MS)
        self._zoom_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._zoom_anim.valueChanged.connect(lambda v: self.set_zoom(float(v)))

    def _use_gpu(self) -> None:
        """Рисование видеокартой с вертикальной синхронизацией, 60 кадров в секунду; без OpenGL обычный режим."""
        if QGuiApplication.platformName() in ("offscreen", "minimal"):
            return
        try:
            from PySide6.QtGui import QSurfaceFormat
            from PySide6.QtOpenGLWidgets import QOpenGLWidget
        except ImportError:
            return
        fmt = QSurfaceFormat()
        fmt.setSamples(4)
        fmt.setSwapInterval(1)
        gl = QOpenGLWidget()
        gl.setFormat(fmt)
        self.setViewport(gl)

    def set_zoom(self, z: float) -> None:
        z = min(max(z, ZOOM_MIN), ZOOM_MAX)
        self.scale(z / self.zoom, z / self.zoom)
        self.zoom = z
        self.zoom_changed.emit(z)

    def wheelEvent(self, e):
        if self._zoom_anim.state() != QVariantAnimation.Running:
            self._zoom_target = self.zoom
        k = 1.15 ** (e.angleDelta().y() / 120)
        self._zoom_target = min(max(self._zoom_target * k, ZOOM_MIN), ZOOM_MAX)
        self._zoom_anim.stop()
        self._zoom_anim.setStartValue(self.zoom)
        self._zoom_anim.setEndValue(self._zoom_target)
        self._zoom_anim.start()

    def fit_all(self) -> None:
        rect = self.scene().itemsBoundingRect()
        if rect.isEmpty():
            return
        self.fitInView(rect.adjusted(-40, -40, 40, 40), Qt.KeepAspectRatio)
        self.zoom = min(max(self.transform().m11(), ZOOM_MIN), ZOOM_MAX)
        self.set_zoom(self.zoom)

    def mouseMoveEvent(self, e):
        self.cursor_moved.emit(self.mapToScene(e.position().toPoint()))
        super().mouseMoveEvent(e)

    def event(self, e):
        # клавиши схемы важнее одноимённых пунктов главного меню, пока фокус на схеме
        if e.type() == QEvent.ShortcutOverride and key_name(e) in HOTKEYS:
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        ed = self.parent()
        if isinstance(ed, SchemaEditor) and ed.run_command(HOTKEYS.get(key_name(e), "")):
            e.accept()
            return
        super().keyPressEvent(e)

    def drawBackground(self, painter, rect):
        painter.fillRect(rect, theme.canvas())
        if self.zoom < 0.5:
            return
        # сетка точек одной заливкой плиткой: быстро при любом масштабе, кадр не тормозит
        painter.fillRect(rect, self._grid_brush())

    def _grid_brush(self) -> QBrush:
        key = (theme.current(), GRID)
        if getattr(self, "_grid_key", None) != key:
            step = int(GRID * 2)
            pm = QPixmap(step, step)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setPen(theme.color("lightgray"))
            p.drawPoint(0, 0)
            p.end()
            self._grid_key, self._grid = key, QBrush(pm)
        return self._grid


class SchemaEditor(QWidget):
    """Независимый виджет редактора схемы.

    Вход: set_network, set_result, set_notes, select. Выход: сигналы element_selected,
    network_changed, note_requested. Ключи элементов как у заметок: bus:3, branch:7, gen:2, load:5.
    """

    element_selected = Signal(str)
    network_changed = Signal()
    note_requested = Signal(str)

    def __init__(self, net: Network | None = None, parent=None, shortcuts: bool = True):
        super().__init__(parent)
        self.setWindowTitle("Схема")
        self.setProperty("window_kind", "scheme")
        self._shortcuts = shortcuts  # False, когда клавиши даёт главное окно
        self.scene = SchemaScene(net, self)
        self.view = SchemaView(self.scene, self)
        self.db = None
        self.project = ""
        self._build_toolbar()
        self.lbl_xy, self.lbl_zoom, self.lbl_mode, self.lbl_msg = QLabel(), QLabel(), QLabel(), QLabel()
        # строка состояния: низкая полоса в одну строку мелкого шрифта
        bar = QWidget()
        bar.setFixedHeight(STATUS_HEIGHT)
        status = QHBoxLayout(bar)
        status.setContentsMargins(4, 0, 4, 0)
        status.setSpacing(12)
        small = bar.font()
        small.setPointSizeF(max(small.pointSizeF() - 1, 7))
        for w in (self.lbl_xy, self.lbl_zoom, self.lbl_mode, self.lbl_msg):
            w.setFont(small)
            status.addWidget(w)
        status.addStretch()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.toolbar)
        lay.addWidget(self.view)
        lay.addWidget(bar)
        self.view.zoom_changed.connect(lambda z: self.lbl_zoom.setText(f"Масштаб {z * 100:.0f}%"))
        self.view.cursor_moved.connect(lambda p: self.lbl_xy.setText(f"X {p.x() / GRID:.0f}  Y {p.y() / GRID:.0f}"))
        self.scene.message.connect(self.lbl_msg.setText)
        self.scene.element_selected.connect(self.element_selected)
        self.scene.network_changed.connect(self._on_changed)
        self.scene.note_requested.connect(self.note_requested)
        self.scene.properties_requested.connect(self.edit_properties)
        self.scene.tool_finished.connect(self._tool_finished)
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._context_menu)
        self._press = None
        self.view.viewport().installEventFilter(self)
        self.view.set_zoom(1.0)
        self._update_mode()

    # панель
    def _act(self, text, slot, key=None, checkable=False, tip=None):
        a = QAction(text, self)
        a.setCheckable(checkable)
        if key and self._shortcuts:
            a.setShortcut(QKeySequence(key))
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        a.setToolTip(tip or text)
        a.triggered.connect(slot)
        self.addAction(a)
        return a

    def _build_toolbar(self) -> None:
        tb = self.toolbar = QToolBar("Схема", self)
        self.act_edit = self._act("Редактирование", self._toggle_edit, "Alt+D", True)
        self.act_edit.setChecked(True)  # на панель не выносится: режим включает карандаш главного окна
        self.act_results = self._act("!", self._toggle_results, "F5", True, "Показать результаты расчёта на схеме")
        tb.addAction(self.act_results)
        self.tool_group = QActionGroup(self)
        self.tool_actions = {}
        for tool, text, key in (("select", "Выбор", None), *((t, n, None) for t, n, _k in CONNECT_ITEMS)):
            a = self._act(text, lambda _=False, t=tool: self.set_tool(t), key, True)
            self.tool_group.addAction(a)
            self.tool_actions[tool] = a  # на панели нет: элементы добавляются через окно «Подключить»
        self.tool_actions["select"].setChecked(True)
        tb.addSeparator()
        tb.addAction(self._act("Удалить", self.delete_selected, None, tip="Удалить выделенное  Del"))
        tb.addAction(self._act("Нанести все узлы", self.place_all))
        tb.addAction(self._act("Укоротить шины", self.fit_buses, None,
                               tip="Укоротить шины по присоединениям, с краю одна свободная клетка"))
        tb.addAction(self._act("Показать всю схему", self.view.fit_all, None, tip="Показать всю схему  Alt+Z"))
        self.act_color = self._act("Цвет по Uном", self._toggle_color, None, True)
        self.act_color.setChecked(True)
        tb.addAction(self.act_color)
        self.act_ortho = self._act("Прямые углы", self._toggle_ortho, None, True,
                                   "Линии только по горизонтали и вертикали, без косых участков")
        self.act_ortho.setChecked(ortho_enabled())
        tb.addAction(self.act_ortho)
        tb.addSeparator()
        tb.addWidget(self._text_layers_button())

    def _text_layers_button(self) -> QToolButton:
        """Кнопка «Текст»: слои подписей, каждый параметр включается и выключается на всей схеме."""
        b = QToolButton(self)
        b.setText("Текст")
        b.setToolTip("Слои текста: номер узла, название, напряжение, параметры ветвей и объектов, результаты")
        b.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(b)
        self.text_layer_actions = {}
        group = None
        for name, text in TEXT_LAYERS.items():
            kind = name.partition(".")[0]
            if group is not None and kind != group:
                m.addSeparator()
            group = kind
            a = m.addAction(text)
            a.setCheckable(True)
            a.setChecked(self.scene.text_layers.get(name, True))
            a.toggled.connect(lambda on, n=name: self.scene.set_text_layer(n, on))
            self.text_layer_actions[name] = a
        m.addSeparator()
        views = QActionGroup(m)
        self.result_view_actions = {}
        for view, text in RESULT_VIEWS.items():
            a = m.addAction(text)
            a.setCheckable(True)
            a.setChecked(self.scene.result_view == view)
            a.triggered.connect(lambda _=False, v=view: self.scene.set_result_view(v))
            views.addAction(a)
            self.result_view_actions[view] = a
        m.addSeparator()
        m.addAction("Раздвинуть надписи", lambda: self.lbl_msg.setText(
            f"Сдвинуто надписей: {self.scene.declutter_labels()}"))
        b.setMenu(m)
        self.text_menu = m
        return b

    # публичный интерфейс
    def set_network(self, net: Network) -> None:
        self.scene.set_network(net)
        self._reload_notes()
        self.view.fit_all()

    def network(self) -> Network:
        return self.scene.net

    def edit_label(self, key: str) -> None:
        """Окно «Надпись»: положение относительно элемента, параметры, свой текст, показать или скрыть."""
        it = self.scene.items_by_key[key]
        dlg = LabelDialog(it, self)
        if dlg.exec():
            self.scene.push_undo()
            dlg.apply()
            it.refresh_label()
            self.network_changed.emit()

    def set_label_hidden(self, key: str, hidden: bool) -> None:
        it = self.scene.items_by_key[key]
        self.scene.push_undo()
        it.lay.setdefault("label", {})["hidden"] = hidden
        it.refresh_label()
        self.network_changed.emit()

    def set_result(self, result: PowerFlowResult | None, show: bool = True) -> None:
        self.scene.result = result
        if result is not None and show:
            self.act_results.setChecked(True)
        self._toggle_results()

    def set_notes(self, db, project: str) -> None:
        """db — energo_calc.db.Database; значки берутся из objects_with_notes."""
        self.db, self.project = db, project
        self._reload_notes()

    def refresh_notes(self) -> None:
        self._reload_notes()

    def select(self, key: str) -> None:
        self.scene.select_key(key)
        if it := self.scene.items_by_key.get(key):
            self.view.centerOn(it)

    def open_connect(self, global_pos=None, bus_key: str = "") -> None:
        """Окно «Подключить»: выбор элемента для добавления от выделенного узла."""
        bus_key = bus_key or (self.scene.selected_key() if self.scene.selected_key().startswith("bus:") else "")
        self.scene.cancel_tool()
        if not self.scene.edit_mode:
            self.lbl_msg.setText("Включите режим редактирования")
            return
        dlg = ConnectMenu(bool(bus_key), self)
        if global_pos is not None:
            dlg.move(global_pos)

        def pick(tool: str) -> None:
            if bus_key:
                self.scene.select_key(bus_key)
            self.set_tool(tool)

        dlg.chosen.connect(pick)
        dlg.exec()

    def eventFilter(self, obj, e):
        """Клик по пустому месту схемы без выделения открывает «Подключить»; при выделении клик его снимает.
        Правая кнопка во время вставки элемента отменяет вставку."""
        if obj is self.view.viewport() and e.type() == QEvent.MouseButtonPress and e.button() == Qt.RightButton \
                and self.scene.tool != "select":
            self.run_command("escape")
            return True
        if obj is self.view.viewport() and e.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease) \
                and e.button() == Qt.LeftButton:
            if e.type() == QEvent.MouseButtonPress:
                self._press = (e.position(), bool(self.scene.selectedItems()), self.scene.tool, e.modifiers())
            elif self._press is not None:
                start, had_sel, tool, mods = self._press
                self._press = None
                moved = (e.position() - start).manhattanLength() > 4
                sp = self.view.mapToScene(e.position().toPoint())
                empty = not any(hasattr(it, "key") or hasattr(it, "owner") for it in self.scene.items(sp))
                if not moved and empty and not had_sel and not mods and self.scene.edit_mode and tool == "select":
                    gp = self.view.viewport().mapToGlobal(e.position().toPoint())
                    QTimer.singleShot(0, lambda: self.open_connect(gp))
        return super().eventFilter(obj, e)

    def set_tool(self, tool: str) -> None:
        """Инструмент вставки: после постановки элемента редактор сам возвращается в выбор; Esc и правая кнопка отменяют."""
        if tool != "select" and not self.scene.edit_mode:
            self.lbl_msg.setText("Включите режим редактирования")
            return
        hint = self.scene.start_tool(tool)
        self.tool_actions[tool].setChecked(True)
        if tool != "select":
            hint += ".  Esc или правая кнопка — отмена"
        self.lbl_msg.setText(hint)
        self.view.setDragMode(QGraphicsView.RubberBandDrag if tool == "select" else QGraphicsView.NoDrag)
        self.view.viewport().setCursor(Qt.ArrowCursor if tool == "select" else Qt.CrossCursor)
        self.view.setFocus()

    def _tool_finished(self) -> None:
        self.tool_actions["select"].setChecked(True)
        self.view.setDragMode(QGraphicsView.RubberBandDrag)
        self.view.viewport().setCursor(Qt.ArrowCursor)

    # команды клавиш и меню
    def run_command(self, cmd: str) -> bool:
        """Выполнить команду из HOTKEYS. Возвращает False, если такой команды нет."""
        sc, edit = self.scene, self.scene.edit_mode
        if not cmd:
            return False
        if cmd == "escape":
            if sc.cancel_tool():
                self._tool_finished()
                self.lbl_msg.setText("Вставка отменена")
            else:
                sc.clearSelection()
                sc.refresh()
            return True
        if cmd in ("rotate_cw", "rotate_ccw", "flip_h", "flip_v"):
            if edit and sc.transform_selection({"rotate_cw": "rot_cw", "rotate_ccw": "rot_ccw"}.get(cmd, cmd)):
                self.lbl_msg.setText({"rotate_cw": "Повёрнуто по часовой", "rotate_ccw": "Повёрнуто против часовой",
                                      "flip_h": "Отражено по горизонтали", "flip_v": "Отражено по вертикали"}[cmd])
            elif edit:
                self.lbl_msg.setText("Выделите узел, объект или группу")
            return True
        actions = {
            "delete": self.delete_selected, "connect": lambda: self.open_connect(),
            "undo": self.undo, "redo": self.redo, "copy": self.copy_selected, "paste": self.paste,
            "duplicate": self.duplicate, "select_all": self.scene.select_all, "properties": self.edit_selected,
            "frame": lambda: self.set_tool("select"), "zoom_in": lambda: self.view.set_zoom(self.view.zoom * 1.25),
            "zoom_out": lambda: self.view.set_zoom(self.view.zoom / 1.25), "fit": self.view.fit_all,
            "add_bus": lambda: self.set_tool("bus"),
        }
        fn = actions.get(cmd)
        if fn is None:
            return False
        fn()
        return True

    def undo(self) -> None:
        if not self.scene.edit_mode:
            return
        self.lbl_msg.setText("Отменено" if self.scene.undo() else "Нечего отменять")

    def redo(self) -> None:
        if not self.scene.edit_mode:
            return
        self.lbl_msg.setText("Повторено" if self.scene.redo() else "Нечего повторять")

    def copy_selected(self) -> None:
        frag = self.scene.copy_selection()
        if frag is None:
            self.lbl_msg.setText("Выделите узлы: копируются узлы, их объекты и ветви между ними")
            return
        _clipboard["frag"] = frag
        self.lbl_msg.setText(f"Скопировано узлов: {len(frag['buses'])}, ветвей: {len(frag['branches'])}")

    def paste(self) -> None:
        if not self.scene.edit_mode or not _clipboard.get("frag"):
            return
        pos = self.view.mapFromGlobal(QCursor.pos())
        at = self.view.mapToScene(pos) if self.view.viewport().rect().contains(pos) else None
        keys = self.scene.paste(_clipboard["frag"], at)
        self.lbl_msg.setText(f"Вставлено узлов: {len(keys)}")

    def duplicate(self) -> None:
        if not self.scene.edit_mode:
            return
        frag = self.scene.copy_selection()
        if frag is None:
            self.lbl_msg.setText("Выделите узлы для копии")
            return
        keys = self.scene.paste(frag)
        self.lbl_msg.setText(f"Копия рядом, узлов: {len(keys)}")

    def edit_selected(self) -> None:
        if key := self.scene.selected_key():
            self.edit_properties(key)

    # действия
    def _reload_notes(self) -> None:
        self.scene.notes = self.db.objects_with_notes(self.project) if self.db else {}
        self.scene.refresh()

    def _on_changed(self) -> None:
        self.tool_actions[self.scene.tool].setChecked(True)
        self.scene.refresh()
        self.network_changed.emit()

    def _toggle_edit(self) -> None:
        self.scene.edit_mode = self.act_edit.isChecked()
        self.scene.apply_mode()
        if not self.scene.edit_mode:
            self.set_tool("select")
        self._update_mode()

    def _update_mode(self) -> None:
        self.lbl_mode.setText("Редактирование" if self.scene.edit_mode else "Просмотр")
        for t, a in self.tool_actions.items():
            a.setEnabled(self.scene.edit_mode or t == "select")

    def _toggle_color(self) -> None:
        self.scene.color_by_voltage = self.act_color.isChecked()
        self.scene.refresh()

    def _toggle_ortho(self) -> None:
        set_ortho(self.act_ortho.isChecked())
        self.scene.rebuild()

    def _toggle_results(self) -> None:
        self.scene.show_results = self.act_results.isChecked()
        if self.scene.show_results and self.scene.result is None:
            self.lbl_msg.setText("Нет результатов расчёта, показаны исходные данные")
        self.scene.refresh()

    def place_all(self) -> None:
        n = self.scene.place_all()
        self.lbl_msg.setText(f"Нанесено узлов: {n}")
        self.view.fit_all()

    def fit_buses(self) -> None:
        if self.scene.edit_mode:
            self.lbl_msg.setText(f"Укорочено шин: {self.scene.fit_all_buses()}")

    def delete_selected(self) -> None:
        if not self.scene.edit_mode:
            return
        keys = [it.key for it in self.scene.selectedItems() if hasattr(it, "key")]
        from .extras import FreeText, delete_texts
        notes = [it for it in self.scene.selectedItems() if isinstance(it, FreeText)]
        if notes and not keys:
            self.lbl_msg.setText(f"Удалено заметок: {delete_texts(self.scene, notes)}.  Ctrl+Z — вернуть")
            return
        if not keys:
            return
        ans = QMessageBox.question(self, "Удаление", f"Удалить из модели элементов: {len(keys)}? "
                                   "Связанные ветви и объекты узлов тоже удаляются.")
        if ans == QMessageBox.Yes:
            n = self.scene.delete_keys(keys)
            self.lbl_msg.setText(f"Удалено элементов: {n}.  Ctrl+Z — вернуть")

    def edit_properties(self, key: str) -> None:
        it = self.scene.items_by_key.get(key)
        if it is None:
            return
        dlg = PropertiesDialog(it.obj, self)
        if not self.scene.edit_mode:
            for name, w in dlg.editors.items():
                w.setEnabled(name == "in_service")
        if dlg.exec():
            self.scene.push_undo()
            dlg.apply()
            self.scene.rebuild()
            self.scene.select_key(key)
            self.network_changed.emit()

    def _menu_act(self, m: QMenu, text: str, fn, cmd: str = "") -> QAction:
        """Пункт меню с подсказкой клавиши справа."""
        key = KEY_HINT.get(cmd, cmd if cmd and not cmd.isidentifier() else "")
        return m.addAction(f"{text}\t{key}" if key else text, fn)

    def _context_menu(self, pos) -> None:
        if self.scene.tool != "select":  # правая кнопка во время вставки только отменяет её
            self.run_command("escape")
            return
        sp = self.view.mapToScene(pos)
        # правый клик по надписи относится к её элементу
        key = next((it.key if hasattr(it, "key") else it.owner.key for it in self.scene.items(sp)
                    if hasattr(it, "key") or hasattr(it, "owner")), "")
        if key and not self.scene.items_by_key[key].isSelected():
            self.scene.select_key(key)
        m = QMenu(self)
        edit = self.scene.edit_mode
        a = self._menu_act
        if key:
            a(m, "Свойства", lambda: self.edit_properties(key), "properties")
            m.addAction("Заметки", lambda: self.note_requested.emit(key))
            it = self.scene.items_by_key[key]
            m.addAction("Надпись...", lambda: self.edit_label(key))
            hidden = (it.lay.get("label") or {}).get("hidden", False)
            m.addAction("Показать надпись" if hidden else "Скрыть надпись", lambda: self.set_label_hidden(key, not hidden))
            obj = self.scene.items_by_key[key].obj
            if hasattr(obj, "in_service"):
                m.addAction("Отключить" if obj.in_service else "Включить", lambda: self.scene.toggle(key))
            if edit:
                m.addSeparator()
                if key.startswith("bus:"):
                    a(m, "Подключить...", lambda: self.open_connect(), "connect")
                a(m, "Повернуть по часовой", lambda: self.run_command("rotate_cw"), "rotate_cw")
                a(m, "Повернуть против часовой", lambda: self.run_command("rotate_ccw"), "rotate_ccw")
                a(m, "Отразить по горизонтали", lambda: self.run_command("flip_h"), "flip_h")
                a(m, "Отразить по вертикали", lambda: self.run_command("flip_v"), "flip_v")
                m.addSeparator()
                a(m, "Копировать", self.copy_selected, "copy")
                a(m, "Дублировать", self.duplicate, "duplicate")
                if isinstance(self.scene.items_by_key[key], BranchItem):
                    m.addAction("Добавить излом", lambda: self._add_bend(key, sp))
                    m.addAction("Убрать изломы", lambda: self._clear_bends(key))
                m.addAction("Убрать со схемы", lambda: self.scene.unplace(key))
                a(m, "Удалить", self.delete_selected, "delete")
        elif edit:
            a(m, "Подключить...", lambda: self.open_connect(self.view.mapToGlobal(pos)), "connect")
            a(m, "Добавить узел", lambda: self.set_tool("bus"), "add_bus")
            if _clipboard.get("frag"):
                a(m, "Вставить", lambda: (self.scene.paste(_clipboard["frag"], sp)), "paste")
            m.addAction("Нанести все узлы", self.place_all)
        if edit:
            m.addSeparator()
            a(m, "Отменить", self.undo, "undo").setEnabled(bool(self.scene.history.undo_stack))
            a(m, "Повторить", self.redo, "redo").setEnabled(bool(self.scene.history.redo_stack))
        m.addSeparator()
        a(m, "Выделить всё", self.scene.select_all, "select_all")
        a(m, "Показать всю схему", self.view.fit_all, "fit")
        m.addAction("Отмена вставки\tEsc, правая кнопка").setEnabled(False)
        m.exec(self.view.mapToGlobal(pos))

    def _add_bend(self, key: str, p: QPointF) -> None:
        it = self.scene.items_by_key[key]
        self.scene.push_undo()
        pts = it.lay.setdefault("points", [])
        # вставка излома в ближайший сегмент
        best, idx = None, len(pts)
        full = it._pts
        for i, (a, b) in enumerate(zip(full, full[1:])):
            d = abs((b - a).x() * (a - p).y() - (a - p).x() * (b - a).y())
            if best is None or d < best:
                best, idx = d, i
        pts.insert(idx, [round(p.x() / GRID), round(p.y() / GRID)])
        self.scene._changed(key)

    def _clear_bends(self, key: str) -> None:
        self.scene.push_undo()
        self.scene.items_by_key[key].lay["points"] = []
        self.scene._changed(key)
