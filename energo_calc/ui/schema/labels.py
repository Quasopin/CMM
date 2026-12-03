"""Надписи элементов схемы, как в EnergyCS: положение относительно элемента, перенос мышью, состав и свой текст.

Настройки надписи лежат в Network.layout рядом с геометрией элемента, ключ label:
pos — corner, right, left, top, bottom или custom; dx, dy — сдвиг для custom; hidden — скрыта;
fields — показанные параметры; text — дополнительный текст, строки через перевод строки.
Все надписи скрываются разом слоем «Подписи» в меню схемы.
"""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QFontMetricsF, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGraphicsItem,
                               QLineEdit, QPlainTextEdit, QVBoxLayout)

from .. import theme

FONT = QFont("Arial", 8)
POSITIONS = {"corner": "Справа в углу", "right": "Справа", "left": "Слева", "top": "Сверху", "bottom": "Снизу", "custom": "Своё место"}
GAP = 4.0

# вид элемента → параметры надписи: ключ, название, значение по умолчанию
FIELDS = {
    "bus": [("num", "Номер узла", True), ("name", "Название", True), ("unom", "Uном", False)],
    "branch": [("num", "Номер ветви", False), ("name", "Обозначение", False), ("type", "Тип или марка", False),
               ("z", "Сопротивление R+jX", False)],
    "gen": [("num", "Номер", False), ("name", "Обозначение", False), ("type", "Тип", False), ("p", "Мощность P", False)],
    "load": [("num", "Номер", False), ("pq", "Мощность P+jQ", False)],
}
# параметры, которые вводятся прямо в окне «Надпись»
EDITABLE = {"name", "type"}
DEFAULT_POS = {"bus": "corner", "branch": "right", "gen": "right", "load": "right"}


def kind_of(key: str) -> str:
    return key.partition(":")[0]


def field_text(kind: str, field: str, o) -> str:
    ex = getattr(o, "extra", {}) or {}
    if field == "num":
        return str(o.id)
    if field == "name":
        return getattr(o, "name", "") or str(ex.get("name") or "")
    if field == "unom":
        return f"Uн={o.u_nom:g}"
    if field == "type":
        return str(ex.get("type") or getattr(o, "catalog_ref", None) or "")
    if field == "z":
        return f"Z={o.r:g}+j{o.x:g}"
    if field == "p":
        return f"P={o.p:g}"
    if field == "pq":
        return f"{o.p:g}{o.q:+g}j"
    return ""


def settings(lay: dict, kind: str) -> dict:
    """Настройки надписи с подставленными значениями по умолчанию; сам layout не меняется."""
    s = dict(lay.get("label") or {})
    s.setdefault("pos", DEFAULT_POS.get(kind, "right"))
    s.setdefault("hidden", False)
    s.setdefault("fields", [k for k, _, on in FIELDS.get(kind, []) if on])
    s.setdefault("text", "")
    return s


class LabelItem(QGraphicsItem):
    """Надпись элемента: отдельный предмет сцены поверх всех линий, следует за элементом, переносится мышью."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.kind = kind_of(owner.key)
        self.setZValue(10)
        self.setFlag(QGraphicsItem.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)
        self.setCursor(Qt.SizeAllCursor)
        self._lines: list[str] = []
        self._rect = QRectF()
        self._placing = False

    # содержание
    def cfg(self) -> dict:
        return settings(self.owner.lay, self.kind)

    def lines(self) -> list[str]:
        s, o = self.cfg(), self.owner.obj
        out: list[str] = []
        if not s["hidden"] and self.owner.on("labels"):
            # номер и обозначение в одной строке, остальные параметры каждый своей строкой
            vals = {f: field_text(self.kind, f, o) for f in s["fields"]}
            head = " ".join(t for f in ("num", "name") if (t := vals.get(f)))
            if head:
                out.append(head)
            out += [t for f, t in vals.items() if f not in ("num", "name") and t]
            out += [t for t in s["text"].splitlines() if t.strip()]
        out += self.owner.result_lines()
        return out

    def refresh(self) -> None:
        self.prepareGeometryChange()
        self._lines = self.lines()
        fm = QFontMetricsF(FONT)
        w = max((fm.horizontalAdvance(t) for t in self._lines), default=0.0)
        self._rect = QRectF(0, 0, w + 4, fm.height() * len(self._lines) + 2)
        self.place()
        self.update()

    def place(self) -> None:
        """Поставить надпись по выбранному положению относительно рамки элемента."""
        s = self.cfg()
        self._placing = True
        if s["pos"] == "custom":
            self.setPos(self.owner.mapToScene(QPointF(s.get("dx", 0.0), s.get("dy", 0.0)) + self.owner.label_base()))
        else:
            box, w, h = self.owner.label_box(), self._rect.width(), self._rect.height()
            c = box.center()
            p = {"right": QPointF(box.right() + GAP + 2, c.y() - h / 2), "left": QPointF(box.left() - GAP - w, c.y() - h / 2),
                 "top": QPointF(box.left(), box.top() - GAP - h),
                 # у правого конца шины над ней: не мешает присоединениям посередине и линии справа
                 "corner": QPointF(box.right() - w, box.top() - GAP / 2 - h), "bottom": QPointF(box.left(), box.bottom() + GAP)}
            pos = s["pos"]
            if pos == "corner" and box.width() < 20:  # узел-точка: угла нет, надпись справа
                pos = "right"
            self.setPos(self.owner.mapToScene(p.get(pos, p["right"])))
        self._placing = False

    # Qt
    def boundingRect(self) -> QRectF:
        return self._rect

    def paint(self, painter, option, widget=None):
        if not self._lines:
            return
        # без подложки: выключатели и линии под надписью остаются видны
        painter.setFont(FONT)
        painter.setPen(QPen(theme.color("black")))
        fm = QFontMetricsF(FONT)
        for i, t in enumerate(self._lines):
            painter.drawText(QPointF(2, 1 + fm.ascent() + fm.height() * i), t)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged and not self._placing:
            d = self.owner.mapFromScene(self.pos()) - self.owner.label_base()
            lab = self.owner.lay.setdefault("label", {})
            lab.update(pos="custom", dx=round(d.x(), 1), dy=round(d.y(), 1))
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        sch = self.scene()
        if sch is not None and self.cfg()["pos"] == "custom":
            sch.network_changed.emit()


class LabelDialog(QDialog):
    """Окно «Надпись»: показывать или скрыть, положение, параметры и свой текст."""

    def __init__(self, item, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Надпись")
        self.item = item
        kind = kind_of(item.key)
        s = settings(item.lay, kind)
        form = QFormLayout()
        self.show_cb = QCheckBox("Показывать надпись")
        self.show_cb.setChecked(not s["hidden"])
        form.addRow(self.show_cb)
        self.pos_cb = QComboBox()
        for k, v in POSITIONS.items():
            self.pos_cb.addItem(v, k)
        self.pos_cb.setCurrentIndex(max(self.pos_cb.findData(s["pos"]), 0))
        form.addRow("Положение", self.pos_cb)
        self.fields, self.values = {}, {}
        obj = item.obj
        for k, title, _ in FIELDS.get(kind, []):
            cb = QCheckBox(title)
            cb.setChecked(k in s["fields"])
            self.fields[k] = cb
            if k in EDITABLE:
                ed = QLineEdit(field_text(kind, k, obj))
                ed.setPlaceholderText("Т-1" if k == "name" else "ТДН-40000")
                self.values[k] = ed
                form.addRow(cb, ed)
            else:
                form.addRow(cb)
        self.text = QPlainTextEdit(s["text"])
        self.text.setPlaceholderText("Любые строки, каждая с новой строки")
        self.text.setFixedHeight(60)
        form.addRow("Дополнительный текст", self.text)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Применить")
        bb.button(QDialogButtonBox.Cancel).setText("Отмена")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)

    def apply(self) -> None:
        obj = self.item.obj
        for k, ed in self.values.items():
            v = ed.text().strip()
            if k == "name" and hasattr(obj, "name"):
                obj.name = v
            else:
                obj.extra[k] = v
        lab = self.item.lay.setdefault("label", {})
        if self.pos_cb.currentData() == "custom" and "dx" not in lab:
            d = self.item.mapFromScene(self.item.label.pos()) - self.item.label_base()  # своё место начинается с нынешнего
            lab.update(dx=round(d.x(), 1), dy=round(d.y(), 1))
        lab.update(hidden=not self.show_cb.isChecked(), pos=self.pos_cb.currentData(),
                   fields=[k for k, cb in self.fields.items() if cb.isChecked()], text=self.text.toPlainText())
