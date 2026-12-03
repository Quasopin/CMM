"""Оболочка: главное окно с вкладками окон, меню, панель инструментов, файлы модели. Точка входа main."""

from .context import App
from .window import MainWindow, main

__all__ = ["App", "MainWindow", "main"]
