"""Окно свойств элемента схемы: правит поля записи модели напрямую."""

from dataclasses import fields

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QLineEdit, QSpinBox)

CAPTIONS = {
    "id": "Номер", "name": "Наименование", "u_nom": "Uном, кВ", "kind": "Вид", "u_set": "Uзад, кВ",
    "angle_set": "Угол, град", "from_bus": "Узел начала", "to_bus": "Узел конца", "r": "R, Ом", "x": "X, Ом",
    "b": "B, мкСм", "g": "G, мкСм", "ratio": "Кт", "in_service": "Включено", "catalog_ref": "Марка из справочника",
    "bus": "Узел", "p": "P, МВт", "q": "Q, Мвар", "q_min": "Qmin, Мвар", "q_max": "Qmax, Мвар",
    "s_nom": "Sном, МВА", "model": "Модель", "xd1": "xd штрих, о.е.", "h": "H, с", "d": "Демпфирование",
}
CHOICES = {
    ("Bus", "kind"): ["PQ", "PV", "SLACK"],
    ("Branch", "kind"): ["line", "trafo"],
    ("Generator", "model"): ["classic", "avr"],
    ("Load", "model"): ["const_pq", "const_z", "static_char"],
}
TITLES = {"Bus": "Узел", "Branch": "Ветвь", "Generator": "Генератор", "Load": "Нагрузка"}
SKIP = {"extra"}


class PropertiesDialog(QDialog):
    def __init__(self, obj, parent=None):
        super().__init__(parent)
        self.obj = obj
        cls = type(obj).__name__
        self.setWindowTitle(f"Свойства: {TITLES.get(cls, cls)} {obj.id}")
        form = QFormLayout(self)
        self.editors = {}
        for f in fields(obj):
            if f.name in SKIP:
                continue
            v = getattr(obj, f.name)
            if (cls, f.name) in CHOICES:
                w = QComboBox()
                w.addItems(CHOICES[(cls, f.name)])
                w.setCurrentText(str(v))
            elif isinstance(v, bool):
                w = QCheckBox()
                w.setChecked(v)
            elif isinstance(v, int) and not isinstance(v, bool):
                w = QSpinBox()
                w.setRange(0, 10 ** 7)
                w.setValue(v)
                w.setEnabled(f.name != "id")
            elif isinstance(v, float):
                w = QDoubleSpinBox()
                w.setRange(-1e7, 1e7)
                w.setDecimals(4)
                w.setValue(v)
            else:
                w = QLineEdit("" if v is None else str(v))
            self.editors[f.name] = w
            form.addRow(CAPTIONS.get(f.name, f.name), w)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Применить")
        bb.button(QDialogButtonBox.Cancel).setText("Отмена")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def apply(self) -> None:
        for name, w in self.editors.items():
            old = getattr(self.obj, name)
            if isinstance(w, QComboBox):
                v = w.currentText()
            elif isinstance(w, QCheckBox):
                v = w.isChecked()
            elif isinstance(w, (QSpinBox, QDoubleSpinBox)):
                v = w.value()
            else:
                t = w.text().strip()
                if name == "u_set":
                    try:
                        v = float(t.replace(",", ".")) if t else None
                    except ValueError:
                        v = old
                elif isinstance(old, str):
                    v = t
                else:
                    v = t or None
            setattr(self.obj, name, v)
