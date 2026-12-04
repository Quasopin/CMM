"""Справочник оборудования в одной книге Excel: лист на каждый вид элемента, выгрузка и загрузка с проверкой.

Книга заполняется вручную. Первая строка листа заголовки вида «r0, Ом/км», дальше одна строка на запись.
Столбец «Код изделия» связывает строку с записью базы: при загрузке запись с тем же кодом обновляется, пустой
код означает новую запись. Столбцы, которых нет в TITLES, переносятся в params под своим заголовком.
Лист «Описание» только для чтения человеком, при загрузке пропускается. Скрытый последний столбец «Ссылка
программы» хранит ref записи; у новых строк он пустой и ref строится из вида и названия.
"""

import re
from pathlib import Path

CODE, NAME, SOURCE, REF = "Код изделия", "Название", "Источник", "Ссылка программы"
INFO_SHEET = "Описание"

# ключ params -> заголовок столбца
TITLES = {
    "u_nom": "Uном, кВ", "r0": "r0, Ом/км", "x0": "x0, Ом/км", "b0": "b0, мкСм/км", "i_dop": "Iдоп, А",
    "s_nom": "Sном, МВА", "u_hv": "Uвн, кВ", "u_mv": "Uсн, кВ", "u_lv": "Uнн, кВ", "uk": "Uк, %",
    "uk_hm": "Uк ВН-СН, %", "uk_hl": "Uк ВН-НН, %", "uk_ml": "Uк СН-НН, %", "pk": "Pк, кВт", "px": "Pх, кВт",
    "ix": "Iх, %", "type": "Вид турбо или гидро", "p_nom": "Pном, МВт", "cos_phi": "cos φ",
    "xd": "Xd, о.е.", "xd1": "Xd', о.е.", "xd2": "Xd'', о.е.", "td01": "T'd0, с", "h": "H, с",
    "xq": "Xq, о.е.", "xq1": "Xq', о.е.", "xq2": "Xq'', о.е.", "x2": "X2, о.е.", "xl": "Xl, о.е.",
    "ra": "Ra, о.е.", "td02": "T''d0, с", "tq01": "T'q0, с", "tq02": "T''q0, с", "ta": "Ta, с", "tj": "Tj, с",
    "dyn_model": "Модель динамики", "model": "Модель", "i_nom": "Iном, А", "x": "Xр, Ом", "q_nom": "Qном, Мвар",
    "dp": "Потери ΔP, кВт", "steps": "Число ступеней", "e2": "E'', о.е.", "kp": "Кратность пускового тока",
    "mp": "Пусковой момент, о.е.", "mmax": "Максимальный момент, о.е.", "sn": "Скольжение номинальное, о.е.",
    "eff": "КПД, о.е.", "kz": "Коэффициент загрузки, о.е.", "mc_exp": "Показатель момента механизма",
    "r": "Статизм, о.е.", "db_hz": "Зона нечувствительности, Гц", "kf": "Кратность форсировки",
    "kp_min": "Kp не менее, о.е.", "ku_min": "Ku не менее, о.е.", "u_cr": "Uкр, о.е.",
    "t_main": "Отключение основной защитой, с", "t_ureov": "Отключение с УРОВ, с", "f_nom": "fном, Гц",
    "droop_min": "Статизм не менее, о.е.", "droop_max": "Статизм не более, о.е.",
    "duration_min": "Длительность, мин", "ranges": "Диапазоны настройки", "formula": "Формула",
    "disturbances": "Возмущения", "source": SOURCE,
}
KEYS = {v: k for k, v in TITLES.items()}

_AUTO = re.compile(r"А[ОТ]Д")  # АТДЦТН, АОДЦТН, АОДЦТ: автотрансформаторы


def _is_auto(e: dict) -> bool:
    return bool(e["params"].get("auto")) or bool(_AUTO.search(e["name"].upper()))


# лист: kind, отбор записей, столбцы по порядку, обязательные числа больше нуля, постоянные params
SHEETS = [
    ("Провода и кабели", "line", lambda e: True, ["u_nom", "r0", "x0", "b0", "i_dop"], ["u_nom", "r0"], {}),
    ("Трансформаторы", "trafo", lambda e: e["params"].get("windings", 2) != 3,
     ["s_nom", "u_hv", "u_lv", "uk", "pk", "px", "ix"], ["s_nom", "u_hv", "u_lv", "uk"], {"windings": 2}),
    ("Трёхобмоточные", "trafo", lambda e: e["params"].get("windings") == 3 and not _is_auto(e),
     ["s_nom", "u_hv", "u_mv", "u_lv", "uk_hm", "uk_hl", "uk_ml", "pk", "px", "ix"],
     ["s_nom", "u_hv", "u_mv", "u_lv", "uk_hm", "uk_hl", "uk_ml"], {"windings": 3}),
    ("Автотрансформаторы", "trafo", lambda e: e["params"].get("windings") == 3 and _is_auto(e),
     ["s_nom", "u_hv", "u_mv", "u_lv", "uk_hm", "uk_hl", "uk_ml", "pk", "px", "ix"],
     ["s_nom", "u_hv", "u_mv", "u_lv", "uk_hm", "uk_hl", "uk_ml"], {"windings": 3, "auto": 1}),
    ("Генераторы", "gen", lambda e: True,
     ["type", "p_nom", "cos_phi", "s_nom", "u_nom", "xd", "xd1", "xd2", "td01", "h", "xq", "xq1", "xq2", "x2",
      "xl", "ra", "td02", "tq01", "tq02", "ta", "tj", "dyn_model"], ["p_nom", "u_nom", "xd", "xd1", "xd2"], {}),
    ("Двигатели и подпитка", "motor", lambda e: True,
     ["model", "e2", "x2", "kp", "mp", "mmax", "sn", "cos_phi", "eff", "tj", "mc_exp", "kz"], ["x2"], {}),
    ("Реакторы", "reactor", lambda e: True, ["u_nom", "i_nom", "x", "q_nom", "dp"], ["u_nom", "x"], {}),
    ("БСК", "bsk", lambda e: True, ["u_nom", "q_nom", "steps"], ["u_nom", "q_nom"], {}),
    ("Возбуждение и АРВ", "exc", lambda e: True, ["model"], [], {}),
    ("Регуляторы турбин", "gov", lambda e: True, ["model"], [], {}),
    ("Модели нагрузки", "load", lambda e: True, ["model"], [], {}),
    ("Нормативы", "norm", lambda e: True, [], [], {}),
]
_TEXT_KEYS = {"type", "model", "dyn_model", "ranges", "formula", "disturbances", "source"}

INFO = [
    ("Лист", "Что на листе"),
    ("Провода и кабели", "Удельные параметры на 1 км одной цепи; одна марка на каждое Uном отдельной строкой"),
    ("Трансформаторы", "Двухобмоточные, паспортные Sном, напряжения, Uк, Pк, Pх, Iх"),
    ("Трёхобмоточные", "Трёхобмоточные трансформаторы, Uк по парам обмоток"),
    ("Автотрансформаторы", "Автотрансформаторы и группы из трёх однофазных: Sном, Pк и Pх на группу"),
    ("Генераторы", "Паспорт машины и параметры для динамики; пустые ячейки динамики программа не заполняет"),
    ("Двигатели и подпитка", "Сверхпереходные E'' и X'' и пусковые характеристики"),
    ("Реакторы", "Токоограничивающие и шунтирующие реакторы"),
    ("БСК", "Батареи статических конденсаторов"),
    ("Возбуждение и АРВ, Регуляторы турбин, Модели нагрузки, Нормативы", "Данные для расчёта динамики"),
    ("", ""),
    ("Код изделия", "Связь строки с записью программы. Для новой строки оставить пустым, код назначится сам"),
    ("Название", "Марка или тип, обязательно. Повтор названия на листе считается ошибкой"),
    ("Числа", "Дробная часть через точку или запятую. Единицы указаны в заголовке столбца"),
    ("Новый столбец", "Любой столбец с новым заголовком сохраняется в записи под этим заголовком"),
]


def _sheet_of(e: dict) -> tuple | None:
    for s in SHEETS:
        if s[1] == e["kind"] and s[2](e):
            return s
    return None


def export_xlsx(db, path: str | Path) -> int:
    """Записывает весь справочник базы в одну книгу. Возвращает число записей."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    entries = [db._entry(r) for r in db.con.execute("SELECT * FROM catalog ORDER BY kind, name")]
    groups: dict[str, list[dict]] = {}
    extra_sheets: dict[str, list[dict]] = {}  # виды, которых нет в SHEETS
    for e in entries:
        s = _sheet_of(e)
        if s:
            groups.setdefault(s[0], []).append(e)
        else:
            extra_sheets.setdefault(e["kind"], []).append(e)
    wb = Workbook()
    info = wb.active
    info.title = INFO_SHEET
    for row in INFO:
        info.append(row)
    info["A1"].font = info["B1"].font = Font(bold=True)
    info.column_dimensions["A"].width = 40
    info.column_dimensions["B"].width = 100
    sheets = [(s[0], s[1], s[3], s[5]) for s in SHEETS] + [(k, k, [], {}) for k in extra_sheets]
    for title, kind, cols, fixed in sheets:
        rows = groups.get(title) or extra_sheets.get(kind if title == kind else "", [])
        keys = list(cols)
        for e in rows:
            for k in e["params"]:
                if k not in keys and k not in fixed and k not in ("code", "source", "uk"):
                    keys.append(k)
        if any("source" in e["params"] for e in rows):
            keys.append("source")
        ws = wb.create_sheet(title)
        ws.append([CODE, NAME] + [TITLES.get(k, k) for k in keys] + [REF])
        for e in rows:
            ws.append([e["code"], e["name"]] + [_cell(e["params"].get(k)) for k in keys] + [e["ref"]])
        for c in ws[1]:
            c.font = Font(bold=True)
            c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "C2"
        ws.column_dimensions["A"].width = 12
        ws.column_dimensions["B"].width = 30
        for i in range(3, len(keys) + 3):
            ws.column_dimensions[ws.cell(1, i).column_letter].width = 13
        if "source" in keys:
            ws.column_dimensions[ws.cell(1, len(keys) + 2).column_letter].width = 60
        ws.column_dimensions[ws.cell(1, len(keys) + 3).column_letter].hidden = True
    wb.save(path)
    return len(entries)


def _cell(v):
    if isinstance(v, (int, float, str)) or v is None:
        return v
    return str(v)


def _number(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    try:
        return float(str(v).strip().replace(",", ".").replace(" ", ""))
    except ValueError:
        return None


def read_xlsx(path: str | Path) -> tuple[list[dict], list[str]]:
    """Читает книгу. Возвращает записи kind, name, code, params и список ошибок вида «лист, строка: что не так».
    Строки с ошибками в записи не попадают."""
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True, read_only=True)
    by_title = {s[0]: s for s in SHEETS}
    out, errors = [], []
    for ws in wb.worksheets:
        if ws.title == INFO_SHEET:
            continue
        spec = by_title.get(ws.title)
        kind, required, fixed = (spec[1], spec[4], spec[5]) if spec else (ws.title, [], {})
        if not spec and not re.fullmatch(r"[a-z_]+", kind):
            errors.append(f"Лист {ws.title}: неизвестный лист, пропущен")
            continue
        rows = ws.iter_rows(values_only=True)
        head = next(rows, None)
        if not head:
            continue
        head = [str(h).strip() if h is not None else "" for h in head]
        if NAME not in head:
            errors.append(f"Лист {ws.title}: нет столбца {NAME}")
            continue
        keys = [KEYS.get(h, h) for h in head]
        missing = [TITLES[k] for k in required if k not in keys]
        if missing:
            errors.append(f"Лист {ws.title}: нет столбцов {', '.join(missing)}")
            continue
        seen: dict[str, int] = {}
        for n, row in enumerate(rows, start=2):
            vals = dict(zip(keys, row))
            if all(v is None or str(v).strip() == "" for v in vals.values()):
                continue
            where = f"Лист {ws.title}, строка {n}"
            name = str(vals.get(NAME) or "").strip()
            row_err = []
            if not name:
                row_err.append("нет названия")
            params = dict(fixed)
            code = None
            ref = str(vals.get(REF) or "").strip()
            for k, v in vals.items():
                if k in (NAME, REF, "") or v is None or str(v).strip() == "":
                    continue
                if k == CODE:
                    code = _number(v)
                    if code is None or code != int(code) or code <= 0:
                        row_err.append(f"код изделия {v} не целое положительное число")
                        code = None
                    else:
                        code = int(code)
                    continue
                num = _number(v)
                if k in _TEXT_KEYS or num is None and k not in TITLES:
                    params[k] = str(v).strip()
                elif num is None:
                    row_err.append(f"{TITLES.get(k, k)}: «{v}» не число")
                else:
                    params[k] = int(num) if isinstance(num, float) and num.is_integer() and k == "steps" else num
            for k in required:
                v = params.get(k)
                if v is None:
                    row_err.append(f"не заполнено {TITLES[k]}")
                elif isinstance(v, (int, float)) and v <= 0:
                    row_err.append(f"{TITLES[k]} должно быть больше нуля")
            for k in ("r0", "x0", "b0", "i_dop", "pk", "px", "ix", "q_nom", "dp"):
                if isinstance(params.get(k), (int, float)) and params[k] < 0:
                    row_err.append(f"{TITLES[k]} отрицательное")
            if kind == "trafo" and not row_err:
                lo = params.get("u_mv") or params["u_lv"]
                if params["u_hv"] <= lo:
                    row_err.append("Uвн должно быть больше напряжения других обмоток")
                if params.get("windings") == 3:
                    params["uk"] = params["uk_hl"]
            if kind == "gen" and not row_err:
                if params.get("cos_phi") and not params.get("s_nom"):
                    params["s_nom"] = round(params["p_nom"] / params["cos_phi"], 2)
                if not params.get("s_nom"):
                    row_err.append(f"не заполнено {TITLES['s_nom']} или {TITLES['cos_phi']}")
            dup = f"{name}|{params.get('u_nom')}" if kind == "line" else name
            if name and dup in seen:
                row_err.append(f"название повторяет строку {seen[dup]}")
            seen.setdefault(dup, n)
            if row_err:
                errors.append(f"{where}: {'; '.join(row_err)}")
                continue
            out.append({"kind": kind, "name": name, "code": code, "ref": ref, "params": params})
    wb.close()
    return out, errors


def _ref(e: dict) -> str:
    if e["kind"] == "line":
        return f"line:{e['name']}-{e['params']['u_nom']:g}"
    return f"{e['kind']}:{e['name']}"


def apply_entries(db, entries: list[dict]) -> int:
    """Записывает прочитанные записи в базу. Строка с известным кодом обновляет свою запись,
    остальные добавляются или заменяют запись с тем же названием. Возвращает число записей."""
    by_code = {e["code"]: e for e in (db._entry(r) for r in db.con.execute("SELECT * FROM catalog"))}
    for e in entries:
        old = by_code.get(e["code"]) if e["code"] else None
        params = dict(e["params"])
        if e["code"]:
            params["code"] = e["code"]
        if old and old["kind"] == e["kind"]:
            ref = old["ref"]
        else:
            ref = e.get("ref") if str(e.get("ref") or "").startswith(e["kind"] + ":") else _ref(e)
            if old:  # код занят записью другого вида: назначить новый
                params.pop("code", None)
        db.catalog_put(ref, e["kind"], e["name"], params)
    return len(entries)


def import_xlsx(db, path: str | Path, partial: bool = True) -> tuple[int, list[str]]:
    """Читает книгу и пишет записи в базу. Без partial при любой ошибке база не меняется."""
    entries, errors = read_xlsx(path)
    if errors and not partial:
        return 0, errors
    return apply_entries(db, entries), errors
