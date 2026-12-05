"""Наглядные демо-сети на заданное число узлов для проверки отображения и расчётов.

Сеть строится как районная сеть 110 кВ с опорной сетью 220 кВ, параметры из типового справочника:
- ПС 110/10 кВ: шина 110 кВ, ТДН-16000/110, шина 10 кВ с нагрузкой. Сеть 110 кВ — слабо замкнутая решётка
  АС-240/32, как в стресс-тесте sandbox_stress_test/gen_network.py;
- узловые ПС 220/110 кВ на каждой четвёртой ПС по строке и столбцу: шина 220 кВ, АТДЦТН-250000/220/110 звездой
  с шиной НН 11 кВ, на НН шунтирующий реактор; шины 220 кВ связаны решёткой ВЛ АС-400/51;
- электростанции на части узловых ПС: блок ТГВ-200-2М и ТДЦ-250000/220, данные динамики из справочника;
- распределительные сети на каждой четвёртой ПС 110 кВ: ТДТН-25000/110 на шины 35 и 10 кВ, ВЛ 35 кВ на ПС 35/6 кВ
  с ТМН-6300/35, кабель 6 кВ на РП 6 кВ, кабель 10 кВ на ТП; так в сети все классы схемы АО АЖК;
- опорная сеть РК, примерная, по открытым данным KEGOC: транзит 500 кВ Север – Юг ЭГРЭС-1 – Нура – Агадырь –
  ЮКГРЭС – Алма в две цепи, ветка ЮКГРЭС – Шу – Жамбыл – Шымкент, ВЛ 1150 кВ Экибастузская – Кокшетауская
  с АОДЦТ-667000/1150/500 по концам. Объёмы генерации станций Севера неизвестны, поэтому ЭГРЭС-1 — балансирующий
  узел, шина бесконечной мощности. Сеть АЖК 220 кВ демо-сети подключена к ПС 500 кВ Алма через АТДЦТН-500000/500/220.

Координаты в единицах сетки схемы, Network.layout. Районы по четвертям, подсхемы по строкам решётки.
Запуск: python -m energo_calc.examples.demo — пишет demo_10, demo_100, demo_1000, demo_2000 и mustang_example в папку examples.
"""

import math
import random
import sys
from pathlib import Path

from ..core.io_json import save_network
from ..core.model import Branch, Bus, Generator, Load, Network
from ..db import Database, gen_fields, line_rxb, trafo3_star, trafo_rxgb

CW = 22  # шаг решётки ПС по горизонтали в единицах сетки
ROW, ROW_HUB = 20, 44  # шаг строк: обычный и перед строкой узловых ПС, над которой блоки станций
HUB = 4  # узловая ПС 220 кВ через столько ПС по строке и столбцу


def _catalog():
    with Database(":memory:") as db:
        def get(kind, name, u=None):
            for e in db.catalog_find(kind, name):
                if e["name"].startswith(name) and (u is None or float(e["params"].get("u_nom", 0)) == u):
                    return e
            raise LookupError(name)
        return {
            "l110": get("line", "АС-240/32", 110.0), "l220": get("line", "АС-400/51", 220.0),
            "t110": get("trafo", "ТДН-16000/110"), "at": get("trafo", "АТДЦТН-250000/220/110"),
            "tg": get("trafo", "ТДЦ-250000/220"), "at500": get("trafo", "АТДЦТН-500000/500/220"),
            "gen": get("gen", "ТГВ-200-2М"), "l500": get("line", "3хАС-400/51", 500.0),
            "l1150": get("line", "8хАС-330/43", 1150.0), "at1150": get("trafo", "3хАОДЦТ-667000/1150/500"),
            "t3": get("trafo", "ТДТН-25000/110"), "t35": get("trafo", "ТМН-6300/35"),
            "l35": get("line", "АС-95/16", 35.0), "k10": get("line", "ААБ-3х120", 10.0),
            "k6": get("line", "ААБ-3х95", 6.0), "tg500": get("trafo", "ТДЦ-250000/500"),
        }


class _Builder:
    def __init__(self, name: str, seed: int):
        self.net = Network(name=name)
        self.rnd = random.Random(seed)
        self.cat = _catalog()

    def bus(self, name, u, x, y, size=6, vert=False, **extra) -> Bus:
        b = Bus(len(self.net.buses) + 1, name, u, extra=extra)
        self.net.buses.append(b)
        self.net.layout[f"bus:{b.id}"] = {"x": x, "y": y, "size": size, "vert": vert}
        return b

    def branch(self, f: Bus, t: Bus, kind: str, label: str, entry=None, pts=(), **p) -> Branch:
        """pts — изломы трассы в единицах сетки: одна точка на вертикали даёт прямую ветвь между шинами."""
        br = Branch(len(self.net.branches) + 1, f.id, t.id, kind=kind, extra={"label": label, **p.pop("extra", {})}, **p)
        if entry is not None:
            br.catalog_ref = str(entry["code"])
        self.net.branches.append(br)
        self.net.layout[f"branch:{br.id}"] = {"points": [list(q) for q in pts]}
        return br

    def leaf(self, key: str, ax: float, dy: float) -> None:
        """Генератор или нагрузка на отводе: ax вдоль шины от её начала, dy вниз или вверх, без сдвига вбок."""
        self.net.layout[key] = {"ax": ax, "dx": 0, "dy": dy}

    def line(self, f: Bus, t: Bus, key: str, km: float, pts=()) -> Branch:
        e = self.cat[key]
        return self.branch(f, t, "line", f"ВЛ {f.name} - {t.name}", e, pts, **line_rxb(e["params"], km),
                           extra={"length": round(km, 1), "i_dop": e["params"]["i_dop"]})

    def trafo2(self, hv: Bus, lv: Bus, key: str, label: str, pts=(), **over) -> Branch:
        """over — замена паспортных данных, например u_lv 6,3 кВ у исполнения на 6 кВ."""
        e = self.cat[key]
        p = {**e["params"], **over}
        if p.get("windings") == 3:  # автотрансформатор связи без нагрузки НН: пара ВН-СН
            p = {**p, "u_lv": p["u_mv"], "uk": p["uk_hm"]}
        i_dop = p["s_nom"] / (math.sqrt(3) * hv.u_nom) * 1000
        return self.branch(hv, lv, "trafo", label, e, pts, **trafo_rxgb(p),
                           extra={k: p[k] for k in ("s_nom", "u_hv", "u_lv", "pk", "px", "uk", "ix")}
                           | {"i_dop": round(i_dop, 1)})

    def trafo3(self, hv: Bus, mv: Bus, lv: Bus, key: str, label: str, x: float, y: float, pts: dict) -> None:
        e = self.cat[key]
        star = self.bus(f"Звезда {label}", hv.u_nom, x, y, size=0, star="auto", region=hv.extra.get("region"))
        self.net.layout[f"bus:{star.id}"]["label"] = {"hidden": True}
        beams = trafo3_star(e["params"])
        for to, k in ((hv, "hv"), (mv, "mv"), (lv, "lv")):
            f, t = (hv, star) if k == "hv" else (star, to)
            self.branch(f, t, "trafo", f"{label} {k.upper()}", e, pts.get(k, ()), **beams[k],
                        extra={"symbol": "wire", "trafo3": "auto"})


def make_demo(n: int, seed: int = 7) -> Network:
    """Сеть не меньше чем на n узлов, ближайшая сверху. Для малых n — одна узловая ПС и четыре ПС 110 кВ."""
    rows = cols = 2
    while True:  # решётка почти квадратная, растёт по столбцам и строкам по очереди
        net = _make(rows, cols, seed, n)
        if len(net.buses) >= n or rows * cols > n:
            return net
        if cols <= rows:
            cols += 1
        else:
            rows += 1


def _make(rows: int, cols: int, seed: int, n: int) -> Network:
    B = _Builder(f"Демо-сеть {n} узлов", seed)
    rnd = B.rnd
    s110, s10, hubs = {}, {}, {}
    hub_rc = [(r, c) for r in range(HUB // 2, rows, HUB) for c in range(HUB // 2, cols, HUB)] or [(0, 0)]
    hub_rows = {r for r, _ in hub_rc}
    ys = [0]  # строки без узловых ПС ставятся плотно, место сверху только под шину 220 кВ и станции
    for r in range(1, rows):
        ys.append(ys[-1] + (ROW_HUB if r in hub_rows else ROW))
    for r in range(rows):
        for c in range(cols):
            reg = f"Район {'С' if r < rows / 2 else 'Ю'}{'З' if c < cols / 2 else 'В'}"
            # ячейка ПС: шина 110 кВ x..x+10, под ней трансформатор по x+5 и шина 10 кВ, связь со строкой ниже по x+1
            x, y = c * CW, ys[r]
            a = B.bus(f"ПС {r + 1}-{c + 1}", 110.0, x, y, 10, region=reg, subscheme=f"Строка {r + 1}")
            b = B.bus(f"ПС {r + 1}-{c + 1} 10", 10.0, x + 3, y + 10, 5, region=reg, subscheme=f"Строка {r + 1}")
            s110[r, c], s10[r, c] = a, b
            t = B.trafo2(a, b, "t110", f"Т ПС {r + 1}-{c + 1}", pts=[(x + 5, y + 5)])
            t.ratio *= 1 + 4 * 0.0178  # РПН ±9×1,78 %, ступень +4 под режим наибольших нагрузок
            t.extra["tap"] = 4
            p = rnd.uniform(1.5, 4.0)
            ld = Load(len(B.net.loads) + 1, b.id, round(p, 2), round(p * rnd.uniform(0.35, 0.5), 2),
                      extra={"label": f"Нагр. {r + 1}-{c + 1}", "object": "load", "region": reg})
            if (r + c) % 3 == 0:  # часть нагрузок со статическими характеристиками
                ld.model, ld.extra["schn"] = "static_char", "1"
            B.net.loads.append(ld)
            B.leaf(f"load:{ld.id}", 2, 3)
    for r in range(rows):
        for c in range(cols):
            if (r * cols + c) % 4 == 1:
                _distribution(B, s110[r, c], s10[r, c], c * CW, ys[r], f"{r + 1}-{c + 1}")
    # сеть 110 кВ: все горизонтальные связи, первый столбец и около 30 % вертикальных
    for r in range(rows):
        for c in range(cols):
            if c + 1 < cols:
                B.line(s110[r, c], s110[r, c + 1], "l110", rnd.uniform(8.0, 20.0))
            if r + 1 < rows and (c == 0 or rnd.random() < 0.3):
                B.line(s110[r, c], s110[r + 1, c], "l110", rnd.uniform(8.0, 20.0),
                       pts=[(c * CW + 1, (ys[r] + ys[r + 1]) / 2)])
    # узловые ПС 220/110 кВ
    for i, (r, c) in enumerate(hub_rc):
        a = s110[r, c]
        reg = a.extra["region"]
        # над шиной 110 кВ: шина 220 кВ с x+3, звезда АТ на вертикали x+5, вертикальная шина НН справа
        x, y = c * CW, ys[r]
        # всё вниз от шин: шина 220 кВ, под ней звезда АТ на вертикали x+5 и шина 110 кВ; шина НН сбоку от звезды
        h = B.bus(f"УПС {r + 1}-{c + 1} 220", 220.0, x + 3, y - 18, 7, region=reg)
        lv = B.bus(f"УПС {r + 1}-{c + 1} НН", 10.0, x + 8, y - 9, 3, region=reg)
        B.trafo3(h, a, lv, "at", f"АТ УПС {r + 1}-{c + 1}", x + 5, y - 9,
                 {"hv": [(x + 5, y - 13)], "mv": [(x + 5, y - 4)]})
        B.net.loads.append(Load(len(B.net.loads) + 1, lv.id, 0.0, 10.0, model="const_z",
                                extra={"object": "shunt_reactor", "label": f"ШР {r + 1}-{c + 1}", "s_nom": 10.0,
                                       "u_nom": 11.0}))
        B.net.layout[f"load:{len(B.net.loads)}"] = {"ax": 1.5, "dx": 0, "dy": 3}
        hubs[r, c] = h
    hub_keys = list(hubs)
    for (r, c) in hub_keys:  # решётка 220 кВ по соседним узловым ПС
        for dr, dc in ((0, HUB), (HUB, 0)):
            if (r + dr, c + dc) in hubs:
                km = HUB * 15.0 * rnd.uniform(0.9, 1.2)
                x, y, y2 = c * CW, ys[r], ys[r + dr]
                # по строке прямо от конца шины к началу соседней; по столбцу обходом слева, между столбцами ПС
                pts = [] if dr == 0 else [(x + 4, y - 21), (x - 5, y - 21), (x - 5, y2 - 21), (x + 4, y2 - 21)]
                B.line(hubs[r, c], hubs[r + dr, c + dc], "l220", km, pts=pts)
    # станции: на каждой второй узловой ПС, начиная со второй; P на 85 % нагрузки
    load_p = sum(ld.p for ld in B.net.loads)
    plants = hub_keys[1::2] or hub_keys[:1]
    ge = B.cat["gen"]
    units = max(1, math.ceil(0.85 * load_p / 180.0 / len(plants)))
    for (r, c) in plants:
        h = hubs[r, c]
        x, y = c * CW, ys[r]
        B.net.layout[f"bus:{h.id}"]["size"] = 17 + 4 * (units - 1)  # блоки висят под шиной 220 кВ справа от АТ через 4
        for j in range(units):
            gx = x + 18 + 4 * j
            gb = B.bus(f"Г{j + 1} ЭС {r + 1}-{c + 1}", 15.75, gx - 2, y - 10, 4, region=h.extra["region"])
            gb.kind, gb.u_set = "PV", 15.0
            B.trafo2(h, gb, "tg", f"Т{j + 1} блока ЭС {r + 1}-{c + 1}", pts=[(gx, y - 14)])
            f = gen_fields(ge["params"])
            g = Generator(len(B.net.generators) + 1, gb.id, round(0.85 * load_p / len(plants) / units, 1),
                          q_min=-60.0, q_max=124.0, s_nom=f["s_nom"], xd1=f["xd1"], h=f["h"], d=2.0, model="avr",
                          extra={**f["extra"], "label": f"Г{j + 1} ЭС {r + 1}-{c + 1}", "u_nom": 15.75})
            g.catalog_ref = str(ge["code"])
            B.net.generators.append(g)
            B.leaf(f"gen:{g.id}", 2, 3)
    # опорная сеть РК 500 и 1150 кВ, связь с сетью 220 кВ у первой узловой ПС
    r, c = hub_keys[0]
    _backbone(B, hubs[r, c], c * CW, ys[r])
    return B.net


def _load(B: _Builder, bus: Bus, p: float, tg: float, label: str, **kw) -> None:
    ld = Load(len(B.net.loads) + 1, bus.id, round(p, 2), round(p * tg, 2),
              extra={"label": label, "object": "load", "region": bus.extra.get("region")}, **kw)
    B.net.loads.append(ld)
    B.leaf(f"load:{ld.id}", 1, 3)


def _distribution(B: _Builder, a: Bus, b10: Bus, x: float, y: float, rc: str) -> None:
    """ПС 110/35/10 кВ и сети 35, 10 и 6 кВ за ней."""
    rnd, reg = B.rnd, a.extra["region"]
    m35 = B.bus(f"ПС {rc} 35", 35.0, x + 11, y + 10, 4, region=reg)
    n10 = B.bus(f"ПС {rc} 10-2", 10.0, x + 11, y + 16, 3, region=reg)
    B.trafo3(a, m35, n10, "t3", f"Т2 ПС {rc}", x + 13, y + 6, {"hv": [(x + 9, y + 3)]})
    _load(B, m35, rnd.uniform(3.0, 6.0), 0.4, f"Нагр. 35 {rc}")
    _load(B, n10, rnd.uniform(1.0, 2.5), 0.4, f"Нагр. 10-2 {rc}", model="const_z")
    p35 = B.bus(f"ПС 35 {rc}", 35.0, x + 16, y + 10, 3, region=reg)
    B.line(m35, p35, "l35", rnd.uniform(6.0, 14.0))
    b6 = B.bus(f"ПС 35 {rc} 6", 6.0, x + 16, y + 16, 3, region=reg)
    B.trafo2(p35, b6, "t35", f"Т ПС 35 {rc}", pts=[(x + 17, y + 13)], u_lv=6.3)
    _load(B, b6, rnd.uniform(1.5, 2.5), 0.45, f"Нагр. 6 {rc}")
    rp6 = B.bus(f"РП 6 {rc}", 6.0, x + 19, y + 16, 2, region=reg)
    B.line(rp6, b6, "k6", rnd.uniform(0.8, 2.0))
    _load(B, rp6, rnd.uniform(0.5, 1.0), 0.45, f"Нагр. РП 6 {rc}")
    tp = B.bus(f"ТП 10 {rc}", 10.0, x + 7, y + 16, 2, region=reg)
    B.line(b10, tp, "k10", rnd.uniform(1.0, 3.0))
    _load(B, tp, rnd.uniform(0.3, 0.8), 0.4, f"Нагр. ТП 10 {rc}")


# ПС 500 кВ: имя, x, y на схеме над решёткой, нагрузка региона МВт
_RK_500 = {
    "ЭГРЭС-1": (0, -150, 0.0), "Нура": (30, -150, 150.0), "Агадырь": (60, -150, 60.0), "ЮКГРЭС": (90, -120, 0.0),
    "Алма": (0, 0, 0.0), "Шу": (120, -120, 40.0), "Жамбыл": (150, -120, 80.0), "Шымкент": (180, -120, 120.0),
    "Кокшетау": (30, -190, 150.0),
}
REACTOR_SHARE = 0.85  # доля зарядной мощности ВЛ 500 кВ, которую берут ШР на её концах
# ВЛ 500 кВ: начало, конец, км, цепей
_RK_LINES = [
    ("ЭГРЭС-1", "Нура", 300, 1), ("Нура", "Агадырь", 230, 1), ("Агадырь", "ЮКГРЭС", 360, 2),
    ("ЮКГРЭС", "Алма", 370, 2), ("ЮКГРЭС", "Шу", 400, 1), ("Шу", "Жамбыл", 140, 1), ("Жамбыл", "Шымкент", 190, 1),
]


def _reactor(B: _Builder, bus: Bus, q: float, u_nom: float) -> None:
    B.net.loads.append(Load(len(B.net.loads) + 1, bus.id, 0.0, q, model="const_z",
                            extra={"object": "shunt_reactor", "label": f"ШР {bus.name}", "s_nom": q, "u_nom": u_nom}))
    B.leaf(f"load:{len(B.net.loads)}", 6, 3)


def _backbone(B: _Builder, hub: Bus, x0: float, y0: float) -> None:
    """Опорная сеть РК: ВЛ 500 и 1150 кВ, ЭГРЭС-1 балансирующий узел, ШР на концах длинных ВЛ."""
    reg = hub.extra["region"]
    s = {}
    for name, (dx, dy, p) in _RK_500.items():
        b = B.bus(f"ПС {name} 500", 500.0, x0 + dx, y0 - 30 + dy, 8, region=reg, subscheme="РК 500")
        s[name] = b
        if p:
            _load(B, b, p, 0.4, f"Регион {name}")
    slack = s["ЭГРЭС-1"]
    slack.kind, slack.u_set = "SLACK", 515.0
    q_reactor = dict.fromkeys(s, 0.0)
    for f, t, km, n in _RK_LINES:
        for k in range(n):
            br = B.line(s[f], s[t], "l500", km * (1 + 0.01 * k))
            br.extra["label"] += f" цепь {k + 1}" if n > 1 else ""
            qc = br.b * 1e-6 * 500.0**2  # Мвар зарядной мощности ВЛ при Uном
            q_reactor[f] += REACTOR_SHARE * qc / 2
            q_reactor[t] += REACTOR_SHARE * qc / 2
    for name, q in q_reactor.items():
        if q > 0:
            _reactor(B, s[name], round(q / 60.0) * 60.0, 525.0)
    # Жамбылская ГРЭС: два блока ТГВ-200 на 500 кВ держат напряжение юга
    ge = B.cat["gen"]
    jb = s["Жамбыл"]
    for j in range(2):
        gb = B.bus(f"Г{j + 1} ЖГРЭС", 15.75, jb.extra.get("x", 0) + 4 * j, 0, 4, region=reg)
        B.net.layout[f"bus:{gb.id}"] = {**B.net.layout[f"bus:{jb.id}"], "size": 4}
        B.net.layout[f"bus:{gb.id}"]["x"] += 2 + 4 * j
        B.net.layout[f"bus:{gb.id}"]["y"] += 12
        gb.kind, gb.u_set = "PV", 15.75
        B.trafo2(jb, gb, "tg500", f"Т{j + 1} блока ЖГРЭС")
        f = gen_fields(ge["params"])
        g = Generator(len(B.net.generators) + 1, gb.id, 170.0, q_min=-60.0, q_max=124.0, s_nom=f["s_nom"],
                      xd1=f["xd1"], h=f["h"], d=2.0, model="avr",
                      extra={**f["extra"], "label": f"Г{j + 1} ЖГРЭС", "u_nom": 15.75})
        g.catalog_ref = str(ge["code"])
        B.net.generators.append(g)
        B.leaf(f"gen:{g.id}", 2, 3)
    # 1150 кВ: Экибастузская – Кокшетауская, АТ на 500 кВ по концам
    e1150 = B.bus("ПС Экибастузская 1150", 1150.0, x0, y0 - 220, 8, region=reg, subscheme="РК 1150")
    k1150 = B.bus("ПС Кокшетауская 1150", 1150.0, x0 + 30, y0 - 250, 8, region=reg, subscheme="РК 1150")
    B.line(e1150, k1150, "l1150", 430.0)
    for b in (e1150, k1150):  # ШР 1150 кВ 3×ОРЦ-417000/1150 гасят зарядную мощность ВЛ
        _reactor(B, b, 1251.0, 1200.0)
    sc = {}
    for hv, lv, name in ((e1150, slack, "Экибастузская"), (k1150, s["Кокшетау"], "Кокшетауская")):
        sc[str(B.trafo2(hv, lv, "at1150", f"АТ 1150/500 ПС {name}").id)] = {"conn": "YNa"}
    for k in (1, 2):  # на ПС Алма два АТ связи
        sc[str(B.trafo2(s["Алма"], hub, "at500", f"АТ{k} 500/220 ПС Алма").id)] = {"conn": "YNa"}
    B.net.extra["sc"] = {"branches": sc, "systems": {str(slack.id): {"sk": 20000.0, "x_r": 15.0}}}


def main(out_dir: Path) -> None:
    for n in (10, 100, 1000, 2000):
        net = make_demo(n)
        path = out_dir / f"demo_{n}.ecs.json"
        save_network(net, path)
        print(path.name, len(net.buses), "узлов", len(net.branches), "ветвей", len(net.generators), "ген.")
    from .mustang import build
    save_network(build(), out_dir / "mustang_example.ecs.json")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent)
