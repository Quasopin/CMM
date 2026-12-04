"""Меню Правка для таблиц и схемы: файл, Word, Excel, поиск, закрепление столбцов, текст, калька, NanoCAD."""

import json
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox, QTableView, QTableWidget

from ..results.tables import Table
from .widgets import open_file, table_to_excel, table_to_word, temp_path

FRAGMENT_FILTER = "Фрагмент схемы *.ecsfrag.json"


# ---------- активное окно ----------

def active_widget(app):
    sub = app.area.activeSubWindow() if app.area else None
    return sub.widget() if sub else None


def table_form(app):
    from ..tables.forms import TableForm
    w = active_widget(app)
    return w if isinstance(w, TableForm) else None


def editor(app):
    from ..schema import SchemaEditor
    w = active_widget(app)
    return w if isinstance(w, SchemaEditor) else None


def any_view(app) -> QTableView | None:
    """Таблица активного окна: TableForm, окно отчёта или любая другая с QTableView."""
    w = active_widget(app)
    if w is None:
        return None
    if isinstance(w, QTableView):
        return w
    v = getattr(w, "view", None)
    if isinstance(v, QTableView):
        return v
    for v in w.findChildren(QTableView):
        if v.isVisible() and not v.isHidden():
            return v
    return None


def view_table(view: QTableView, title: str = "Таблица") -> Table:
    """Видимые строки и столбцы таблицы как Table."""
    m = view.model()
    cols = [c for c in range(m.columnCount()) if not view.isColumnHidden(c)]
    head = [str(m.headerData(c, Qt.Horizontal) or "").replace("\n", ", ").strip(", ") for c in cols]
    rows = []
    for r in range(m.rowCount()):
        if view.isRowHidden(r):
            continue
        rows.append([_cell(m.index(r, c).data(Qt.DisplayRole)) for c in cols])
    return Table(title, head, rows)


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, (int, float)):
        return v
    t = str(v)
    try:
        return float(t.replace(",", ".").replace(" ", "")) if t and t.replace(",", "").replace(".", "").replace("-", "").isdigit() else t
    except ValueError:
        return t


def _title(app) -> str:
    w = active_widget(app)
    return w.windowTitle() if w is not None else "Таблица"


def _need_table(app) -> QTableView | None:
    v = any_view(app)
    if v is None:
        QMessageBox.information(app.window, "Правка", "Откройте таблицу")
    return v


# ---------- таблицы ----------

def copy_to_file(app) -> None:
    if (ed := editor(app)) is not None:
        return scheme_to_file(app, ed)
    v = _need_table(app)
    if v is None:
        return
    from ..results.export import table_to_csv
    path, _ = QFileDialog.getSaveFileName(app.window, "Копировать в файл", f"{_title(app)}.csv",
                                          "Таблица CSV *.csv;;Книга Excel *.xlsx")
    if not path:
        return
    t = view_table(v, _title(app))
    if path.endswith(".xlsx"):
        Path(path).write_bytes(table_to_excel(t).read_bytes())
    else:
        table_to_csv(t, path)
    app.status(f"Таблица записана: {path}")


def load_from_file(app) -> None:
    if (f := table_form(app)) is not None:
        f.import_excel()
    elif (ed := editor(app)) is not None:
        paste_file(app, ed)
    else:
        QMessageBox.information(app.window, "Загрузить из файла", "Откройте таблицу исходных данных")


def to_word(app) -> None:
    v = _need_table(app)
    if v is not None:
        open_file(table_to_word(view_table(v, _title(app))))


def to_excel(app) -> None:
    if (f := table_form(app)) is not None:
        from ..tables import grid
        path = temp_path(f"{f.spec.title}.xlsx")
        try:
            grid.export_xlsx(f.spec, f.ctx, str(path), f.model.objects)
        except ImportError:
            path = table_to_excel(view_table(f.view, f.spec.title))
        open_file(path)
        return
    v = _need_table(app)
    if v is not None:
        open_file(table_to_excel(view_table(v, _title(app))))


def from_excel(app) -> None:
    """Принять из MS Excel: блок, скопированный в Excel, вставляется с текущей ячейки; без буфера — файл."""
    f = table_form(app)
    if f is None:
        QMessageBox.information(app.window, "Принять из MS Excel", "Откройте таблицу исходных данных")
        return
    text = QGuiApplication.clipboard().text()
    if "\t" in text or "\n" in text.strip():
        if not f.view.cells():
            f.view.setCurrentIndex(f.model.index(0, 0))
        f.paste_row()
        app.status("Данные из Excel вставлены с текущей ячейки")
    else:
        f.import_excel()


def select_row(app) -> None:
    v = _need_table(app)
    if v is None:
        return
    rows = {i.row() for i in v.selectionModel().selectedIndexes()} or {v.currentIndex().row()}
    sm = v.selectionModel()
    for r in rows:
        if r >= 0:
            sm.select(v.model().index(r, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)


_find = {"text": ""}


def find(app, again: bool = False) -> None:
    if (ed := editor(app)) is not None:
        return find_on_scheme(app, ed, again)
    v = _need_table(app)
    if v is None:
        return
    if not again or not _find["text"]:
        text, ok = QInputDialog.getText(app.window, "Найти", "Номер, название или значение", text=_find["text"])
        if not ok or not text.strip():
            return
        _find["text"] = text.strip()
    needle = _find["text"].casefold()
    m = v.model()
    rows, cols = m.rowCount(), m.columnCount()
    cur = v.currentIndex()
    start = (cur.row() * cols + cur.column() + 1) if cur.isValid() and again else 0
    for k in range(rows * cols):
        pos = (start + k) % (rows * cols)
        r, c = divmod(pos, cols)
        if v.isRowHidden(r) or v.isColumnHidden(c):
            continue
        val = str(m.index(r, c).data(Qt.DisplayRole) or "")
        if needle == val.casefold() or (len(needle) > 1 and needle in val.casefold()):
            v.setCurrentIndex(m.index(r, c))
            v.scrollTo(m.index(r, c))
            return
    QMessageBox.information(app.window, "Найти", f"«{_find['text']}» не найдено")


def freeze(app, on: bool) -> None:
    f = table_form(app)
    if f is None:
        QMessageBox.information(app.window, "Заморозить", "Откройте таблицу исходных данных")
        return
    view = f.view
    n = max(view.currentIndex().column() + 1, 1) if on else 0
    view.n_frozen = n
    view.sync_frozen()
    app.status(f"Закреплено столбцов: {n}" if n else "Столбцы разморожены")


# ---------- схема ----------

def find_on_scheme(app, ed, again: bool = False) -> None:
    if not again or not _find["text"]:
        text, ok = QInputDialog.getText(app.window, "Найти на схеме", "Номер узла или название", text=_find["text"])
        if not ok or not text.strip():
            return
        _find["text"] = text.strip()
    needle = _find["text"].casefold()
    net = ed.network()
    hits = [f"bus:{b.id}" for b in net.buses if str(b.id) == needle or (needle in b.name.casefold())]
    hits += [f"branch:{br.id}" for br in net.branches if needle in str(br.extra.get("label", "")).casefold()]
    hits = [k for k in hits if k in ed.scene.items_by_key]
    if not hits:
        QMessageBox.information(app.window, "Найти", f"«{_find['text']}» на схеме не найдено")
        return
    cur = ed.scene.selected_key()
    key = hits[(hits.index(cur) + 1) % len(hits)] if again and cur in hits else hits[0]
    ed.select(key)
    app.select(key)


def scheme_to_file(app, ed) -> None:
    """Выделенный фрагмент в файл; без выделения вся схема рисунком или чертежом."""
    frag = ed.scene.copy_selection()
    if frag is None:
        app.action("file.export").trigger()
        return
    path, _ = QFileDialog.getSaveFileName(app.window, "Копировать фрагмент в файл", "фрагмент.ecsfrag.json",
                                          FRAGMENT_FILTER)
    if path:
        Path(path).write_text(json.dumps(frag, ensure_ascii=False, indent=1, default=_json_default), encoding="utf-8")
        app.status(f"Фрагмент записан: узлов {len(frag.get('buses', []))}")


def _json_default(o):
    from dataclasses import asdict, is_dataclass
    if is_dataclass(o):
        return asdict(o)
    raise TypeError(type(o).__name__)


def paste_file(app, ed=None) -> None:
    ed = ed or editor(app)
    if ed is None:
        QMessageBox.information(app.window, "Вставить из файла", "Откройте окно схемы")
        return
    if not ed.scene.edit_mode:
        QMessageBox.information(app.window, "Вставить из файла", "Включите режим редактирования")
        return
    path, _ = QFileDialog.getOpenFileName(app.window, "Вставить из файла", "", FRAGMENT_FILTER + ";;Все файлы *")
    if not path:
        return
    try:
        frag = _fragment_from_json(json.loads(Path(path).read_text(encoding="utf-8")))
        keys = ed.scene.paste(frag)
    except Exception as e:  # noqa: BLE001 — чужой файл
        QMessageBox.warning(app.window, "Вставить из файла", f"Файл не прочитан: {e}")
        return
    app.status(f"Вставлено узлов: {len(keys)}")


def _fragment_from_json(d: dict) -> dict:
    """Фрагмент из файла: объекты модели восстанавливаются из словарей."""
    from dataclasses import fields
    from ...core.model import Branch, Bus, Generator, Load
    out = dict(d)
    for key, cls in (("buses", Bus), ("branches", Branch), ("generators", Generator), ("loads", Load)):
        if key in d:
            names = {f.name for f in fields(cls)}
            out[key] = [x if not isinstance(x, dict) else cls(**{k: v for k, v in x.items() if k in names})
                        for x in d[key]]
    return out


def add_text(app) -> None:
    from ..schema import extras
    ed = editor(app) or (app.show_window("scheme").widget() if app.show_window("scheme") else None)
    if ed is None:
        return
    if not ed.scene.edit_mode:
        QMessageBox.information(app.window, "Добавить текст", "Включите режим редактирования")
        return
    text, ok = QInputDialog.getMultiLineText(app.window, "Добавить текст", "Текст заметки на схеме")
    if not ok or not text.strip():
        return
    layers = extras.text_layers(ed.network())
    layer, ok = QInputDialog.getItem(app.window, "Добавить текст", "Слой заметок", layers, 0, True)
    if not ok:
        return
    pos = ed.view.mapFromGlobal(QCursor.pos())
    at = ed.view.mapToScene(pos) if ed.view.viewport().rect().contains(pos) else \
        ed.view.mapToScene(ed.view.viewport().rect().center())
    extras.add_text(ed.scene, at, text, layer)
    app.status("Текст добавлен, двойной щелчок меняет его, Del удаляет")


def tracing(app) -> None:
    """Калька: рисунок-подложка под схемой для обрисовки, например скан или карта."""
    act = app.action("edit.tracing")
    net = app.network
    tr = net.extra.get("tracing") or {}
    if act.isChecked():
        if not tr.get("path") or not Path(tr["path"]).exists():
            path, _ = QFileDialog.getOpenFileName(app.window, "Калька: рисунок под схему", "",
                                                  "Рисунки *.png *.jpg *.jpeg *.bmp *.gif")
            if not path:
                act.setChecked(False)
                return
            op, ok = QInputDialog.getInt(app.window, "Калька", "Прозрачность рисунка, процентов видимости", 35, 5, 100)
            tr = {"path": path, "x": 0, "y": 0, "scale": 1.0, "opacity": (op if ok else 35) / 100}
        tr["on"] = True
    else:
        tr["on"] = False
    net.extra["tracing"] = tr
    if (sub := app.subwindow("scheme")) is not None:
        sub.widget().scene.rebuild()
    app.mark_modified()


def tracing_settings(app) -> None:
    tr = app.network.extra.get("tracing")
    if not tr:
        app.action("edit.tracing").setChecked(True)
        return tracing(app)
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QSpinBox
    dlg = QDialog(app.window)
    dlg.setWindowTitle("Калька")
    form = QFormLayout(dlg)
    x, y = QDoubleSpinBox(minimum=-1e5, maximum=1e5), QDoubleSpinBox(minimum=-1e5, maximum=1e5)
    sc = QDoubleSpinBox(minimum=0.01, maximum=100, decimals=3, singleStep=0.1)
    op = QSpinBox(minimum=5, maximum=100)
    x.setValue(float(tr.get("x", 0)))
    y.setValue(float(tr.get("y", 0)))
    sc.setValue(float(tr.get("scale", 1)))
    op.setValue(int(float(tr.get("opacity", 0.35)) * 100))
    for label, w in (("Сдвиг X, клеток", x), ("Сдвиг Y, клеток", y), ("Масштаб рисунка", sc), ("Видимость, %", op)):
        form.addRow(label, w)
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    form.addRow(bb)
    if dlg.exec():
        tr.update(x=x.value(), y=y.value(), scale=sc.value(), opacity=op.value() / 100)
        if (sub := app.subwindow("scheme")) is not None:
            sub.widget().scene.rebuild()
        app.mark_modified()


def to_cad(app) -> None:
    """Передать в NanoCAD: чертёж DXF открывается в NanoCAD из параметров программы или в программе для DXF."""
    from ..export import export_file
    base = app.path.name.replace(".ecs.json", "") if app.path else "схема"
    path = (app.path.parent if app.path else temp_path("x").parent) / f"{base}.dxf"
    try:
        export_file(app, str(path))
    except ImportError:
        QMessageBox.warning(app.window, "Передать в NanoCAD",
                            "Для чертежа DXF нужен пакет ezdxf. Установите его командой pip install ezdxf")
        return
    except Exception as e:  # noqa: BLE001
        QMessageBox.warning(app.window, "Передать в NanoCAD", f"Чертёж не записан: {e}")
        return
    cad = str(app.settings.value("options/nanocad", "") or "")
    if cad and Path(cad).exists():
        from PySide6.QtCore import QProcess
        QProcess.startDetached(cad, [str(path)])
    else:
        open_file(path)
    app.status(f"Чертёж передан: {path}")
