"""Общий контекст окон-инструментов: доступ к сети проекта, базе и выделенному объекту."""

from dataclasses import dataclass, field
from typing import Callable

from PySide6.QtWidgets import QTableWidget, QTableWidgetItem
from PySide6.QtCore import Qt

from ...core.model import Network
from ...db import Database


@dataclass
class ToolContext:
    get_network: Callable[[], Network]
    set_network: Callable[[Network], None]  # замена сети, например после утяжеления
    db: Database | None = None
    project: str = "project"
    listeners: list[Callable[[], None]] = field(default_factory=list)  # вызываются после set_network

    def replace_network(self, net: Network) -> None:
        self.set_network(net)
        self.notify()

    def notify(self) -> None:
        """Перечитать данные во всех окнах; закрытые окна убираются из списка."""
        for f in list(self.listeners):
            try:
                f()
            except RuntimeError:  # виджет уже удалён
                self.listeners.remove(f)


def ro_item(text, color: str | None = None) -> QTableWidgetItem:
    """Ячейка только для чтения; color не используется, текст всегда цвета темы."""
    it = QTableWidgetItem("" if text is None else str(text))
    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
    return it


def num(text: str) -> float:
    """Число из ячейки, запятая допустима, пусто — ноль."""
    t = (text or "").strip().replace(",", ".")
    return float(t) if t else 0.0


def fmt(v: float, digits: int = 3) -> str:
    text = f"{v:.{digits}f}"
    text = text.rstrip("0").rstrip(".") if "." in text else text  # 8760 без точки не режется
    return "0" if text in ("-0", "") else text


def save_csv(table: QTableWidget, path: str) -> None:
    """Таблица в CSV с разделителем точка с запятой, открывается в Excel."""
    import csv
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow([table.horizontalHeaderItem(c).text() for c in range(table.columnCount())])
        for r in range(table.rowCount()):
            w.writerow([(table.item(r, c).text() if table.item(r, c) else "") for c in range(table.columnCount())])
