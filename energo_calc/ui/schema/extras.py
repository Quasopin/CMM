"""Графика схемы поверх модели: текстовые заметки со слоями, калька-подложка и показ одной подсхемы.

Данные в Network.extra: scheme_texts список {"x", "y", "text", "layer", "size"} в единицах сетки,
text_layers_off выключенные слои заметок, tracing {"path", "x", "y", "scale", "opacity", "on"}.
Подсхема узла в Bus.extra["subscheme"], пусто значит «Главная». Сцена вызывает decorate после rebuild.
"""

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QPixmap
from PySide6.QtWidgets import QGraphicsItem, QGraphicsPixmapItem, QGraphicsSimpleTextItem, QInputDialog

from .. import theme
from .items import GRID

MAIN = "Главная"
DEFAULT_LAYER = "Основной"


def texts(net) -> list[dict]:
    return net.extra.setdefault("scheme_texts", [])


def text_layers(net) -> list[str]:
    return sorted({t.get("layer") or DEFAULT_LAYER for t in net.extra.get("scheme_texts", [])} | {DEFAULT_LAYER})


def subschemes(net) -> list[str]:
    return [MAIN] + sorted({b.extra.get("subscheme") for b in net.buses if b.extra.get("subscheme")} - {MAIN})


def bus_subscheme(b) -> str:
    return b.extra.get("subscheme") or MAIN


class FreeText(QGraphicsSimpleTextItem):
    """Текстовая заметка на схеме: переносится мышью в режиме редактирования, двойной щелчок меняет текст."""

    def __init__(self, data: dict, scene):
        super().__init__(data.get("text", ""))
        self.data_ref, self.sch = data, scene
        f = QFont("Arial")
        f.setPixelSize(int(data.get("size") or 12))
        self.setFont(f)
        self.setBrush(theme.ink())
        self.setZValue(9)
        self.setPos(QPointF(float(data.get("x", 0)) * GRID, float(data.get("y", 0)) * GRID))
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)
        self.setToolTip(f"Заметка, слой {data.get('layer') or DEFAULT_LAYER}")

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange and not self.sch.edit_mode:
            return self.pos()
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.data_ref["x"] = round(self.pos().x() / GRID, 1)
            self.data_ref["y"] = round(self.pos().y() / GRID, 1)
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if self.sch.edit_mode:
            self.sch.network_changed.emit()

    def mouseDoubleClickEvent(self, e):
        if not self.sch.edit_mode:
            return
        views = self.sch.views()
        text, ok = QInputDialog.getMultiLineText(views[0] if views else None, "Текст на схеме", "Текст",
                                                 self.data_ref.get("text", ""))
        if ok and text.strip():
            self.data_ref["text"] = text
            self.setText(text)
            self.sch.network_changed.emit()


def decorate(scene) -> None:
    """Заметки, калька и фильтр подсхемы после перестройки сцены."""
    net = scene.net
    off = set(net.extra.get("text_layers_off", []))
    for t in net.extra.get("scheme_texts", []):
        if (t.get("layer") or DEFAULT_LAYER) not in off and str(t.get("text", "")).strip():
            scene.addItem(FreeText(t, scene))
    tr = net.extra.get("tracing")
    if tr and tr.get("on", True) and tr.get("path") and Path(tr["path"]).exists():
        pix = QPixmap(tr["path"])
        if not pix.isNull():
            it = QGraphicsPixmapItem(pix)
            it.setZValue(-100)
            it.setOpacity(float(tr.get("opacity", 0.35)))
            it.setScale(float(tr.get("scale", 1.0)))
            it.setPos(float(tr.get("x", 0)) * GRID, float(tr.get("y", 0)) * GRID)
            it.setFlag(QGraphicsItem.ItemIsSelectable, False)
            it.setAcceptedMouseButtons(Qt.NoButton)
            it.setData(0, "tracing")
            scene.addItem(it)
    apply_subscheme(scene, getattr(scene, "subscheme", ""))


def free_texts(scene) -> list[FreeText]:
    return [it for it in scene.items() if isinstance(it, FreeText)]


def add_text(scene, at: QPointF, text: str, layer: str = DEFAULT_LAYER, size: int = 12) -> dict:
    scene.push_undo()
    rec = {"x": round(at.x() / GRID, 1), "y": round(at.y() / GRID, 1), "text": text, "layer": layer or DEFAULT_LAYER,
           "size": size}
    texts(scene.net).append(rec)
    scene.addItem(FreeText(rec, scene))
    scene.network_changed.emit()
    return rec


def delete_texts(scene, items: list[FreeText]) -> int:
    if not items:
        return 0
    scene.push_undo()
    lst = texts(scene.net)
    for it in items:
        if it.data_ref in lst:
            lst.remove(it.data_ref)
        scene.removeItem(it)
    scene.network_changed.emit()
    return len(items)


def apply_subscheme(scene, name: str) -> None:
    """Показать только узлы подсхемы name и их ветви и объекты; пустое имя показывает всё."""
    scene.subscheme = name or ""
    net = scene.net
    shown = None if not name else {b.id for b in net.buses if bus_subscheme(b) == name}
    for key, it in scene.items_by_key.items():
        if shown is None:
            vis = True
        elif key.startswith("bus:"):
            vis = int(key[4:]) in shown
        elif key.startswith("branch:"):
            o = it.obj
            vis = o.from_bus in shown and o.to_bus in shown
        else:
            vis = it.obj.bus in shown
        it.setVisible(vis)
        it.label.setVisible(vis)


def visible_rect(scene) -> QRectF:
    rect = QRectF()
    for it in scene.items_by_key.values():
        if it.isVisible():
            rect = rect.united(it.sceneBoundingRect())
    for it in free_texts(scene):
        rect = rect.united(it.sceneBoundingRect())
    return rect
