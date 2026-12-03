"""Светлая и тёмная тема: палитра Qt, замена цветов рисования, стиль matplotlib. Выбор хранится в QSettings."""

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QPalette

THEMES = {"light": "Светлая", "dark": "Тёмная"}
KEY = "view/theme"

_current = "light"
_light_palette: QPalette | None = None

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
    global _current, _light_palette
    if name is None:
        name = str(_settings().value(KEY, "light"))
        save = False
    if name not in THEMES:
        name = "light"
    if _light_palette is None:
        qapp.setStyle("Fusion")  # Fusion одинаково слушает палитру на всех системах
        _light_palette = qapp.style().standardPalette()
    _current = name
    qapp.setPalette(_dark_palette() if name == "dark" else _light_palette)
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
