"""Столбцы таблиц исходных данных без Qt: чтение и запись прямо в Network.

Поля, которых нет в dataclass модели, лежат в extra объекта. Вид объекта нагрузки хранится в
Load.extra["object"]: load, node, sd, ad, shunt_reactor; ветви токоограничивающего реактора помечены
Branch.extra["object"] = "reactor". Мощности в модели в МВт и Мвар, в таблицах по размерности общих данных.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable

from ...core.model import Branch, Bus, Generator, Load, Network

try:
    from ...db import gen_fields
except ImportError:  # db не обязателен для логики таблиц
    gen_fields = None


class TableError(Exception):
    """Отказ в изменении: заголовок окна сообщения и текст."""

    def __init__(self, title: str, text: str):
        super().__init__(text)
        self.title, self.text = title, text


@dataclass
class Ctx:
    """Окружение таблицы: сеть, база и вопросы пользователю. Без Qt вопросы отвечают да."""

    net: Network
    db: Any = None
    ask: Callable[[str, str], bool] = lambda title, text: True
    warn: Callable[[str, str], None] = lambda title, text: None
    pick_bus: Callable[[str], int | None] = lambda title: None
    warned: set = field(default_factory=set)


@dataclass
class Col:
    key: str
    title: str  # имя и единица через перевод строки; {P} и {Q} заменяются единицами мощности
    get: Callable[[Ctx, Any], Any]
    set: Callable[[Ctx, Any, Any], None] | None = None
    kind: str = "float"  # float, int, str, bool, choice
    choices: Callable[[Ctx, Any], list] | None = None  # пары код, полное имя
    power: bool = False  # значение в единицах мощности
    maxlen: int = 0
    free: bool = False  # в списке выбора можно ввести своё значение
    shown: Callable[[Any], str] | None = None  # вид булевого значения

    @property
    def editable(self) -> bool:
        return self.set is not None


# ---------- общие данные ----------

COMMON = [
    ("power_unit", "Размерность мощности", "choice", "МВт и Мвар", ["МВт и Мвар", "кВт и квар"]),
    ("tol", "Точность баланса мощности", "float", 0.1, None),
    ("init", "Начальные приближения", "choice", "Текущие", ["Нулевые", "Текущие"]),
    ("seidel", "Число итераций м.Зейделя на старте", "int", 0, None),
    ("method", "Метод расчета", "choice", "Ньютона", ["Ньютона", "Ньютона по параметру", "Ньютона + нормализация"]),
    ("max_iter", "Максимальное число итераций", "int", 100, None),
    ("hour", "Расчетный час графика нагрузки", "int", 0, None),
    ("feeders_apart", "Отдельный расчет фидеров", "bool", False, None),
    ("trafo_nl", "Учет ХХ трансформаторов", "bool", True, None),
    ("auto_calc", "Авторасчет при изменениях", "bool", False, None),
    ("f_nom", "Частота сети, Гц", "float", 50.0, None),
    ("protocol", "Протокол расчета", "bool", True, None),
    ("kt_mode", "Коэффициент трансформации", "choice", "Uк/Uн", ["Uк/Uн", "Uн/Uк", "n*dKт"]),
    ("kt_form", "Форма представления Кт", "choice", "Кт'+jКт\"", ["Кт'+jКт\"", "Модуль и угол"]),
    ("tap_view", "Способ вывода положения РПН или ПБВ", "choice", "Логич.-9..+9", ["Логич.-9..+9", "Порядковый 1..21"]),
    ("spr", "Внешний справочник по умолчанию", "str", "Energy.SPR", None),
    ("caption", "Техническая надпись", "str", "", None),
    ("strict", "Строгое соответствие модели и схемы", "bool", True, None),
    ("calc_kind", "Вид расчета", "choice", "Установившийся режим",
     ["Установившийся режим", "Утяжеление", "Динамика"]),
    ("t_air", "Температура воздуха", "float", 25.0, None),
    ("t_ground", "Температура земли", "float", 15.0, None),
    ("idop_mode", "Особенности учета Iдоп", "str", "***", None),
    ("p_dir", "Положительное направление мощности", "choice", "К концу", ["К концу", "К началу"]),
    ("numbering", "Нумерация узлов", "choice", "0.Исходная", ["0.Исходная", "1.Альтернативная", "2.Коды ветвей"]),
    ("cos_std", "Стандартный cosФи токовых нагрузок", "float", 0.0, None),
]


def common(net: Network) -> dict:
    """Общие данные модели с умолчаниями; частота берётся из Network.f_nom."""
    data = {k: d for k, _, _, d, _ in COMMON}
    data.update(net.extra.get("common", {}))
    data["f_nom"] = net.f_nom
    return data


def apply_common(net: Network, values: dict) -> None:
    f = float(values.get("f_nom", net.f_nom))
    values = {**values, "f_nom": f if 20 <= f <= 250 else 50.0}
    net.f_nom = values["f_nom"]
    net.extra["common"] = {k: v for k, v in values.items() if k != "f_nom"}


def scale(ctx: Ctx) -> float:
    return 1000.0 if common(ctx.net)["power_unit"].startswith("кВт") else 1.0


def units(ctx: Ctx) -> tuple[str, str]:
    return ("кВт", "квар") if scale(ctx) > 1 else ("МВт", "Мвар")


# ---------- вспомогательные ----------

def ext(obj) -> dict:
    return obj.extra


def obj_kind(ld: Load) -> str:
    return ld.extra.get("object", "load")


def bus_or_none(net: Network, bid: int) -> Bus | None:
    return next((b for b in net.buses if b.id == bid), None)


def bus_label(b: Bus | None) -> str:
    return "" if b is None else (b.name or str(b.id))


def bus_choices(ctx: Ctx, _obj=None) -> list:
    return [(str(b.id), f"{b.id} {b.name}".strip()) for b in ctx.net.buses]


def parse_bus(ctx: Ctx, value) -> Bus:
    text = str(value).strip().split(" ")[0]
    b = None
    if text.isdigit():
        b = bus_or_none(ctx.net, int(text))
    if b is None:
        b = next((x for x in ctx.net.buses if x.name == str(value).strip()), None)
    if b is None:
        raise TableError("Узел", f"Узел {value} не найден")
    return b


def num(value) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", ".")
    if text in ("", "нет"):
        return 0.0
    try:
        return float(text)
    except ValueError:
        raise TableError("Ввод", f"Ожидается число: {value}") from None


def next_id(items) -> int:
    return max((x.id for x in items), default=0) + 1


def check_unom(ctx: Ctx, bus: Bus, u_type: float) -> None:
    """Uном узла и типа различаются: изменить узел или отказаться от типа."""
    if u_type and abs(bus.u_nom - u_type) > 1e-6:
        if not ctx.ask("Различие номинальных напряжений",
                       f"Uном узла {bus.id} {fmt(bus.u_nom)} кВ, у типа {fmt(u_type)} кВ.\n"
                       "Изменить напряжение узла под тип?"):
            raise TableError("Тип", "Тип не выбран, узел оставлен без изменения")
        bus.u_nom = u_type


def fmt(v, digits: int = 3) -> str:
    if v is None or v == "":
        return ""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float):
        text = f"{v:.{digits}f}"
        text = text.rstrip("0").rstrip(".") if "." in text else text  # 8760 без точки не режется
        return "0" if text in ("-0", "") else text.replace(".", ",")
    return str(v)


# ---------- узлы ----------

def bus_loads(net: Network, bid: int) -> list[Load]:
    return [ld for ld in net.loads if ld.bus == bid and ld.in_service and obj_kind(ld) != "shunt_reactor"]


def bus_gens(net: Network, bid: int) -> list[Generator]:
    return [g for g in net.generators if g.bus == bid and g.in_service]


def own_load(net: Network, bid: int) -> Load:
    ld = next((x for x in net.loads if x.bus == bid and obj_kind(x) == "node"), None)
    if ld is None:
        ld = Load(id=next_id(net.loads), bus=bid, p=0.0, q=0.0, extra={"object": "node"})
        net.loads.append(ld)
    return ld


def own_gen(net: Network, bid: int) -> Generator:
    gens = [g for g in net.generators if g.bus == bid]
    g = next((x for x in gens if x.extra.get("object") == "node"), None) or (gens[0] if len(gens) == 1 else None)
    if g is None:
        g = Generator(id=next_id(net.generators), bus=bid, p=0.0, extra={"object": "node", "q": 0.0})
        net.generators.append(g)
    return g


def set_bus_load(attr: str):
    def setter(ctx: Ctx, b: Bus, v):
        target = num(v) / scale(ctx)
        own = own_load(ctx.net, b.id)
        others = sum(getattr(x, attr) for x in bus_loads(ctx.net, b.id) if x is not own)
        setattr(own, attr, target - others)
    return setter


def get_gen_q(g: Generator) -> float:
    return g.extra.get("q", 0.0)


def set_bus_gen(attr: str):
    def setter(ctx: Ctx, b: Bus, v):
        g = own_gen(ctx.net, b.id)
        target = num(v) / scale(ctx)
        others = [x for x in bus_gens(ctx.net, b.id) if x is not g]
        if attr == "q":
            g.extra["q"] = target - sum(get_gen_q(x) for x in others)
        else:
            setattr(g, attr, target - sum(getattr(x, attr) for x in others))
    return setter


def set_u_fix(ctx: Ctx, b: Bus, v):
    u = num(v)
    if u <= 0:
        b.u_set = None
        if b.kind.upper() == "PV":
            b.kind = "PQ"
        return
    b.u_set = u
    if b.kind.upper() != "SLACK":
        b.kind = "PV"
    if not bus_gens(ctx.net, b.id):
        g = own_gen(ctx.net, b.id)
        g.q_min, g.q_max = -9999.0, 9999.0


def get_schn(_ctx, b: Bus) -> str:
    return "БУ" if b.kind.upper() == "SLACK" else str(b.extra.get("schn", "") or "")


def set_schn(ctx: Ctx, b: Bus, v):
    v = str(v).strip()
    if v == "БУ":
        for other in ctx.net.buses:
            if other is not b and other.kind.upper() == "SLACK":
                other.kind = "PV" if other.u_set else "PQ"
        b.kind = "SLACK"
        if b.u_set is None:
            b.u_set = b.u_nom
        return
    if v and v not in "1234567":
        raise TableError("СХН", "СХН задаётся номером от 1 до 7")
    if b.kind.upper() == "SLACK":
        b.kind = "PV" if b.u_set else "PQ"
    b.extra["schn"] = v
    own = own_load(ctx.net, b.id)
    own.model = "static_char" if v else "const_pq"
    own.extra["schn"] = v


def set_unom(_ctx, b, v):
    u = num(v)
    if u <= 0:
        raise TableError("Uном", "Номинальное напряжение должно быть больше нуля")
    b.u_nom = u


def set_name(limit: int):
    def setter(_ctx, obj, v):
        text = str(v).strip()
        if limit and len(text) > limit:
            raise TableError("Наименование", f"Не более {limit} символов")
        obj.name = text
    return setter


def ext_get(key, default=""):
    return lambda _ctx, o: o.extra.get(key, default)


def ext_set(key, kind="str"):
    def setter(_ctx, o, v):
        if kind == "float":
            o.extra[key] = num(v)
        elif kind == "int":
            o.extra[key] = int(num(v))
        elif kind == "bool":
            o.extra[key] = bool(v)
        else:
            o.extra[key] = str(v).strip()
    return setter


def toggle(key):
    return lambda _ctx, o, _v: o.extra.__setitem__(key, not o.extra.get(key, False))


def regions(ctx: Ctx, _o=None) -> list:
    names = sorted({b.extra.get("region", "") for b in ctx.net.buses} | {""})
    return [(n, n) for n in names]


def renumber_bus(net: Network, old: int, new: int) -> None:
    if old == new:
        return
    if new < 1 or new > 2**20:
        raise TableError("Номер узла", "Номер узла от 1 до 1048576")
    if bus_or_none(net, new) is not None:
        raise TableError("Номер узла", f"Узел с номером {new} уже существует")
    net.bus(old).id = new
    for br in net.branches:
        if br.from_bus == old:
            br.from_bus = new
        if br.to_bus == old:
            br.to_bus = new
    for obj in (*net.generators, *net.loads):
        if obj.bus == old:
            obj.bus = new
    if f"bus:{old}" in net.layout:  # узел остаётся на своём месте схемы
        net.layout[f"bus:{new}"] = net.layout.pop(f"bus:{old}")


def power(attr_get):
    return lambda ctx, o: attr_get(ctx, o) * scale(ctx)


BUS_COLS = [
    Col("mark", "", ext_get("mark", False), toggle("mark"), "bool", shown=lambda v: "√" if v else ""),
    Col("name", "Наименование\n", lambda c, b: b.name, set_name(12), "str", maxlen=12),
    Col("schn", "СХН\n", get_schn, set_schn, "choice",
        choices=lambda c, o: [("", "")] + [(str(i), str(i)) for i in range(1, 8)] + [("БУ", "БУ")]),
    Col("region", "Район\n", ext_get("region"), ext_set("region"), "choice", choices=regions, maxlen=20, free=True),
    Col("u_nom", "Uном\nкВ", lambda c, b: b.u_nom, set_unom),
    Col("p_load", "P нагр.\n{P}", power(lambda c, b: sum(x.p for x in bus_loads(c.net, b.id))),
        set_bus_load("p"), power=True),
    Col("q_load", "Q нагр.\n{Q}", power(lambda c, b: sum(x.q for x in bus_loads(c.net, b.id))),
        set_bus_load("q"), power=True),
    Col("p_gen", "P ген.\n{P}", power(lambda c, b: sum(g.p for g in bus_gens(c.net, b.id))),
        set_bus_gen("p"), power=True),
    Col("q_gen", "Q ген.\n{Q}", power(lambda c, b: sum(get_gen_q(g) for g in bus_gens(c.net, b.id))),
        set_bus_gen("q"), power=True),
    Col("u_set", "|U|\nкВ", lambda c, b: b.u_set if b.kind.upper() in ("PV", "SLACK") else None, set_u_fix),
    Col("angle_set", "δ БУ\nград", lambda c, b: b.angle_set if b.kind.upper() == "SLACK" else None,
        lambda c, b, v: setattr(b, "angle_set", num(v))),
    Col("q_min", "Q min\n{Q}", lambda c, b: sum(g.q_min for g in bus_gens(c.net, b.id)) * scale(c)
        if bus_gens(c.net, b.id) else None, set_bus_gen("q_min"), power=True),
    Col("q_max", "Q max\n{Q}", lambda c, b: sum(g.q_max for g in bus_gens(c.net, b.id)) * scale(c)
        if bus_gens(c.net, b.id) else None, set_bus_gen("q_max"), power=True),
    Col("q_fp", "Q max/min\nкак функция P", ext_get("q_fp"), ext_set("q_fp"), "str"),
    Col("graph", "График\nнагрузки", ext_get("graph", False), toggle("graph"), "bool",
        shown=lambda v: "график" if v else ""),
    Col("code", "Код\n", ext_get("code"), ext_set("code"), "str"),
    Col("subscheme", "Подсхема\n", ext_get("subscheme"), ext_set("subscheme"), "str"),
]


def add_bus(ctx: Ctx) -> Bus:
    u = ctx.net.buses[-1].u_nom if ctx.net.buses else 110.0
    b = Bus(id=next_id(ctx.net.buses), u_nom=u)
    ctx.net.buses.append(b)
    return b


def delete_bus(ctx: Ctx, b: Bus) -> None:
    if any(b.id in (br.from_bus, br.to_bus) for br in ctx.net.branches):
        raise TableError("Удаление", f"К узлу {b.id} подключены ветви, сначала удалите их")
    ctx.net.buses.remove(b)
    ctx.net.generators[:] = [g for g in ctx.net.generators if g.bus != b.id]
    ctx.net.loads[:] = [ld for ld in ctx.net.loads if ld.bus != b.id]


# ---------- ветви ----------

BRANCH_KINDS = [("none", "- - - -"), ("line", "Линия"), ("trafo", "Трансформатор"), ("shunt", "Шунт"),
                ("reactor", "Реактор"), ("switch", "Выключатель"), ("emf", "Источник ЭДС"), ("load", "Нагрузка")]
BRANCH_STATUS = [("Сущ", "Существующий"), ("Нов", "Новый"), ("Дем", "Демонтируемый")]


def branch_key(br: Branch) -> str:
    return f"{br.from_bus}-{br.to_bus}"


def warn_object(ctx: Ctx, br: Branch) -> None:
    """Правка ветви, сформированной объектом: одно предупреждение на ветвь, затем правка разрешается."""
    if br.extra.get("object") and ("branch", br.id) not in ctx.warned:
        ctx.warned.add(("branch", br.id))
        ctx.warn("Ветвь объекта", "Ветвь сформирована объектом, правка изменит только схему замещения")


def br_set(attr, conv=num):
    def setter(ctx, br, v):
        warn_object(ctx, br)
        setattr(br, attr, conv(v))
    return setter


def set_end(attr: str):
    def setter(ctx: Ctx, br: Branch, v):
        b = parse_bus(ctx, v)
        other = br.to_bus if attr == "from_bus" else br.from_bus
        if b.id == other:
            raise TableError("Переключение", "Нельзя замыкать ветвь на себя")
        setattr(br, attr, b.id)
    return setter


def sync_service(br: Branch) -> None:
    br.in_service = not br.extra.get("off_from", False) and not br.extra.get("off_to", False)


def toggle_switch(side: str):
    def setter(_ctx, br: Branch, _v):
        val = not br.extra.get(side, False)
        br.extra[side] = val
        if br.kind == "switch":
            br.extra["off_from"] = br.extra["off_to"] = val
        sync_service(br)
    return setter


def set_branch_kind(ctx, br: Branch, v):
    codes = dict((full, code) for code, full in BRANCH_KINDS)
    code = codes.get(v, v)
    if code not in dict(BRANCH_KINDS):
        raise TableError("Вид", f"Неизвестный вид ветви: {v}")
    br.kind = code
    if code != "trafo":
        br.ratio = 1.0


def get_kt(_ctx, br: Branch) -> float:
    """Kт' = Uконца/Uначала; в модели ratio = Uнач/Uкон."""
    return 1.0 / br.ratio if br.ratio else 0.0


def set_kt(ctx, br: Branch, v):
    k = num(v)
    if k <= 0:
        raise TableError("Kт", "Коэффициент трансформации больше нуля")
    warn_object(ctx, br)
    br.ratio = 1.0 / k


SWITCH_SHOWN = lambda v: "▮" if v else "▯"  # закрашенный отключён


def branch_types(ctx: Ctx, br=None) -> list:
    """Марки проводов для линий и типы трансформаторов из справочника, по виду ветви."""
    if ctx.db is None:
        return []
    kinds = {"line": ["line"], "trafo": ["trafo"]}.get(getattr(br, "kind", ""), ["line", "trafo"])
    entries = [e for k in kinds for e in ctx.db.catalog_find(k)]
    u = getattr(bus_or_none(ctx.net, getattr(br, "from_bus", None)), "u_nom", 0.0)
    if u:  # сначала типы под класс напряжения узла начала
        near = lambda e: abs(e["params"].get("u_nom", e["params"].get("u_hv", 0.0)) - u) <= 0.15 * u
        entries = [e for e in entries if near(e)] + [e for e in entries if not near(e)]
    return [(e["name"], e["name"]) for e in entries]


def _apply_branch_type(ctx: Ctx, br: Branch) -> None:
    ref = br.catalog_ref
    entry = ctx.db.catalog_get(ref) if ctx.db is not None and ref else None
    if entry is None:
        return
    from ...db import line_rxb
    if entry["kind"] == "line":
        f = line_rxb(entry["params"], br.extra.get("length", 1.0) or 1.0, int(br.extra.get("circuits", 1) or 1))
        br.r, br.x, br.b, br.kind = f["r"], f["x"], f["b"], "line"
        if entry["params"].get("i_dop"):
            br.extra["i_dop"] = entry["params"]["i_dop"]
    else:
        br.extra.update({k: entry["params"][k] for k in TRAFO_PASSPORT if k in entry["params"]})
        br.kind = "trafo"
        _trafo_from_passport(br)


TRAFO_PASSPORT = ("s_nom", "u_hv", "u_lv", "pk", "px", "uk", "ix")


def _trafo_from_passport(br: Branch) -> None:
    """Паспорт двухобмоточного трансформатора в R, X, G, B и Kт ветви, приведение к стороне ВН."""
    from ...db import trafo_rxgb
    prm = {k: br.extra.get(k) for k in TRAFO_PASSPORT}
    if not all(prm[k] for k in ("s_nom", "u_hv", "u_lv", "uk")):
        return
    prm = {k: float(v or 0.0) for k, v in prm.items()}
    f = trafo_rxgb(prm)
    br.r, br.x, br.g, br.b, br.ratio = f["r"], f["x"], f["g"], f["b"], f["ratio"]
    br.extra["i_dop"] = round(prm["s_nom"] / (3 ** 0.5 * prm["u_hv"]) * 1000, 1)


def set_passport(key):
    def setter(ctx: Ctx, br: Branch, v):
        value = num(v)
        if value < 0:
            raise TableError("Паспорт", "Значение не может быть отрицательным")
        br.extra[key] = value
        _trafo_from_passport(br)
    return setter


def set_branch_type(ctx: Ctx, br: Branch, v):
    name = str(v).strip()
    entry = None
    if ctx.db is not None and name:
        entry = next((e for k in ("line", "trafo") for e in ctx.db.catalog_find(k, name) if e["name"] == name), None)
    warn_object(ctx, br)
    br.extra["type"] = name
    br.catalog_ref = str(entry["code"]) if entry else None
    _apply_branch_type(ctx, br)


def get_code(_ctx, o) -> str:
    return o.catalog_ref if o.catalog_ref and str(o.catalog_ref).isdigit() else ""


def get_type_name(ctx: Ctx, o) -> str:
    """Тип показывается по коду изделия из справочника; без связи — введённое название."""
    entry = ctx.db.catalog_get(o.catalog_ref) if ctx.db is not None and o.catalog_ref else None
    return entry["name"] if entry else o.extra.get("type", "")


def set_code(type_setter):
    def setter(ctx: Ctx, o, v):
        text = str(v).strip()
        if not text:
            o.catalog_ref = None
            return
        if not text.isdigit():
            raise TableError("Код изделия", "Код изделия — целое число")
        entry = ctx.db.catalog_by_code(int(text)) if ctx.db is not None else None
        if entry is None:
            raise TableError("Код изделия", f"В справочнике нет записи с кодом {text}")
        type_setter(ctx, o, entry["name"])
    return setter


def set_length(ctx: Ctx, br: Branch, v):
    length = num(v)
    if length < 0:
        raise TableError("Длина", "Длина не может быть отрицательной")
    br.extra["length"] = length
    _apply_branch_type(ctx, br)

BRANCH_COLS = [
    Col("mark", "", ext_get("mark", False), toggle("mark"), "bool", shown=lambda v: "√" if v else ""),
    Col("from_name", "Имя узла\nначала", lambda c, br: bus_label(bus_or_none(c.net, br.from_bus)),
        set_end("from_bus"), "choice", choices=bus_choices),
    Col("to_name", "Имя узла\nконца", lambda c, br: bus_label(bus_or_none(c.net, br.to_bus)),
        set_end("to_bus"), "choice", choices=bus_choices),
    Col("label", "Обозначение\n", ext_get("label"), ext_set("label"), "str"),
    Col("off_from", "В\nН", ext_get("off_from", False), toggle_switch("off_from"), "bool", shown=SWITCH_SHOWN),
    Col("kind", "Вид\n", lambda c, br: dict(BRANCH_KINDS).get(br.kind, br.kind), set_branch_kind, "choice",
        choices=lambda c, o: [(full, full) for _, full in BRANCH_KINDS]),
    Col("btype", "Тип по\nсправочнику", get_type_name, set_branch_type, "choice", choices=branch_types, free=True),
    Col("code", "Код\nизделия", get_code, set_code(set_branch_type), "str"),
    Col("length", "Длина\nкм", ext_get("length", None), set_length),
    Col("off_to", "В\nК", ext_get("off_to", False), toggle_switch("off_to"), "bool", shown=SWITCH_SHOWN),
    Col("u_from", "Uном н\nкВ", lambda c, br: getattr(bus_or_none(c.net, br.from_bus), "u_nom", None)),
    Col("r", "R\nОм", lambda c, br: br.r, br_set("r")),
    Col("x", "X\nОм", lambda c, br: br.x, br_set("x")),
    Col("g", "G\nмкСм", lambda c, br: br.g, br_set("g")),
    Col("b", "B\nмкСм", lambda c, br: br.b, br_set("b")),
    Col("kt", "Kт'\nо.е.", get_kt, set_kt),
    Col("kt_im", "jKт\"\n", ext_get("kt_im", 0.0), ext_set("kt_im", "float")),
    Col("i_dop", "Iдоп\nA", ext_get("i_dop", None), ext_set("i_dop", "float")),
    Col("i_dop_eq", "Iдоп об.\nA", ext_get("i_dop_eq", None), ext_set("i_dop_eq", "float")),
    Col("i_place", "Место\nIдоп", ext_get("i_place", "Н"), ext_set("i_place"), "choice",
        choices=lambda c, o: [("Н", "Начало"), ("К", "Конец")]),
    Col("period", "Период\n№", ext_get("period", 0), ext_set("period", "int"), "int"),
    Col("status", "Состояние\n", ext_get("status", "Сущ"), ext_set("status"), "choice",
        choices=lambda c, o: BRANCH_STATUS),
    Col("auto", "Авто\nсчет", ext_get("auto", True), toggle("auto"), "bool", shown=lambda v: "+" if v else ""),
]


def add_branch(ctx: Ctx) -> Branch | None:
    """Выбор узла начала; узел конца создаётся автоматически с тем же Uном."""
    start = ctx.pick_bus("Узел начала")
    if start is None:
        return None
    b0 = ctx.net.bus(start)
    end = Bus(id=next_id(ctx.net.buses), u_nom=b0.u_nom)
    ctx.net.buses.append(end)
    br = Branch(id=next_id(ctx.net.branches), from_bus=start, to_bus=end.id, r=0.0, x=0.1)
    ctx.net.branches.append(br)
    return br


def delete_branch(ctx: Ctx, br: Branch) -> None:
    if br.extra.get("object") and br.extra.get("object") != "reactor":
        raise TableError("Удаление", "Ветвь является частью сложного объекта, удалите объект целиком")
    ctx.net.branches.remove(br)


# ---------- объекты ----------

OBJ_STATUS = [("Сущ", "Существующий"), ("Нов", "Новый"), ("Дем", "Демонтированный"), ("Зам", "Заменяемый")]
LOAD_STATUS = OBJ_STATUS[:3] + [("Замена", "Замена"), ("Восст", "Восстановление")]


def set_obj_bus(ctx: Ctx, o, v):
    b = parse_bus(ctx, v)
    u_type = o.extra.get("u_nom", 0.0)
    if u_type and abs(b.u_nom - u_type) > 1e-6:
        if not ctx.ask("Различие номинальных напряжений",
                       f"Uном узла {b.id} {fmt(b.u_nom)} кВ отличается от Uном объекта {fmt(u_type)} кВ.\n"
                       "Изменить Uном узла?"):
            raise TableError("Узел подключения", "Переназначение отменено")
        b.u_nom = u_type
    o.bus = b.id


def set_service(_ctx, o, _v):
    o.in_service = not o.in_service


def obj_common_head(type_col: Col) -> list[Col]:
    return [
        Col("bus", "Номер узла", lambda c, o: o.bus, None, "int"),
        Col("bus_name", "Узел подключения", lambda c, o: bus_label(bus_or_none(c.net, o.bus)),
            set_obj_bus, "choice", choices=bus_choices),
        Col("label", "Обозначение", ext_get("label"), ext_set("label"), "str"),
        type_col,
    ]


def obj_common_tail(status=OBJ_STATUS) -> list[Col]:
    return [
        Col("in_service", "Включено", lambda c, o: o.in_service, set_service, "bool",
            shown=lambda v: "В_" if v else "О_"),
        Col("period", "Период №", ext_get("period", 0), ext_set("period", "int"), "int"),
        Col("status", "Состояние", ext_get("status", "Сущ"), ext_set("status"), "choice",
            choices=lambda c, o: status),
    ]


def tg_prev(p: float, q: float) -> float:
    return q / p if p else 0.0


# генераторы

def gen_types(ctx: Ctx, _o=None) -> list:
    if ctx.db is None:
        return []
    return [(e["name"], e["name"]) for e in ctx.db.catalog_find("gen")]


def set_gen_type(ctx: Ctx, g: Generator, v):
    name = str(v).strip()
    entry = None
    if ctx.db is not None:
        entry = next((e for e in ctx.db.catalog_find("gen", name) if e["name"] == name), None)
    if entry is None:
        g.extra["type"] = name
        g.catalog_ref = None
        return
    prm = entry["params"]
    check_unom(ctx, ctx.net.bus(g.bus), prm.get("u_nom", 0.0))
    f = gen_fields(prm)
    g.s_nom, g.xd1, g.h, g.p = f["s_nom"], f["xd1"], f["h"], f["p"]
    g.extra.update(f["extra"])
    cos = prm.get("cos_phi", 0.85)
    g.extra.update(type=name, u_nom=prm.get("u_nom", 0.0), p_nom=prm["p_nom"], cos_phi=cos,
                   xras=prm.get("xd2", g.extra.get("xras", 0.2)), k_zag=100.0,
                   q=g.p * math.tan(math.acos(cos)))
    g.catalog_ref = str(entry["code"])


def set_gen_p(ctx, g: Generator, v):
    old_tg = tg_prev(g.p, get_gen_q(g))
    g.p = num(v) / scale(ctx)
    if g.extra.get("p_nom"):
        g.extra["k_zag"] = g.p / g.extra["p_nom"] * 100
    g.extra.setdefault("q", g.p * old_tg)


def set_k_zag(ctx, o, v):
    """Кзаг меняет P = Кзаг·Pном и Q при прежнем cosφ."""
    k = num(v)
    p_nom = o.extra.get("p_nom") or (o.p * 100 / o.extra.get("k_zag", 100.0) if o.extra.get("k_zag") else o.p)
    q_attr = "q" if isinstance(o, Load) else None
    q = o.q if q_attr else get_gen_q(o)
    tg = tg_prev(o.p, q)
    o.extra["p_nom"] = p_nom
    o.extra["k_zag"] = k
    o.p = p_nom * k / 100
    if q_attr:
        o.q = o.p * tg
    else:
        o.extra["q"] = o.p * tg


def set_gen_fix(ctx: Ctx, g: Generator, v):
    u = num(v)
    g.extra["fix_u"] = u
    b = ctx.net.bus(g.bus)
    if u > 0:
        b.u_set = u
        if b.kind.upper() != "SLACK":
            b.kind = "PV"
    elif not any(x.extra.get("fix_u") for x in bus_gens(ctx.net, b.id)) and b.kind.upper() == "PV":
        b.kind, b.u_set = "PQ", None


def gen_q_set(ctx, g, v):
    g.extra["q"] = num(v) / scale(ctx)


GEN_COLS = obj_common_head(Col("type", "Тип генератора", get_type_name, set_gen_type, "choice",
                               choices=gen_types, free=True)) + [
    Col("code", "Код изделия", get_code, set_code(set_gen_type), "str"),
    Col("u_nom", "Uном, кВ", ext_get("u_nom", None), ext_set("u_nom", "float")),
    Col("fix_u", "Фиксация |U|, кВ", lambda c, g: g.extra.get("fix_u") or "нет", set_gen_fix),
    Col("p", "Pг, {P}", lambda c, g: g.p * scale(c), set_gen_p, power=True),
    Col("q", "Qг, {Q}", lambda c, g: get_gen_q(g) * scale(c), gen_q_set, power=True),
    Col("xras", "Xрас, о.е.", ext_get("xras", None), ext_set("xras", "float")),
    Col("k_zag", "Кзаг, %", ext_get("k_zag", 100.0), set_k_zag),
    Col("q_fp", "Q max/min как функция P", ext_get("q_fp"), ext_set("q_fp"), "str"),
    Col("q_min", "Q min, {Q}", lambda c, g: g.q_min * scale(c),
        lambda c, g, v: setattr(g, "q_min", num(v) / scale(c)), power=True),
    Col("q_max", "Q max, {Q}", lambda c, g: g.q_max * scale(c),
        lambda c, g, v: setattr(g, "q_max", num(v) / scale(c)), power=True),
    Col("graph", "График нагрузки", ext_get("graph", False), toggle("graph"), "bool",
        shown=lambda v: "график" if v else ""),
] + obj_common_tail() + [
    # динамика: те же объекты, без переноса данных
    # Классическая: E' за x'd; Полная: E'' за x''d с затуханием, нужны Xd и Xd''; С АРВ: полная и регулятор возбуждения
    Col("model", "Модель динамики",
        lambda c, g: {"classic": "Классическая", "detail": "Полная", "avr": "С АРВ"}.get(g.model, g.model),
        lambda c, g, v: setattr(g, "model", {"Классическая": "classic", "Полная": "detail", "С АРВ": "avr"}.get(v, v)),
        "choice", choices=lambda c, o: [("Классическая", "Классическая"), ("Полная", "Полная"), ("С АРВ", "С АРВ")]),
    Col("s_nom", "Sном, МВА", lambda c, g: g.s_nom, lambda c, g, v: setattr(g, "s_nom", num(v))),
    Col("xd", "Xd, о.е.", ext_get("xd", None), ext_set("xd", "float")),
    Col("xd1", "Xd', о.е.", lambda c, g: g.xd1, lambda c, g, v: setattr(g, "xd1", num(v))),
    Col("xd2", "Xd'', о.е.", ext_get("xd2", None), ext_set("xd2", "float")),
    Col("td01", "T'd0, с", ext_get("td01", None), ext_set("td01", "float")),
    Col("h", "H, с", lambda c, g: g.h, lambda c, g, v: setattr(g, "h", num(v))),
    Col("d", "D, о.е.", lambda c, g: g.d, lambda c, g, v: setattr(g, "d", num(v))),
]


def add_gen(ctx: Ctx):
    bid = ctx.pick_bus("Узел подключения")
    if bid is None:
        return None
    g = Generator(id=next_id(ctx.net.generators), bus=bid, p=0.0, extra={"q": 0.0, "k_zag": 100.0})
    ctx.net.generators.append(g)
    return g


# нагрузки, двигатели, шунтирующие реакторы

def load_s(ld: Load) -> float:
    return math.hypot(ld.p, ld.q)


def load_u(ctx, ld: Load) -> float:
    return getattr(bus_or_none(ctx.net, ld.bus), "u_nom", 0.0)


def get_i(ctx, ld: Load):
    u = load_u(ctx, ld)
    return load_s(ld) / (math.sqrt(3) * u) * 1000 if u else None


def set_i(ctx, ld: Load, v):
    """Ток в А меняет P и Q при неизменном cosφ."""
    u = load_u(ctx, ld)
    s_new = math.sqrt(3) * u * num(v) / 1000
    s_old = load_s(ld)
    cos, sin = (ld.p / s_old, ld.q / s_old) if s_old else (1.0, 0.0)
    ld.p, ld.q = s_new * cos, s_new * sin


def get_cos(_c, ld: Load):
    s = load_s(ld)
    return ld.p / s if s else None


def set_cos(_c, ld: Load, v):
    c = num(v)
    if not 0 < c <= 1:
        raise TableError("cosФ", "cosФ от 0 до 1")
    ld.q = math.copysign(ld.p * math.tan(math.acos(c)), ld.q or 1.0)


def set_tg(_c, ld: Load, v):
    ld.q = ld.p * num(v)


def set_load_attr(attr):
    return lambda c, o, v: setattr(o, attr, num(v) / scale(c))


def set_load_schn(_c, ld: Load, v):
    v = str(v).strip()
    if v and v not in "1234567":
        raise TableError("СХН", "СХН задаётся номером от 1 до 7")
    ld.extra["schn"] = v
    ld.model = "static_char" if v else "const_pq"


LOAD_COLS = obj_common_head(Col("region", "Район", ext_get("region"), ext_set("region"), "choice",
                                choices=regions, free=True, maxlen=20)) + [
    Col("schn", "СХН", ext_get("schn"), set_load_schn, "choice",
        choices=lambda c, o: [("", "")] + [(str(i), str(i)) for i in range(1, 8)]),
    Col("u", "Uн, кВ", load_u),
    Col("p", "Pн, {P}", lambda c, o: o.p * scale(c), set_load_attr("p"), power=True),
    Col("q", "Qн, {Q}", lambda c, o: o.q * scale(c), set_load_attr("q"), power=True),
    Col("i", "I, А", get_i, set_i),
    Col("cos", "cosФ", get_cos, set_cos),
    Col("tg", "tgФ", lambda c, o: o.q / o.p if o.p else None, set_tg),
] + obj_common_tail(LOAD_STATUS) + [
    Col("growth", "Коэфф. роста", ext_get("growth"), ext_set("growth"), "str"),
    Col("fixed", "Фиксир. замер", ext_get("fixed"), ext_set("fixed"), "str"),
    Col("graph", "График нагрузки", ext_get("graph", False), toggle("graph"), "bool",
        shown=lambda v: "график" if v else ""),
]


def motor_cols(kind: str) -> list[Col]:
    cols = obj_common_head(Col("type", "Тип", ext_get("type"), ext_set("type"), "str")) + [
        Col("u_nom", "Uном, кВ", ext_get("u_nom", None), ext_set("u_nom", "float")),
        Col("p", "Pдв, {P}", lambda c, o: o.p * scale(c), set_load_attr("p"), power=True),
        Col("q", "Qдв, {Q}", lambda c, o: o.q * scale(c), set_load_attr("q"), power=True),
        Col("xd2", "Xd'', о.е.", ext_get("xd2", 0.2), ext_set("xd2", "float")),
        Col("k_zag", "Кзаг, %", ext_get("k_zag", 100.0), set_k_zag),
    ] + obj_common_tail() + [
        Col("tj", "Tj, с", ext_get("tj", None), ext_set("tj", "float")),
        Col("kpd", "КПД, %", ext_get("kpd", None), ext_set("kpd", "float")),
    ]
    if kind == "sd":
        cols += [Col("xd", "Xd, о.е.", ext_get("xd", None), ext_set("xd", "float")),
                 Col("xd1", "Xd', о.е.", ext_get("xd1", None), ext_set("xd1", "float")),
                 Col("td01", "T'd0, с", ext_get("td01", None), ext_set("td01", "float"))]
    else:
        cols += [Col("s_nom_slip", "sном, о.е.", ext_get("s_nom_slip", None), ext_set("s_nom_slip", "float")),
                 Col("m_max", "Mmax/Mном", ext_get("m_max", None), ext_set("m_max", "float")),
                 Col("m_start", "Mпуск/Mном", ext_get("m_start", None), ext_set("m_start", "float")),
                 Col("i_start", "Iпуск/Iном", ext_get("i_start", None), ext_set("i_start", "float"))]
    return cols


SD_COLS = motor_cols("sd")
AD_COLS = motor_cols("ad")


def shunt_q(o: Load) -> float:
    return o.extra.get("s_nom", 0.0) * (3 if o.extra.get("one_phase") else 1)


def set_shunt(key, kind="float"):
    def setter(c, o, v):
        ext_set(key, kind)(c, o, v)
        o.q, o.p = shunt_q(o), 0.0
    return setter


SHUNT_COLS = obj_common_head(Col("type", "Тип", ext_get("type"), ext_set("type"), "str")) + [
    Col("u_nom", "Uном, кВ", ext_get("u_nom", None), ext_set("u_nom", "float")),
    Col("s_nom", "Sном, МВА", ext_get("s_nom", 0.0), set_shunt("s_nom")),
    Col("one_phase", "Однофазный", ext_get("one_phase", False),
        lambda c, o, v: (o.extra.__setitem__("one_phase", not o.extra.get("one_phase", False)),
                         setattr(o, "q", shunt_q(o))), "bool", shown=lambda v: "да" if v else "нет"),
] + obj_common_tail()


def add_load_obj(kind: str):
    def adder(ctx: Ctx):
        bid = ctx.pick_bus("Узел подключения")
        if bid is None:
            return None
        model = "const_z" if kind == "shunt_reactor" else "const_pq"
        ld = Load(id=next_id(ctx.net.loads), bus=bid, p=0.0, q=0.0, model=model, extra={"object": kind})
        ctx.net.loads.append(ld)
        return ld
    return adder


# токоограничивающие реакторы

def set_reactor_x(c, br: Branch, v):
    br.x, br.r = num(v), 0.0


def set_reactor_i(c, br: Branch, v):
    br.extra["i_nom"] = num(v)
    br.extra["i_dop_eq"] = num(v)


REACTOR_COLS = [
    Col("from_name", "Узел начала", lambda c, br: bus_label(bus_or_none(c.net, br.from_bus)),
        set_end("from_bus"), "choice", choices=bus_choices),
    Col("to_name", "Узел конца", lambda c, br: bus_label(bus_or_none(c.net, br.to_bus)),
        set_end("to_bus"), "choice", choices=bus_choices),
    Col("label", "Обозначение", ext_get("label"), ext_set("label"), "str"),
    Col("type", "Тип", ext_get("type"), ext_set("type"), "str"),
    Col("i_nom", "Iном, А", ext_get("i_nom", None), set_reactor_i),
    Col("x", "Хр, Ом", lambda c, br: br.x, set_reactor_x),
    Col("period", "Период №", ext_get("period", 0), ext_set("period", "int"), "int"),
    Col("status", "Состояние", ext_get("status", "Сущ"), ext_set("status"), "choice",
        choices=lambda c, o: OBJ_STATUS),
]


def add_reactor(ctx: Ctx):
    br = add_branch(ctx)
    if br is not None:
        br.kind, br.extra["object"] = "reactor", "reactor"
    return br


def delete_reactor(ctx: Ctx, br: Branch) -> None:
    ctx.net.branches.remove(br)
    end = br.to_bus
    if not any(end in (x.from_bus, x.to_bus) for x in ctx.net.branches) \
            and not any(o.bus == end for o in (*ctx.net.generators, *ctx.net.loads)):
        ctx.net.buses[:] = [b for b in ctx.net.buses if b.id != end]


def remove_from(attr):
    def deleter(ctx: Ctx, o):
        getattr(ctx.net, attr).remove(o)
        if attr == "generators" and o.extra.get("fix_u"):
            set_gen_fix(ctx, o, 0)
    return deleter


# ---------- описание таблиц ----------

@dataclass
class TableSpec:
    key: str
    title: str
    cols: list[Col]
    rows: Callable[[Network], list]
    add: Callable[[Ctx], Any]
    delete: Callable[[Ctx, Any], None]
    row_key: Callable[[Any], str]
    vertical: bool = False  # карточка объекта по умолчанию; все таблицы открываются строками
    colored: bool = False  # расцветка строк по классу напряжения
    note_ref: Callable[[Any], str] = lambda o: ""


# ---------- отдельные окна объектов: линии и двухобмоточные трансформаторы ----------

def _branch_col(key, title=None, kind=None):
    c = next(x for x in BRANCH_COLS if x.key == key)
    return Col(c.key, title or c.title.replace("\n", ", ").strip(", "), c.get, c.set, kind or c.kind, c.choices,
               c.power, c.maxlen, c.free, c.shown)


def set_line_unom(ctx: Ctx, br: Branch, v):
    """Uном линии задаётся обоим узлам: у линии напряжения концов совпадают."""
    for bid in (br.from_bus, br.to_bus):
        b = bus_or_none(ctx.net, bid)
        if b is not None:
            set_unom(ctx, b, v)


LINE_COLS = [
    Col("u_nom", "Uном, кВ", lambda c, br: getattr(bus_or_none(c.net, br.from_bus), "u_nom", None), set_line_unom),
    _branch_col("from_name", "Имя узла начала"), _branch_col("to_name", "Имя узла конца"),
    _branch_col("label", "Обозначение"), _branch_col("btype", "Марка провода"), _branch_col("code", "Код изделия"),
    _branch_col("length", "Длина, км"), _branch_col("i_dop", "Iдоп, А"),
    _branch_col("r", "R, Ом"), _branch_col("x", "X, Ом"), _branch_col("b", "B, мкСм"),
    _branch_col("period", "Период №"), _branch_col("status", "Состояние"),
]

TRAFO_COLS = [
    Col("u_hv", "Uвн, кВ", ext_get("u_hv", None), set_passport("u_hv")),
    Col("u_lv", "Uнн, кВ", ext_get("u_lv", None), set_passport("u_lv")),
    _branch_col("from_name", "Узел ВН"), _branch_col("to_name", "Узел НН"),
    _branch_col("label", "Обозначение"), _branch_col("btype", "Тип"), _branch_col("code", "Код изделия"),
    Col("s_nom", "Sном, МВА", ext_get("s_nom", None), set_passport("s_nom")),
    Col("px", "Pхх, кВт", ext_get("px", None), set_passport("px")),
    Col("pk", "Pкз, кВт", ext_get("pk", None), set_passport("pk")),
    Col("uk", "Uкз, %", ext_get("uk", None), set_passport("uk")),
    Col("ix", "Iхх, %", ext_get("ix", None), set_passport("ix")),
    _branch_col("r", "R, Ом"), _branch_col("x", "X, Ом"), _branch_col("g", "G, мкСм"), _branch_col("b", "B, мкСм"),
    _branch_col("kt", "Kт, о.е."), _branch_col("i_dop", "Iдоп, А"),
    _branch_col("period", "Период №"), _branch_col("status", "Состояние"),
]


def add_kind_branch(kind):
    def adder(ctx: Ctx):
        br = add_branch(ctx)
        if br is not None:
            br.kind = kind
        return br
    return adder


def _loads_of(kind):
    return lambda net: [ld for ld in net.loads if obj_kind(ld) == kind]


TABLES: dict[str, TableSpec] = {t.key: t for t in [
    TableSpec("buses", "Исходные данные по узлам", BUS_COLS, lambda n: n.buses, add_bus, delete_bus,
              lambda b: str(b.id), note_ref=lambda b: f"bus:{b.id}"),
    TableSpec("branches", "Исходные данные по ветвям", BRANCH_COLS, lambda n: n.branches, add_branch,
              delete_branch, branch_key, colored=True, note_ref=lambda br: f"branch:{br.id}"),
    TableSpec("lines", "Линии", LINE_COLS, lambda n: [br for br in n.branches if br.kind == "line"
                                                       and not br.extra.get("object")],
              add_kind_branch("line"), delete_branch, branch_key, note_ref=lambda br: f"branch:{br.id}"),
    TableSpec("trafos", "Трансформаторы двухобмоточные", TRAFO_COLS,
              lambda n: [br for br in n.branches if br.kind == "trafo" and not br.extra.get("object")],
              add_kind_branch("trafo"), delete_branch, branch_key, note_ref=lambda br: f"branch:{br.id}"),
    TableSpec("generators", "Генераторы", GEN_COLS, lambda n: n.generators, add_gen, remove_from("generators"),
              lambda g: str(g.id), note_ref=lambda g: f"gen:{g.id}"),
    TableSpec("loads", "Нагрузки", LOAD_COLS, _loads_of("load"), add_load_obj("load"), remove_from("loads"),
              lambda o: str(o.id), note_ref=lambda o: f"load:{o.id}"),
    TableSpec("sync_motors", "Синхронные двигатели", SD_COLS, _loads_of("sd"), add_load_obj("sd"),
              remove_from("loads"), lambda o: str(o.id), note_ref=lambda o: f"load:{o.id}"),
    TableSpec("async_motors", "Асинхронные двигатели", AD_COLS, _loads_of("ad"), add_load_obj("ad"),
              remove_from("loads"), lambda o: str(o.id), note_ref=lambda o: f"load:{o.id}"),
    TableSpec("current_reactors", "Реакторы токоограничивающие", REACTOR_COLS,
              lambda n: [br for br in n.branches if br.extra.get("object") == "reactor"], add_reactor,
              delete_reactor, branch_key, colored=True, note_ref=lambda br: f"branch:{br.id}"),
    TableSpec("shunt_reactors", "Реакторы шунтирующие", SHUNT_COLS, _loads_of("shunt_reactor"),
              add_load_obj("shunt_reactor"), remove_from("loads"), lambda o: str(o.id),
              note_ref=lambda o: f"load:{o.id}"),
]}


def problem(col: Col, ctx: Ctx, obj) -> str:
    """Текст замечания к ячейке или пустая строка; ячейка подсвечивается в таблице."""
    key = col.key
    if key in ("from_name", "to_name", "bus_name"):
        bid = {"from_name": "from_bus", "to_name": "to_bus"}.get(key, "bus")
        if bus_or_none(ctx.net, getattr(obj, bid, None)) is None:
            return "Узел не найден"
    if key == "u_nom" and isinstance(obj, Bus) and not obj.u_nom > 0:
        return "Uном должно быть больше нуля"
    if key == "x" and isinstance(obj, Branch) and obj.kind not in ("switch", "none") and obj.r == 0 and obj.x == 0:
        return "R и X равны нулю, задайте сопротивление"
    if key == "kt" and isinstance(obj, Branch) and obj.kind == "trafo":
        a, b = bus_or_none(ctx.net, obj.from_bus), bus_or_none(ctx.net, obj.to_bus)
        if a and b and a.u_nom and b.u_nom and abs(obj.ratio - a.u_nom / b.u_nom) > 0.3 * a.u_nom / b.u_nom:
            return "Kт сильно отличается от отношения Uном узлов"
    if key == "u_from" and isinstance(obj, Branch) and obj.kind == "line":
        a, b = bus_or_none(ctx.net, obj.from_bus), bus_or_none(ctx.net, obj.to_bus)
        if a and b and abs(a.u_nom - b.u_nom) > 0.15 * max(a.u_nom, b.u_nom):
            return "У линии разные Uном узлов начала и конца"
    if key == "s_nom" and isinstance(obj, Generator) and not obj.s_nom > 0:
        return "Sном должно быть больше нуля"
    return ""


def frozen_count(spec: "TableSpec") -> int:
    """Число левых столбцов, закреплённых при прокрутке: до имени узла или узла подключения включительно."""
    keys = [c.key for c in spec.cols[:5]]
    for k in ("to_name", "bus_name", "name"):
        if k in keys:
            return keys.index(k) + 1
    return 1


def title_of(col: Col, ctx: Ctx) -> str:
    p, q = units(ctx)
    return col.title.replace("{P}", p).replace("{Q}", q)


def show(col: Col, ctx: Ctx, obj) -> str:
    v = col.get(ctx, obj)
    if col.kind == "bool":
        return (col.shown or (lambda x: "√" if x else ""))(bool(v))
    return fmt(v)


def write(col: Col, ctx: Ctx, obj, value) -> None:
    if not col.editable:
        raise TableError("Правка", "Поле только для чтения")
    if col.kind == "choice" and col.choices and not col.free:
        allowed = col.choices(ctx, obj)
        if allowed:
            by_full = {full: code for code, full in allowed}
            value = by_full.get(value, value)
            if value not in {code for code, _ in allowed} and col.key not in ("from_name", "to_name", "bus_name"):
                raise TableError(col.title.split("\n")[0], f"Недопустимое значение: {value}")
    col.set(ctx, obj, value)


def voltage_color(u: float | None) -> str:
    """Цвет текста строки по классу напряжения, имена цветов Qt."""
    if u is None:
        return "blue"
    for level, color in ((220, "darkmagenta"), (110, "red"), (10, "green"), (6, "darkgoldenrod")):
        if abs(u - level) < 0.15 * level:
            return color
    return "blue"
