"""Адаптер файлов проекта EnergyCS. Только интерфейс: структура формата будет описана по образцам файлов."""

from pathlib import Path

from .model import Network


def import_energycs(path: str | Path) -> Network:
    """Читает проект EnergyCS в Network."""
    raise NotImplementedError("нужны образцы файлов EnergyCS")


def export_energycs(net: Network, path: str | Path) -> None:
    """Записывает Network в файл EnergyCS."""
    raise NotImplementedError("нужны образцы файлов EnergyCS")
