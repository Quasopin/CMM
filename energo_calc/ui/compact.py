"""Таблицы приложения: инженерный шрифт и минимальная высота строк, высота шрифта плюс небольшой отступ."""

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication, QTableView

PAD = 6
# Bahnschrift построен на чертёжном шрифте DIN 1451, есть в Windows 10 и 11; цифры одной ширины
FONTS = ("Bahnschrift", "Segoe UI", "DejaVu Sans")
SIZE = 10
_font = None


def table_font() -> QFont:
    global _font
    if _font is None:
        have = set(QFontDatabase.families())
        family = next((f for f in FONTS if f in have), None)
        _font = QFont(family, SIZE) if family else QFont(QApplication.font().family(), SIZE)
        _font.setStyleStrategy(QFont.PreferAntialias)
    return _font


def compact(view: QTableView) -> None:
    f = table_font()
    if view.font().family() != f.family():
        view.setFont(f)
        view.horizontalHeader().setFont(f)
        view.verticalHeader().setFont(f)
    h = view.fontMetrics().height() + PAD
    vh = view.verticalHeader()
    vh.setMinimumSectionSize(h)
    vh.setDefaultSectionSize(h)
    view.horizontalHeader().setMinimumSectionSize(24)


class _Filter(QObject):
    def eventFilter(self, obj, e):
        if e.type() == QEvent.Polish and isinstance(obj, QTableView):
            compact(obj)
        return False


_filter = None


def install() -> None:
    """Один раз на приложение: каждая новая таблица получает компактные строки."""
    global _filter
    app = QApplication.instance()
    if app is None or _filter is not None:
        return
    _filter = _Filter(app)
    app.installEventFilter(_filter)
    for w in app.allWidgets():
        if isinstance(w, QTableView):
            compact(w)



def stretch_except_first(view: QTableView) -> None:
    """Первый столбец по содержимому, остальные делят оставшуюся ширину окна пропорционально содержимому."""
    m = view.model()
    n = m.columnCount() if m is not None else 0
    if n < 2:
        return
    base = getattr(view, "_base_widths", None)
    if not base or len(base) != n:
        return
    avail = view.viewport().width() - base[0]
    rest = sum(base[1:])
    k = avail / rest if rest and avail > rest else 1.0
    view.setColumnWidth(0, base[0])
    used = base[0]
    for c in range(1, n):
        w = int(base[c] * k) if c < n - 1 or k == 1.0 else max(base[c], view.viewport().width() - used)
        view.setColumnWidth(c, w)
        used += w
