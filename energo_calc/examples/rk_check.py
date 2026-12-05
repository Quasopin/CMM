"""Проверка целостности проверочной схемы РК и любой сети в формате .ecs.json перед расчётами и сверкой.

check(net) возвращает список замечаний, пустой список — схема целая:
- есть все классы напряжения CLASSES;
- один балансирующий узел, сеть связна по включённым ветвям, нет узлов без ветвей и висячих узлов;
- ветви со ссылкой на справочник совпадают с записью: класс ВЛ равен Uном узлов, R и X ВЛ равны удельным на длину,
  классы обмоток трансформатора подходят к Uном узлов; ступени РПН в пределах;
- генераторы не больше Sном, нагрузки и шунты с конечными значениями;
- есть все виды элементов программы, ELEMENT_KINDS.
Запуск: python -m energo_calc.examples.rk_check путь.ecs.json — печатает состав и замечания.
"""

import math
import sys
from collections import Counter

from ..core.model import Network

CLASSES = (1150.0, 500.0, 220.0, 110.0, 35.0, 10.0, 6.0)


def _obj(ld) -> str:
    return ld.extra.get("object", "load")


def _star_ids(net: Network) -> set[int]:
    return {b.id for b in net.buses if b.extra.get("star")}


def _trafo3_groups(net: Network) -> int:
    stars = _star_ids(net)
    return sum(1 for s in stars if sum(s in (br.from_bus, br.to_bus) for br in net.branches if br.kind == "trafo") == 3)


def _is_auto(net: Network, br) -> bool:
    """Автотрансформатор: по справочнику АТ или АО в имени, либо по метке."""
    return "АТ" in str(br.extra.get("label", "")).split(" ")[0] or "АТ" in str(br.extra.get("type", ""))


# вид элемента: подпись, условие наличия
ELEMENT_KINDS = {
    "slack": ("БШМ, балансирующий узел", lambda n: any(b.kind.upper() == "SLACK" for b in n.buses)),
    "pv": ("Узел PV с генератором", lambda n: any(b.kind.upper() == "PV" for b in n.buses)),
    "pq": ("Узел PQ", lambda n: any(b.kind.upper() == "PQ" for b in n.buses)),
    "line": ("ВЛ", lambda n: any(br.kind == "line" and not br.extra.get("cable") for br in n.branches)),
    "cable": ("КЛ", lambda n: any(br.kind == "line" and br.extra.get("cable") for br in n.branches)),
    "parallel": ("Параллельные цепи", lambda n: max(Counter(
        tuple(sorted((br.from_bus, br.to_bus))) for br in n.branches if br.kind == "line").values(), default=0) > 1),
    "trafo2": ("Двухобмоточный трансформатор", lambda n: any(
        br.kind == "trafo" and br.from_bus not in _star_ids(n) and br.to_bus not in _star_ids(n)
        and not _is_auto(n, br) for br in n.branches)),
    "trafo3": ("Трёхобмоточный трансформатор звездой", lambda n: _trafo3_groups(n) > 0),
    "auto": ("Автотрансформатор", lambda n: any(br.kind == "trafo" and _is_auto(n, br) for br in n.branches)),
    "block": ("Блок генератор — трансформатор", lambda n: any(
        br.kind == "trafo" and any(g.bus == br.to_bus for g in n.generators) for br in n.branches)),
    "switch": ("Выключатель, ветвь", lambda n: any(br.kind == "switch" for br in n.branches)),
    "reactor": ("Токоограничивающий реактор", lambda n: any(br.extra.get("object") == "reactor" for br in n.branches)),
    "off": ("Ветвь, отключённая выключателем", lambda n: any(
        not br.in_service and (br.extra.get("off_from") or br.extra.get("off_to")) for br in n.branches)),
    "shunt_reactor": ("Шунтирующий реактор", lambda n: any(_obj(ld) == "shunt_reactor" for ld in n.loads)),
    "bsk": ("БСК", lambda n: any(_obj(ld) == "bsk" for ld in n.loads)),
    "const_pq": ("Нагрузка постоянной мощности", lambda n: any(
        _obj(ld) == "load" and ld.model == "const_pq" for ld in n.loads)),
    "const_z": ("Нагрузка постоянного сопротивления", lambda n: any(
        _obj(ld) == "load" and ld.model == "const_z" for ld in n.loads)),
    "static_char": ("Нагрузка с СХН", lambda n: any(ld.model == "static_char" for ld in n.loads)),
    "sd": ("Синхронный двигатель", lambda n: any(_obj(ld) == "sd" for ld in n.loads)),
    "ad": ("Асинхронный двигатель", lambda n: any(_obj(ld) == "ad" for ld in n.loads)),
    "gen_classic": ("Генератор, классическая модель", lambda n: any(g.model == "classic" for g in n.generators)),
    "gen_detail": ("Генератор, полная модель", lambda n: any(g.model == "detail" for g in n.generators)),
    "gen_avr": ("Генератор с АРВ", lambda n: any(g.model == "avr" for g in n.generators)),
}


def inventory(net: Network) -> dict:
    """Состав сети: узлы по классам и число элементов каждого вида."""
    stars = _star_ids(net)
    classes = Counter(b.u_nom for b in net.buses if b.id not in stars)
    return {"buses": len(net.buses), "branches": len(net.branches), "generators": len(net.generators),
            "loads": len(net.loads), "classes": dict(sorted(classes.items(), reverse=True)),
            "kinds": {k: bool(f(net)) for k, (_t, f) in ELEMENT_KINDS.items()}}


def _catalog() -> dict:
    from ..db import Database
    with Database(":memory:") as db:
        out = {}
        for kind in ("line", "trafo", "gen"):
            for e in db.catalog_find(kind, ""):
                out[str(e["code"])] = (kind, e)
        return out


def _near(u: float, ref: float, tol: float = 0.12) -> bool:
    return ref > 0 and abs(u / ref - 1) <= tol


def check(net: Network, kinds: bool = True) -> list[str]:
    errs: list[str] = []
    ids = {b.id: b for b in net.buses}
    stars = _star_ids(net)
    if len(ids) != len(net.buses):
        errs.append("Повторяются номера узлов")
    have = {b.u_nom for b in net.buses}
    for u in CLASSES:
        if u not in have:
            errs.append(f"Нет класса {u:g} кВ")
    slack = [b for b in net.buses if b.kind.upper() == "SLACK"]
    if len(slack) != 1:
        errs.append(f"Балансирующих узлов {len(slack)}, нужен один")

    # связность и висячие узлы
    adj = {i: set() for i in ids}
    deg = Counter()
    for br in net.branches:
        if br.from_bus not in ids or br.to_bus not in ids:
            errs.append(f"Ветвь {br.id}: узел не найден")
            continue
        deg[br.from_bus] += 1
        deg[br.to_bus] += 1
        if br.in_service:
            adj[br.from_bus].add(br.to_bus)
            adj[br.to_bus].add(br.from_bus)
    attached = {o.bus for o in (*net.generators, *net.loads)}
    for b in net.buses:
        if deg[b.id] == 0:
            errs.append(f"Узел {b.id} {b.name}: нет ветвей")
        elif deg[b.id] == 1 and b.id not in attached and b.kind.upper() != "SLACK":
            errs.append(f"Узел {b.id} {b.name}: висячий, одна ветвь и ничего не подключено")
    if slack and slack[0].id in adj:
        seen, todo = {slack[0].id}, [slack[0].id]
        while todo:
            for j in adj[todo.pop()]:
                if j not in seen:
                    seen.add(j)
                    todo.append(j)
        lost = [b for b in net.buses if b.id not in seen]
        if lost:
            errs.append(f"Сеть несвязна: {len(lost)} узлов без связи с БШМ, например {lost[0].name}")

    # справочник
    cat = _catalog()
    for br in net.branches:
        if br.kind not in ("switch", "reactor") and br.r == 0 and br.x == 0:
            errs.append(f"Ветвь {br.id}: нулевое сопротивление")
        if not br.catalog_ref:
            continue
        kind_e = cat.get(br.catalog_ref)
        if kind_e is None:
            errs.append(f"Ветвь {br.id}: нет записи справочника {br.catalog_ref}")
            continue
        kind, e = kind_e
        p = e["params"]
        uf, ut = ids[br.from_bus].u_nom, ids[br.to_bus].u_nom
        label = br.extra.get("label", br.id)
        if kind == "line":
            km = float(br.extra.get("length", 0))
            if not (uf == ut == float(p["u_nom"])):
                errs.append(f"{label}: класс {p['u_nom']} кВ по справочнику, узлы {uf:g} и {ut:g} кВ")
            if km <= 0 or not math.isclose(br.r, p["r0"] * km, rel_tol=1e-6) \
                    or not math.isclose(br.x, p["x0"] * km, rel_tol=1e-6):
                errs.append(f"{label}: R, X не равны удельным {e['name']} на {km} км")
        elif kind == "trafo":
            hv_ok = br.from_bus in stars or _near(uf, p["u_hv"])
            lows = [p["u_lv"]] + ([p["u_mv"]] if p.get("u_mv") else [])
            lv_ok = br.to_bus in stars or any(_near(ut, u) for u in lows)
            if not (hv_ok and lv_ok):
                errs.append(f"{label}: {e['name']} не подходит к узлам {uf:g} и {ut:g} кВ")
        if "tap" in br.extra and abs(br.extra["tap"]) > br.extra.get("tap_max", 99):
            errs.append(f"{label}: ступень РПН {br.extra['tap']} за пределом")

    for g in net.generators:
        if g.bus not in ids:
            errs.append(f"Генератор {g.id}: узел не найден")
        if g.p > g.s_nom + 1e-6:
            errs.append(f"Генератор {g.extra.get('label', g.id)}: P больше Sном")
    for ld in net.loads:
        if ld.bus not in ids:
            errs.append(f"Нагрузка {ld.id}: узел не найден")
        if not (math.isfinite(ld.p) and math.isfinite(ld.q)):
            errs.append(f"Нагрузка {ld.id}: не число")

    if kinds:
        for _k, (title, f) in ELEMENT_KINDS.items():
            if not f(net):
                errs.append(f"Нет элемента: {title}")
    return errs


def main(path: str) -> int:
    from ..core.io_json import load_network
    net = load_network(path)
    inv = inventory(net)
    print(f"{net.name}: узлов {inv['buses']}, ветвей {inv['branches']}, генераторов {inv['generators']}, "
          f"нагрузок и шунтов {inv['loads']}")
    print("Классы, кВ:", ", ".join(f"{u:g}: {n}" for u, n in inv["classes"].items()))
    errs = check(net)
    for e in errs:
        print(" -", e)
    print("Замечаний нет" if not errs else f"Замечаний {len(errs)}")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
