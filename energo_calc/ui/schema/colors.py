"""Расцветка схемы по классу напряжения. Цвета заданы словами Qt по шкале спецификации 2, раздел 3.19."""

from PySide6.QtGui import QColor

from .. import theme

# Uном кВ → цвет; объект с Uном не ниже границы получает цвет
VOLTAGE_COLORS: list[tuple[float, str]] = [
    (500, "darkcyan"), (330, "teal"), (220, "green"), (150, "olive"), (110, "purple"),
    (35, "crimson"), (20, "red"), (10, "darkorange"), (6, "blue"), (0, "black"),
]
OFF_COLOR = "gray"
SELECTED_COLOR = "red"


def voltage_color(u_nom: float, enabled: bool = True) -> QColor:
    if not enabled:
        return theme.color(OFF_COLOR)
    for border, name in VOLTAGE_COLORS:
        if u_nom >= border:
            return theme.color(name)
    return theme.color("black")
