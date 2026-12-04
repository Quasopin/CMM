"""Операции над моделью без Qt для пунктов меню Сервис, Файл и Результаты.

Сведения о модели, проверка, перенумерация, обезличивание, сравнение двух моделей,
результаты по районам, перетоки между районами, результаты объектов и структура потерь мощности.
Таблицы возвращаются как ui.results.tables.Table, их показывает общее окно отчёта.
"""

import math
from collections import Counter

from ...core.model import Network
from ..results.tables import NO_REGION, SQRT3, Table, _shunt, bus_loads, region


# ---------- сведения и проверка ----------

def model_info(net: Network, path=None) -> Table:
    t = Table("Информация о модели", ["Параметр", "Значение"])
    lines = [b for b in net.branches if b.kind == "line"]
    trafos = [b for b in net.branches if b.kind == "trafo"]
    rows = [
        ("Наименование", net.name or "без имени"), ("Файл", str(path) if path else "не сохранена"),
        ("Узлов", len(net.buses)), ("Балансирующих узлов", sum(b.kind.upper() == "SLACK" for b in net.buses)),
        ("Узлов с фиксацией U", sum(b.kind.upper() == "PV" for b in net.buses)),
        ("Ветвей всего", len(net.branches)), ("Линий", len(lines)), ("Трансформаторов", len(trafos)),
        ("Выключателей", sum(b.kind == "switch" for b in net.branches)),
        ("Отключённых ветвей", sum(not b.in_service for b in net.branches)),
        ("Генераторов", len(net.generators)), ("Нагрузок и двигателей", len(net.loads)),
        ("Суммарная нагрузка P, МВт", round(sum(x.p for x in net.loads if x.in_service), 3)),
        ("Суммарная нагрузка Q, Мвар", round(sum(x.q for x in net.loads if x.in_service), 3)),
        ("Суммарная генерация P, МВт", round(sum(g.p for g in net.generators if g.in_service), 3)),
        ("Протяжённость линий, км", round(sum(float(b.extra.get("length") or 0) for b in lines), 2)),
        ("Мощность трансформаторов, МВА", round(sum(float(b.extra.get("s_nom") or 0) for b in trafos), 1)),
        ("Классы напряжения, кВ", ", ".join(f"{u:g}" for u in sorted({b.u_nom for b in net.buses}, reverse=True))),
        ("Районов", len({region(b) for b in net.buses})),
        ("Подсхем", len({b.extra.get("subscheme") for b in net.buses if b.extra.get("subscheme")})),
        ("Узлов на схеме", sum(f"bus:{b.id}" in net.layout for b in net.buses)),
        ("Частота, Гц", net.f_nom), ("Базисная мощность, МВА", net.s_base),
    ]
    for k, v in rows:
        t.rows.append([k, v])
    return t


def islands(net: Network) -> list[set[int]]:
    """Связные части сети по включённым ветвям."""
    adj: dict[int, set[int]] = {b.id: set() for b in net.buses}
    for br in net.branches:
        if br.in_service and br.from_bus in adj and br.to_bus in adj:
            adj[br.from_bus].add(br.to_bus)
            adj[br.to_bus].add(br.from_bus)
    seen, out = set(), []
    for start in adj:
        if start in seen:
            continue
        part, todo = {start}, [start]
        while todo:
            for n in adj[todo.pop()]:
                if n not in part:
                    part.add(n)
                    todo.append(n)
        seen |= part
        out.append(part)
    return out


def check_model(net: Network) -> list[tuple[str, str, str]]:
    """Замечания к модели: уровень ошибка или внимание, объект, текст. Пустой список значит модель в порядке."""
    out = []
    ids = {b.id for b in net.buses}

    def add(level, ref, text):
        out.append((level, ref, text))

    for bid, n in Counter(b.id for b in net.buses).items():
        if n > 1:
            add("ошибка", f"bus:{bid}", f"Номер узла {bid} повторяется {n} раза")
    for bid, n in Counter(b.id for b in net.branches).items():
        if n > 1:
            add("ошибка", f"branch:{bid}", f"Номер ветви {bid} повторяется {n} раза")
    if net.buses and not any(b.kind.upper() == "SLACK" for b in net.buses):
        add("ошибка", "", "Нет балансирующего узла")
    for b in net.buses:
        if not b.u_nom > 0:
            add("ошибка", f"bus:{b.id}", f"Узел {b.id}: Uном не задано")
        if b.kind.upper() in ("PV", "SLACK") and not b.u_set:
            add("внимание", f"bus:{b.id}", f"Узел {b.id}: не задан модуль напряжения")
    for br in net.branches:
        ref = f"branch:{br.id}"
        if br.from_bus not in ids or br.to_bus not in ids:
            add("ошибка", ref, f"Ветвь {br.from_bus}-{br.to_bus}: узел не найден")
            continue
        if br.from_bus == br.to_bus:
            add("ошибка", ref, f"Ветвь {br.from_bus}-{br.to_bus} замкнута на себя")
        if br.kind not in ("switch", "none") and br.r == 0 and br.x == 0:
            add("внимание", ref, f"Ветвь {br.from_bus}-{br.to_bus}: R и X равны нулю")
        ua, ub = net.bus(br.from_bus).u_nom, net.bus(br.to_bus).u_nom
        if br.kind == "line" and ua and ub and abs(ua - ub) > 0.1 * max(ua, ub):
            add("внимание", ref, f"Линия {br.from_bus}-{br.to_bus} соединяет узлы {ua:g} и {ub:g} кВ")
        if br.kind == "trafo" and ua and ub and br.ratio > 0 and abs(br.ratio - ua / ub) > 0.3 * ua / ub:
            add("внимание", ref, f"Трансформатор {br.from_bus}-{br.to_bus}: Kт {br.ratio:g} далёк от {ua / ub:.3g}")
        if br.x < 0 and br.kind == "line":
            add("внимание", ref, f"Линия {br.from_bus}-{br.to_bus}: X отрицательное")
    for kind, objs in (("gen", net.generators), ("load", net.loads)):
        for o in objs:
            if o.bus not in ids:
                add("ошибка", f"{kind}:{o.id}", f"{'Генератор' if kind == 'gen' else 'Нагрузка'} {o.id}: узел {o.bus} не найден")
    slack = {b.id for b in net.buses if b.kind.upper() == "SLACK"}
    for part in islands(net):
        if not part & slack:
            loads = sum(x.p for x in net.loads if x.bus in part and x.in_service)
            gens = [g for g in net.generators if g.bus in part and g.in_service]
            if len(part) == 1 and not loads and not gens:
                b = next(iter(part))
                add("внимание", f"bus:{b}", f"Узел {b} не связан с сетью")
            elif loads or gens:
                add("ошибка", f"bus:{min(part)}", f"Подсхема из {len(part)} узлов с узлом {min(part)} без балансирующего узла")
    return out


def renumber(net: Network, start: int = 1, step: int = 1, by: str = "order") -> dict[int, int]:
    """Перенумерация узлов подряд: by order по порядку в таблице, voltage по убыванию Uном, region по районам.
    Связи ветвей, объектов и положение на схеме сохраняются. Возвращает старый номер → новый."""
    keys = {"order": None, "voltage": lambda b: (-b.u_nom, b.id), "region": lambda b: (region(b), b.id)}[by]
    order = sorted(net.buses, key=keys) if keys else list(net.buses)
    mapping = {b.id: start + i * step for i, b in enumerate(order)}
    for b in net.buses:
        b.id = mapping[b.id]
    for br in net.branches:
        br.from_bus, br.to_bus = mapping.get(br.from_bus, br.from_bus), mapping.get(br.to_bus, br.to_bus)
    for o in (*net.generators, *net.loads):
        o.bus = mapping.get(o.bus, o.bus)
    lay = {k: v for k, v in net.layout.items() if not k.startswith("bus:")}
    for old, new in mapping.items():
        if f"bus:{old}" in net.layout:
            lay[f"bus:{new}"] = net.layout[f"bus:{old}"]
    net.layout.clear()
    net.layout.update(lay)
    if by != "order":
        net.buses.sort(key=lambda b: b.id)
    return mapping


def anonymize(net: Network) -> int:
    """Обезличить модель для передачи: названия узлов, обозначения, районы и подсхемы заменяются условными.
    Схема замещения, нагрузки и графика не меняются. Возвращает число изменённых полей."""
    n = 0
    regions = {r: f"Район {i}" for i, r in enumerate(sorted({b.extra.get("region") for b in net.buses
                                                              if b.extra.get("region")}), 1)}
    subs = {s: f"Подсхема {i}" for i, s in enumerate(sorted({b.extra.get("subscheme") for b in net.buses
                                                              if b.extra.get("subscheme")}), 1)}
    net.name = "Модель"
    for b in net.buses:
        if b.name:
            b.name = f"Узел {b.id}"
            n += 1
        for key, table in (("region", regions), ("subscheme", subs)):
            if b.extra.get(key):
                b.extra[key] = table[b.extra[key]]
                n += 1
        for key in ("code", "comment", "address"):
            if b.extra.pop(key, None):
                n += 1
    for objs in (net.branches, net.generators, net.loads):
        for o in objs:
            for key in ("label", "name", "comment", "address"):
                if o.extra.get(key):
                    o.extra[key] = f"{'Л' if key == 'label' else 'О'}{o.id}" if key in ("label", "name") else ""
                    n += 1
    for key in ("stamp", "measurements"):
        if net.extra.pop(key, None) is not None:
            n += 1
    return n


# ---------- сравнение двух моделей ----------

def _fields(o) -> dict:
    d = {k: v for k, v in vars(o).items() if k != "extra"}
    d.update({f"extra.{k}": v for k, v in (o.extra or {}).items() if not isinstance(v, (dict, list))})
    return d


def _same(a, b) -> bool:
    if isinstance(a, float) or isinstance(b, float):
        try:
            return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-9)
        except (TypeError, ValueError):
            return False
    return a == b


def compare(a: Network, b: Network) -> Table:
    """Различия модели a (текущей) и b (файла): добавленные, удалённые и изменённые узлы, ветви и объекты."""
    t = Table("Сравнение моделей", ["Объект", "Номер", "Что", "Текущая модель", "Файл"])
    for title, ka, kb in (("Узел", a.buses, b.buses), ("Ветвь", a.branches, b.branches),
                          ("Генератор", a.generators, b.generators), ("Нагрузка", a.loads, b.loads)):
        da, db = {o.id: o for o in ka}, {o.id: o for o in kb}
        for i in sorted(da.keys() | db.keys()):
            if i not in db:
                t.rows.append([title, i, "есть только в текущей", "есть", ""])
            elif i not in da:
                t.rows.append([title, i, "есть только в файле", "", "есть"])
            else:
                fa, fb = _fields(da[i]), _fields(db[i])
                for k in sorted(fa.keys() | fb.keys()):
                    va, vb = fa.get(k), fb.get(k)
                    if not _same(va, vb):
                        t.rows.append([title, i, k, "" if va is None else str(va), "" if vb is None else str(vb)])
    for k in ("name", "f_nom", "s_base"):
        if not _same(getattr(a, k), getattr(b, k)):
            t.rows.append(["Модель", "", k, str(getattr(a, k)), str(getattr(b, k))])
    return t


# ---------- результаты по районам и объектам ----------

def area_levels(net: Network, pf) -> Table:
    """Уровни напряжений по районам и классам Uном: минимум, максимум, среднее в о.е."""
    t = Table("Уровни напряжений районов", ["Район", "Uном, кВ", "Узлов", "Umin, кВ", "Узел min", "Umax, кВ",
                                             "Узел max", "Uср, о.е.", "Вне ±10 %"])
    groups: dict = {}
    for b in net.buses:
        if b.id in pf.buses:
            groups.setdefault((region(b), b.u_nom), []).append(b)
    for (reg, u), bs in sorted(groups.items(), key=lambda x: (x[0][0], -x[0][1])):
        vals = [(pf.buses[b.id].u, b) for b in bs]
        lo, hi = min(vals, key=lambda x: x[0]), max(vals, key=lambda x: x[0])
        out = sum(abs(v / u - 1) > 0.1 for v, _ in vals) if u else 0
        t.rows.append([reg, u, len(bs), lo[0], f"{lo[1].id} {lo[1].name}".strip(), hi[0],
                       f"{hi[1].id} {hi[1].name}".strip(), sum(v for v, _ in vals) / len(vals) / u if u else None, out])
        t.keys.append(reg)
        t.classes.append(u)
    return t


def area_flows(net: Network, pf) -> Table:
    """Межрайонные перетоки: сумма по ветвям между районами, мощность в начале со стороны первого района."""
    t = Table("Межрайонные перетоки мощности", ["Из района", "В район", "Ветвей", "P, МВт", "Q, Мвар",
                                                "dP, МВт", "Ветви"])
    acc: dict = {}
    for br in net.branches:
        if not br.in_service or br.id not in pf.branch_flows:
            continue
        ra, rb = region(net.bus(br.from_bus)), region(net.bus(br.to_bus))
        if ra == rb:
            continue
        s_f, s_t = pf.branch_flows[br.id]
        if ra > rb:
            ra, rb = rb, ra
            s_f, s_t = s_t, s_f
        rec = acc.setdefault((ra, rb), [0, 0j, 0.0, []])
        rec[0] += 1
        rec[1] += s_f
        rec[2] += (s_f + s_t).real
        rec[3].append(f"{br.from_bus}-{br.to_bus}")
    for (ra, rb), (n, s, dp, names) in sorted(acc.items()):
        t.rows.append([ra, rb, n, s.real, s.imag, dp, ", ".join(names)])
        t.keys.append((ra, rb))
        t.classes.append(0)
    if not acc:
        t.rows.append([NO_REGION if len({region(b) for b in net.buses}) <= 1 else "", "", 0, None, None, None,
                       "ветвей между районами нет"])
        t.classes.append(0)
    return t


def objects_results(net: Network, pf) -> Table:
    """Результаты по объектам: генераторы и нагрузки с напряжением и током в точке подключения."""
    t = Table("Результаты по объектам", ["Объект", "Номер", "Узел", "Наименование узла", "U, кВ", "P, МВт",
                                         "Q, Мвар", "I, А", "Состояние"])
    for g in net.generators:
        st = pf.buses.get(g.bus)
        u = st.u if st else None
        q = pf.gen_q.get(g.id, 0.0)
        b = net.bus(g.bus)
        s = complex(g.p, q)
        t.rows.append(["генератор", g.id, g.bus, b.name, u, g.p, q, abs(s) / (SQRT3 * u) * 1000 if u else None,
                       "вкл" if g.in_service else "откл"])
        t.keys.append(f"gen:{g.id}")
        t.classes.append(b.u_nom)
    for ld in net.loads:
        st = pf.buses.get(ld.bus)
        b = net.bus(ld.bus)
        u = st.u if st else None
        k = (u / b.u_nom) ** 2 if u and ld.model == "const_z" else 1.0
        s = complex(ld.p, ld.q) * k
        kind = {"sd": "синхронный двигатель", "ad": "асинхронный двигатель",
                "shunt_reactor": "реактор"}.get(ld.extra.get("kind", ""), "нагрузка")
        t.rows.append([kind, ld.id, ld.bus, b.name, u, s.real, s.imag, abs(s) / (SQRT3 * u) * 1000 if u else None,
                       "вкл" if ld.in_service else "откл"])
        t.keys.append(f"load:{ld.id}")
        t.classes.append(b.u_nom)
    return t


def losses_structure(net: Network, pf) -> Table:
    """Структура потерь мощности по классам напряжения: нагрузочные в линиях и трансформаторах,
    холостой ход трансформаторов, проводимость линий. Доля от суммарных потерь и от потребления."""
    t = Table("Структура потерь мощности", ["Uном, кВ", "Составляющая", "dP, МВт", "dQ, Мвар", "Доля, %"])
    acc: dict = {}
    for br in net.branches:
        if not br.in_service or br.id not in pf.branch_flows:
            continue
        s_f, s_t = pf.branch_flows[br.id]
        sh_f, sh_t = _shunt(net, br, pf)
        u = max(net.bus(br.from_bus).u_nom, net.bus(br.to_bus).u_nom)
        load = s_f + s_t - sh_f - sh_t
        if br.kind == "trafo":
            parts = [("нагрузочные в трансформаторах", load), ("холостой ход трансформаторов", sh_f + sh_t)]
        else:
            parts = [("нагрузочные в линиях", load), ("проводимость линий", complex((sh_f + sh_t).real, 0))]
        for name, s in parts:
            acc[(u, name)] = acc.get((u, name), 0j) + s
    total = sum(s.real for s in acc.values())
    for (u, name), s in sorted(acc.items(), key=lambda x: (-x[0][0], x[0][1])):
        t.rows.append([u, name, s.real, s.imag, s.real / total * 100 if total else None])
        t.keys.append(u)
        t.classes.append(u)
    consumed = sum(bus_loads(net, pf, b.id).real for b in net.buses if b.id in pf.buses)
    t.rows.append(["", "Всего", total, sum(s.imag for s in acc.values()), 100.0 if total else None])
    t.classes.append(0)
    if consumed:
        t.rows.append(["", "Потери от потребления, %", total / consumed * 100, None, None])
        t.classes.append(0)
    return t
