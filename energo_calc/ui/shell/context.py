"""App: общий доступ блоков интерфейса к модели, базе, области вкладок и действиям меню. Контракт описан в ui/README.md."""

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMessageBox, QWidget

from ...core.model import Network
from ...db import Database
from .tabs import TabArea, TabPage

APP_DIR = Path.home() / ".energo_calc"


class App(QObject):
    network_replaced = Signal()  # новая модель после создать, открыть, закрыть
    network_changed = Signal()  # модель изменена блоком через mark_modified
    results_changed = Signal()  # обновились pf_result или dyn_result
    selection_changed = Signal(str)  # выделен объект: bus:3, branch:7, gen:2, load:5 или пусто

    def __init__(self, db_path: str | Path | None = None):
        super().__init__()
        if db_path is None:
            APP_DIR.mkdir(exist_ok=True)
            db_path = APP_DIR / "energo.db"
        self.database = Database(db_path)
        self.settings = QSettings("EnergoCalc", "EnergoCalc")
        self.network = Network(name="Новая модель")
        self.path: Path | None = None
        self.modified = False
        self.pf_result = None  # PowerFlowResult
        self.dyn_result = None  # DynamicResult
        self.events: list = []  # события динамики, core.results.Event
        self.selection = ""
        self.window = None  # MainWindow, ставится окном
        self.area: TabArea | None = None  # вкладки окон, ставится окном
        self._actions: dict[str, QAction] = {}
        self._handlers: dict[str, Callable[[], None]] = {}
        self._windows: dict[str, tuple[str, Callable]] = {}
        self._open: dict[str, TabPage] = {}

    # --- модель
    @property
    def project_key(self) -> str:
        """Ключ проекта для заметок в базе: полный путь файла или имя несохранённой модели."""
        return str(self.path) if self.path else self.network.name

    def set_network(self, net: Network, path: Path | None = None) -> None:
        self.network, self.path, self.modified = net, path, False
        self.pf_result = self.dyn_result = None
        self.events = []
        self.selection = ""
        self.network_replaced.emit()

    def mark_modified(self) -> None:
        """Блок вызывает после любой правки Network. Результаты сбрасываются как неактуальные."""
        self.modified = True
        self.pf_result = self.dyn_result = None
        self.network_changed.emit()
        self.results_changed.emit()

    def set_results(self, pf=None, dyn=None) -> None:
        if pf is not None:
            self.pf_result = pf
        if dyn is not None:
            self.dyn_result = dyn
        self.results_changed.emit()

    def select(self, obj: str) -> None:
        if obj != self.selection:
            self.selection = obj
            self.selection_changed.emit(obj)

    # --- действия меню
    def action(self, action_id: str) -> QAction:
        return self._actions[action_id]

    def set_handler(self, action_id: str, fn: Callable[[], None]) -> None:
        """Назначить обработчик пункту меню вместо заглушки «в разработке»."""
        if action_id not in self._actions:
            raise KeyError(action_id)
        self._handlers[action_id] = fn

    def has_handler(self, action_id: str) -> bool:
        return action_id in self._handlers

    def run(self, action_id: str) -> None:
        fn = self._handlers.get(action_id)
        if fn is None:
            text = self._actions[action_id].text() if action_id in self._actions else action_id
            QMessageBox.information(self.window, "ЭнергоРасчёт", f"«{text}»: в разработке")
            return
        fn()

    def add_action(self, menu_id: str, action_id: str, text: str, shortcut: str = "",
                   fn: Callable[[], None] | None = None, checkable: bool = False) -> QAction:
        """Новый пункт в конец меню menu_id: file, edit, scheme, data, res, calc, feed, meas, svc, cat, win, help."""
        act = self.window.add_menu_action(menu_id, action_id, text, shortcut, checkable)
        if fn:
            self._handlers[action_id] = fn
        return act

    # --- окна во вкладках
    def register_window(self, key: str, title: str, factory: Callable[["App"], QWidget],
                        action_id: str | None = None) -> None:
        """Окно-одиночка: factory(app) создаёт виджет. action_id получает обработчик show_window(key)."""
        self._windows[key] = (title, factory)
        if action_id:
            self.set_handler(action_id, lambda: self.show_window(key))

    def has_window(self, key: str) -> bool:
        return key in self._windows

    def show_window(self, key: str) -> TabPage | None:
        """Открыть или поднять вкладку окна key. Возвращает вкладку или None, если окно не зарегистрировано."""
        sub = self.subwindow(key)
        if sub is None:
            if key not in self._windows:
                return None
            title, factory = self._windows[key]
            widget = factory(self)
            widget.setWindowTitle(widget.windowTitle() or title)
            sub = self.add_subwindow(widget)
            sub.setProperty("window_key", key)
            self._open[key] = sub
            sub.destroyed.connect(lambda *_, s=sub: self._open.get(key) is s and self._open.pop(key))
        sub.show()
        self.area.setActiveSubWindow(sub)
        return sub

    def add_subwindow(self, widget: QWidget) -> TabPage:
        """Произвольное окно во вкладке, можно много копий. Тип окна для меню Правка: свойство window_kind = scheme или table."""
        from PySide6.QtCore import Qt
        widget.setAttribute(Qt.WA_DeleteOnClose)
        sub = self.area.addSubWindow(widget)
        sub.show()
        return sub

    def subwindow(self, key: str) -> TabPage | None:
        """Открытая вкладка окна key. Закрытая вкладка до удаления Qt уже не считается открытой."""
        sub = self._open.get(key)
        if sub is not None and (self.area is None or self.area.pane_of(sub) is None):
            self._open.pop(key, None)
            return None
        return sub

    def status(self, text: str, ms: int = 5000) -> None:
        self.window.statusBar().showMessage(text, ms)
