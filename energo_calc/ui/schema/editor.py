"""Окно «Схема»: панель инструментов, холст с масштабом и строка состояния."""

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QAction, QActionGroup, QBrush, QGuiApplication, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (QGraphicsView, QHBoxLayout, QLabel, QMenu, QMessageBox, QToolBar, QVBoxLayout,
                               QWidget)

from energo_calc.core import Network, PowerFlowResult

from .. import theme
from .connect_menu import ConnectMenu
from .labels import LabelDialog
from .items import GRID, BranchItem, ortho_enabled, set_ortho
from .props import PropertiesDialog
from .scene import SchemaScene

ZOOM_MIN, ZOOM_MAX = 0.05, 3.0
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
        for tool, text, key in (("select", "Выбор", "Esc"), ("bus", "Узел", "Ctrl+Space"), ("line", "Линия", None),
                                ("trafo", "Трансформатор", None), ("switch", "Выключатель", None), ("gen", "Генератор", None),
                                ("load", "Нагрузка", None)):
            a = self._act(text, lambda _=False, t=tool: self.set_tool(t), key, True)
            self.tool_group.addAction(a)
            self.tool_actions[tool] = a  # на панели нет: элементы добавляются через окно «Подключить»
        self.tool_actions["select"].setChecked(True)
        self._act("Подключить", lambda: self.open_connect(), "Ins")
        tb.addSeparator()
        tb.addAction(self._act("Удалить", self.delete_selected, "Del"))
        tb.addAction(self._act("Нанести все узлы", self.place_all))
        tb.addAction(self._act("Показать всю схему", self.view.fit_all, "Alt+Z"))
        self.act_color = self._act("Цвет по Uном", self._toggle_color, None, True)
        self.act_color.setChecked(True)
        tb.addAction(self.act_color)
        self.act_ortho = self._act("Прямые углы", self._toggle_ortho, None, True,
                                   "Линии только по горизонтали и вертикали, без косых участков")
        self.act_ortho.setChecked(ortho_enabled())
        tb.addAction(self.act_ortho)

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
            dlg.apply()
            it.refresh_label()
            self.network_changed.emit()

    def set_label_hidden(self, key: str, hidden: bool) -> None:
        it = self.scene.items_by_key[key]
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
        """Клик по пустому месту схемы в режиме редактирования открывает «Подключить»."""
        if obj is self.view.viewport() and e.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease) \
                and e.button() == Qt.LeftButton:
            if e.type() == QEvent.MouseButtonPress:
                sel = self.scene.selected_key()
                self._press = (e.position(), sel if sel.startswith("bus:") else "", self.scene.tool)
            elif self._press is not None:
                start, bus_key, tool = self._press
                self._press = None
                moved = (e.position() - start).manhattanLength() > 4
                sp = self.view.mapToScene(e.position().toPoint())
                empty = not any(hasattr(it, "key") for it in self.scene.items(sp))
                if not moved and empty and self.scene.edit_mode and tool == "select":
                    gp = self.view.viewport().mapToGlobal(e.position().toPoint())
                    QTimer.singleShot(0, lambda: self.open_connect(gp, bus_key))
        return super().eventFilter(obj, e)

    def set_tool(self, tool: str) -> None:
        self.scene.cancel_tool()
        self.scene.tool = tool
        self.tool_actions[tool].setChecked(True)
        hints = {"bus": "Кликните первый и второй край узла", "line": "Кликните узел конца ветви",
                 "trafo": "Кликните узел конца трансформатора", "gen": "Кликните место генератора у выделенного узла",
                 "load": "Кликните место нагрузки у выделенного узла"}
        self.lbl_msg.setText(hints.get(tool, ""))
        self.view.setDragMode(QGraphicsView.RubberBandDrag if tool == "select" else QGraphicsView.NoDrag)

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

    def delete_selected(self) -> None:
        if not self.scene.edit_mode:
            return
        keys = [it.key for it in self.scene.selectedItems() if hasattr(it, "key")]
        if not keys:
            return
        ans = QMessageBox.question(self, "Удаление", f"Удалить из модели элементов: {len(keys)}? "
                                   "Связанные ветви и объекты узлов тоже удаляются.")
        if ans == QMessageBox.Yes:
            for k in keys:
                if any(k == f"{p}:{o.id}" for p, objs in (("bus", self.scene.net.buses),
                       ("branch", self.scene.net.branches), ("gen", self.scene.net.generators),
                       ("load", self.scene.net.loads)) for o in objs):
                    self.scene.delete(k)

    def edit_properties(self, key: str) -> None:
        it = self.scene.items_by_key.get(key)
        if it is None:
            return
        dlg = PropertiesDialog(it.obj, self)
        if not self.scene.edit_mode:
            for name, w in dlg.editors.items():
                w.setEnabled(name == "in_service")
        if dlg.exec():
            dlg.apply()
            self.scene.rebuild()
            self.scene.select_key(key)
            self.network_changed.emit()

    def _context_menu(self, pos) -> None:
        sp = self.view.mapToScene(pos)
        # правый клик по надписи относится к её элементу
        key = next((it.key if hasattr(it, "key") else it.owner.key for it in self.scene.items(sp)
                    if hasattr(it, "key") or hasattr(it, "owner")), "")
        if key and not self.scene.items_by_key[key].isSelected():
            self.scene.select_key(key)
        m = QMenu(self)
        edit = self.scene.edit_mode
        if key:
            m.addAction("Свойства", lambda: self.edit_properties(key))
            m.addAction("Заметки", lambda: self.note_requested.emit(key))
            it = self.scene.items_by_key[key]
            m.addAction("Надпись...", lambda: self.edit_label(key))
            hidden = (it.lay.get("label") or {}).get("hidden", False)
            m.addAction("Показать надпись" if hidden else "Скрыть надпись", lambda: self.set_label_hidden(key, not hidden))
            obj = self.scene.items_by_key[key].obj
            if hasattr(obj, "in_service"):
                m.addAction("Отключить" if obj.in_service else "Включить", lambda: self.scene.toggle(key))
            if key.startswith("bus:") and edit:
                m.addSeparator()
                m.addAction("Подключить...", lambda: self.open_connect())
            if edit:
                m.addSeparator()
                if isinstance(self.scene.items_by_key[key], BranchItem):
                    m.addAction("Добавить излом", lambda: self._add_bend(key, sp))
                    m.addAction("Убрать изломы", lambda: self._clear_bends(key))
                m.addAction("Убрать со схемы", lambda: self.scene.unplace(key))
                m.addAction("Удалить", self.delete_selected)
        elif edit:
            m.addAction("Подключить...", lambda: self.open_connect(self.view.mapToGlobal(pos)))
            m.addAction("Нанести все узлы", self.place_all)
        m.addSeparator()
        m.addAction("Показать всю схему", self.view.fit_all)
        m.exec(self.view.mapToGlobal(pos))

    def _add_bend(self, key: str, p: QPointF) -> None:
        it = self.scene.items_by_key[key]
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
        self.scene.items_by_key[key].lay["points"] = []
        self.scene._changed(key)
