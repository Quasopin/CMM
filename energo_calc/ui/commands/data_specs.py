"""Дополнительные таблицы исходных данных на общем механизме tables.logic: те же правка, Excel и поиск.

Выключатели, балансирующие узлы и системы, узлы-источники с фиксацией напряжения, РПН и ПБВ трансформаторов.
Положение отпайки хранится в Branch.extra: tap_kind РПН или ПБВ, tap_n число ступеней в каждую сторону,
tap_step шаг в процентах, tap_pos текущая ступень, kt_nom номинальный Kт' = Uнн/Uвн. Kт' = kt_nom·(1 + pos·step/100).
"""

from ..tables import logic
from ..tables.logic import (BRANCH_COLS, BUS_COLS, Col, TableError, TableSpec, branch_key, bus_or_none, ext_get,
                            num)


def _col(cols, key, title=None):
    c = next(x for x in cols if x.key == key)
    return Col(c.key, title or c.title.replace("\n", ", ").strip(", "), c.get, c.set, c.kind, c.choices,
               c.power, c.maxlen, c.free, c.shown)


# ---------- выключатели ----------

def _set_on(_ctx, br, _v):
    br.in_service = not br.in_service
    br.extra["off_from"] = br.extra["off_to"] = not br.in_service


SWITCH_COLS = [
    _col(BRANCH_COLS, "from_name", "Узел начала"), _col(BRANCH_COLS, "to_name", "Узел конца"),
    _col(BRANCH_COLS, "label", "Обозначение"), _col(BRANCH_COLS, "kind", "Вид"),
    Col("on", "Включена", lambda c, br: br.in_service, _set_on, "bool", shown=lambda v: "вкл" if v else "откл"),
    _col(BRANCH_COLS, "off_from", "Выключатель начала"), _col(BRANCH_COLS, "off_to", "Выключатель конца"),
    _col(BRANCH_COLS, "i_dop", "Iдоп, А"), _col(BRANCH_COLS, "status", "Состояние"),
]


def _add_switch(ctx):
    br = logic.add_branch(ctx)
    if br is not None:
        br.kind = "switch"
        br.r = br.x = 0.0
    return br


# ---------- балансирующие узлы и источники ----------

def _bus_kind_adder(kind: str):
    def adder(ctx):
        bid = ctx.pick_bus("Балансирующий узел" if kind == "SLACK" else "Узел источник")
        if bid is None:
            return None
        b = bus_or_none(ctx.net, bid)
        if kind == "SLACK":
            for other in ctx.net.buses:
                if other is not b and other.kind.upper() == "SLACK":
                    other.kind = "PV" if other.u_set else "PQ"
        b.kind = kind
        if not b.u_set:
            b.u_set = b.u_nom * (1.05 if kind == "PV" else 1.0)
        if kind == "PV" and not logic.bus_gens(ctx.net, b.id):
            logic.own_gen(ctx.net, b.id)
        return b
    return adder


def _bus_kind_remover(_ctx, b):
    """Строка таблицы удаляется, узел остаётся в модели как нагрузочный."""
    b.kind = "PQ"
    b.u_set = None


def _set_system_x(_ctx, b, v):
    b.extra["x_system"] = num(v)


SLACK_COLS = [
    Col("id", "Номер", lambda c, b: b.id), _col(BUS_COLS, "name", "Наименование"),
    _col(BUS_COLS, "region", "Район"), _col(BUS_COLS, "u_nom", "Uном, кВ"),
    Col("u_set", "|U|, кВ", lambda c, b: b.u_set, lambda c, b, v: setattr(b, "u_set", num(v) or None)),
    _col(BUS_COLS, "angle_set", "δ, град"), _col(BUS_COLS, "p_gen", "P ген, {P}"),
    Col("s_kz", "Sкз системы, МВА", ext_get("s_kz", None), lambda c, b, v: b.extra.__setitem__("s_kz", num(v))),
    Col("x_system", "Xсист, Ом", ext_get("x_system", None), _set_system_x),
]

SOURCE_COLS = [
    Col("id", "Номер", lambda c, b: b.id), _col(BUS_COLS, "name", "Наименование"),
    _col(BUS_COLS, "region", "Район"), _col(BUS_COLS, "u_nom", "Uном, кВ"), _col(BUS_COLS, "u_set", "|U|, кВ"),
    _col(BUS_COLS, "p_gen", "P ген, {P}"), _col(BUS_COLS, "q_gen", "Q ген, {Q}"),
    _col(BUS_COLS, "q_min", "Q min, {Q}"), _col(BUS_COLS, "q_max", "Q max, {Q}"),
]


# ---------- РПН и ПБВ ----------

def kt_nom(br) -> float:
    return float(br.extra.get("kt_nom") or (1.0 / br.ratio if br.ratio else 1.0))


def apply_tap(br) -> None:
    """Kт' по номиналу и ступени; ratio модели = 1 / Kт'."""
    n = int(br.extra.get("tap_n") or 0)
    pos = max(-n, min(n, int(br.extra.get("tap_pos") or 0)))
    br.extra["tap_pos"] = pos
    k = kt_nom(br) * (1 + pos * float(br.extra.get("tap_step") or 0) / 100)
    br.ratio = 1.0 / k if k else br.ratio


def _tap_set(key, kind="float"):
    def setter(_ctx, br, v):
        br.extra.setdefault("kt_nom", kt_nom(br))
        if kind == "str":
            br.extra[key] = str(v).strip()
        else:
            x = num(v)
            if key == "tap_n" and x < 0:
                raise TableError("РПН", "Число ступеней не меньше нуля")
            br.extra[key] = int(x) if kind == "int" else x
        apply_tap(br)
    return setter


def _set_kt_nom(_ctx, br, v):
    k = num(v)
    if k <= 0:
        raise TableError("Kт", "Коэффициент трансформации больше нуля")
    br.extra["kt_nom"] = k
    apply_tap(br)


TAP_COLS = [
    _col(BRANCH_COLS, "from_name", "Узел ВН"), _col(BRANCH_COLS, "to_name", "Узел НН"),
    _col(BRANCH_COLS, "label", "Обозначение"), _col(BRANCH_COLS, "btype", "Тип"),
    Col("tap_kind", "Регулирование", ext_get("tap_kind", "РПН"), _tap_set("tap_kind", "str"), "choice",
        choices=lambda c, o: [("РПН", "РПН"), ("ПБВ", "ПБВ")]),
    Col("kt_nom", "Kт ном, о.е.", lambda c, br: kt_nom(br), _set_kt_nom),
    Col("tap_n", "Ступеней ±", ext_get("tap_n", 9), _tap_set("tap_n", "int"), "int"),
    Col("tap_step", "Шаг, %", ext_get("tap_step", 1.78), _tap_set("tap_step")),
    Col("tap_pos", "Ступень", ext_get("tap_pos", 0), _tap_set("tap_pos", "int"), "int"),
    Col("kt", "Kт, о.е.", lambda c, br: 1.0 / br.ratio if br.ratio else None),
    Col("u_lv", "Uнн при Uном ВН, кВ", lambda c, br: getattr(bus_or_none(c.net, br.from_bus), "u_nom", 0)
        / br.ratio if br.ratio else None),
]


SPECS = [
    TableSpec("switches", "Выключатели", SWITCH_COLS,
              lambda n: [br for br in n.branches if br.kind == "switch" or br.extra.get("off_from") is not None
                         or br.extra.get("off_to") is not None],
              _add_switch, logic.delete_branch, branch_key, note_ref=lambda br: f"branch:{br.id}"),
    TableSpec("slack", "Балансирующие узлы, системы", SLACK_COLS,
              lambda n: [b for b in n.buses if b.kind.upper() == "SLACK"], _bus_kind_adder("SLACK"),
              _bus_kind_remover, lambda b: str(b.id), note_ref=lambda b: f"bus:{b.id}"),
    TableSpec("sources", "Узлы источники", SOURCE_COLS, lambda n: [b for b in n.buses if b.kind.upper() == "PV"],
              _bus_kind_adder("PV"), _bus_kind_remover, lambda b: str(b.id), note_ref=lambda b: f"bus:{b.id}"),
    TableSpec("taps", "РПН и ПБВ трансформаторов", TAP_COLS,
              lambda n: [br for br in n.branches if br.kind == "trafo"],
              logic.add_kind_branch("trafo"), logic.delete_branch, branch_key, note_ref=lambda br: f"branch:{br.id}"),
]


def install() -> list[str]:
    """Добавить таблицы в общий список таблиц; возвращает их ключи."""
    from .. import tables
    for spec in SPECS:
        logic.TABLES[spec.key] = spec
        tables.FORMS[spec.key] = spec.title
    return [s.key for s in SPECS]
