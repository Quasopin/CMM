"""Открыть в Excel: узлы и ветви во временную книгу, после сохранения изменения загружаются обратно."""

import os
import sys
import tempfile
import time

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices

from . import grid, logic

KEYS = ("buses", "branches")
_links: list["ExcelLink"] = []  # живые связи, иначе таймер удалится сборщиком


def _locked(path: str) -> bool:
    """Файл открыт в Excel: есть файл владельца ~$ или Windows не даёт переименовать."""
    folder, name = os.path.split(path)
    if os.path.exists(os.path.join(folder, "~$" + name[2:])) or os.path.exists(os.path.join(folder, "~$" + name)):
        return True
    if sys.platform == "win32":
        try:
            os.rename(path, path)
        except OSError:
            return True
    return False


def temp_path() -> str:
    folder = os.path.join(tempfile.gettempdir(), "EnergoCalc")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "Узлы и ветви.xlsx")
    if os.path.exists(path) and _locked(path):  # прежняя книга ещё открыта
        path = os.path.join(folder, f"Узлы и ветви {time.strftime('%H%M%S')}.xlsx")
    return path


class ExcelLink(QObject):
    """Следит за книгой: после сохранения и закрытия Excel читает изменения в модель."""

    loaded = Signal(int, list)  # число строк и ошибки
    closed = Signal()

    def __init__(self, ctx: logic.Ctx, path: str, parent=None, interval: int = 1500):
        super().__init__(parent)
        self.ctx, self.path = ctx, path
        self.mtime = os.path.getmtime(path)
        self.base = grid.load_book(path)  # книга в момент выгрузки: загружаются только изменения
        self.was_locked = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check)
        self.timer.start(interval)

    def check(self) -> None:
        if not os.path.exists(self.path):
            self.stop()
            return
        locked = _locked(self.path)
        self.was_locked |= locked
        mtime = os.path.getmtime(self.path)
        if mtime != self.mtime and not locked:
            self.mtime = mtime
            try:
                n, errors = grid.import_known(self.ctx, self.path, KEYS, self.base)
                self.base = grid.load_book(self.path)
            except Exception as e:  # файл сохранён в другом формате или повреждён
                n, errors = 0, [f"Файл не прочитан: {e}"]
            self.loaded.emit(n, errors)
        if self.was_locked and not locked:
            self.stop()

    def stop(self) -> None:
        self.timer.stop()
        if self in _links:
            _links.remove(self)
        self.closed.emit()


def open_in_excel(ctx: logic.Ctx, on_loaded, parent=None) -> ExcelLink:
    """on_loaded(n, errors) вызывается после каждой загрузки изменений."""
    path = temp_path()
    grid.export_book(ctx, path, KEYS)
    link = ExcelLink(ctx, path, parent)
    link.loaded.connect(on_loaded)
    _links.append(link)
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606 — файл создан программой
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
    return link
