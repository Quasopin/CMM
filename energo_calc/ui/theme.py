"""Светлая и тёмная тема: палитра Qt, общий плоский стиль QSS, замена цветов рисования, стиль matplotlib.
Выбор хранится в QSettings."""

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QPalette

THEMES = {"light": "Светлая", "dark": "Тёмная"}
KEY = "view/theme"

_current = "light"

DARK_BASE = QColor(37, 37, 38)
DARK_WINDOW = QColor(50, 50, 52)

# цвет словом для светлого фона → читаемый на тёмном
DARK_MAP = {
    "black": "white", "darkblue": "white", "blue": "lightblue", "navy": "lightblue",
    "royalblue": "lightblue", "deepskyblue": "lightblue", "darkmagenta": "plum", "magenta": "plum",
    "purple": "plum", "green": "palegreen", "darkgreen": "palegreen", "olive": "khaki",
    "teal": "paleturquoise", "darkcyan": "paleturquoise", "darkyellow": "gold", "darkgoldenrod": "gold",
    "crimson": "lightcoral", "red": "salmon", "darkorange": "orange", "gray": "silver", "lightgray": "dimgray",
    "lightsteelblue": "slategray",
}


def _settings() -> QSettings:
    return QSettings("EnergoCalc", "EnergoCalc")


def current() -> str:
    return _current


def is_dark() -> bool:
    return _current == "dark"


def color(name: str) -> QColor:
    """Цвет словом Qt с учётом темы; white на тёмной теме даёт фон окна рисования."""
    if not is_dark():
        return QColor("darkgoldenrod" if name.lower() == "darkyellow" else name)
    if name.lower() == "white":
        return QColor(DARK_BASE)
    return QColor(DARK_MAP.get(name.lower(), name))


def ink() -> QColor:
    """Основной цвет линий и надписей: чёрный на светлой теме, белый на тёмной."""
    return QColor("white") if is_dark() else QColor("black")


def color_name(name: str) -> str:
    """То же, что color, но строкой для мест, где цвет хранится словом."""
    return color(name).name()


def canvas() -> QColor:
    """Фон схемы и графиков."""
    return QColor(DARK_BASE) if is_dark() else QColor("white")


def _light_palette() -> QPalette:
    """Светлая палитра задана явно: системная палитра Windows в тёмном режиме дала бы белый текст на светлом фоне."""
    p = QPalette()
    text, disabled = QColor(31, 31, 31), QColor(140, 140, 140)
    window, base = QColor(243, 243, 243), QColor("white")
    p.setColor(QPalette.Window, window)
    p.setColor(QPalette.WindowText, text)
    p.setColor(QPalette.Base, base)
    p.setColor(QPalette.AlternateBase, QColor(246, 246, 246))
    p.setColor(QPalette.ToolTipBase, base)
    p.setColor(QPalette.ToolTipText, text)
    p.setColor(QPalette.Text, text)
    p.setColor(QPalette.Button, QColor(239, 239, 239))
    p.setColor(QPalette.ButtonText, text)
    p.setColor(QPalette.BrightText, QColor("red"))
    p.setColor(QPalette.Link, QColor(47, 111, 181))
    p.setColor(QPalette.LinkVisited, QColor(110, 70, 160))
    p.setColor(QPalette.Highlight, QColor(48, 140, 198))
    p.setColor(QPalette.HighlightedText, QColor("white"))
    p.setColor(QPalette.PlaceholderText, disabled)
    p.setColor(QPalette.Light, QColor("white"))
    p.setColor(QPalette.Midlight, QColor(227, 227, 227))
    p.setColor(QPalette.Mid, QColor(184, 184, 184))
    p.setColor(QPalette.Dark, QColor(160, 160, 160))
    p.setColor(QPalette.Shadow, QColor(118, 118, 118))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, disabled)
    return p


def _dark_palette() -> QPalette:
    p = QPalette()
    text, disabled = QColor("white"), QColor("darkgray")
    p.setColor(QPalette.Window, DARK_WINDOW)
    p.setColor(QPalette.WindowText, text)
    p.setColor(QPalette.Base, DARK_BASE)
    p.setColor(QPalette.AlternateBase, DARK_WINDOW)
    p.setColor(QPalette.ToolTipBase, DARK_WINDOW)
    p.setColor(QPalette.ToolTipText, text)
    p.setColor(QPalette.Text, text)
    p.setColor(QPalette.Button, DARK_WINDOW)
    p.setColor(QPalette.ButtonText, text)
    p.setColor(QPalette.BrightText, QColor("tomato"))
    p.setColor(QPalette.Link, QColor("white"))
    p.setColor(QPalette.LinkVisited, QColor("silver"))
    p.setColor(QPalette.Highlight, QColor(90, 90, 96))
    p.setColor(QPalette.HighlightedText, QColor("white"))
    p.setColor(QPalette.PlaceholderText, disabled)
    p.setColor(QPalette.Light, QColor(70, 70, 72))
    p.setColor(QPalette.Midlight, QColor(60, 60, 62))
    p.setColor(QPalette.Mid, QColor(80, 80, 82))
    p.setColor(QPalette.Dark, QColor(25, 25, 26))
    p.setColor(QPalette.Shadow, QColor("black"))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, disabled)
    return p


# цвета плоского стиля: окно, поле ввода, рамка, наведение, нажатие, текст, приглушённый текст, акцент
FLAT = {
    "light": dict(window="#f3f3f3", base="#ffffff", border="#d4d4d4", hover="#e4e4e4", pressed="#d6d6d6",
                  text="#1f1f1f", muted="#6b6b6b", accent="#2f6fb5", handle="#c2c2c2"),
    "dark": dict(window="#323234", base="#252526", border="#48484b", hover="#3d3d40", pressed="#4a4a4e",
                 text="#ffffff", muted="#a9a9a9", accent="#4f8fd6", handle="#5a5a5e"),
}

_QSS = """
QMainWindow::separator {{ background: {border}; width: 1px; height: 1px; }}
QWidget {{ color: {text}; }}
QMainWindow, QDialog, QMessageBox, QDockWidget, QStatusBar {{ background: {window}; color: {text}; }}
QToolBar {{ background: {window}; color: {text}; border: none; border-bottom: 1px solid {border}; spacing: 2px; padding: 2px; }}
QToolBar::separator {{ background: {border}; width: 1px; margin: 4px 3px; }}
QToolButton {{ background: transparent; color: {text}; border: 1px solid transparent; border-radius: 3px; padding: 2px; }}
QToolButton:hover {{ background: {hover}; border-color: {border}; }}
QToolButton:pressed, QToolButton:checked {{ background: {pressed}; }}
QMenuBar {{ background: {window}; color: {text}; border-bottom: 1px solid {border}; }}
QMenuBar::item {{ background: transparent; color: {text}; padding: 4px 8px; }}
QMenuBar::item:selected, QMenuBar::item:pressed {{ background: {hover}; color: {text}; }}
QMenu {{ background: {base}; color: {text}; border: 1px solid {border}; padding: 3px 0; }}
QMenu::item {{ color: {text}; padding: 4px 24px 4px 24px; }}
QMenu::item:selected {{ background: {hover}; color: {text}; }}
QMenu::item:disabled {{ color: {muted}; }}
QMenu::separator {{ height: 1px; background: {border}; margin: 3px 8px; }}
QStatusBar {{ background: {window}; border-top: 1px solid {border}; }}
QStatusBar::item {{ border: none; }}
QTabWidget::pane {{ border: none; border-top: 1px solid {border}; }}
QTabBar {{ background: {window}; }}
QTabBar::tab {{ background: transparent; color: {muted}; border: none; border-bottom: 2px solid transparent;
               padding: 5px 10px; min-height: 18px; }}
QTabBar::tab:hover {{ color: {text}; background: {hover}; }}
QTabBar::tab:selected {{ color: {text}; background: {base}; border-bottom: 2px solid {accent}; }}
QTabBar::close-button {{ subcontrol-position: right; image: url({close_icon}); border-radius: 2px; margin: 1px; }}
QTabBar::close-button:hover {{ background: {pressed}; }}
QDockWidget::title {{ background: {window}; color: {text}; padding: 4px 6px; border-bottom: 1px solid {border}; }}
QSplitter::handle {{ background: {border}; }}
QSplitter::handle:hover {{ background: {accent}; }}
QPushButton {{ background: {base}; color: {text}; border: 1px solid {border}; border-radius: 3px; padding: 4px 12px; min-height: 18px; }}
QPushButton:hover {{ background: {hover}; }}
QPushButton:pressed, QPushButton:checked {{ background: {pressed}; }}
QPushButton:default {{ border-color: {accent}; }}
QPushButton:disabled {{ color: {muted}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
    background: {base}; color: {text}; border: 1px solid {border}; border-radius: 3px; padding: 2px 4px; }}
QComboBox QAbstractItemView {{ background: {base}; color: {text}; border: 1px solid {border}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
    border-color: {accent}; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox::down-arrow, QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({down_icon}); width: 10px; height: 10px; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({up_icon}); width: 10px; height: 10px; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    border: none; background: transparent; width: 16px; }}
QSpinBox::up-button:hover, QSpinBox::down-button:hover, QDoubleSpinBox::up-button:hover,
QDoubleSpinBox::down-button:hover {{ background: {hover}; }}
QGroupBox {{ border: 1px solid {border}; border-radius: 3px; margin-top: 10px; padding-top: 4px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 3px; }}
QHeaderView::section {{ background: {window}; color: {text}; border: none; border-right: 1px solid {border};
                        border-bottom: 1px solid {border}; padding: 3px 5px; }}
QTableView, QTreeView, QListView {{ background: {base}; color: {text}; border: none; gridline-color: {border}; }}
QTableView QTableCornerButton::section {{ background: {window}; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle {{ background: {handle}; border-radius: 4px; margin: 2px; }}
QScrollBar::handle:vertical {{ min-height: 24px; }}
QScrollBar::handle:horizontal {{ min-width: 24px; }}
QScrollBar::handle:hover {{ background: {muted}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QToolTip {{ background: {base}; color: {text}; border: 1px solid {border}; padding: 3px; }}
"""


_ICON_PATHS = {"close": "M4 4L10 10M10 4L4 10", "down": "M3.5 5.5L7 9L10.5 5.5", "up": "M3.5 8.5L7 5L10.5 8.5"}


def _icon(kind: str, name: str, color_: str) -> str:
    """Плоский значок QSS цвета color_: крестик вкладки или стрелка списка. Файл SVG во временной папке."""
    import tempfile
    from pathlib import Path
    path = Path(tempfile.gettempdir()) / f"energo_calc_{kind}_{name}.svg"
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 14 14">'
           f'<path d="{_ICON_PATHS[kind]}" fill="none" stroke="{color_}" stroke-width="1.4" '
           f'stroke-linecap="round" stroke-linejoin="round"/></svg>')
    try:
        if not path.exists() or path.read_text(encoding="utf-8") != svg:
            path.write_text(svg, encoding="utf-8")
    except OSError:
        return ""
    return path.as_posix()


def stylesheet(name: str | None = None) -> str:
    """Общий плоский стиль приложения для темы name, по умолчанию текущей."""
    name = "dark" if (name or _current) == "dark" else "light"
    c = FLAT[name]
    return _QSS.format(close_icon=_icon("close", name, c["muted"]), down_icon=_icon("down", name, c["text"]),
                       up_icon=_icon("up", name, c["text"]), **c)


def _apply_matplotlib() -> None:
    try:
        import matplotlib
    except ImportError:
        return
    rc = matplotlib.rcParams
    if is_dark():
        bg, fg = DARK_BASE.name(), "white"
        rc.update({"figure.facecolor": bg, "axes.facecolor": bg, "savefig.facecolor": bg,
                   "axes.edgecolor": fg, "axes.labelcolor": fg, "text.color": fg, "xtick.color": fg,
                   "ytick.color": fg, "grid.color": "gray", "legend.facecolor": DARK_WINDOW.name(),
                   "legend.edgecolor": "gray"})
    else:
        for k in ("figure.facecolor", "axes.facecolor", "savefig.facecolor", "axes.edgecolor", "axes.labelcolor",
                  "text.color", "xtick.color", "ytick.color", "grid.color", "legend.facecolor", "legend.edgecolor"):
            rc[k] = matplotlib.rcParamsDefault[k]


def style_figure(fig) -> None:
    """Фон уже созданной фигуры matplotlib под текущую тему."""
    import matplotlib
    fig.set_facecolor(matplotlib.rcParams["figure.facecolor"])


def apply(qapp, name: str | None = None, save: bool = True) -> str:
    """Применить тему: name light или dark, None — сохранённая. Перерисовывает открытые окна."""
    global _current
    if name is None:
        name = str(_settings().value(KEY, "light"))
        save = False
    if name not in THEMES:
        name = "light"
    if qapp.style().name().lower() != "fusion":
        qapp.setStyle("Fusion")  # Fusion одинаково слушает палитру на всех системах
    _current = name
    qapp.setPalette(_dark_palette() if name == "dark" else _light_palette())
    qapp.setStyleSheet(stylesheet(name))
    _apply_matplotlib()
    if save:
        _settings().setValue(KEY, name)
    _repaint(qapp)
    return name


def _repaint(qapp) -> None:
    from PySide6.QtWidgets import QGraphicsView
    for w in qapp.allWidgets():
        if isinstance(w, QGraphicsView):
            w.resetCachedContent()
            if w.scene() is not None:
                w.scene().update()
            w.viewport().update()
        fig = getattr(w, "figure", None)
        if fig is not None and hasattr(fig, "set_facecolor"):
            style_figure(fig)
            for ax in fig.axes:
                ax.set_facecolor(fig.get_facecolor())
            canvas_ = getattr(w, "canvas", None)
            if canvas_ is not None and hasattr(canvas_, "draw_idle"):
                canvas_.draw_idle()
        w.update()
