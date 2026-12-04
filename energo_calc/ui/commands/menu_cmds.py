"""Пункты меню Файл, Данные, Результаты, Фидеры, Замеры, Сервис, Справочник и Справка."""

import csv
import json
import shutil
from datetime import date, datetime
from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QInputDialog,
                               QLineEdit, QMessageBox, QSpinBox, QTextBrowser, QTreeWidget, QTreeWidgetItem,
                               QWidget)

from ...core.io_json import load_network, save_network
from ...losses.settings import HOURS
from ..results.tables import NO_REGION, Table
from . import model_ops
from .widgets import RecordsEditor, ReportWindow


def ask(app, title, text) -> bool:
    return QMessageBox.question(app.window, title, text) == QMessageBox.Yes


def report(app, key: str, title: str, build) -> None:
    """Окно отчёта-одиночка: при повторном вызове обновляется."""
    if not app.has_window(key):
        app.register_window(key, title, lambda a: ReportWindow(a, title, build))
    sub = app.show_window(key)
    if sub is not None:
        w = sub.widget()
        w.build = build  # повторный вызов, например сравнение с другим файлом, строит заново
        w.setWindowTitle(title)
        w.refresh()


def editor_window(app, key: str, factory) -> QWidget | None:
    if not app.has_window(key):
        app.register_window(key, "", factory)
    sub = app.show_window(key)
    return sub.widget() if sub else None


def ensure_pf(app):
    """Результат расчёта режима; если его нет, режим считается."""
    if app.pf_result is None and app.network.buses:
        from ...statics import solve_power_flow
        app.set_results(pf=solve_power_flow(app.network))
    if app.pf_result is None:
        raise ValueError("Нет расчёта режима: модель пуста")
    if not app.pf_result.converged:
        raise ValueError("Режим не сошёлся, результаты недостоверны")
    return app.pf_result


# ---------- Файл ----------

def compare(app) -> None:
    path, _ = QFileDialog.getOpenFileName(app.window, "Сравнить с моделью", "", "Модель *.ecs.json;;Все файлы *")
    if not path:
        return
    try:
        other = load_network(path)
    except Exception as e:  # noqa: BLE001
        QMessageBox.warning(app.window, "Сравнить", f"Файл не прочитан: {e}")
        return
    report(app, "compare", f"Сравнение с {Path(path).name}", lambda a: model_ops.compare(a.network, other))


def import_menu(app) -> None:
    items = ["Все таблицы из Excel", "Таблица активного окна из Excel или CSV", "Графики нагрузки из CSV"]
    text, ok = QInputDialog.getItem(app.window, "Импорт", "Что загрузить", items, 0, False)
    if not ok:
        return
    if text == items[0]:
        app.action("data.import_excel").trigger()
    elif text == items[1]:
        app.action("edit.load_from_file").trigger()
    else:
        import_curves(app)


def import_curves(app) -> None:
    """CSV: номер узла или default и 24 коэффициента P; строка может начинаться с заголовка."""
    from ...losses.settings import set_bus_curve
    path, _ = QFileDialog.getOpenFileName(app.window, "Графики нагрузки", "", "CSV *.csv *.txt")
    if not path:
        return
    n, bad = 0, []
    text = Path(path).read_text(encoding="utf-8-sig")
    delim = ";" if ";" in text.splitlines()[0] else "," if text else ";"
    for i, row in enumerate(csv.reader(text.splitlines(), delimiter=delim)):
        try:
            vals = [float(x.replace(",", ".")) for x in row[1:HOURS + 1]]
            if len(vals) != HOURS:
                raise ValueError
            set_bus_curve(app.network, row[0].strip(), vals)
            n += 1
        except (ValueError, IndexError):
            if i:
                bad.append(i + 1)
    app.mark_modified()
    app.status(f"Загружено графиков: {n}" + (f", пропущены строки {bad[:5]}" if bad else ""), 8000)


def backup_path(path: Path) -> Path:
    return path.with_name(path.name + ".bak")


def restore(app) -> None:
    if app.path is None or not backup_path(app.path).exists():
        QMessageBox.information(app.window, "Восстановить", "Резервной копии нет. Она создаётся при каждом сохранении "
                                "модели, предыдущая версия файла с расширением bak")
        return
    bak = backup_path(app.path)
    when = datetime.fromtimestamp(bak.stat().st_mtime).strftime("%d.%m.%Y %H:%M")
    if not ask(app, "Восстановить", f"Загрузить предыдущую версию модели от {when}? Текущие несохранённые правки "
                                    "пропадут, файл перезапишется только при сохранении"):
        return
    path = app.path
    app.set_network(load_network(bak), path)
    app.mark_modified()
    app.status(f"Восстановлена версия от {when}")


def templates_dir() -> Path:
    from ..shell.context import APP_DIR
    d = APP_DIR / "templates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_template(app) -> None:
    name, ok = QInputDialog.getText(app.window, "Шаблон модели", "Название шаблона", text=app.network.name)
    if not ok or not name.strip():
        return
    path = templates_dir() / f"{name.strip()}.ecs.json"
    if path.exists() and not ask(app, "Шаблон модели", f"Шаблон «{name}» уже есть. Заменить?"):
        return
    save_network(app.network, path)
    app.status(f"Шаблон сохранён: {path}")


def new_from_template(app) -> None:
    names = sorted(p.name[:-9] for p in templates_dir().glob("*.ecs.json"))
    if not names:
        QMessageBox.information(app.window, "Создать по шаблону", "Шаблонов нет. Сохраните модель командой "
                                "Файл, Сохранить в качестве шаблона модели")
        return
    name, ok = QInputDialog.getItem(app.window, "Создать по шаблону", "Шаблон", names, 0, False)
    if ok and app.window._confirm_discard():
        net = load_network(templates_dir() / f"{name}.ecs.json")
        net.name = "Новая модель"
        app.set_network(net)


# ---------- Данные ----------

def areas_rows(app) -> list[dict]:
    """Районы модели: Network.extra["areas"] дополняется районами, указанными в узлах."""
    net = app.network
    areas = net.extra.setdefault("areas", [])
    have = {a.get("name") for a in areas}
    for r in sorted({b.extra.get("region") for b in net.buses if b.extra.get("region")} - have):
        areas.append({"num": len(areas) + 1, "name": r, "parent": "", "comment": ""})
    for a in areas:
        ids = {b.id for b in net.buses if b.extra.get("region") == a.get("name")}
        a["nodes"] = len(ids)
        a["p_load"] = round(sum(x.p for x in net.loads if x.bus in ids and x.in_service), 3)
    return areas


def areas_window(app) -> None:
    def rename():
        w = editor_window(app, "areas_tbl", make)
        rec = w.current_row()
        if rec is None:
            return
        old = rec.get("_old") or rec.get("name")
        new, ok = QInputDialog.getText(app.window, "Район", "Новое название района", text=old)
        if ok and new.strip() and new.strip() != old:
            for b in app.network.buses:
                if b.extra.get("region") == old:
                    b.extra["region"] = new.strip()
            for a in app.network.extra.get("areas", []):
                if a.get("parent") == old:
                    a["parent"] = new.strip()
            rec["name"] = new.strip()
            app.mark_modified()
            w.reload()

    def make(a):
        w = RecordsEditor(a, "Районы", [("num", "Номер", "int"), ("name", "Наименование", "str"),
                                        ("parent", "Входит в район", "choice"), ("comment", "Примечание", "str"),
                                        ("nodes", "Узлов", "ro"), ("p_load", "P нагр, МВт", "ro")],
                          lambda: areas_rows(a), "Район узла задаётся в таблице узлов",
                          choices={"parent": lambda: [""] + [x.get("name") for x in a.network.extra.get("areas", [])]},
                          buttons=[("Переименовать в узлах", rename)],
                          new_row=lambda: {"num": len(a.network.extra.get("areas", [])) + 1, "name": "Новый район"})
        w.setProperty("window_key", "areas")
        return w
    editor_window(app, "areas_tbl", make)


def area_tree(app) -> None:
    def make(a):
        w = QTreeWidget()
        w.setWindowTitle("Структура районов")
        w.setProperty("window_kind", "table")
        w.setHeaderLabels(["Район", "Узлов", "P нагр, МВт", "Uном, кВ"])

        def fill():
            w.clear()
            rows = areas_rows(a)
            items = {}
            for r in rows:
                buses = [b for b in a.network.buses if b.extra.get("region") == r["name"]]
                items[r["name"]] = QTreeWidgetItem([r["name"], str(r["nodes"]), f"{r['p_load']:g}",
                                                    ", ".join(f"{u:g}" for u in sorted({b.u_nom for b in buses},
                                                                                         reverse=True))])
            for r in rows:
                parent = items.get(r.get("parent"))
                (parent.addChild if parent and parent is not items[r["name"]] else w.addTopLevelItem)(items[r["name"]])
            rest = [b for b in a.network.buses if not b.extra.get("region")]
            if rest:
                w.addTopLevelItem(QTreeWidgetItem([NO_REGION, str(len(rest)), "", ""]))
            w.expandAll()
            for c in range(4):
                w.resizeColumnToContents(c)
        a.network_replaced.connect(fill)
        a.network_changed.connect(fill)
        fill()
        return w
    editor_window(app, "area_tree", make)


def periods_window(app) -> None:
    editor_window(app, "periods", lambda a: RecordsEditor(
        a, "Периоды ввода объектов", [("num", "Номер периода", "int"), ("name", "Наименование", "str"),
                                      ("date", "Дата ввода", "str"), ("comment", "Примечание", "str")],
        lambda: a.network.extra.setdefault("periods", []),
        "Номер периода указывается у ветвей и объектов в столбце Период",
        new_row=lambda: {"num": len(a.network.extra.get("periods", [])) + 1, "name": "", "date": str(date.today())}))


def trends_window(app) -> None:
    def apply():
        rows = app.network.extra.get("trends", [])
        nums = sorted({int(r.get("period") or 0) for r in rows})
        if not nums:
            return
        p, ok = QInputDialog.getItem(app.window, "Нагрузки по периодам", "Применить коэффициенты периода",
                                     [str(n) for n in nums], len(nums) - 1, False)
        if not ok or not ask(app, "Нагрузки по периодам", f"Умножить нагрузки районов на коэффициенты периода {p}? "
                                                          "Правку можно не сохранять, если результат не нужен"):
            return
        n = apply_trend(app.network, int(p))
        app.mark_modified()
        app.status(f"Изменено нагрузок: {n}")

    editor_window(app, "trends", lambda a: RecordsEditor(
        a, "Нагрузки по периодам, тренды", [("region", "Район", "choice"), ("period", "Период", "int"),
                                            ("k_p", "Коэфф. P", "float"), ("k_q", "Коэфф. Q", "float"),
                                            ("comment", "Примечание", "str")],
        lambda: a.network.extra.setdefault("trends", []), "Пустой район относится ко всем узлам",
        choices={"region": lambda: [""] + sorted({b.extra.get("region") for b in a.network.buses
                                                  if b.extra.get("region")})},
        buttons=[("Применить к нагрузкам", apply)],
        new_row=lambda: {"region": "", "period": 1, "k_p": 1.0, "k_q": 1.0}))


def apply_trend(net, period: int) -> int:
    """Нагрузки умножаются на коэффициенты тренда периода: свой район, иначе строка без района."""
    rows = [r for r in net.extra.get("trends", []) if int(r.get("period") or 0) == period]
    by_region = {r.get("region") or "": r for r in rows}
    n = 0
    for ld in net.loads:
        reg = net.bus(ld.bus).extra.get("region") or ""
        r = by_region.get(reg) or by_region.get("")
        if r is None:
            continue
        ld.p *= float(r.get("k_p") or 1)
        ld.q *= float(r.get("k_q") or r.get("k_p") or 1)
        n += 1
    return n


def sections_window(app) -> None:
    """Участки линий: линия из участков разных марок и длин; R, X, B ветви равны сумме участков."""
    def from_catalog():
        w = editor_window(app, "line_sections", make)
        rec = w.current_row()
        if rec is None or app.database is None:
            return
        lines = app.database.catalog_find("line")
        names = [e["name"] for e in lines]
        if not names:
            return
        name, ok = QInputDialog.getItem(app.window, "Марка провода", "Марка", names, 0, False)
        if ok:
            prm = lines[names.index(name)]["params"]
            rec.update(wire=name, r0=float(prm.get("r0", 0)), x0=float(prm.get("x0", 0)), b0=float(prm.get("b0", 0)))
            app.mark_modified()
            w.reload()

    def recalc():
        n = apply_sections(app.network)
        app.mark_modified()
        app.status(f"Пересчитано линий: {n}")

    def make(a):
        return RecordsEditor(
            a, "Участки линий", [("branch", "Номер ветви", "int"), ("n", "Участок", "int"), ("wire", "Марка", "str"),
                                 ("length", "Длина, км", "float"), ("r0", "r0, Ом/км", "float"),
                                 ("x0", "x0, Ом/км", "float"), ("b0", "b0, мкСм/км", "float")],
            lambda: a.network.extra.setdefault("line_sections", []),
            "Номер ветви как в таблице ветвей. Пересчёт записывает в ветвь сумму участков",
            buttons=[("Марка из справочника", from_catalog), ("Пересчитать ветви", recalc)],
            new_row=lambda: {"branch": int(a.selection[7:]) if a.selection.startswith("branch:") else 0, "n": 1,
                             "wire": "", "length": 1.0, "r0": 0.0, "x0": 0.0, "b0": 0.0})
    editor_window(app, "line_sections", make)


def apply_sections(net) -> int:
    groups: dict[int, list] = {}
    for s in net.extra.get("line_sections", []):
        groups.setdefault(int(s.get("branch") or 0), []).append(s)
    n = 0
    for br in net.branches:
        secs = groups.get(br.id)
        if not secs or br.kind != "line":
            continue
        br.r = sum(float(s.get("r0") or 0) * float(s.get("length") or 0) for s in secs)
        br.x = sum(float(s.get("x0") or 0) * float(s.get("length") or 0) for s in secs)
        br.b = sum(float(s.get("b0") or 0) * float(s.get("length") or 0) for s in secs)
        br.extra["length"] = sum(float(s.get("length") or 0) for s in secs)
        br.extra["label"] = br.extra.get("label") or "+".join(str(s.get("wire", "")) for s in secs)
        n += 1
    return n


# ---------- Фидеры ----------

def feeders(app):
    from ..tools.feeders_window import feeders_of
    return feeders_of(app.network)


def _pick_feeder(app, title: str):
    fs = feeders(app)
    if not fs:
        QMessageBox.information(app.window, title, "Фидеров нет. Задайте обозначение фидера у головной ветви в окне "
                                "Фидеры, Схемные параметры")
        app.action("feed.scheme_params").trigger()
        return None
    names = [f"{f.get('name')} ветвь {bid}" for bid, f in fs.items()]
    if len(names) == 1:
        return next(iter(fs))
    text, ok = QInputDialog.getItem(app.window, title, "Фидер", names, 0, False)
    return list(fs)[names.index(text)] if ok else None


def _head_values(app, bid, title):
    f = feeders(app)[bid]
    net = app.network
    br = next(b for b in net.branches if b.id == bid)
    f.setdefault("u", net.bus(br.from_bus).u_set or net.bus(br.from_bus).u_nom)
    if not f.get("p"):
        QMessageBox.information(app.window, title, f"Для фидера {f.get('name')} задайте отпуск P и Q в окне Фидеры, "
                                "Установившийся режим")
        app.action("feed.steady").trigger()
        return None
    return f


def feeder_settings(app) -> None:
    s = app.network.extra.setdefault("feeder_settings", {})
    dlg = QDialog(app.window)
    dlg.setWindowTitle("Настройка расчета фидера")
    form = QFormLayout(dlg)
    u_dev = QLineEdit(str(s.get("u_dev", 5)))
    cos = QLineEdit(str(s.get("cos", 0.9)))
    ask_sh = QCheckBox("Предлагать мощность при нехватке отпуска на потери")
    ask_sh.setChecked(s.get("ask", True))
    form.addRow("Допустимое отклонение U, %", u_dev)
    form.addRow("cosφ отпуска по умолчанию", cos)
    form.addRow(ask_sh)
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    form.addRow(bb)
    if dlg.exec():
        try:
            s.update(u_dev=float(u_dev.text().replace(",", ".")), cos=float(cos.text().replace(",", ".")),
                     ask=ask_sh.isChecked())
        except ValueError:
            QMessageBox.warning(app.window, "Фидеры", "Нужны числа")
            return
        app.mark_modified()


def feeder_umin_umax(app) -> None:
    from ...statics.feeder_daily import feeder_daily
    bid = _pick_feeder(app, "Расчет Umin-Umax по графикам")
    if bid is None or (f := _head_values(app, bid, "Расчет Umin-Umax")) is None:
        return
    dev = float(app.network.extra.get("feeder_settings", {}).get("u_dev", 5))

    def build(a):
        net = a.network
        res = feeder_daily(net, bid, f["u"], f["p"], f.get("q", 0.0), f.get("name", ""))
        t = Table(f"Umin-Umax фидера {f.get('name')} по суточным графикам",
                  ["Узел", "Наименование", "Uном, кВ", "Umin, кВ", "Час min", "dUmin, %", "Umax, кВ", "Час max",
                   "dUmax, %", "Замечание"])
        for r in res.buses:
            b = net.bus(r.bus)
            dl, dh = (r.u_min / b.u_nom - 1) * 100, (r.u_max / b.u_nom - 1) * 100
            note = "ниже допустимого" if dl < -dev else "выше допустимого" if dh > dev else ""
            t.rows.append([b.id, b.name, b.u_nom, r.u_min, r.h_min, dl, r.u_max, r.h_max, dh, note])
            t.keys.append(f"bus:{b.id}")
            t.classes.append(b.u_nom)
        t.rows.append(["", "Потери за сутки, МВт·ч", "", None, None, None, sum(res.dp_hours), None, None, ""])
        t.classes.append(0)
        a.network.extra.setdefault("feeder_daily", {})[str(bid)] = res.dp_hours
        return t
    report(app, "feed_umin_umax", "Umin-Umax фидера", build)


def feeder_kt(app) -> None:
    from ...statics.feeder_daily import apply_kt, determine_kt
    bid = _pick_feeder(app, "Определение Кт")
    if bid is None or (f := _head_values(app, bid, "Определение Кт")) is None:
        return
    try:
        res = determine_kt(app.network, bid, f["u"], f["p"], f.get("q", 0.0))
    except ValueError as e:
        QMessageBox.warning(app.window, "Определение Кт", str(e))
        return
    text = (f"Фидер {f.get('name')}\nОтпуск {f['p']:g} МВт, {f.get('q', 0):g} Мвар, cosφ {res.cos:.3f}\n"
            f"Трансформаторов ТП {len(res.trafos)}, суммарная Sном {res.s_nom:.3f} МВА\n"
            f"Потери в фидере {res.dp:.4f} МВт\nКоэффициент загрузки Кт = {res.kt:.3f}\n\n"
            "Задать нагрузки ТП фидера равными Кт·Sном?")
    if QMessageBox.question(app.window, "Определение Кт", text.replace(".", ",")) == QMessageBox.Yes:
        apply_kt(app.network, res)
        f["kt"] = round(res.kt, 4)
        app.mark_modified()
        app.status(f"Нагрузки ТП заданы по Кт {res.kt:.3f}")


def feeder_main_branches(app) -> None:
    from ...statics.feeders import FeederRingError, feeder_tree

    def build(a):
        t = Table("Фидеры, главные ветви", ["Фидер", "Головная ветвь", "Элементов", "Главная ветвь до узла",
                                            "Длина главной ветви, км", "Путь главной ветви"])
        for bid, f in feeders(a).items():
            try:
                elems = feeder_tree(a.network, bid)
            except (FeederRingError, StopIteration):
                t.rows.append([f.get("name"), bid, None, "кольцо или нет ветви", None, ""])
                t.classes.append(0)
                continue
            by_child = {e.child: e for e in elems}
            dist = {}
            for e in elems:
                dist[e.child] = dist.get(e.parent, 0.0) + float(e.branch.extra.get("length") or 0)
            far = max(dist, key=lambda k: (dist[k], by_child[k].depth))
            path, cur = [], far
            while cur in by_child:
                path.append(cur)
                cur = by_child[cur].parent
            path.append(cur)
            t.rows.append([f.get("name"), f"{elems[0].parent}-{elems[0].child}", len(elems), far, dist[far],
                           "-".join(str(x) for x in reversed(path))])
            t.keys.append(f"branch:{bid}")
            t.classes.append(0)
        return t
    report(app, "feed_main", "Фидеры, главные ветви", build)


def feeder_plots(app) -> None:
    """Суточный график фидера: коэффициенты графика столбцами, потери по часам линией."""
    from ...losses.settings import bus_curve
    from ..losses.chart import CurveChart
    bid = _pick_feeder(app, "Графики фидеров")
    if bid is None:
        return
    net = app.network
    br = next(b for b in net.branches if b.id == bid)
    kp, _kq = bus_curve(net, br.from_bus)
    f = feeders(app)[bid]
    lines = [("P отпуска, МВт", "blue", [k * float(f.get("p") or 0) for k in kp])]
    dp = net.extra.get("feeder_daily", {}).get(str(bid))
    if dp:
        lines.append(("Потери P, МВт", "red", dp))
    w = CurveChart()
    w.setWindowTitle(f"График фидера {f.get('name')}")
    w.setProperty("window_kind", "table")
    w.set_data(kp, lines)
    app.add_subwindow(w)
    if not dp:
        app.status("Потери по часам появятся после расчёта Umin-Umax по графикам")


# ---------- Замеры ----------

def meas(app) -> dict:
    m = app.network.extra.setdefault("measurements", {})
    m.setdefault("date", str(date.today()))
    m.setdefault("items", [])
    return m


MEAS_COLS = [("obj", "Объект", "str"), ("p", "P, МВт", "float"), ("q", "Q, Мвар", "float"), ("u", "U, кВ", "float"),
             ("i", "I, А", "float"), ("date", "Дата", "str"), ("comment", "Примечание", "str")]


def meas_date(app) -> None:
    m = meas(app)
    text, ok = QInputDialog.getText(app.window, "Дата замера", "Дата замера, ГГГГ-ММ-ДД", text=m["date"])
    if ok and text.strip():
        m["date"] = text.strip()
        app.mark_modified()
        app.status(f"Дата замера {m['date']}")


def meas_edit(app) -> QWidget | None:
    return editor_window(app, "measurements", lambda a: RecordsEditor(
        a, "Замеры", MEAS_COLS, lambda: meas(a)["items"],
        "Объект: load:5 нагрузка, bus:3 узел, branch:7 головная ветвь фидера. Назначить объект F11",
        new_row=lambda: {"obj": a.selection, "p": 0.0, "q": 0.0, "u": 0.0, "i": 0.0, "date": meas(a)["date"]}))


def apply_measurements(net, items: list[dict]) -> int:
    """Замеры в модель: нагрузке P и Q, узлу с фиксацией |U|, головной ветви фидера отпуск. Пустые и нули пропускаются."""
    from ..tools.feeders_window import feeders_of
    n = 0
    for it in items:
        kind, _, num = str(it.get("obj", "")).partition(":")
        if not num.isdigit():
            continue
        i = int(num)
        p, q, u = float(it.get("p") or 0), float(it.get("q") or 0), float(it.get("u") or 0)
        if kind == "load" and (ld := next((x for x in net.loads if x.id == i), None)) and (p or q):
            ld.p, ld.q = p, q
            n += 1
        elif kind == "bus" and (b := next((x for x in net.buses if x.id == i), None)):
            if u and b.kind.upper() in ("PV", "SLACK"):
                b.u_set = u
                n += 1
            elif p or q:
                ld = next((x for x in net.loads if x.bus == i and x.in_service), None)
                if ld:
                    ld.p, ld.q = p, q
                    n += 1
        elif kind == "branch" and any(br.id == i for br in net.branches) and (p or q):
            f = feeders_of(net).setdefault(i, {"name": f"Фидер {i}", "color": "red"})
            f.update(p=p, q=q)
            if u:
                f["u"] = u
            n += 1
    return n


def meas_apply(app) -> None:
    m = meas(app)
    if not m["items"]:
        QMessageBox.information(app.window, "Применить замеры", "Замеров нет, введите их командой Ввод и редактирование")
        return
    if ask(app, "Применить замеры", f"Перенести в модель замеров: {len(m['items'])} на {m['date']}?"):
        n = apply_measurements(app.network, m["items"])
        app.mark_modified()
        app.status(f"Применено замеров: {n}")


def meas_import(app) -> None:
    path, _ = QFileDialog.getOpenFileName(app.window, "Импорт замеров", "", "CSV *.csv")
    if not path:
        return
    keys = [k for k, *_ in MEAS_COLS]
    m = meas(app)
    with open(path, encoding="utf-8-sig") as f:
        rows = list(csv.reader(f, delimiter=";"))
    if rows and rows[0] and not rows[0][0].partition(":")[2].isdigit():
        rows = rows[1:]
    for row in rows:
        rec = dict(zip(keys, row))
        for k in ("p", "q", "u", "i"):
            try:
                rec[k] = float(str(rec.get(k) or 0).replace(",", "."))
            except ValueError:
                rec[k] = 0.0
        m["items"].append(rec)
    app.mark_modified()
    if (sub := app.subwindow("measurements")) is not None:
        sub.widget().reload()
    app.status(f"Загружено замеров: {len(rows)}")


def meas_export(app) -> None:
    path, _ = QFileDialog.getSaveFileName(app.window, "Экспорт замеров", f"замеры {meas(app)['date']}.csv", "CSV *.csv")
    if not path:
        return
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow([t for _k, t, _x in MEAS_COLS])
        for it in meas(app)["items"]:
            w.writerow([str(it.get(k, "")).replace(".", ",") if isinstance(it.get(k), float) else it.get(k, "")
                        for k, *_ in MEAS_COLS])
    app.status(f"Замеры записаны: {path}")


def meas_assign(app) -> None:
    if not app.selection:
        QMessageBox.information(app.window, "Назначить объект", "Выделите объект на схеме или в таблице")
        return
    w = meas_edit(app)
    rec = w.current_row() if w else None
    if rec is None:
        meas(app)["items"].append({"obj": app.selection, "date": meas(app)["date"]})
    else:
        rec["obj"] = app.selection
    app.mark_modified()
    w.reload()
    app.status(f"Замеру назначен объект {app.selection}")


# ---------- Сервис ----------

def journal(app) -> list[tuple[str, str]]:
    return app.__dict__.setdefault("_journal_rows", [])


def install_journal(app) -> None:
    """Журнал событий: сообщения строки состояния, смена модели, расчёты."""
    rows = journal(app)

    def log(text):
        rows.append((datetime.now().strftime("%H:%M:%S"), text))
        del rows[:-2000]
    old = app.status

    def status(text, ms=5000):
        log(text)
        old(text, ms)
    app.status = status
    app.network_replaced.connect(lambda: log(f"Модель {app.path or app.network.name}"))
    app.results_changed.connect(lambda: app.pf_result is not None and log(
        "Расчёт режима: " + ("сошёлся" if app.pf_result.converged else "не сошёлся")
        + f", итераций {app.pf_result.iterations}"))
    app.log = log


def journal_window(app) -> None:
    report(app, "journal", "Журнал событий", lambda a: Table("Журнал событий", ["Время", "Событие"],
                                                               [list(r) for r in reversed(journal(a))]))


def protocol_window(app) -> None:
    def build(a):
        from ..results.tables import protocol
        parts = []
        if a.pf_result is not None:
            parts.append(protocol(a.network, a.pf_result))
        else:
            parts.append("Расчёт режима не выполнялся, F9 рассчитать")
        problems = model_ops.check_model(a.network)
        parts.append(f"\nПроверка модели: замечаний {len(problems)}")
        parts += [f"{lvl}: {text}" for lvl, _r, text in problems[:50]]
        parts.append("\nПоследние события:")
        parts += [f"{t} {s}" for t, s in journal(a)[-30:]]
        return "\n".join(parts)
    report(app, "protocol", "Протокол", build)


def options_dialog(app) -> None:
    s = app.settings
    dlg = QDialog(app.window)
    dlg.setWindowTitle("Параметры программы")
    form = QFormLayout(dlg)
    cad = QLineEdit(str(s.value("options/nanocad", "") or ""))
    cad.setToolTip("Путь к nCad.exe; пусто — DXF открывается программой, связанной с ним в Windows")
    backup = QCheckBox("Резервная копия предыдущей версии при сохранении")
    backup.setChecked(str(s.value("options/backup", "true")).lower() != "false")
    mru = QSpinBox(minimum=0, maximum=20)
    mru.setValue(len(app.window._mru()))
    clear = QCheckBox("Очистить список последних файлов")
    form.addRow("Программа NanoCAD", cad)
    form.addRow(backup)
    form.addRow(clear)
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    form.addRow(bb)
    if dlg.exec():
        s.setValue("options/nanocad", cad.text().strip())
        s.setValue("options/backup", "true" if backup.isChecked() else "false")
        if clear.isChecked():
            s.setValue("mru", [])
        app.status("Параметры программы сохранены")


def db_restore(app) -> None:
    db = app.database
    if not ask(app, "Восстановление БД", f"Проверить базу {db.path}, вернуть недостающие типовые записи справочника "
                                         "и УГО и сжать файл? Правки пользователя не затираются"):
        return
    ok = db.con.execute("PRAGMA integrity_check").fetchone()[0]
    copy = db.path.with_name(db.path.name + ".bak")
    shutil.copyfile(db.path, copy)
    n = db.seed_catalog() + db.seed_ugo()
    db.number_catalog()
    db.con.execute("VACUUM")
    QMessageBox.information(app.window, "Восстановление БД",
                            f"Проверка целостности: {'в порядке' if ok == 'ok' else ok}\n"
                            f"Восстановлено записей: {n}\nКопия базы до восстановления: {copy}")


def renumber_dialog(app) -> None:
    items = ["По порядку в таблице", "По убыванию Uном", "По районам"]
    how, ok = QInputDialog.getItem(app.window, "Перенумерация узлов", "Порядок", items, 0, False)
    if not ok:
        return
    start, ok = QInputDialog.getInt(app.window, "Перенумерация узлов", "Первый номер", 1, 1, 10**6)
    if not ok:
        return
    step, ok = QInputDialog.getInt(app.window, "Перенумерация узлов", "Шаг", 1, 1, 1000)
    if not ok or not ask(app, "Перенумерация узлов", f"Перенумеровать узлов: {len(app.network.buses)}? "
                                                     "Связи, схема и заметки сохраняются"):
        return
    mapping = model_ops.renumber(app.network, start, step, ["order", "voltage", "region"][items.index(how)])
    db, proj = app.database, app.project_key
    tmp = {old: f"bus:tmp{old}" for old in mapping}
    for old in mapping:  # через временные ключи, чтобы номера не перепутались
        db.rename_object(proj, f"bus:{old}", tmp[old])
    for old, new in mapping.items():
        db.rename_object(proj, tmp[old], f"bus:{new}")
    if app.selection.startswith("bus:"):
        app.selection = ""
    app.mark_modified()
    app.network_replaced.emit()
    app.status(f"Перенумеровано узлов: {len(mapping)}")


def anonymize_dialog(app) -> None:
    if not ask(app, "Обезличить модель", "Заменить названия узлов, обозначения, районы и подсхемы условными и убрать "
                                         "штамп и замеры? После этого сохраните модель под другим именем"):
        return
    n = model_ops.anonymize(app.network)
    app.mark_modified()
    app.network_replaced.emit()
    app.status(f"Обезличено полей: {n}. Сохраните модель командой Сохранить как")


def check_window(app) -> None:
    def build(a):
        t = Table("Проверка модели", ["Уровень", "Объект", "Замечание"])
        for lvl, ref, text in model_ops.check_model(a.network):
            t.rows.append([lvl, ref, text])
            t.keys.append(ref)
            t.classes.append(0)
        if not t.rows:
            return "Замечаний нет, модель готова к расчёту"
        return t
    report(app, "check", "Проверка модели", build)


# ---------- Справочник ----------

def external(app):
    return app.__dict__.get("_external_db")


def open_external(app, path: str | None = None) -> bool:
    from ...db import Database
    if not path:
        path, _ = QFileDialog.getOpenFileName(app.window, "Внешний справочник", "", "База справочника *.db")
    if not path:
        return False
    if (old := external(app)) is not None:
        old.close()
    app._external_db = Database(path, seed=False)
    app.settings.setValue("catalog/external", path)
    app.action("cat.external").setChecked(True)
    app.status(f"Внешний справочник: {path}")
    return True


def toggle_external(app) -> None:
    if app.action("cat.external").isChecked():
        last = str(app.settings.value("catalog/external", "") or "")
        if not (last and Path(last).exists() and open_external(app, last)) and not open_external(app):
            app.action("cat.external").setChecked(False)
    elif (db := external(app)) is not None:
        db.close()
        app._external_db = None
        app.status("Внешний справочник отключён")


def _need_external(app):
    db = external(app)
    if db is None:
        app.action("cat.external").setChecked(True)
        toggle_external(app)
        db = external(app)
    return db


def _entries(db) -> list[dict]:
    return [db._entry(r) for r in db.con.execute("SELECT * FROM catalog ORDER BY kind, name")]


def copy_selected(app) -> None:
    ext = _need_external(app)
    if ext is None:
        return
    refs = []
    sub = app.subwindow("catalog")
    if sub is not None:
        w = sub.widget()
        refs = [w._ref(r) for r in sorted({i.row() for i in w.table.selectedIndexes()})]
    if not refs and app.selection:
        kind, _, num = app.selection.partition(":")
        objs = {"branch": app.network.branches, "gen": app.network.generators}.get(kind, [])
        o = next((x for x in objs if str(x.id) == num), None)
        if o is not None and o.catalog_ref and (e := app.database.catalog_get(o.catalog_ref)):
            refs = [e["ref"]]
    n = 0
    for ref in filter(None, refs):
        e = app.database.catalog_get(ref)
        if e:
            ext.catalog_put(e["ref"], e["kind"], e["name"], dict(e["params"]))
            n += 1
    app.status(f"Скопировано во внешний справочник: {n}" if n else "Выделите записи в окне справочника или объект")


def merge_catalogs(app) -> None:
    ext = _need_external(app)
    if ext is None:
        return
    a = b = 0
    for e in _entries(ext):
        if app.database.catalog_get(e["ref"]) is None:
            app.database.catalog_put(e["ref"], e["kind"], e["name"], dict(e["params"]))
            a += 1
    for e in _entries(app.database):
        if ext.catalog_get(e["ref"]) is None:
            ext.catalog_put(e["ref"], e["kind"], e["name"], dict(e["params"]))
            b += 1
    QMessageBox.information(app.window, "Слить справочники", f"Добавлено в справочник модели: {a}\n"
                                                             f"Добавлено во внешний справочник: {b}")


def update_catalog(app) -> None:
    ext = _need_external(app)
    if ext is None or not ask(app, "Обновить справочник модели", "Записи с тем же именем заменятся данными внешнего "
                                                                 "справочника. Продолжить?"):
        return
    n = 0
    for e in _entries(ext):
        app.database.catalog_put(e["ref"], e["kind"], e["name"], dict(e["params"]))
        n += 1
    app.status(f"Обновлено записей справочника: {n}")


def clear_catalog(app) -> None:
    net = app.network
    used = {str(o.catalog_ref) for o in (*net.branches, *net.generators) if o.catalog_ref}
    used |= {str(o.extra.get("code")) for o in (*net.branches, *net.generators, *net.loads) if o.extra.get("code")}
    unused = [e for e in _entries(app.database) if e["ref"] not in used and str(e["code"]) not in used]
    if not unused:
        app.status("Все записи справочника используются в модели")
        return
    if not ask(app, "Очистить справочник модели", f"Удалить записи, не используемые в модели: {len(unused)}? "
                                                  "Типовые записи можно вернуть командой Сервис, Восстановление БД"):
        return
    for e in unused:
        app.database.catalog_delete(e["ref"])
    app.status(f"Удалено записей справочника: {len(unused)}")


def catalog_export(app) -> None:
    path, _ = QFileDialog.getSaveFileName(app.window, "Экспорт справочника", "справочник.json", "JSON *.json")
    if path:
        Path(path).write_text(json.dumps([{k: e[k] for k in ("ref", "kind", "name", "params")}
                                          for e in _entries(app.database)], ensure_ascii=False, indent=1),
                              encoding="utf-8")
        app.status(f"Справочник записан: {path}")


def catalog_import(app) -> None:
    path, _ = QFileDialog.getOpenFileName(app.window, "Импорт справочника", "", "JSON *.json")
    if not path:
        return
    try:
        rows = json.loads(Path(path).read_text(encoding="utf-8"))
        for e in rows:
            app.database.catalog_put(e["ref"], e["kind"], e["name"], dict(e.get("params") or {}))
    except Exception as e:  # noqa: BLE001
        QMessageBox.warning(app.window, "Импорт справочника", f"Файл не прочитан: {e}")
        return
    app.status(f"Загружено записей справочника: {len(rows)}")


def catalog_save_as(app) -> None:
    path, _ = QFileDialog.getSaveFileName(app.window, "Сохранить справочник как", "справочник.db",
                                          "База справочника *.db")
    if not path:
        return
    from ...db import Database
    out = Database(path, seed=False)
    for e in _entries(app.database):
        out.catalog_put(e["ref"], e["kind"], e["name"], dict(e["params"]))
    out.close()
    app.status(f"Справочник сохранён: {path}")


def _catalog_refresh(app) -> None:
    sub = app.subwindow("catalog")
    w = sub.widget() if sub is not None else None
    if w is not None and hasattr(w, "refresh"):
        w.refresh()


def _xlsx_remember(app, path: str) -> None:
    app.settings.setValue("catalog/xlsx", path)
    app.settings.setValue("catalog/xlsx_mtime", Path(path).stat().st_mtime)


def catalog_xlsx_export(app) -> None:
    """Весь справочник в одну книгу Excel, лист на каждый вид элемента."""
    from ...db.catalog_xlsx import export_xlsx
    last = str(app.settings.value("catalog/xlsx", "") or "") or "Справочник оборудования.xlsx"
    path, _ = QFileDialog.getSaveFileName(app.window, "Выгрузить справочник в Excel", last, "Книга Excel *.xlsx")
    if not path:
        return
    try:
        n = export_xlsx(app.database, path)
    except Exception as e:  # noqa: BLE001
        QMessageBox.warning(app.window, "Выгрузка справочника", f"Файл не записан: {e}")
        return
    _xlsx_remember(app, path)
    app.status(f"Справочник выгружен в Excel, записей {n}: {path}")


def _xlsx_errors(app, title: str, errors: list[str]) -> None:
    more = f"\nи ещё ошибок: {len(errors) - 40}" if len(errors) > 40 else ""
    QMessageBox.warning(app.window, title, "\n".join(errors[:40]) + more)


def catalog_xlsx_import(app, path: str = "") -> None:
    """Загрузка книги Excel с проверкой. При ошибках спрашивает, загружать ли верные строки."""
    from ...db.catalog_xlsx import apply_entries, read_xlsx
    title = "Загрузка справочника"
    if not path:
        last = str(app.settings.value("catalog/xlsx", "") or "")
        path, _ = QFileDialog.getOpenFileName(app.window, "Загрузить справочник из Excel", last, "Книга Excel *.xlsx")
    if not path:
        return
    try:
        entries, errors = read_xlsx(path)
    except Exception as e:  # noqa: BLE001
        QMessageBox.warning(app.window, title, f"Файл не прочитан: {e}")
        return
    if errors and not entries:
        _xlsx_errors(app, title, errors)
        return
    if errors:
        more = f"\nи ещё ошибок: {len(errors) - 30}" if len(errors) > 30 else ""
        if not ask(app, title, "Найдены ошибки, эти строки не будут загружены:\n" + "\n".join(errors[:30]) + more
                   + f"\n\nЗагрузить верные строки, {len(entries)}?"):
            return
    n = apply_entries(app.database, entries)
    _xlsx_remember(app, path)
    _catalog_refresh(app)
    app.status(f"Справочник загружен из Excel, записей {n}" + (f", строк с ошибками {len(errors)}" if errors else ""))


def catalog_xlsx_auto(app) -> None:
    on = app.action("cat.xlsx_auto").isChecked()
    app.settings.setValue("catalog/xlsx_auto", on)
    if on and not str(app.settings.value("catalog/xlsx", "") or ""):
        catalog_xlsx_import(app)
    app.status("Справочник из Excel при запуске: " + ("читается" if on else "не читается"))


def catalog_xlsx_startup(app) -> None:
    """При запуске читает связанную книгу, если она изменилась после последней загрузки. Нет файла или в нём
    ошибки: остаётся справочник базы, заполненный встроенными типовыми данными."""
    on = str(app.settings.value("catalog/xlsx_auto", "false")).lower() == "true"
    if "cat.xlsx_auto" in app._actions:
        app.action("cat.xlsx_auto").setChecked(on)
    path = str(app.settings.value("catalog/xlsx", "") or "")
    if not on or not path:
        return
    p = Path(path)
    if not p.exists():
        app.status(f"Файл справочника не найден, используется встроенный: {path}", 10000)
        return
    if float(app.settings.value("catalog/xlsx_mtime", 0) or 0) == p.stat().st_mtime:
        return
    from ...db.catalog_xlsx import import_xlsx
    try:
        n, errors = import_xlsx(app.database, p, partial=False)
    except Exception as e:  # noqa: BLE001
        app.status(f"Справочник Excel не прочитан, используется встроенный: {e}", 10000)
        return
    if errors:
        app.status(f"В справочнике Excel ошибок {len(errors)}, он не загружен. Справочник, Загрузить из Excel "
                   "покажет ошибки", 15000)
        return
    _xlsx_remember(app, path)
    app.status(f"Справочник обновлён из Excel, записей {n}", 10000)


# ---------- Справка ----------

NORMS = [
    ("Приказ Минэнерго России от 30.12.2008 № 326", "Расчёт нормативов технологических потерь электроэнергии"),
    ("ГОСТ Р 52735-2007", "Короткие замыкания в электроустановках, методы расчёта выше 1 кВ"),
    ("ГОСТ 28249-93", "Короткие замыкания в электроустановках до 1 кВ"),
    ("РД 153-34.0-20.527-98", "Руководящие указания по расчёту токов КЗ и выбору оборудования"),
    ("Приказ Минэнерго России от 03.08.2018 № 630", "Методические указания по устойчивости энергосистем"),
    ("ГОСТ Р 55890-2013", "Оперативно-диспетчерское управление, регулирование частоты и перетоков"),
    ("СТО 56947007-29.240.30.010-2008", "Схемы принципиальные электрические распределительных устройств 35-750 кВ"),
    ("ГОСТ 2.702-2011, ГОСТ 2.721-74, ГОСТ 2.723-68, ГОСТ 2.728-74, ГОСТ 2.755-87",
     "Правила выполнения электрических схем и условные графические обозначения"),
    ("ГОСТ 32144-2013", "Нормы качества электрической энергии, отклонение напряжения"),
]


def help_window(app, key: str, title: str, html: str) -> None:
    def make(_a):
        w = QTextBrowser()
        w.setOpenExternalLinks(True)
        w.setWindowTitle(title)
        w.setHtml(html)
        return w
    if not app.has_window(key):
        app.register_window(key, title, make)
    app.show_window(key)


def manual_html(app) -> str:
    from ..shell import menus
    parts = ["<h2>ЭнергоРасчёт</h2><p>Одна модель сети для установившегося режима, динамики, токов КЗ и потерь: "
             "данные вводятся один раз в таблицах или на схеме, результаты всех расчётов видны в окнах и на схеме.</p>"
             "<p>Порядок работы: Данные, Узлы и Ветви или схема, затем Расчёт, Установившийся режим F9, затем "
             "Результаты. Динамика стартует от рассчитанного режима: Расчёт, Динамика, События.</p>"]
    for mid, title, _items in menus.MENUS:
        m = app.window.menus.get(mid)
        if m is None:
            continue
        parts.append(f"<h3>{title}</h3><table cellpadding=2>")
        for a in m.actions():
            if a.isSeparator() or not a.text() or a.objectName().startswith(("svc.theme",)):
                continue
            if a.menu() is not None:
                continue
            key = a.shortcut().toString()
            parts.append(f"<tr><td>{a.text().split(chr(9))[0]}</td><td><b>{key}</b></td></tr>")
        parts.append("</table>")
    return "".join(parts)


def norms_html() -> str:
    return "<h2>Нормативная документация</h2><table border=1 cellpadding=4 cellspacing=0>" + "".join(
        f"<tr><td><b>{n}</b></td><td>{t}</td></tr>" for n, t in NORMS) + "</table>"


def changes_html(app) -> str:
    from ... import __version__
    notes = app.database.important(app.project_key) if app.database else []
    rows = "".join(f"<li>{n['created'][:10]} {n['object']}: {n['text']}</li>" for n in notes) or "<li>нет</li>"
    return (f"<h2>ЭнергоРасчёт {__version__}</h2><h3>Изменения</h3><ul>"
            "<li>Все пункты меню работают: таблицы выключателей, балансирующих узлов, источников, РПН и ПБВ, "
            "районов, периодов, трендов и участков линий</li>"
            "<li>Подсхемы, текстовые заметки со слоями, калька, таблицы схемы, печать со штампом</li>"
            "<li>Фидеры: Umin-Umax по суточным графикам, определение Кт, главные ветви, графики</li>"
            "<li>Замеры, журнал событий, протокол, проверка, перенумерация и обезличивание модели</li>"
            "<li>Внешний справочник: слияние, обновление, импорт и экспорт</li></ul>"
            f"<h3>Важные отметки модели</h3><ul>{rows}</ul>")
