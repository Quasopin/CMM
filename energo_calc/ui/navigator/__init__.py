"""Дерево модели: прикреплённая слева панель с районами, классами напряжения, подсхемами, фидерами, выключателями.

Щелчок выделяет объект через app.select, двойной щелчок ещё и открывает схему.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDockWidget, QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from .tree import Node, build_tree

__all__ = ["Navigator", "Node", "build_tree", "register"]

KEY = Qt.UserRole


class Navigator(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.find = QLineEdit(placeholderText="Поиск по дереву")
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.addWidget(self.find)
        lay.addWidget(self.tree)
        self.find.textChanged.connect(self._filter)
        self.tree.itemClicked.connect(lambda it: self._go(it, False))
        self.tree.itemActivated.connect(lambda it: self._go(it, True))
        for sig in (app.network_replaced, app.network_changed):
            sig.connect(self.refresh)
        app.selection_changed.connect(self._mark)
        self.refresh()

    def feeders(self) -> dict:
        sub = self.app.subwindow("feeders")
        if sub is not None and hasattr(sub.widget(), "feeders"):
            return sub.widget().feeders
        return {int(k): v for k, v in (self.app.network.extra.get("feeders") or {}).items()}

    def refresh(self) -> None:
        opened = {self._path(it) for it in self._items() if it.isExpanded()}
        self.tree.clear()

        def add(parent, node: Node):
            it = QTreeWidgetItem(parent, [node.text])
            it.setData(0, KEY, node.key)
            for ch in node.children:
                add(it, ch)
            return it

        for root in build_tree(self.app.network, self.feeders()):
            add(self.tree, root)
        for it in self._items():
            it.setExpanded(self._path(it) in opened)
        self._filter(self.find.text())

    def _items(self):
        out, stack = [], [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop()
            out.append(it)
            stack += [it.child(i) for i in range(it.childCount())]
        return out

    @staticmethod
    def _path(it) -> str:
        parts = []
        while it is not None:
            parts.append(it.text(0).split(":")[0])
            it = it.parent()
        return "/".join(reversed(parts))

    def _filter(self, text: str) -> None:
        text = text.strip().lower()

        def walk(it) -> bool:
            kids = [walk(it.child(i)) for i in range(it.childCount())]
            show = not text or text in it.text(0).lower() or any(kids)
            it.setHidden(not show)
            if text and any(kids):
                it.setExpanded(True)
            return show

        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))

    def _go(self, it, open_scheme: bool) -> None:
        key = it.data(0, KEY)
        if not key:
            return
        if open_scheme:
            self.app.show_window("scheme")
        self.app.select(key)
        if open_scheme:  # повторное выделение центрирует схему
            self.app.selection_changed.emit(key)

    def _mark(self, key: str) -> None:
        for it in self._items():
            if key and it.data(0, KEY) == key and not it.isHidden():
                self.tree.blockSignals(True)
                self.tree.setCurrentItem(it)
                self.tree.blockSignals(False)
                return


def _pane_icon():
    """Значок области навигации в стиле Проводника: контур окна и отделённая левая панель со строками."""
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
    icon = QIcon()
    blue = QColor(30, 30, 30)
    for size in (16, 20, 24, 32, 48):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        k = size / 24
        pen = QPen(blue, 1.6 * k)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(2.5 * k, 4.5 * k, 19 * k, 15 * k), 3 * k, 3 * k)
        p.drawLine(QPointF(10 * k, 4.5 * k), QPointF(10 * k, 19.5 * k))
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        for y in (8.5, 12, 15.5):
            p.drawLine(QPointF(5 * k, y * k), QPointF(7.5 * k, y * k))
        p.end()
        icon.addPixmap(pm)
    return icon


def register(app) -> None:
    dock = QDockWidget("Дерево модели", app.window)
    dock.setObjectName("navigator")
    dock.setWidget(Navigator(app, dock))
    app.window.addDockWidget(Qt.LeftDockWidgetArea, dock)
    act = app.add_action("win", "win.navigator", "Дерево модели", "F12", checkable=True)
    act.setToolTip("Область навигации: скрыть или показать дерево модели, клавиша F12")
    act.setIcon(_pane_icon())
    shown = app.settings.value("navigator/visible", True, type=bool)
    act.setChecked(shown)
    dock.setVisible(shown)

    def toggled(on):
        act.setChecked(on)
        try:
            if app.window.isVisible() and not app.window.isMinimized():
                app.settings.setValue("navigator/visible", on)
        except RuntimeError:  # окно уже закрыто
            pass
    dock.visibilityChanged.connect(toggled)
    app.set_handler("win.navigator", lambda: dock.setVisible(act.isChecked()))
    # кнопка в начале панели инструментов
    from PySide6.QtWidgets import QToolBar
    bars = app.window.findChildren(QToolBar)
    if bars:
        first = bars[0].actions()[0] if bars[0].actions() else None
        bars[0].insertAction(first, act)
        bars[0].insertSeparator(first)
        btn = bars[0].widgetForAction(act)
        if btn is not None:  # только значок, как кнопка области навигации в Проводнике
            btn.setToolButtonStyle(Qt.ToolButtonIconOnly)
