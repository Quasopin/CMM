"""Экспорт схемы: DXF для САПР через ezdxf, SVG и PDF отрисовкой сцены схемы.

Берёт открытую схему с её слоями и раскраской; если схема закрыта, строит сцену из app.network.
"""

from pathlib import Path

from .dxf import LAYER_NAMES, export_dxf

__all__ = ["LAYER_NAMES", "export_dxf", "export_svg", "export_pdf", "register"]

FILTERS = "Чертёж DXF (*.dxf);;Рисунок SVG (*.svg);;Документ PDF (*.pdf)"


def _render(scene, painter, target) -> None:
    from PySide6.QtCore import Qt
    sel = scene.selected_key()
    scene.clearSelection()
    src = scene.itemsBoundingRect().adjusted(-20, -20, 20, 20)
    scene.render(painter, target, src, Qt.KeepAspectRatio)
    if sel:
        scene.select_key(sel)


def export_svg(scene, path: str | Path) -> None:
    from PySide6.QtCore import QRectF, QSize
    from PySide6.QtGui import QPainter
    from PySide6.QtSvg import QSvgGenerator
    r = scene.itemsBoundingRect().adjusted(-20, -20, 20, 20)
    gen = QSvgGenerator()
    gen.setFileName(str(path))
    gen.setSize(QSize(int(r.width()), int(r.height())))
    gen.setViewBox(QRectF(0, 0, r.width(), r.height()))
    gen.setTitle("Схема сети")
    p = QPainter(gen)
    _render(scene, p, QRectF(0, 0, r.width(), r.height()))
    p.end()


def export_pdf(scene, path: str | Path) -> None:
    from PySide6.QtCore import QMarginsF, QRectF
    from PySide6.QtGui import QPageLayout, QPageSize, QPainter, QPdfWriter
    r = scene.itemsBoundingRect()
    w = QPdfWriter(str(path))
    orient = QPageLayout.Landscape if r.width() >= r.height() else QPageLayout.Portrait
    w.setPageLayout(QPageLayout(QPageSize(QPageSize.A3), orient, QMarginsF(10, 10, 10, 10)))
    w.setTitle("Схема сети")
    p = QPainter(w)
    _render(scene, p, QRectF(0, 0, w.width(), w.height()))
    p.end()


def scheme_scene(app):
    """Сцена открытой схемы или временная по текущей модели."""
    sub = app.subwindow("scheme")
    if sub is not None and hasattr(sub.widget(), "scene"):
        return sub.widget().scene
    from ..schema import SchemaScene
    sc = SchemaScene(app.network)
    sc.result = app.pf_result
    sc.show_results = app.pf_result is not None
    sc.refresh()
    return sc


def export_file(app, path: str) -> None:
    sc = scheme_scene(app)
    ext = Path(path).suffix.lower()
    if ext == ".dxf":
        export_dxf(app.network, path, sc.result, sc.color_mode, sc.layers, sc.show_results)
    elif ext == ".svg":
        export_svg(sc, path)
    elif ext == ".pdf":
        export_pdf(sc, path)
    else:
        raise ValueError(f"Неизвестный формат {ext}")


def register(app) -> None:
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    def run():
        base = str(app.path.with_suffix("")) if app.path else "схема"
        path, flt = QFileDialog.getSaveFileName(app.window, "Экспорт схемы", base, FILTERS)
        if not path:
            return
        if not Path(path).suffix:
            path += "." + flt.split("*.")[1][:3]
        try:
            export_file(app, path)
        except Exception as e:  # noqa: BLE001 — показываем пользователю
            QMessageBox.warning(app.window, "Экспорт", f"Не удалось сохранить {path}: {e}")
            return
        app.status(f"Схема сохранена в {path}")

    app.set_handler("file.export", run)
