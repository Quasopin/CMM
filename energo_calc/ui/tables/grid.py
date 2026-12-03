"""Работа с таблицей как в Excel: блоки ячеек, буфер обмена в формате TSV, импорт и экспорт xlsx. Без Qt."""

from . import logic
from .logic import TableError

KEY_TITLE = "Номер"
_BUS_KEYS = ("bus_name", "bus", "from_name")
_FALSE = {"", "0", "нет", "false", "ложь", "no"}


def parse_tsv(text: str) -> list[list[str]]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [line.split("\t") for line in lines]


def to_tsv(rows: list[list[str]]) -> str:
    return "\n".join("\t".join(r) for r in rows)


def header(col: logic.Col, ctx: logic.Ctx) -> str:
    return logic.title_of(col, ctx).replace("\n", ", ").strip(", ") or col.key


def write_cell(col: logic.Col, ctx: logic.Ctx, obj, text) -> bool:
    """Запись текста ячейки; для флажков переключение, только если значение отличается."""
    if not col.editable:
        return False
    text = "" if text is None else str(text).strip()
    if col.kind == "bool":
        shown = col.shown or (lambda x: "√" if x else "")
        want = True if text == shown(True) else False if text == shown(False) else text.casefold() not in _FALSE
        if want == bool(col.get(ctx, obj)):
            return False
        logic.write(col, ctx, obj, None)
        return True
    if text == logic.show(col, ctx, obj) or (not text and col.kind == "choice" and not col.free):
        return False
    logic.write(col, ctx, obj, text)
    return True


def add_row(spec: logic.TableSpec, ctx: logic.Ctx, values: dict):
    """Новая запись без диалога выбора узла: узел берётся из вставленной строки или первый в модели."""
    bus_text = next((values[k] for k in _BUS_KEYS if str(values.get(k, "")).strip()), None)
    bid = None
    if bus_text is not None:
        bid = logic.parse_bus(ctx, bus_text).id
    elif ctx.net.buses:
        bid = ctx.net.buses[0].id
    prev = ctx.pick_bus
    ctx.pick_bus = lambda _title: bid
    try:
        return spec.add(ctx)
    finally:
        ctx.pick_bus = prev


def drop_orphans(ctx: logic.Ctx, before: set[int]) -> None:
    """Узлы, созданные автоматически при добавлении ветви и потом не использованные."""
    net = ctx.net
    used = {x for br in net.branches for x in (br.from_bus, br.to_bus)}
    used |= {o.bus for o in (*net.generators, *net.loads)}
    net.buses[:] = [b for b in net.buses if b.id in before or b.id in used]


def write_block(spec: logic.TableSpec, ctx: logic.Ctx, row0: int, col0: int, block: list[list[str]],
                vertical: bool = False, record: int = 0, rows=None) -> tuple[bool, list[str]]:
    """Вставка блока с позиции row0, col0. Строки за концом таблицы добавляются, None пропускается.
    Ошибки собираются списком."""
    errors, changed = [], False
    get = rows or (lambda: spec.rows(ctx.net))
    if vertical:
        objs = get()
        if not objs:
            return False, ["Нет записи для вставки"]
        obj = objs[min(record, len(objs) - 1)]
        for i, line in enumerate(block):
            r = row0 + i
            if r >= len(spec.cols) or not line or line[0] is None:
                continue
            changed |= _write(spec.cols[r], ctx, obj, line[0], f"{header(spec.cols[r], ctx)}", errors)
        return changed, errors
    buses_before = {b.id for b in ctx.net.buses}
    for i, line in enumerate(block):
        if not any(v and v.strip() for v in line):
            continue
        objs = get()
        r = row0 + i
        cells = {spec.cols[col0 + j].key: v for j, v in enumerate(line) if col0 + j < len(spec.cols) and v}
        if r < len(objs):
            obj = objs[r]
        else:
            try:
                obj = add_row(spec, ctx, cells)
            except TableError as e:
                errors.append(f"Строка {r + 1}: {e.text}")
                continue
            if obj is None:
                errors.append(f"Строка {r + 1}: запись не добавлена")
                continue
            changed = True
        for j, v in enumerate(line):
            c = col0 + j
            if c < len(spec.cols) and v is not None:
                changed |= _write(spec.cols[c], ctx, obj, v, f"Строка {r + 1}, {header(spec.cols[c], ctx)}", errors)
    if spec.key != "buses":
        drop_orphans(ctx, buses_before)
    return changed, errors


def _write(col, ctx, obj, text, where, errors) -> bool:
    try:
        return write_cell(col, ctx, obj, text)
    except TableError as e:
        errors.append(f"{where}: {e.text}")
        return False


def fill_down(spec: logic.TableSpec, ctx: logic.Ctx, cells: list[tuple[int, int]],
              rows=None) -> tuple[bool, list[str]]:
    """Значение верхней ячейки каждого столбца выделения копируется в остальные ячейки столбца."""
    objs = rows() if rows else spec.rows(ctx.net)
    by_col: dict[int, list[int]] = {}
    for r, c in cells:
        if r < len(objs):
            by_col.setdefault(c, []).append(r)
    errors, changed = [], False
    for c, rows in by_col.items():
        rows.sort()
        col = spec.cols[c]
        value = logic.show(col, ctx, objs[rows[0]])
        for r in rows[1:]:
            changed |= _write(col, ctx, objs[r], value, f"Строка {r + 1}, {header(col, ctx)}", errors)
    return changed, errors


# ---------- Excel ----------

def _cell_value(col: logic.Col, text: str):
    if col.kind in ("float", "int") and text:
        try:
            v = float(text.replace(",", "."))
            return int(v) if v.is_integer() else v
        except ValueError:
            pass
    return text


def _write_sheet(ws, spec: logic.TableSpec, ctx: logic.Ctx, objs) -> int:
    from openpyxl.styles import Font
    ws.title = spec.title[:31]
    ws.append([KEY_TITLE] + [header(c, ctx) for c in spec.cols])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for o in objs:
        ws.append([spec.row_key(o)] + [_cell_value(c, logic.show(c, ctx, o)) for c in spec.cols])
    for i, c in enumerate([KEY_TITLE] + [header(c, ctx) for c in spec.cols], 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = max(8, min(30, len(c) + 2))
    ws.freeze_panes = "B2"
    return len(objs)


def export_xlsx(spec: logic.TableSpec, ctx: logic.Ctx, path: str, rows=None) -> int:
    from openpyxl import Workbook
    wb = Workbook()
    n = _write_sheet(wb.active, spec, ctx, rows() if rows else spec.rows(ctx.net))
    wb.save(path)
    return n


def export_book(ctx: logic.Ctx, path: str, keys=("buses", "branches")) -> None:
    """Несколько таблиц в одну книгу, по листу на таблицу."""
    from openpyxl import Workbook
    wb = Workbook()
    for i, key in enumerate(keys):
        spec = logic.TABLES[key]
        _write_sheet(wb.active if i == 0 else wb.create_sheet(), spec, ctx, list(spec.rows(ctx.net)))
    wb.save(path)


def import_known(ctx: logic.Ctx, path: str, keys=("buses", "branches"), base: dict | None = None) -> tuple[int, list[str]]:
    """Обратная загрузка книги из export_book: лист каждой таблицы ищется по названию.
    base: книга в момент выгрузки, загружаются только изменённые ячейки."""
    book = load_book(path)
    total, errors = 0, []
    for key in keys:
        spec = logic.TABLES[key]
        rows = book.get(spec.title[:31])
        if not rows:
            continue
        r, d = find_header(rows, spec, ctx)
        heads = headers(rows, r, d)
        n, errs = import_rows(spec, ctx, rows, r + d, heads, auto_map(spec, ctx, heads),
                              (base or {}).get(spec.title[:31]))
        total += n
        errors += [f"{spec.title}: {e}" for e in errs]
    return total, errors


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return logic.fmt(v, 6)
    return str(v)


# ---------- импорт произвольного файла Excel ----------

KEY = -1  # столбец ключа строки: номер узла или код ветви
SKIP = None

# синонимы заголовков: ключ столбца таблицы и варианты в чужих файлах, после нормализации
SYNONYMS = {
    "name": ["наименование", "название", "имя", "имяузла", "наименованиеузла", "подстанция", "пс"],
    "u_nom": ["uном", "uн", "uном.", "номинальноенапряжение", "напряжение", "unom", "классн", "u"],
    "p_load": ["pнагр", "pн", "pнагрузки", "активнаянагрузка", "активнаямощность", "p", "pload"],
    "q_load": ["qнагр", "qн", "qнагрузки", "реактивнаянагрузка", "реактивнаямощность", "q", "qload"],
    "p_gen": ["pген", "pг", "генерацияp", "pgen"],
    "q_gen": ["qген", "qг", "генерацияq", "qgen"],
    "u_set": ["|u|", "uзад", "uфикс", "заданноенапряжение"],
    "q_min": ["qmin", "qмин"], "q_max": ["qmax", "qмакс"],
    "region": ["район", "участок", "рэс"],
    "from_name": ["узелначала", "начало", "нач", "имяузланачала", "номерузланачала", "nнач", "№нач", "узел1",
                  "from", "отузла"],
    "to_name": ["узелконца", "конец", "кон", "имяузлаконца", "номерузлаконца", "nкон", "№кон", "узел2", "to",
                "кузлу"],
    "bus_name": ["узелподключения", "узел", "номерузла", "№узла", "шина"],
    "label": ["обозначение", "диспетчерскоенаименование", "диспетчерскоеимя", "наименованиелинии"],
    "kind": ["вид", "видветви", "типветви"],
    "btype": ["марка", "маркапровода", "типпровода", "типпосправочнику", "типтрансформатора", "тип", "сечение"],
    "type": ["тип", "марка", "типгенератора", "типдвигателя", "типтрансформатора"],
    "length": ["длина", "l", "lкм", "протяженность", "длиналинии"],
    "r": ["r", "rом", "активноесопротивление", "сопротивлениеr"],
    "x": ["x", "xом", "реактивноесопротивление", "индуктивноесопротивление", "хр"],
    "g": ["g", "gмксм", "активнаяпроводимость"],
    "b": ["b", "bмксм", "емкостнаяпроводимость", "реактивнаяпроводимость"],
    "kt": ["kт", "kt", "коэффициенттрансформации", "ктр", "kт'"],
    "i_dop": ["iдоп", "допустимыйток", "длительнодопустимыйток", "iдд"],
    "i_nom": ["iном", "номинальныйток"],
    "s_nom": ["sном", "номинальнаямощность", "мощность", "s"],
    "p": ["pг", "pн", "pдв", "p", "активнаямощность"], "q": ["qг", "qн", "qдв", "q", "реактивнаямощность"],
    "cos": ["cosф", "cosφ", "cos", "косинус"], "tg": ["tgф", "tgφ", "tg"],
    "status": ["состояние"], "period": ["период", "период№"],
}
KEY_SYNONYMS = ["номер", "№", "n", "номерузла", "№узла", "№п/п", "код", "кодветви", "nузла"]
_UNIT_WORDS = ("квт", "квар", "мвт", "мвар", "ква", "мва", "квт.", "кв", "ом", "мксм", "км", "а", "%", "о.е.", "град")


def norm_full(text) -> str:
    t = str(text or "").casefold().replace("ё", "е")
    return "".join(ch for ch in t if ch.isalnum() or ch in "|'№\"")


def norm(text) -> str:
    """Заголовок без регистра, пробелов, знаков и единицы измерения после запятой."""
    t = str(text or "").casefold().replace("ё", "е").replace("\n", " ")
    for sep in (",", "("):
        if sep in t:
            t = t.split(sep)[0]
    return "".join(ch for ch in t if ch.isalnum() or ch in "|'№")


def unit_of(text) -> str:
    t = str(text or "").casefold().replace("\n", " ")
    for sep in (",", "("):
        if sep in t:
            return t.split(sep, 1)[1].strip(" )").replace(" ", "")
    return t.split(" ")[-1] if " " in t else ""


def load_book(path: str) -> dict[str, list[list]]:
    """Все листы: строки значений, объединённые ячейки заполнены значением левой верхней. xlsx, xlsm, csv."""
    low = path.lower()
    if low.endswith(".csv") or low.endswith(".txt"):
        import csv
        raw = open(path, "rb").read()
        text = next((raw.decode(e) for e in ("utf-8-sig", "cp1251") if _decodes(raw, e)), raw.decode("latin-1"))
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=";,\t") if text.strip() else csv.excel
        return {"CSV": [list(r) for r in csv.reader(text.splitlines(), dialect)]}
    if low.endswith(".xls"):
        try:
            import xlrd
        except ImportError:
            raise ImportError("Файл старого формата xls: сохраните его в Excel как xlsx") from None
        book = xlrd.open_workbook(path)
        return {sh.name: [sh.row_values(r) for r in range(sh.nrows)] for sh in book.sheets()}
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=True)
    out = {}
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        for rng in ws.merged_cells.ranges:
            v = ws.cell(rng.min_row, rng.min_col).value
            for r in range(rng.min_row - 1, min(rng.max_row, len(rows))):
                for c in range(rng.min_col - 1, rng.max_col):
                    if c < len(rows[r]) and rows[r][c] is None:
                        rows[r][c] = v
        out[ws.title] = rows
    return out


def _decodes(raw: bytes, enc: str) -> bool:
    try:
        raw.decode(enc)
        return True
    except UnicodeDecodeError:
        return False


def _is_number(v) -> bool:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return True
    try:
        float(str(v).replace(",", ".").replace(" ", "").replace("\xa0", ""))
        return True
    except ValueError:
        return False


def _match(spec: logic.TableSpec, ctx: logic.Ctx, head: str):
    """Индекс столбца таблицы, KEY или SKIP для одного заголовка."""
    h = norm(head)
    if not h:
        return SKIP
    full = norm_full(head)  # точное совпадение с заголовком программы, запятая внутри названия не отрезается
    exact = {norm_full(header(c, ctx)): i for i, c in enumerate(spec.cols) if c.editable or c.key == "bus"}
    if full in exact:
        return exact[full]
    own = {norm(header(c, ctx)): i for i, c in enumerate(spec.cols) if c.editable or c.key == "bus"}
    if h in own:
        return own[h]
    if h in {norm(KEY_TITLE)} | set(KEY_SYNONYMS):
        bus_col = next((i for i, c in enumerate(spec.cols) if c.key == "bus_name"), None)
        return bus_col if bus_col is not None and h in ("номерузла", "№узла", "nузла") else KEY
    keys = {c.key: i for i, c in enumerate(spec.cols) if c.editable}
    for key, names in SYNONYMS.items():
        if key in keys and h in names:
            return keys[key]
    for key, names in SYNONYMS.items():  # начало заголовка, например «Uном ВН»
        if key in keys and any(len(n) > 2 and h.startswith(n) for n in names):
            return keys[key]
    return SKIP


def find_header(rows: list[list], spec: logic.TableSpec, ctx: logic.Ctx, limit: int = 30) -> tuple[int, int]:
    """Строка заголовков с наибольшим числом узнанных столбцов и число строк шапки, 1 или 2."""
    best, best_row = -1, 0
    for r in range(min(limit, len(rows))):
        score = sum(_match(spec, ctx, v) is not SKIP for v in rows[r] if v not in (None, ""))
        if score > best:
            best, best_row = score, r
    depth = 1
    nxt = rows[best_row + 1] if best_row + 1 < len(rows) else []
    vals = [v for v in nxt if v not in (None, "")]
    if vals and not any(_is_number(v) for v in vals):  # вторая строка шапки: единицы или подписи
        depth = 2
    return best_row, depth


def headers(rows: list[list], row: int, depth: int) -> list[str]:
    width = max((len(r) for r in rows[row:row + depth]), default=0)
    out = []
    for c in range(width):
        parts = []
        for r in rows[row:row + depth]:
            v = r[c] if c < len(r) else None
            if v not in (None, "") and str(v).strip() not in parts:
                parts.append(str(v).strip())
        out.append(", ".join(parts))
    return out


def auto_map(spec: logic.TableSpec, ctx: logic.Ctx, heads: list[str]) -> dict[int, int]:
    """Столбец файла → столбец таблицы или KEY; каждый столбец таблицы берётся один раз."""
    out, used = {}, set()
    for j, h in enumerate(heads):
        m = _match(spec, ctx, h)
        if m is SKIP or (m in used and m != KEY):
            continue
        out[j] = m
        used.add(m)
    return out


def unit_factor(col: logic.Col, ctx: logic.Ctx, head: str) -> float:
    """Пересчёт кВт и МВт под единицы таблицы."""
    if not col.power:
        return 1.0
    u = unit_of(head)
    in_kilo = u.startswith("к")
    in_mega = u.startswith("м") and not u.startswith("мк")
    table_kilo = logic.scale(ctx) != 1.0
    if in_kilo and not table_kilo:
        return 0.001
    if in_mega and table_kilo:
        return 1000.0
    return 1.0


def _cell_text(v, factor: float = 1.0) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "1" if v else ""
    if isinstance(v, (int, float)):
        return logic.fmt(float(v) * factor, 6)
    t = str(v).strip().replace("\xa0", " ")
    if factor != 1.0 and _is_number(t):
        return logic.fmt(float(t.replace(",", ".").replace(" ", "")) * factor, 6)
    if _is_number(t):
        return t.replace(" ", "")
    return t


def import_rows(spec: logic.TableSpec, ctx: logic.Ctx, rows: list[list], first: int, heads: list[str],
                mapping: dict[int, int], base: list[list] | None = None) -> tuple[int, list[str]]:
    """Строки файла с first. Строка с ключом обновляет найденную запись, иначе добавляется новая.
    base: тот же лист в момент выгрузки, неизменённые ячейки не записываются."""
    key_at = next((j for j, m in mapping.items() if m == KEY), None)
    factors = {j: unit_factor(spec.cols[m], ctx, heads[j] if j < len(heads) else "")
               for j, m in mapping.items() if m != KEY}
    errors, count = [], 0
    for n, raw in enumerate(rows[first:], first + 1):
        line = list(raw)
        old = base[n - 1] if base is not None and n - 1 < len(base) else None
        if old is not None and list(old) == line:
            continue
        cells = {m: _cell_text(line[j], factors.get(j, 1.0)) if j < len(line) else ""
                 for j, m in mapping.items()
                 if m == KEY or old is None or j >= len(old) or old[j] != (line[j] if j < len(line) else None)}
        if not any(v for m, v in cells.items() if m != KEY):
            continue
        texts = {str(v).strip() for v in line if v not in (None, "")}
        if len(texts) == 1 and not _is_number(next(iter(texts))):  # объединённая подпись: заголовок или «Выполнено в программе»
            continue
        objs = list(spec.rows(ctx.net))
        key = cells.get(KEY, "").strip()
        if key.endswith(",0") or key.endswith(".0"):
            key = key[:-2]
        index = next((i for i, o in enumerate(objs) if spec.row_key(o) == key), len(objs)) if key else len(objs)
        block = [None] * len(spec.cols)
        for m, v in cells.items():
            if m != KEY:
                block[m] = v
        _, errs = write_block(spec, ctx, index, 0, [block])
        if spec.key == "buses" and index == len(objs) and key.isdigit() and len(spec.rows(ctx.net)) > len(objs):
            try:
                logic.renumber_bus(ctx.net, spec.rows(ctx.net)[-1].id, int(key))
            except TableError as e:
                errs.append(e.text)
        errors += [f"Строка файла {n}: {e.split(': ', 1)[-1]}" for e in errs]
        count += 1
    return count, errors


def best_sheet(book: dict[str, list[list]], spec: logic.TableSpec, ctx: logic.Ctx) -> str:
    def score(rows):
        r, d = find_header(rows, spec, ctx)
        return len(auto_map(spec, ctx, headers(rows, r, d))) if rows else 0
    return max(book, key=lambda name: score(book[name]))


def import_xlsx(spec: logic.TableSpec, ctx: logic.Ctx, path: str) -> tuple[int, list[str]]:
    """Без окна: лучший лист, строка заголовков и столбцы определяются сами."""
    book = load_book(path)
    if not book:
        return 0, ["В файле нет листов"]
    rows = book[best_sheet(book, spec, ctx)]
    if not rows:
        return 0, ["Лист пуст"]
    r, d = find_header(rows, spec, ctx)
    heads = headers(rows, r, d)
    mapping = auto_map(spec, ctx, heads)
    if not [m for m in mapping.values() if m != KEY]:
        return 0, ["Заголовки столбцов не узнаны, сопоставьте их в окне импорта"]
    return import_rows(spec, ctx, rows, r + d, heads, mapping)


BOOK_TABLES = ("buses", "branches", "generators", "loads")
_SHEET_HINTS = {"buses": ("узл", "node", "bus"), "branches": ("ветв", "лини", "branch", "line", "трансф"),
                "generators": ("генер", "gen"), "loads": ("нагруз", "load")}


def sheet_table(name: str, rows: list[list], ctx: logic.Ctx) -> tuple[str, int]:
    """Таблица, к которой относится лист, и число узнанных столбцов; пустая строка, если лист не узнан."""
    best, best_score = "", 0
    low = name.lower()
    for key in BOOK_TABLES:
        spec = logic.TABLES[key]
        r, d = find_header(rows, spec, ctx)
        found = len([m for m in auto_map(spec, ctx, headers(rows, r, d)).values() if m != KEY])
        score = found + (2 if any(h in low for h in _SHEET_HINTS[key]) else 0)
        if found >= 2 and score > best_score:
            best, best_score = key, score
    return best, best_score


def import_book(ctx: logic.Ctx, path: str) -> tuple[dict[str, int], list[str]]:
    """Все листы книги разом: каждый лист в свою таблицу, сначала узлы, затем ветви и объекты."""
    book = load_book(path)
    plan: dict[str, tuple[str, list[list]]] = {}
    for name, rows in book.items():
        if not rows:
            continue
        key, score = sheet_table(name, rows, ctx)
        if key and (key not in plan or score > sheet_table(plan[key][0], plan[key][1], ctx)[1]):
            plan[key] = (name, rows)
    counts, errors = {}, []
    for key in BOOK_TABLES:
        if key not in plan:
            continue
        name, rows = plan[key]
        spec = logic.TABLES[key]
        r, d = find_header(rows, spec, ctx)
        heads = headers(rows, r, d)
        n, errs = import_rows(spec, ctx, rows, r + d, heads, auto_map(spec, ctx, heads))
        counts[spec.title] = n
        errors += [f"Лист {name}: {e}" for e in errs]
    if not counts:
        errors.append("Ни один лист не узнан: заголовки столбцов не похожи на узлы, ветви, генераторы или нагрузки")
    return counts, errors
