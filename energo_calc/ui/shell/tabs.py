"""Окна программы во вкладках: две панели вкладок в разделителе вместо MDI.

TabArea повторяет нужную блокам часть прежнего API области окон: addSubWindow, activeSubWindow,
setActiveSubWindow, subWindowList, closeAllSubWindows, сигнал subWindowActivated. Окно блока
лежит в TabPage, у которой есть widget(), show(), close(), как у прежнего подокна.
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QApplication, QMenu, QSplitter, QTabWidget, QVBoxLayout, QWidget


class TabPage(QWidget):
    """Вкладка с окном блока. Свойства window_key и window_kind блоки ставят как раньше."""

    def __init__(self, widget: QWidget, area: "TabArea"):
        super().__init__()
        self._widget = widget
        self._area = area
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(widget)
        widget.windowTitleChanged.connect(self._area._retitle)

    def widget(self) -> QWidget:
        return self._widget

    def windowTitle(self) -> str:
        return self._widget.windowTitle()

    def show(self) -> None:
        super().show()
        self._area.setActiveSubWindow(self)

    def close(self) -> bool:
        """Закрыть вкладку, если окно согласно закрыться."""
        if not self._widget.close():
            return False
        self._area._remove(self)
        self.deleteLater()
        return True

    # у вкладки нет размеров окна: прежние вызовы ничего не делают
    def showNormal(self) -> None:
        self._area.setActiveSubWindow(self)

    def showMinimized(self) -> None:
        pass

    def isMaximized(self) -> bool:
        return False


class TabArea(QSplitter):
    """Основная панель вкладок и вторая, которая появляется для раскладок рядом и снизу."""

    subWindowActivated = Signal(object)

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(4)
        self.panes = [self._make_pane(), self._make_pane()]
        for p in self.panes:
            self.addWidget(p)
        self.panes[1].hide()
        self._active = self.panes[0]
        self._last: TabPage | None = None
        QApplication.instance().focusChanged.connect(self._on_focus)

    def _make_pane(self) -> QTabWidget:
        t = QTabWidget()
        t.setDocumentMode(True)
        t.setTabsClosable(True)
        t.setMovable(True)
        t.setElideMode(Qt.ElideRight)
        t.tabCloseRequested.connect(lambda i, t=t: t.widget(i).close())
        t.currentChanged.connect(lambda *_, t=t: self._on_current(t))
        bar = t.tabBar()
        bar.setContextMenuPolicy(Qt.CustomContextMenu)
        bar.customContextMenuRequested.connect(lambda pos, t=t: self._tab_menu(t, pos))
        return t

    # --- API прежней области окон
    def addSubWindow(self, widget: QWidget, pane: int = 0) -> TabPage:
        page = TabPage(widget, self)
        t = self.panes[pane]
        t.addTab(page, widget.windowTitle())
        t.setTabToolTip(t.indexOf(page), widget.windowTitle())
        self._sync()
        return page

    def subWindowList(self) -> list[TabPage]:
        return [p.widget(i) for p in self.panes for i in range(p.count())]

    def activeSubWindow(self) -> TabPage | None:
        page = self._active.currentWidget()
        if page is None:
            for p in self.panes:
                if p.currentWidget() is not None:
                    return p.currentWidget()
        return page

    def setActiveSubWindow(self, page: TabPage | None) -> None:
        if page is None:
            return
        pane = self.pane_of(page)
        if pane is None:
            return
        self._active = pane
        pane.setCurrentWidget(page)
        self._emit()

    def closeAllSubWindows(self) -> None:
        for page in self.subWindowList():
            page.close()

    def cascadeSubWindows(self) -> None:
        """Все вкладки в одну панель."""
        side = self.panes[1]
        for page in [side.widget(i) for i in range(side.count())]:
            self.move_to(page, 0)

    def tileSubWindows(self) -> None:
        """Вкладки поровну в две панели рядом."""
        self.setOrientation(Qt.Horizontal)
        for i, page in enumerate(self.subWindowList()):
            self.move_to(page, i % 2)
        self.set_ratio(.5)

    # --- панели
    def pane_of(self, page: QWidget) -> QTabWidget | None:
        for p in self.panes:
            if p.indexOf(page) >= 0:
                return p
        return None

    def move_to(self, page: TabPage, pane: int) -> None:
        src, dst = self.pane_of(page), self.panes[pane]
        if src is None or src is dst:
            return
        src.removeTab(src.indexOf(page))
        dst.addTab(page, page.windowTitle())
        dst.setTabToolTip(dst.indexOf(page), page.windowTitle())
        self._sync()

    def set_ratio(self, first: float) -> None:
        total = max(self.width() if self.orientation() == Qt.Horizontal else self.height(), 2)
        a = int(total * min(max(first, .1), .9))
        self.setSizes([a, total - a])

    def _sync(self) -> None:
        """Вторая панель видна, только пока в ней есть вкладки."""
        side = self.panes[1]
        side.setVisible(side.count() > 0)
        if side.count() == 0 and self._active is side:
            self._active = self.panes[0]

    def _remove(self, page: TabPage) -> None:
        pane = self.pane_of(page)
        if pane is not None:
            pane.removeTab(pane.indexOf(page))
        self._sync()
        self._emit()

    def _retitle(self, *_):
        for p in self.panes:
            for i in range(p.count()):
                p.setTabText(i, p.widget(i).windowTitle())
                p.setTabToolTip(i, p.widget(i).windowTitle())

    def _on_current(self, pane: QTabWidget) -> None:
        if pane.count() and (pane is self._active or self._active.count() == 0):
            self._active = pane
        self._emit()

    def _on_focus(self, _old, new) -> None:
        w = new
        while w is not None:
            if w in self.panes:
                if w is not self._active:
                    self._active = w
                    self._emit()
                return
            w = w.parentWidget()

    def _emit(self) -> None:
        page = self.activeSubWindow()
        if page is not self._last:
            self._last = page
            self.subWindowActivated.emit(page)

    def _tab_menu(self, pane: QTabWidget, pos) -> None:
        i = pane.tabBar().tabAt(pos)
        if i < 0:
            return
        page = pane.widget(i)
        other = 1 if pane is self.panes[0] else 0
        m = QMenu(self)
        m.addAction("Перенести в соседнюю панель", lambda: (self.move_to(page, other), self.setActiveSubWindow(page)))
        m.addAction("Соседняя панель справа", lambda: self.setOrientation(Qt.Horizontal))
        m.addAction("Соседняя панель снизу", lambda: self.setOrientation(Qt.Vertical))
        m.addSeparator()
        m.addAction("Закрыть", page.close)
        m.addAction("Закрыть остальные", lambda: [p.close() for p in self.subWindowList() if p is not page])
        m.exec(pane.tabBar().mapToGlobal(pos))
