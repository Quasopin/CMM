"""Главное окно: меню, панель инструментов, окна во вкладках, строка состояния, файлы модели, размещение окон."""

import importlib
import pkgutil
import traceback
from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QAction, QActionGroup, QFont, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (QFileDialog, QInputDialog, QLabel, QMainWindow, QMenu,
                               QMessageBox, QStyle, QToolBar)

from ...core.io_json import load_network, save_network
from ...core.model import Network
from .. import theme
from . import icons, menus
from .context import App
from .tabs import TabArea

FILTER = "Модель ЭнергоРасчёт (*.ecs.json);;Все файлы (*)"
MRU_MAX = 6


def _glyph(text: str) -> QIcon:
    dpr = icons.pixel_ratio()
    pix = QPixmap(round(20 * dpr), round(20 * dpr))
    pix.fill(Qt.transparent)
    pix.setDevicePixelRatio(dpr)
    p = QPainter(pix)
    p.setRenderHint(QPainter.TextAntialiasing)
    f = QFont()
    f.setPixelSize(13 if len(text) < 2 else 9)
    f.setBold(True)
    p.setFont(f)
    p.setPen(theme.ink())
    p.drawText(QRect(0, 0, 20, 20), Qt.AlignCenter, text)
    p.end()
    return QIcon(pix)


class MainWindow(QMainWindow):
    def __init__(self, app: App):
        super().__init__()
        self.app = app
        app.window = self
        self.area = TabArea()
        app.area = self.area
        self.setCentralWidget(self.area)
        self.resize(1280, 800)
        self.menus: dict[str, QMenu] = {}
        self.current_layout = menus.DEFAULT_LAYOUT
        self._edit_kind = None
        self._build_menus()
        self._build_toolbar()
        self._apply_theme_extras()
        self.counts = QLabel()
        self.statusBar().addPermanentWidget(self.counts)
        self._bind_shell_handlers()
        app.network_replaced.connect(self._refresh)
        app.network_changed.connect(self._refresh)
        self.area.subWindowActivated.connect(self._on_activated)
        self.block_errors: dict[str, str] = {}
        self._refresh()

    # --- построение меню
    def _make_action(self, aid, text, shortcut, flags) -> QAction:
        act = self.app._actions.get(aid)
        if act is None:
            act = QAction(text, self)
            act.setObjectName(aid)
            if shortcut:
                act.setShortcut(QKeySequence(shortcut))
            act.setCheckable("check" in flags)
            act.triggered.connect(lambda *_, a=aid: self.app.run(a))
            self.app._actions[aid] = act
        return act

    def _fill(self, menu: QMenu, items) -> None:
        for it in items:
            if it == "-":
                menu.addSeparator()
            elif it[0] == "sub":
                self._fill(menu.addMenu(it[1]), it[2])
            else:
                menu.addAction(self._make_action(*it))

    def _build_menus(self) -> None:
        for it in menus.EDIT_TABLE + menus.EXTRA_ACTIONS:  # создать заранее все действия
            if it != "-":
                self._make_action(*it)
        for mid, title, items in menus.MENUS:
            m = self.menuBar().addMenu(title)
            self.menus[mid] = m
            self._fill(m, items)
        self._edit_kind = "scheme"
        self._apply_edit_shortcuts(menus.EDIT_SCHEME)
        self.app.action("file.exit").setShortcut(QKeySequence("Alt+F4"))
        self.menus["file"].aboutToShow.connect(self._fill_mru)
        self.menus["win"].aboutToShow.connect(self._fill_windows)
        self._build_theme_menu()
        self._mru_actions: list[QAction] = []
        self._win_actions: list[QAction] = []

    def _build_theme_menu(self) -> None:
        """Сервис → Тема: светлая или тёмная, выбор сохраняется между запусками."""
        from PySide6.QtWidgets import QApplication
        m = self.menus["svc"]
        m.addSeparator()
        sub = m.addMenu("Тема")
        group = QActionGroup(self)
        for key, text in theme.THEMES.items():
            act = QAction(text, self)
            act.setObjectName(f"svc.theme_{key}")
            act.setCheckable(True)
            act.setChecked(key == theme.current())
            act.triggered.connect(lambda *_, k=key: self.set_theme(k))
            group.addAction(act)
            sub.addAction(act)
            self.app._actions[act.objectName()] = act
        self.theme_group = group

    def set_theme(self, name: str) -> None:
        from PySide6.QtWidgets import QApplication
        theme.apply(QApplication.instance(), name)
        self._apply_theme_extras()

    def _apply_theme_extras(self) -> None:
        """Значки-буквы панели инструментов под текущую тему."""
        for act in getattr(self, "toolbar", None).actions() if getattr(self, "toolbar", None) else []:
            ic = icons.icon(act.objectName())
            if ic is not None:
                act.setIcon(ic)
            elif act.property("glyph"):
                act.setIcon(_glyph(act.property("glyph")))

    def add_menu_action(self, menu_id, aid, text, shortcut, checkable) -> QAction:
        act = self._make_action(aid, text, shortcut, "check" if checkable else "")
        self.menus[menu_id].addAction(act)
        return act

    def _build_toolbar(self) -> None:
        tb = QToolBar("Панель инструментов")
        tb.setObjectName("main_toolbar")
        tb.setIconSize(QSize(24, 24))
        self.addToolBar(tb)
        style = self.style()
        for it in menus.TOOLBAR:
            if it == "-":
                tb.addSeparator()
                continue
            aid, icon = it
            icon = {"SP_ArrowBack": "◀", "SP_ArrowForward": "▶"}.get(icon, icon)  # стрелки стиля не видны на тёмной теме
            act = self.app.action(aid)
            ic = icons.icon(aid)
            if ic is not None:
                act.setIcon(ic)
            elif act.icon().isNull():
                act.setIcon(style.standardIcon(getattr(QStyle, icon)) if icon.startswith("SP_") else _glyph(icon))
                if not icon.startswith("SP_"):
                    act.setProperty("glyph", icon)
            tb.addAction(act)
        self.toolbar = tb

    def _set_edit_kind(self, kind: str) -> None:
        if kind == self._edit_kind:
            return
        m = self.menus["edit"]
        for a in m.actions():
            m.removeAction(a)
        items = menus.EDIT_TABLE if kind == "table" else menus.EDIT_SCHEME
        self._fill(m, items)
        self._apply_edit_shortcuts(items)
        self._edit_kind = kind

    def _apply_edit_shortcuts(self, items) -> None:
        """Клавиши Правки действуют только у пунктов текущего набора: Ctrl+A, Ctrl+T, Ctrl+V различаются для схемы и таблицы."""
        active = {it[0]: it[2] for it in items if it != "-"}
        for it in menus.EDIT_SCHEME + menus.EDIT_TABLE:
            if it != "-":
                self.app.action(it[0]).setShortcut(QKeySequence(active.get(it[0], "")))

    def _on_activated(self, sub) -> None:
        if sub is not None:
            kind = sub.widget().property("window_kind") if sub.widget() else None
            self._set_edit_kind("table" if kind == "table" else "scheme")

    # --- обработчики оболочки
    def _bind_shell_handlers(self) -> None:
        h = self.app.set_handler
        h("file.new", self.file_new)
        h("file.open", self.file_open)
        h("file.save", self.file_save)
        h("file.save_as", self.file_save_as)
        h("file.close", self.file_new)
        h("file.exit", self.close)
        h("win.layout", self.choose_layout)
        h("win.restore", lambda: self.apply_layout(self.current_layout))
        h("win.close", self.close_active_window)
        h("win.close_all", self.area.closeAllSubWindows)
        h("win.normal", lambda: self.area.setOrientation(
            Qt.Vertical if self.area.orientation() == Qt.Horizontal else Qt.Horizontal))
        h("win.cascade", self.area.cascadeSubWindows)
        h("win.tile", self.area.tileSubWindows)
        h("calc.pf", self.run_power_flow)
        h("help.about", self.about)

    def load_blocks(self) -> None:
        """Импорт energo_calc.ui.<блок> и вызов register(app) у каждого, кроме shell. Ошибка блока не роняет окно."""
        import energo_calc.ui as ui_pkg
        # commands дополняет пункты, которые не взяли другие блоки, поэтому идёт последним
        for info in sorted(pkgutil.iter_modules(ui_pkg.__path__), key=lambda i: i.name == "commands"):
            if not info.ispkg or info.name == "shell":
                continue
            try:
                mod = importlib.import_module(f"energo_calc.ui.{info.name}")
                if hasattr(mod, "register"):
                    mod.register(self.app)
            except Exception:
                self.block_errors[info.name] = traceback.format_exc()
        self._add_block_buttons()
        self._apply_theme_extras()  # значки блоков, например дерева модели, тоже из icons
        if self.block_errors:
            self.app.status("Не загружены блоки: " + ", ".join(self.block_errors), 15000)

    def _add_block_buttons(self) -> None:
        """Кнопки расчётов, которые блоки добавляют в меню после построения панели: токи КЗ, потери."""
        for aid in menus.TOOLBAR_BLOCKS:
            act = self.app._actions.get(aid)
            if act is not None and act not in self.toolbar.actions():
                ic = icons.icon(aid)
                if ic is not None:
                    act.setIcon(ic)
                self.toolbar.addAction(act)

    # --- файлы
    def _confirm_discard(self) -> bool:
        if not self.app.modified:
            return True
        r = QMessageBox.question(self, "ЭнергоРасчёт", "Сохранить изменения модели?",
                                 QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
        if r == QMessageBox.Cancel:
            return False
        return r == QMessageBox.No or self.file_save()

    def file_new(self) -> None:
        if self._confirm_discard():
            self.app.set_network(Network(name="Новая модель"))

    def file_open(self, path: str | None = None) -> bool:
        if not self._confirm_discard():
            return False
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Открыть модель", self._last_dir(), FILTER)
            if not path:
                return False
        try:
            net = load_network(path)
        except Exception as e:
            QMessageBox.warning(self, "ЭнергоРасчёт", f"Не удалось открыть {path}:\n{e}")
            return False
        self.app.set_network(net, Path(path).resolve())
        self._add_mru(str(self.app.path))
        return True

    def file_save(self) -> bool:
        if self.app.path is None:
            return self.file_save_as()
        return self._write(self.app.path)

    def file_save_as(self) -> bool:
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить модель как", self._last_dir(), FILTER)
        if not path:
            return False
        if not path.endswith(".ecs.json"):
            path += ".ecs.json"
        return self._write(Path(path).resolve())

    def _write(self, path: Path) -> bool:
        try:
            if path.exists() and str(self.app.settings.value("options/backup", "true")).lower() != "false":
                import shutil  # предыдущая версия для Файл, Восстановить
                shutil.copyfile(path, path.with_name(path.name + ".bak"))
            save_network(self.app.network, path)
        except OSError as e:
            QMessageBox.warning(self, "ЭнергоРасчёт", f"Не удалось сохранить {path}:\n{e}")
            return False
        old = self.app.path
        if old != path:
            if old is None:  # заметки несохранённой модели переходят к файлу
                self.app.database.con.execute("UPDATE notes SET project=? WHERE project=?",
                                              (str(path), self.app.network.name))
                self.app.database.con.commit()
            self.app.path = path
            self._add_mru(str(path))
        self.app.modified = False
        self._refresh()
        self.app.status(f"Сохранено: {path}")
        return True

    def _last_dir(self) -> str:
        mru = self._mru()
        return str(Path(mru[0]).parent) if mru else str(Path.home())

    def _mru(self) -> list[str]:
        v = self.app.settings.value("mru", [])
        return [v] if isinstance(v, str) else list(v or [])

    def _add_mru(self, path: str) -> None:
        lst = [p for p in self._mru() if p != path]
        self.app.settings.setValue("mru", ([path] + lst)[:MRU_MAX])

    def _fill_mru(self) -> None:
        m = self.menus["file"]
        for a in self._mru_actions:
            m.removeAction(a)
        self._mru_actions = []
        lst = self._mru()
        if lst:
            self._mru_actions.append(m.addSeparator())
        for i, p in enumerate(lst, 1):
            a = m.addAction(f"{i} {p}")
            a.triggered.connect(lambda *_, p=p: self.file_open(p))
            self._mru_actions.append(a)

    # --- окна
    def _fill_windows(self) -> None:
        m = self.menus["win"]
        for a in self._win_actions:
            m.removeAction(a)
        self._win_actions = []
        subs = self.area.subWindowList()
        if subs:
            self._win_actions.append(m.addSeparator())
        active = self.area.activeSubWindow()
        for i, sub in enumerate(subs, 1):
            a = m.addAction(f"{i} {sub.windowTitle()}")
            a.setCheckable(True)
            a.setChecked(sub is active)
            a.triggered.connect(lambda *_, s=sub: self.area.setActiveSubWindow(s))
            self._win_actions.append(a)

    def close_active_window(self) -> None:
        sub = self.area.activeSubWindow()
        if sub is not None:
            sub.close()

    def keyPressEvent(self, e) -> None:
        """Esc, если его не забрало окно: выход из режима схемы, затем закрытие вкладки."""
        if e.key() != Qt.Key_Escape:
            return super().keyPressEvent(e)
        sub = self.area.activeSubWindow()
        if sub is None:
            return
        w = sub.widget()
        scene = getattr(w, "scene", None)
        if hasattr(w, "set_tool") and getattr(scene, "tool", "select") != "select":
            w.set_tool("select")
        else:
            sub.close()

    def choose_layout(self) -> None:
        names = [n for n, _ in menus.LAYOUTS]
        name, ok = QInputDialog.getItem(self, "Схема расположения окон", "Размещение:", names,
                                        names.index(self.current_layout), False)
        if ok:
            self.apply_layout(name)

    def apply_layout(self, name: str) -> None:
        """Раскладка во вкладках: окно в левом верхнем углу раскладки идёт в основную панель,
        остальные во вторую, справа или снизу по их положению. Доли размеров берутся из раскладки."""
        self.current_layout = name
        rects = dict(menus.LAYOUTS)[name]
        area = self.area
        if rects is None:
            area.cascadeSubWindows()
            return
        first = None
        side_x = side_y = None
        for key, x, y, w, h in rects:
            sub = self.app.show_window(key)
            if sub is None:
                continue
            if x == 0 and y == 0:
                area.move_to(sub, 0)
                first = first or (sub, w, h)
            else:
                area.move_to(sub, 1)
                if side_x is None:
                    side_x, side_y = x, y
        if first is not None and side_x is not None:
            horizontal = side_x > 0 and side_y == 0
            area.setOrientation(Qt.Horizontal if horizontal else Qt.Vertical)
            area.set_ratio(first[1] if horizontal else first[2])
        elif first is not None:
            area.cascadeSubWindows()
        if first is not None:
            area.setActiveSubWindow(first[0])

    # --- расчёт и прочее
    def run_power_flow(self) -> None:
        from ...statics import solve_power_flow
        net = self.app.network
        if not net.buses:
            self.app.status("Модель пуста, расчёт не выполнен")
            return
        try:
            res = solve_power_flow(net, prev=self.app.pf_result)
        except Exception as e:
            QMessageBox.warning(self, "ЭнергоРасчёт", f"Ошибка расчёта режима:\n{e}")
            return
        self.app.set_results(pf=res)
        self.app.status(("Режим рассчитан" if res.converged else "Режим не сошёлся") + f", итераций {res.iterations}")

    def about(self) -> None:
        from ... import __version__
        QMessageBox.about(self, "О программе", f"ЭнергоРасчёт {__version__}\nРасчёт установившихся режимов и динамики\nв одной модели")

    def _refresh(self) -> None:
        net = self.app.network
        name = self.app.path.name if self.app.path else net.name
        self.setWindowTitle(f"ЭнергоРасчёт — {name}{' *' if self.app.modified else ''}")
        self.counts.setText(f"Узлов-{len(net.buses)} Ветвей-{len(net.branches)}")

    def closeEvent(self, e) -> None:
        if self._confirm_discard():
            self.app.database.close()
            e.accept()
        else:
            e.ignore()


def main(argv: list[str] | None = None) -> int:
    import sys
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication
    argv = sys.argv if argv is None else argv
    if QApplication.instance() is None:
        # дробный масштаб Windows 125 и 150 процентов без округления: шрифты и линии рисуются в пикселях экрана
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    qapp = QApplication.instance() or QApplication(argv)
    qapp.setApplicationName("ЭнергоРасчёт")
    theme.apply(qapp)
    app = App()
    win = MainWindow(app)
    win.load_blocks()
    files = [a for a in argv[1:] if not a.startswith("-")]
    if files:
        win.file_open(files[0])
    win.show()
    win.apply_layout(win.current_layout)
    return qapp.exec()
