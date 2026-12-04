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
# слои текста: каждый параметр надписи включается и выключается на всей схеме разом.
# Ключ вид.параметр; по умолчанию включены те же, что показываются в надписи без настройки.
TEXT_LAYERS = {
    "bus.num": "Номер узла", "bus.name": "Название узла", "bus.unom": "Напряжение узла",
    "branch.num": "Номер ветви", "branch.name": "Обозначение ветви", "branch.type": "Марка ветви",
    "branch.z": "Сопротивление ветви",
    "gen.num": "Номер генератора", "gen.name": "Обозначение генератора", "gen.type": "Тип генератора",
    "gen.p": "Мощность генератора",
    "load.num": "Номер нагрузки", "load.pq": "Мощность нагрузки",
    "text": "Свой текст надписей", "results": "Результаты расчёта",
}
TEXT_LAYER_KEY = "schema/text_layers"


def default_text_layers() -> dict[str, bool]:
    out = {f"{kind}.{f}": on for kind, items in FIELDS.items() for f, _, on in items}
    out.update(text=True, results=True)
    return out


def load_text_layers() -> dict[str, bool]:
    """Слои текста из QSettings: выбор сохраняется между запусками."""
    from PySide6.QtCore import QSettings
    import json
    out = default_text_layers()
    try:
        out.update(json.loads(QSettings("EnergoCalc", "EnergoCalc").value(TEXT_LAYER_KEY, "{}", type=str)))
    except (ValueError, TypeError):
        pass
    return out


def save_text_layers(layers: dict[str, bool]) -> None:
    from PySide6.QtCore import QSettings
    import json
    QSettings("EnergoCalc", "EnergoCalc").setValue(TEXT_LAYER_KEY, json.dumps(layers))


RESULT_VIEW_KEY = "schema/result_view"
RESULT_VIEWS = {"pq": "Результаты в мощностях P+jQ", "current": "Результаты в токах"}


def load_result_view() -> str:
    from PySide6.QtCore import QSettings
    v = QSettings("EnergoCalc", "EnergoCalc").value(RESULT_VIEW_KEY, "pq", type=str)
    return v if v in RESULT_VIEWS else "pq"


def save_result_view(view: str) -> None:
    from PySide6.QtCore import QSettings
    QSettings("EnergoCalc", "EnergoCalc").setValue(RESULT_VIEW_KEY, view)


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
        return f"{o.u_nom:g} кВ"
    if field == "type":
        return str(ex.get("type") or getattr(o, "catalog_ref", None) or "")
    if field == "z":
        return f"{o.r:g}+j{o.x:g} Ом"
    if field == "p":
        return f"{o.p:g} МВт"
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

    def text_layer(self, name: str) -> bool:
        sch = self.owner.sch
        layers = getattr(sch, "text_layers", None) or {}
        return layers.get(name, True)

    def shown_fields(self) -> list[str]:
        """Параметры надписи: заданные в окне «Надпись», иначе все включённые слоем текста; выключенный слой
        скрывает параметр везде."""
        explicit = (self.owner.lay.get("label") or {}).get("fields")
        names = explicit if explicit is not None else [f for f, _, _ in FIELDS.get(self.kind, [])]
        sch = self.owner.sch
        if sch is None or not getattr(sch, "text_layers", None):
            return list(self.cfg()["fields"])
        return [f for f in names if self.text_layer(f"{self.kind}.{f}")]

    def lines(self) -> list[str]:
        s, o = self.cfg(), self.owner.obj
        out: list[str] = []
        if not s["hidden"] and self.owner.on("labels"):
            # номер и обозначение в одной строке, остальные параметры каждый своей строкой
            vals = {f: field_text(self.kind, f, o) for f in self.shown_fields()}
            head = " ".join(t for f in ("num", "name") if (t := vals.get(f)))
            if head:
                out.append(head)
            out += [t for f, t in vals.items() if f not in ("num", "name") and t]
            if self.text_layer("text"):
                out += [t for t in s["text"].splitlines() if t.strip()]
        if self.text_layer("results"):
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

    def place(self, pos=None) -> None:
        """Поставить надпись по выбранному положению относительно рамки элемента.
        pos — другое место при раздвижке: сторона или пара сторона и отступ в шагах AWAY_STEP от элемента."""
        s = self.cfg()
        if pos is None:
            pos = getattr(self, "_auto_pos", None) or s["pos"]
        pos, away = pos if isinstance(pos, tuple) else (pos, 0)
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
            if away:
                step = AWAY_STEP * away
                shift = {"right": QPointF(step, 0), "left": QPointF(-step, 0), "bottom": QPointF(0, step)}
                p = {k: v + shift.get(k, QPointF(0, -step)) for k, v in p.items()}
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


# порядок мест при раздвижке надписей: сначала выбранное, затем остальные
AUTO_POSITIONS = ("corner", "right", "top", "left", "bottom")
AWAY_STEP = 12.0  # шаг отступа надписи от элемента при раздвижке, пикселей сцены
DECLUTTER_LIMIT = 4000  # на очень больших схемах раздвижка не делается, чтобы не тормозить


def _hits(label: "LabelItem") -> int:
    """Сколько элементов и надписей задевает рамка надписи, свой провод тоже; надпись на надписи считается дважды."""
    sch = label.scene()
    if sch is None:
        return 0
    r = label.sceneBoundingRect().adjusted(1, 1, -1, -1)
    if r.isEmpty():
        return 0
    n = 0
    for it in sch.items(r):
        if it is label or not it.isVisible():
            continue
        if isinstance(it, LabelItem):
            if it._lines and it.sceneBoundingRect().adjusted(1, 1, -1, -1).intersects(r):
                n += 2
        elif hasattr(it, "key"):
            n += 1
    return n


def declutter(labels) -> int:
    """Раздвинуть надписи: у каждой автоматической надписи, которая налезает на чужой элемент или надпись,
    подбирается место вокруг элемента, где наложений нет или меньше всего: пять сторон и два отступа дальше.
    Надписи, перенесённые мышью, не двигаются. Возвращает число сдвинутых."""
    labels = [lb for lb in labels if lb._lines and lb.cfg()["pos"] != "custom"]
    if len(labels) > DECLUTTER_LIMIT:
        return 0
    moved = 0
    for lb in labels:
        lb._auto_pos = None
        lb.place()
        best = _hits(lb)
        if not best:
            continue
        first = lb.cfg()["pos"]
        choice = None
        for away in (0, 1, 2):
            for pos in AUTO_POSITIONS:
                if away == 0 and pos == first:
                    continue
                lb.place((pos, away))
                h = _hits(lb)
                if h < best:
                    best, choice = h, (pos, away)
                if not h:
                    break
            if not best:
                break
        lb._auto_pos = choice
        lb.place()
        moved += choice is not None
    return moved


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
