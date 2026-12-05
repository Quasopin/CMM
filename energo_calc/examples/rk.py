"""Проверочная схема ЕЭС Республики Казахстан на заданное число узлов: 100, 1000, 2000.

Основа — карта-схема электрических сетей 1150-500-220-110 кВ ЕЭС РК 2026 г., НДЦ СО. Схема примерная: состав ПС,
связи и длины ВЛ сняты с карты на глаз, нагрузки районов и мощность станций — оценка по открытым данным, не режим НДЦ.
Где объём генерации неизвестен, баланс берёт БШМ на шинах 500 кВ Экибастузской ГРЭС-1.

Каркас одинаков во всех размерах: транзит 1150 кВ Экибастуз — Кокшетау — Костанай, сеть 500 кВ Север — Юг,
Восток и Запад, узловые ПС 220 кВ областей, крупные станции блоками. Размер набирается распределительной сетью
под узловыми ПС: ПС 110/35/10 кВ с ПС 35/10 кВ и ТП 10 кВ, ПС 110/10 кВ, ГПП 220/6 кВ с секциями 6 кВ.

Классы напряжения: 1150, 500, 220, 110, 35, 20, 15,75, 10,5, 10, 6 кВ. Все виды элементов программы: узлы PQ, PV и
БШМ, ВЛ и КЛ, параллельные цепи, двух- и трёхобмоточные трансформаторы, автотрансформаторы, блоки генератор —
трансформатор, секционный выключатель, токоограничивающий реактор, шунтирующие реакторы, БСК, нагрузки постоянной
мощности, постоянного сопротивления и с СХН, синхронные и асинхронные двигатели, генераторы классической и полной
модели и с АРВ, отключённая выключателем резервная ВЛ. Параметры ветвей — из справочника проекта, ссылка catalog_ref.

Раскладка: площадка ПС — столбик шин сверху вниз 1150, 500, 220, 110 кВ, присоединения вертикально вниз,
распределительная сеть цепочками ПС под шиной 110 кВ. Площадки стоят в клетках сетки по положению на карте РК.
Запуск: python -m energo_calc.examples.rk — пишет rk_100, rk_1000, rk_2000 в папку examples.
Проверка целостности: examples/rk_check.py.
"""

import math
import sys
from pathlib import Path

from ..core.io_json import save_network
from ..core.model import Branch, Bus, Generator, Load, Network
from ..db import Database, gen_fields, line_rxb, trafo_rxgb
from .demo import _Builder

LOAD_K = 0.8  # доля зимнего максимума районов в расчётном режиме
R_COMP = 0.7  # доля зарядной мощности ВЛ 500 и 1150 кВ, компенсируемая шунтирующими реакторами

# площадка: имя, широта и долгота ПС по выгрузке OpenStreetMap из папки «ПС и ЛЭП», классы шин, нагрузка района МВт, МЭС
SITES = {
    "ekib": ("Экибастузская", 51.88, 75.22, (1150, 500, 220), 300, "Северные"),
    "egres1": ("Экибастузская ГРЭС-1", 51.8, 75.37, (500,), 0, "Северные"),
    "egres2": ("Экибастузская ГРЭС-2", 52.03, 75.47, (500,), 0, "Северные"),
    "eek": ("Аксуская ГРЭС", 52.12, 76.88, (500, 220), 0, "Северные"),
    "pavl": ("Павлодар", 52.28, 76.97, (220,), 1100, "Северные"),
    "kokch": ("Кокшетауская", 53.32, 68.92, (1150, 500, 220), 350, "Акмолинские"),
    "petro": ("Петропавловск", 54.9, 69.19, (220,), 300, "Акмолинские"),
    "akm": ("Акмола", 51.22, 71.42, (500, 220), 900, "Акмолинские"),
    "esil": ("Есиль", 51.93, 66.39, (500, 220), 150, "Акмолинские"),
    "kost": ("Костанайская", 53.08, 63.35, (1150, 500, 220), 450, "Сарбайские"),
    "zhit": ("Житикара", 52.16, 61.27, (500, 220), 150, "Сарбайские"),
    "nura": ("Нура", 50.16, 73.17, (500, 220), 300, "Центральные"),
    "karag": ("Караганда", 49.91, 73.24, (220,), 1000, "Центральные"),
    "agad": ("Агадырь", 48.28, 72.88, (500, 220), 200, "Центральные"),
    "zhezk": ("Жезказган", 47.87, 67.56, (500, 220), 450, "Центральные"),
    "ykgres": ("ЮКГРЭС", 45.21, 73.97, (500, 220), 350, "Центральные"),
    "semey": ("Семей", 50.3, 80.05, (500, 220), 350, "Восточные"),
    "ustk": ("Усть-Каменогорск", 50.25, 82.27, (500, 220), 750, "Восточные"),
    "aktog": ("Актогай", 46.93, 79.63, (500, 220), 150, "Восточные"),
    "taldy": ("Талдыкорган", 45.0, 77.9, (500, 220), 300, "Алматинские"),
    "alma": ("Алма", 43.6, 76.95, (500, 220), 600, "Алматинские"),
    "almaty": ("Алматы", 43.62, 76.32, (500, 220), 1000, "Алматинские"),
    "shu": ("Шу", 43.48, 73.65, (500, 220), 150, "Южные"),
    "zhamb": ("Жамбыл", 42.86, 71.1, (500, 220), 400, "Южные"),
    "shym": ("Шымкент", 42.16, 69.76, (500, 220), 800, "Южные"),
    "turk": ("Туркестан", 43.3, 68.25, (220,), 250, "Южные"),
    "kzyl": ("Кызылорда", 44.85, 65.55, (220,), 220, "Южные"),
    "ulke": ("Ульке", 50.27, 57.54, (500, 220), 0, "Актюбинские"),
    "aktobe": ("Актобе", 50.32, 57.16, (220,), 600, "Актюбинские"),
    "ural": ("Уральск", 51.15, 51.29, (220,), 300, "Западные"),
    "atyr": ("Атырау", 47.12, 51.99, (500, 220), 600, "Западные"),
    "kuls": ("Кульсары", 46.95, 53.93, (220,), 250, "Западные"),
    "zhanao": ("Жанаозен", 43.36, 52.79, (220,), 300, "Западные"),
    "aktau": ("Актау", 43.6, 51.29, (220,), 500, "Западные"),
}
SLACK_SITE = "egres1"  # БШМ: шины 500 кВ ЭГРЭС-1
SLACK_U = 510.0

# станция: площадка, имя, тип машины, число машин, класс шин выдачи, P МВт, модель, блочный трансформатор
PLANTS = [
    ("egres2", "ЭГРЭС-2", "ТГВ-500", 2, 500, 850.0, "avr", "ТЦ-630000/500"),
    ("eek", "Аксуская ГРЭС", "ТГВ-300", 7, 500, 2000.0, "avr", "ТДЦ-400000/500"),
    ("pavl", "Павлодарская ТЭЦ-3", "ТВФ-120-2", 4, 110, 380.0, "classic", "ТДЦ-125000/110"),
    ("petro", "Петропавловская ТЭЦ-2", "ТВФ-120-2", 3, 110, 300.0, "classic", "ТДЦ-125000/110"),
    ("akm", "Астанинская ТЭЦ-2", "ТВФ-120-2", 4, 110, 420.0, "detail", "ТДЦ-125000/110"),
    ("karag", "Карагандинская ГРЭС-2", "ТГВ-200-2М", 3, 220, 560.0, "avr", "ТДЦ-250000/220"),
    ("zhezk", "Жезказганская ТЭЦ", "ТВФ-120-2", 2, 110, 180.0, "classic", "ТДЦ-125000/110"),
    ("semey", "Шульбинская ГЭС", "СВ-300-гидро", 2, 220, 500.0, "avr", "ТДЦ-250000/220"),
    ("ustk", "Бухтарминская ГЭС", "СВ-300-гидро", 2, 220, 520.0, "avr", "ТДЦ-250000/220"),
    ("alma", "Мойнакская ГЭС", "СВ-300-гидро", 1, 220, 280.0, "avr", "ТДЦ-250000/220"),
    ("almaty", "Алматинская ТЭЦ-2", "ТГВ-200-2М", 2, 220, 380.0, "detail", "ТДЦ-250000/220"),
    ("zhamb", "Жамбылская ГРЭС", "ТГВ-200-2М", 4, 220, 750.0, "avr", "ТДЦ-250000/220"),
    ("atyr", "Атырауская ТЭЦ", "ТВФ-120-2", 3, 110, 300.0, "classic", "ТДЦ-125000/110"),
    ("aktau", "МАЭК Актау", "ТГВ-200-2М", 4, 220, 700.0, "avr", "ТДЦ-250000/220"),
    ("kzyl", "Кызылординская ТЭЦ-6", "ТВФ-120-2", 1, 110, 100.0, "classic", "ТДЦ-125000/110"),
    ("ural", "Уральская ГТЭС", "ТВФ-120-2", 2, 110, 180.0, "classic", "ТДЦ-125000/110"),
    ("shym", "Шымкентская ТЭЦ-3", "ТВФ-120-2", 2, 110, 200.0, "detail", "ТДЦ-125000/110"),
    ("aktobe", "Актюбинская ТЭЦ", "ТВФ-120-2", 2, 110, 200.0, "classic", "ТДЦ-125000/110"),
    ("taldy", "Капчагайская ГЭС", "СВ-300-гидро", 1, 220, 300.0, "avr", "ТДЦ-250000/220"),
    ("turk", "Туркестанская ПГУ", "ТВФ-120-2", 2, 110, 220.0, "detail", "ТДЦ-125000/110"),
]
STATION_KIND = {"ГРЭС": "ГРЭС", "ТЭЦ": "ТЭЦ", "ГЭС": "ГЭС", "ПГУ": "ПГУ", "ГТЭС": "ГТЭС", "МАЭК": "ТЭЦ"}

# ВИЭ: площадка, имя, вид, P МВт. Выдача через ТДТН 220/35 кВ на шину 35 кВ станции, инвертор с cos φ = 1:
# генератор в узле PQ с Q = 0, в динамике классическая модель с малой инерцией, extra["res"]
RES = [
    ("akm", "ВЭС Ерейментау", "ВЭС", 45.0), ("karag", "СЭС Сарань", "СЭС", 30.0),
    ("zhamb", "ВЭС Шокпар", "ВЭС", 30.0), ("shu", "СЭС Бурное", "СЭС", 35.0),
    ("almaty", "СЭС Капшагай", "СЭС", 30.0), ("alma", "ВЭС Шелек", "ВЭС", 35.0),
    ("shym", "ВЭС Жанатас", "ВЭС", 35.0), ("kzyl", "СЭС Кызылорда", "СЭС", 25.0),
    ("aktau", "ВЭС Жетыбай", "ВЭС", 30.0), ("kost", "ВЭС Аркалык", "ВЭС", 30.0),
]

# виды потребителей: название, cos φ, модель, СХН по справочнику: 1 — узла 110 кВ и выше, 2 — узла 6–10 кВ
CONSUMERS = {
    "home": ("Бытовая и коммунальная", 0.93, "static_char", "2"),
    "agro": ("Сельскохозяйственная", 0.9, "static_char", "2"),
    "traction": ("Тяговая ПС железной дороги", 0.85, "const_pq", None),
    "oil": ("НПС нефтепровода", 0.88, "const_pq", None),
    "gas": ("КС газопровода", 0.9, "const_pq", None),
    "mine": ("Горнодобывающее предприятие", 0.86, "static_char", "2"),
    "metal": ("Металлургическое производство", 0.9, "const_pq", None),
    "region": ("Обобщённая нагрузка района", 0.95, "static_char", "1"),
}
CONSUMER_CYCLE = ("mine", "pump", "metal", "home", "pump")
# ГПП 220/6 кВ: крупный потребитель площадки, обезличенно
INDUSTRY = {
    "ustk": "Титано-магниевый комбинат", "pavl": "Алюминиевый завод", "karag": "Металлургический комбинат",
    "zhezk": "Горно-обогатительный комбинат", "atyr": "Нефтеперерабатывающий завод", "kuls": "НПС нефтепровода",
    "aktobe": "Ферросплавный завод", "ekib": "Угольный разрез", "shym": "Нефтеперерабатывающий завод",
    "zhanao": "Нефтепромысел", "aktau": "Нефтепромысел", "kost": "Горно-обогатительный комбинат",
    "semey": "Цементный завод", "akm": "Водоканал, насосные",
}

# ВЛ: начало, конец, класс, длина км с карты, число цепей. В модели длина считается по координатам ПС, _km
LINES = [
    ("ekib", "kokch", 1150, 470, 1), ("kokch", "kost", 1150, 400, 1),
    ("egres1", "ekib", 500, 15, 2), ("egres2", "ekib", 500, 20, 1), ("eek", "ekib", 500, 140, 1),
    ("ekib", "nura", 500, 330, 1), ("ekib", "semey", 500, 320, 1), ("semey", "ustk", 500, 200, 1),
    ("semey", "aktog", 500, 330, 1), ("aktog", "taldy", 500, 300, 1), ("taldy", "alma", 500, 250, 1),
    ("nura", "akm", 500, 220, 1), ("kokch", "akm", 500, 290, 1), ("kost", "esil", 500, 240, 1),
    ("esil", "akm", 500, 260, 1), ("kost", "zhit", 500, 220, 2), ("zhit", "ulke", 500, 300, 2),
    ("ulke", "atyr", 500, 520, 1), ("nura", "agad", 500, 220, 2), ("agad", "ykgres", 500, 280, 2),
    ("ykgres", "alma", 500, 380, 2), ("ykgres", "shu", 500, 340, 1), ("almaty", "alma", 500, 60, 2),
    ("almaty", "shu", 500, 230, 1), ("shu", "zhamb", 500, 220, 2), ("zhamb", "shym", 500, 160, 2),
    ("agad", "zhezk", 500, 380, 1),
    ("eek", "pavl", 220, 60, 2), ("nura", "karag", 220, 40, 2), ("kokch", "petro", 220, 180, 2),
    ("ulke", "aktobe", 220, 110, 2), ("shym", "turk", 220, 160, 2), ("turk", "kzyl", 220, 280, 2),
    ("atyr", "ural", 220, 480, 2), ("atyr", "kuls", 220, 210, 2), ("kuls", "zhanao", 220, 260, 1),
    ("zhanao", "aktau", 220, 150, 2), ("karag", "agad", 220, 210, 1),
    # шунтирующие связи 220 кВ параллельно транзиту 500 кВ
    ("nura", "akm", 220, 230, 1), ("almaty", "alma", 220, 55, 2), ("shu", "zhamb", 220, 190, 1),
    ("zhamb", "shym", 220, 170, 1), ("semey", "ustk", 220, 210, 1), ("ekib", "pavl", 220, 130, 1),
]
# шунтирующие связи 110 кВ между шинами 110 кВ соседних узловых ПС, если у обеих есть сеть 110 кВ
TIES_110 = [("almaty", "alma", 60), ("karag", "nura", 45), ("ekib", "pavl", 130), ("turk", "shym", 150)]
RESERVE = ("karag", "agad")  # резервная ВЛ 220 кВ отключена выключателем в конце

CAT = {
    "l1150": ("line", "8хАС-330/43", 1150), "l500": ("line", "3хАС-400/51", 500), "l220": ("line", "АС-400/51", 220),
    "l110": ("line", "АС-240/32", 110), "l35": ("line", "АС-120/19", 35), "l10": ("line", "АС-95/16", 10),
    "k10": ("line", "ААБ-3х150", 10), "k6": ("line", "ААБ-3х120", 6),
    "at1150": ("trafo", "3хАОДЦТ-667000/1150/500", None), "at500": ("trafo", "3хАОДЦТН-167000/500/220", None),
    "at220": ("trafo", "АТДЦТН-250000/220/110", None), "t3_110": ("trafo", "ТДТН-25000/110", None),
    "t110": ("trafo", "ТДН-16000/110", None), "t35": ("trafo", "ТД-10000/35", None),
    "gpp": ("trafo", "ТРДНС-63000/220", None), "res_t": ("trafo", "ТДТН-40000/220", None),
    "sd": ("motor", "СТД-5000-23УХЛ4 6 кВ", None), "ad": ("motor", "АЗМ-4000/6-2УХЛ4", None),
    "exc": ("exc", "АРВ-СД, тиристорное независимое СТН", None),
}
CLASSES = (1150.0, 500.0, 220.0, 110.0, 35.0, 10.0, 6.0)

# раскладка площадки в единицах сетки: уровни шин и ширина клетки цепочки распределительной сети
Y_LEV = {1150: 0, 500: 14, 220: 30, 110: 62}
Y_CHAIN, CELL_W, CELL_H, CHAIN_LEN = 78, 14, 32, 4
UNIT_NODES = {"A": 7, "C": 3, "G": 4}  # ПС 110/35/10 с ПС 35 и ТП, ПС 110/10 с ТП, ГПП 220/6 с секциями


def _catalog(B: _Builder) -> None:
    with Database(":memory:") as db:
        for key, (kind, name, u) in CAT.items():
            for e in db.catalog_find(kind, name):
                if e["name"].startswith(name) and (u is None or float(e["params"].get("u_nom", 0)) == u):
                    B.cat[key] = e
                    break
            else:
                raise LookupError(name)
        for _s, _n, gname, *_ in PLANTS:
            B.cat.setdefault(gname, next(e for e in db.catalog_find("gen", gname) if e["name"] == gname))
        for *_, tname in PLANTS:
            B.cat.setdefault(tname, next(e for e in db.catalog_find("trafo", tname) if e["name"] == tname))


class _RK(_Builder):
    def __init__(self, name: str, detailed: bool):
        super().__init__(name, seed=11)
        self.detailed = detailed
        _catalog(self)
        self.region = {}

    def load(self, bus: Bus, p: float, q: float, label: str, ax: float, dy: float, model="const_pq", **extra) -> Load:
        ld = Load(len(self.net.loads) + 1, bus.id, round(p, 2), round(q, 2), model=model,
                  extra={"label": label, "object": "load", "region": bus.extra.get("region"), **extra})
        self.net.loads.append(ld)
        self.leaf(f"load:{ld.id}", ax, dy)
        return ld

    def wire(self, f: Bus, t: Bus, key: str, km: float, pts=(), label=None, cable=False) -> Branch:
        e = self.cat[key]
        br = self.branch(f, t, "line", label or f"{'КЛ' if cable else 'ВЛ'} {f.name} - {t.name}", e, pts,
                         **line_rxb(e["params"], km),
                         extra={"length": round(km, 1), "i_dop": e["params"]["i_dop"], "type": e["name"]}
                         | ({"cable": True} if cable else {}))
        return br


def _km(a: str, b: str) -> float:
    """Длина трассы ВЛ: расстояние по дуге между ПС с коэффициентом извилистости трассы 1,15, не меньше 5 км."""
    (la1, lo1), (la2, lo2) = SITES[a][1:3], SITES[b][1:3]
    p1, p2 = math.radians(la1), math.radians(la2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lo2 - lo1) / 2) ** 2
    return max(5.0, round(1.15 * 2 * 6371 * math.asin(math.sqrt(h))))


def _grid(keys, cell_w, cell_h):
    """Клетки сетки по положению ПС на карте: ближайшая свободная клетка, крупные узлы ставятся первыми."""
    nc, nr = 14, 9
    taken, out = set(), {}
    for k in keys:
        _n, lat, lon, *_ = SITES[k]
        c0, r0 = (lon - 51.0) / 31.5 * (nc - 1), (55.0 - lat) / 13.0 * (nr - 1)
        best = min(((c, r) for c in range(nc) for r in range(nr) if (c, r) not in taken),
                   key=lambda q: (q[0] - c0) ** 2 + 1.3 * (q[1] - r0) ** 2)
        taken.add(best)
        out[k] = (best[0] * cell_w, best[1] * cell_h)
    return out


def _units(n: int, base: int, sites: list[str]) -> dict[str, list[str]]:
    """Распределительная сеть по площадкам, пока не набрано n узлов. Узлы делятся пропорционально нагрузке района:
    очередная ПС достаётся площадке с наименьшим числом узлов на МВт. Порядок ПС на площадке: ПС 110/35/10, ГПП 6 кВ
    у промышленных площадок INDUSTRY, далее ПС 110/10 и 110/35/10 по очереди. Вторая по нагрузке площадка начинает
    с ГПП, чтобы класс 6 кВ был и в малой схеме.
    """
    units = {k: [] for k in sites}
    used = {k: 0 for k in sites}
    budget = n - base

    def next_type(i_site: int, k: str, have: list[str]) -> str:
        m = len(have)
        if m == 0:
            return "G" if i_site == 1 else "A"
        if "G" not in have and k in INDUSTRY and m <= 2:
            return "G"
        return "A" if m % 2 == 0 else "C"

    while budget > 0:
        i, k = min(enumerate(sites), key=lambda e: (used[e[1]] / SITES[e[1]][4], e[0]))
        have = units[k]
        t = next_type(i, k, have)
        cost = UNIT_NODES[t] + (1 if t != "G" and not any(u != "G" for u in have) else 0)
        have.append(t)
        used[k] += cost
        budget -= cost
    return units


def _base_nodes(detailed: bool) -> int:
    n = sum(len(s[3]) for s in SITES.values())
    n += 2 * sum(1150 in s[3] for s in SITES.values())  # звезда и шина НН АТ 1150 кВ
    n += sum(1 for p in PLANTS if detailed or p[4] == 110)  # шина генератора или шина 110 кВ под ТЭЦ
    n += len(RES)  # шина 35 кВ ВИЭ
    return n


def make_rk(n: int) -> Network:
    """Сеть РК не меньше чем на n узлов. До 300 узлов генераторы стоят прямо на шинах станций."""
    detailed = n >= 300
    B = _RK(f"ЕЭС РК, проверочная схема {n} узлов", detailed)
    net = B.net
    base = _base_nodes(detailed)
    dist_sites = [k for k in sorted(SITES, key=lambda k: -SITES[k][4]) if 220 in SITES[k][3] and SITES[k][4] > 0]
    units = _units(n, base, dist_sites)
    plant_at = {p[0]: p for p in PLANTS}
    res_at = {r[0]: r for r in RES}

    # ширина площадки: шины до станции плюс цепочки распределительной сети
    def chains(k):
        m = sum(1 for u in units.get(k, []) if u != "G")
        return math.ceil(m / CHAIN_LEN)

    def site_w(k):
        p = plant_at.get(k)
        x0 = 8 if p and p[4] == 110 else 0
        return max(24, x0 + chains(k) * CELL_W)

    cw = max(site_w(k) for k in SITES) + 14
    ch = Y_CHAIN + CHAIN_LEN * CELL_H + 16
    pos = _grid(sorted(SITES, key=lambda k: -len(SITES[k][3])), cw, ch)

    bus = {}  # (площадка, класс) → шина
    for k, (name, _px, _py, levels, _pl, mes) in SITES.items():
        x, y = pos[k]
        reg = f"{mes} МЭС"
        p = plant_at.get(k)
        need110 = (p and p[4] == 110) or any(u != "G" for u in units.get(k, []))
        for u in levels + ((110,) if need110 and 110 not in levels else ()):
            size = {1150: 14, 500: 23, 220: 29 if k in res_at else 23, 110: site_w(k)}[u]
            b = B.bus(f"{name} {u}", float(u), x, y + Y_LEV[u], size, region=reg, subscheme=name)
            bus[k, u] = b
    net.layout["_rk_pos"] = {k: list(v) for k, v in pos.items()}  # для проверки раскладки, схема его не читает

    # БШМ
    sl = bus[SLACK_SITE, 500]
    sl.kind, sl.u_set = "SLACK", SLACK_U
    sl.extra["label_kind"] = "БШМ"
    net.extra["sc"] = {"systems": {str(sl.id): {"sk": 30000.0, "x_r": 20.0}}}

    for k, (name, *_r) in SITES.items():
        x, y = pos[k]
        lv = SITES[k][3]
        if 1150 in lv:  # АТ 1150/500/20 кВ звездой, на НН шунтирующий реактор
            hv, mv = bus[k, 1150], bus[k, 500]
            nn = B.bus(f"{name} НН 20", 20.0, x + 7, y + 7, 3, region=hv.extra["region"], subscheme=name)
            B.trafo3(hv, mv, nn, "at1150", f"АТ {name} 1150/500", x + 4, y + 7,
                     {"hv": [(x + 4, y + 3)], "mv": [(x + 4, y + 11)]})
            B.shunt(nn, 60.0, 20.0, f"ШР НН {name}", 1.5, 3)
        if 500 in lv and 220 in lv:  # два АТ 500/220 кВ параллельно
            for j, ax in enumerate((3, 6)):
                B.trafo2(bus[k, 500], bus[k, 220], "at500", f"АТ{j + 1} {name} 500/220", pts=[(x + ax, y + 22)])
        if (k, 110) in bus and 220 in lv:
            for j, ax in enumerate((3, 6)):
                t = B.trafo2(bus[k, 220], bus[k, 110], "at220", f"АТ{j + 1} {name} 220/110", pts=[(x + ax, y + 46)])
                _tap(t, 0, 0.02, 6)
        top = bus.get((k, 220)) or bus[k, 500]
        if SITES[k][4]:
            p_reg = SITES[k][4] * LOAD_K
            B.region[k] = _consumer(B, top, p_reg, "region", name, 0.5, 3, k)
            B.region[k].extra.pop("site")

    for k, u_name, gname, units_n, lev, p, model, tname in PLANTS:
        _plant(B, bus, pos[k], k, u_name, gname, units_n, lev, p, model, tname)

    for f, t, u, _km_map, nc in LINES:
        km = _km(f, t)
        key = {1150: "l1150", 500: "l500", 220: "l220"}[u]
        for c in range(nc):
            br = B.wire(bus[f, u], bus[t, u], key, km,
                        label=f"ВЛ {u} {SITES[f][0]} - {SITES[t][0]}" + (f" цепь {c + 1}" if nc > 1 else ""))
            if nc > 1:  # параллельные цепи рисуются параллельно: сдвиг середины трассы
                b1, b2 = net.layout[f"bus:{br.from_bus}"], net.layout[f"bus:{br.to_bus}"]
                mx = (b1["x"] + b1["size"] / 2 + b2["x"] + b2["size"] / 2) / 2 + (c - 0.5) * 3
                my = (b1["y"] + b2["y"]) / 2 + (c - 0.5) * 3
                net.layout[f"branch:{br.id}"]["points"] = [[round(mx, 1), round(my, 1)]]
            if (f, t) == RESERVE:
                br.extra.update({"off_to": True, "status": "Сущ", "note": "резерв, отключена выключателем в конце"})
                br.in_service = False

    # шунтирующие реакторы: около 70 % зарядной мощности примыкающих ВЛ, ступенями по 60 Мвар на 500 и 1150 кВ
    # и по 25 Мвар на 220 кВ, где ВЛ длинные
    for (k, u), b in bus.items():
        if u < 220:
            continue
        qc = sum(u * u * br.b * 1e-6 / 2 for br in net.branches
                 if br.kind == "line" and b.id in (br.from_bus, br.to_bus))
        step = 25.0 if u == 220 else 60.0
        q = step * round(R_COMP * qc / step) if u > 220 or qc > 60 else 0.0
        if q > 0:
            B.shunt(b, q, float(u), f"ШР {u} {SITES[k][0]}", 12 if u == 1150 else 9, 3)

    for k in dist_sites:
        _distribution(B, bus, pos[k], k, units[k], plant_at.get(k))
    for a, b, _km_map in TIES_110:
        if (a, 110) in bus and (b, 110) in bus:
            B.wire(bus[a, 110], bus[b, 110], "l110", _km(a, b),
                   label=f"ВЛ 110 {SITES[a][0]} - {SITES[b][0]} шунтирующая")
    for k, r_name, kind, p in RES:
        _res(B, bus[k, 220], pos[k], k, r_name, kind, p)

    # балансы районов: нагрузка района минус нагрузка распределительной сети под ним
    for k in dist_sites:
        dist_p = sum(ld.p for ld in net.loads if ld.extra.get("site") == k)
        ld = B.region[k]
        ld.p = round(max(ld.p - dist_p, 0.25 * ld.p), 1)
        ld.q = round(ld.p * math.tan(math.acos(ld.extra["cos_phi"])), 1)
    # БСК на шинах районной нагрузки: компенсация около половины реактивной мощности сосредоточенной нагрузки
    for k, ld in B.region.items():
        q = 10.0 * round(0.5 * ld.q / 10.0)
        if q > 0:
            B.shunt(B.net.bus(ld.bus), q, B.net.bus(ld.bus).u_nom, f"БСК {SITES[k][0]}", 1.5, 3, bsk=True)
    _regulate(net)
    net.extra["rk"] = {"source": "Карта-схема ЕЭС РК 2026, НДЦ СО, примерная", "n_target": n, "load_k": LOAD_K}
    return net


def _shunt(self: _RK, b: Bus, q: float, u: float, label: str, ax: float, dy: float, bsk=False) -> Load:
    kind = "bsk" if bsk else "shunt_reactor"
    ld = Load(len(self.net.loads) + 1, b.id, 0.0, -q if bsk else q, model="const_z",
              extra={"object": kind, "label": label, "s_nom": q, "u_nom": u, "region": b.extra.get("region")})
    self.net.loads.append(ld)
    self.leaf(f"load:{ld.id}", ax, dy)
    return ld


_RK.shunt = _shunt


def _tap(t: Branch, step: int, du: float, nmax: int = 9, group: str | None = None) -> None:
    """РПН: Kт = Kт0·(1 + ступень·du), ступени ±nmax. group — лучи СН и НН одного трёхобмоточного трансформатора."""
    r0 = t.extra.setdefault("ratio0", t.ratio)
    t.extra.update({"tap": step, "tap_du": du, "tap_max": nmax} | ({"tap_group": group} if group else {}))
    t.ratio = r0 * (1 + step * du)


U_TARGET = {220.0: 1.03, 110.0: 1.04, 35.0: 1.04, 10.0: 1.03, 6.0: 1.03}


def _regulate(net: Network, passes: int = 15) -> None:
    """Ступени РПН и шунтов под режим наибольших нагрузок, как диспетчер.

    РПН ведёт напряжение стороны СН или НН к уставке U_TARGET. ШР 220 кВ и выше включаются ступенью 60 или 25 Мвар
    выше 1,05 Uном и отключаются ниже 0,98 Uном; БСК районной нагрузки добавляют ступень 10 Мвар ниже 0,98 Uном,
    не больше чем вдвое против начальной. За проход всё меняется не больше чем на одну ступень, каждый расчёт от
    предыдущего режима. В конце остаётся последнее состояние, режим которого сходится с плоского старта.
    """
    from ..statics.newton import solve_power_flow
    buses = {b.id: b for b in net.buses}
    tapped = [br for br in net.branches if "tap_du" in br.extra]
    shunts = [ld for ld in net.loads if ld.extra.get("object") == "shunt_reactor" and buses[ld.bus].u_nom >= 220]
    banks = [ld for ld in net.loads if ld.extra.get("object") == "bsk" and buses[ld.bus].u_nom >= 110]
    for ld in banks:
        ld.extra.setdefault("q0", ld.q)
    groups: dict[str, list[Branch]] = {}
    for br in tapped:
        groups.setdefault(br.extra.get("tap_group") or f"#{br.id}", []).append(br)

    def state():
        return [br.extra["tap"] for br in tapped], [ld.q for ld in shunts + banks]

    def restore(st):
        for br, t in zip(tapped, st[0]):
            _tap(br, t, br.extra["tap_du"], br.extra["tap_max"], br.extra.get("tap_group"))
        for ld, q in zip(shunts + banks, st[1]):
            ld.q = q
            ld.extra["s_nom"] = abs(q)

    calc = net.extra.get("calc")
    net.extra["calc"] = {**(calc or {}), "pf": {**(calc or {}).get("pf", {}), "start": "previous"}}
    res = solve_power_flow(net)
    history = [state()] if res.converged else []
    try:
        for _ in range(passes):
            if not res.converged:
                break
            changed = False
            for brs in groups.values():
                ctl = brs[-1]  # у трёхобмоточного по шине НН
                b = buses[ctl.to_bus]
                if b.kind.upper() != "PQ":  # напряжение держит генератор
                    continue
                v = res.buses[b.id].u / b.u_nom
                step = max(-1, min(1, round((v - U_TARGET.get(b.u_nom, 1.03)) / ctl.extra["tap_du"])))
                new = max(-ctl.extra["tap_max"], min(ctl.extra["tap_max"], ctl.extra["tap"] + step))
                if new != ctl.extra["tap"]:
                    for br in brs:
                        _tap(br, new, br.extra["tap_du"], br.extra["tap_max"], br.extra.get("tap_group"))
                    changed = True
            for ld in shunts:
                b = buses[ld.bus]
                v = res.buses[b.id].u / b.u_nom
                step = 25.0 if b.u_nom == 220 else 60.0
                dq = step if v > 1.05 else -step if v < 0.98 and ld.q >= step else 0.0
                if dq:
                    ld.q += dq
                    ld.extra["s_nom"] = ld.q
                    changed = True
            for ld in banks:
                b = buses[ld.bus]
                v = res.buses[b.id].u / b.u_nom
                if v < 0.98 and ld.q > 2 * ld.extra["q0"] + 5:
                    ld.q -= 10.0
                elif v > 1.05 and ld.q <= -20.0:
                    ld.q += 10.0
                else:
                    continue
                ld.extra["s_nom"] = abs(ld.q)
                changed = True
            if not changed:
                break
            res = solve_power_flow(net, prev=res)
            if res.converged:
                history.append(state())
    finally:
        if calc is None:
            net.extra.pop("calc", None)
        else:
            net.extra["calc"] = calc
    for ld in banks:
        ld.extra.pop("q0", None)
    # файл считают с настройками по умолчанию: берётся последнее состояние, которое сходится с плоского старта
    for st in reversed(history):
        restore(st)
        if solve_power_flow(net).converged:
            return
    raise RuntimeError("Режим схемы РК не сходится с плоского старта")


def _plant(B: _RK, bus, xy, k, name, gname, units_n, lev, p, model, tname) -> None:
    """Станция: эквивалент units_n одинаковых блоков, один генератор и один блочный трансформатор."""
    x, y = xy
    hv = bus[k, lev]
    ge, te = B.cat[gname], B.cat[tname]
    f = gen_fields(ge["params"])
    gp = ge["params"]
    region = hv.extra["region"]
    gx = x + (3 if lev == 110 else 19)
    if B.detailed or lev == 110:
        if lev == 110 and not B.detailed:
            gb = hv
        else:
            gb = B.bus(f"Г {name}", float(gp["u_nom"]), gx - 2, y + Y_LEV[lev] + 7, 4, region=region,
                       subscheme=SITES[k][0])
            br = B.trafo2(hv, gb, tname, f"Т блоков {name}", pts=[(gx, y + Y_LEV[lev] + 3.5)])
            br.r, br.x, br.g, br.b = br.r / units_n, br.x / units_n, br.g * units_n, br.b * units_n
            br.extra.update({"units": units_n, "s_nom": te["params"]["s_nom"] * units_n,
                             "i_dop": round(br.extra["i_dop"] * units_n, 1)})
    else:
        gb = hv
    if gb.kind != "SLACK":
        # на шине станции 1,03 Uном; за блочным трансформатором уставка с учётом его Kт, чтобы на шине станции
        # было около 1,04 Uном, в пределах 0,95–1,05 Uном генератора
        u_pu = 1.03
        if gb is not hv:
            tp = te["params"]
            boost = (tp["u_hv"] / hv.u_nom) / (tp["u_lv"] / gb.u_nom)
            u_pu = min(1.05, max(0.95, 1.04 / boost))
        gb.kind, gb.u_set = "PV", round(gb.u_nom * u_pu, 3)
    s = f["s_nom"] * units_n
    station = next((v for key, v in STATION_KIND.items() if key in name), "ТЭЦ")
    extra = {**f["extra"], "label": name, "u_nom": gp["u_nom"], "units": units_n, "type": ge["name"],
             "station": station}
    if model == "avr":
        ex = B.cat["exc"]["params"]
        extra["avr"] = {"ku": ex["k0u"], "te": ex["te"], "efd_max": 2.0, "efd_min": ex["efd_min"]}
        extra["exc_ref"] = str(B.cat["exc"]["code"])
    g = Generator(len(B.net.generators) + 1, gb.id, p, q_min=round(-0.5 * s, 1), q_max=round(0.75 * s, 1),
                  s_nom=round(s, 1), xd1=f["xd1"], h=f["h"], d=2.0, model=model, extra=extra)
    g.catalog_ref = str(ge["code"])
    B.net.generators.append(g)
    B.leaf(f"gen:{g.id}", 2 if gb is not hv else (gx - x - 1), 3)


def _consumer(B: _RK, b: Bus, p: float, kind: str, label: str, ax: float, dy: float, k: str) -> Load:
    """Нагрузка потребителя своего вида: cos φ и модель из CONSUMERS."""
    title, cos, model, schn = CONSUMERS[kind]
    q = p * math.tan(math.acos(cos))
    extra = {"consumer": title, "cos_phi": cos, "site": k} | ({"schn": schn} if schn else {})
    return B.load(b, p, q, f"{label}, {title.lower()}", ax, dy, model=model, **extra)


def _distribution(B: _RK, bus, xy, k, units, plant) -> None:
    """Сеть 110-35-10 кВ под узловой ПС. Цепочки по вариантам из учебников, номер цепочки по модулю 3:
    0 — одноцепная магистраль, концы соседних цепочек связаны ВЛ, кольцо через две цепочки;
    1 — двухцепная магистраль, на ПС две секции 110 кВ с секционным выключателем, схема мостика;
    2 — магистраль, замкнутая в кольцо обратной ВЛ на шины 110 кВ узловой ПС.
    """
    x, y = xy
    name = SITES[k][0]
    reg = f"{SITES[k][5]} МЭС"
    sub = name
    west = SITES[k][5] in ("Западные", "Актюбинские")
    cx0 = x + (8 if plant and plant[4] == 110 else 0)
    chain_units = [u for u in units if u != "G"]
    prev = {}  # номер цепочки → шины 110 кВ предыдущей ПС: секция 1 и секция 2
    hub = bus.get((k, 110))
    hub_y = y + Y_LEV[110]
    for i, t in enumerate(chain_units):
        ch, row = divmod(i, CHAIN_LEN)
        var = ch % 3
        cx, cy = cx0 + ch * CELL_W, y + Y_CHAIN + row * CELL_H
        tag = f"{name} {i + 1}"
        a = B.bus(f"ПС {tag} 110", 110.0, cx, cy, 7, region=reg, subscheme=sub)
        src = prev.get(ch, (hub, hub))
        top_y = hub_y if ch not in prev else cy - CELL_H
        km = 10.0 + 3 * (i % 5)
        B.wire(src[0], a, "l110", km, pts=[(cx + 1, (top_y + cy) / 2)],
               label=f"ВЛ 110 {src[0].name} - {a.name}" + (" цепь 1" if var == 1 else ""))
        if var == 1:  # вторая цепь на вторую секцию, секции связаны выключателем
            a2 = B.bus(f"ПС {tag} 110 с2", 110.0, cx - 2.5, cy, 2, region=reg, subscheme=sub)
            B.branch(a2, a, "switch", f"СВ 110 ПС {tag}", None, (), r=0.0, x=0.01, extra={"off_from": False})
            B.wire(src[1], a2, "l110", km, pts=[(cx - 1.5, (top_y + cy) / 2)],
                   label=f"ВЛ 110 {src[1].name} - {a2.name} цепь 2")
            prev[ch] = (a, a2)
        else:
            prev[ch] = (a, a)
        if i % 3 == 2:  # тяговая ПС ж/д на стороне 110 кВ
            _consumer(B, a, 6.0, "traction", f"ПС {tag} 110", 6, 2, k)
        ind = CONSUMER_CYCLE[i % len(CONSUMER_CYCLE)]
        if ind == "pump":
            ind = "oil" if west else "gas"
        if t == "A":
            b35 = B.bus(f"ПС {tag} 35", 35.0, cx + 3, cy + 10, 7, region=reg, subscheme=sub)
            b10 = B.bus(f"ПС {tag} 10", 10.0, cx + 7, cy + 5, 3, region=reg, subscheme=sub)
            B.trafo3(a, b35, b10, "t3_110", f"Т ПС {tag}", cx + 4, cy + 5,
                     {"hv": [(cx + 4, cy + 2.5)], "mv": [(cx + 4, cy + 7.5)]})
            for br in B.net.branches[-2:]:  # РПН ±9×1,78 % в нейтрали ВН меняет Kт к СН и НН
                _tap(br, 0, 0.0178, 9, f"Т ПС {tag}")
            _consumer(B, b10, 6.0, "home", f"ПС {tag} 10", 1.5, 3, k)
            _consumer(B, b35, 5.0, ind, f"ПС {tag} 35", 6, 3, k)
            c35 = B.bus(f"ПС {tag}-35 35", 35.0, cx + 3, cy + 16, 5, region=reg, subscheme=sub)
            B.wire(b35, c35, "l35", 8.0 + i % 4, pts=[(cx + 4, cy + 13)])
            c10 = B.bus(f"ПС {tag}-35 10", 10.0, cx + 3, cy + 22, 5, region=reg, subscheme=sub)
            _tap(B.trafo2(c35, c10, "t35", f"Т ПС {tag}-35", pts=[(cx + 4, cy + 19)]), 0, 0.015, 8)
            _consumer(B, c10, 2.5, "agro" if i % 2 else "home", f"ПС {tag}-35", 3, 3, k)
            tp = B.bus(f"ТП {tag}", 10.0, cx + 3, cy + 27, 4, region=reg, subscheme=sub)
            if i % 2:
                B.wire(c10, tp, "k10", 2.0, pts=[(cx + 4, cy + 24.5)], cable=True)
            else:
                B.wire(c10, tp, "l10", 4.0, pts=[(cx + 4, cy + 24.5)])
            ld = _consumer(B, tp, 1.0, "home", f"ТП {tag}", 2, 2, k)
            if i % 3 == 0:  # часть бытовой нагрузки постоянным сопротивлением, без СХН
                ld.model = "const_z"
                ld.extra.pop("schn", None)
        else:
            b10 = B.bus(f"ПС {tag} 10", 10.0, cx + 3, cy + 10, 5, region=reg, subscheme=sub)
            tr = B.trafo2(a, b10, "t110", f"Т ПС {tag}", pts=[(cx + 4, cy + 5)])
            _tap(tr, 0, 0.0178)  # РПН ±9×1,78 %
            _consumer(B, b10, 5.0, ind if ind != "home" else "mine", f"ПС {tag} 10", 4, 3, k)
            tp = B.bus(f"ТП {tag}", 10.0, cx + 3, cy + 16, 4, region=reg, subscheme=sub)
            B.wire(b10, tp, "l10", 3.0, pts=[(cx + 4, cy + 13)])
            _consumer(B, tp, 1.5, "home", f"ТП {tag}", 2, 2, k)
            if i % 3 == 1:  # БСК на 10 кВ
                B.shunt(b10, 2.0, 10.0, f"БСК ПС {tag}", 1, 3, bsk=True)
    ends = sorted(prev.items())
    for ch, (a, _a2) in ends:
        if ch % 3 == 2:  # кольцо: обратная ВЛ от последней ПС на шины узловой ПС справа от цепочки
            cx = cx0 + ch * CELL_W
            last_y = B.net.layout[f"bus:{a.id}"]["y"]
            B.wire(a, hub, "l110", 25.0, pts=[(cx + 12.5, last_y), (cx + 12.5, hub_y)],
                   label=f"ВЛ 110 {a.name} - {hub.name} кольцо")
    zero = [a for ch, (a, _a2) in ends if ch % 3 == 0]
    one = [a for ch, (a, _a2) in ends if ch % 3 == 1]
    if zero and one:  # связь концов одноцепной и двухцепной магистралей
        B.wire(zero[0], one[0], "l110", 18.0, label=f"ВЛ 110 {zero[0].name} - {one[0].name} связь")
    if "G" in units:
        _gpp(B, bus[k, 220], x, y, k, name, reg)


def _res(B: _RK, h: Bus, xy, k, name, kind, p) -> None:
    """ВЭС или СЭС: шина 35 кВ станции за ТДТН 220/35 кВ, инверторы с cos φ = 1."""
    x, y = xy
    b = B.bus(f"{name} 35", 35.0, x + 23, y + Y_LEV[220] + 7, 4, region=h.extra["region"], subscheme=SITES[k][0])
    B.trafo2(h, b, "res_t", f"Т {name}", pts=[(x + 25, y + Y_LEV[220] + 3.5)])
    g = Generator(len(B.net.generators) + 1, b.id, p, q_min=0.0, q_max=0.0, s_nom=round(p * 1.1, 1), xd1=0.3,
                  h=0.5 if kind == "СЭС" else 2.0, d=1.0, model="classic",
                  extra={"label": name, "station": kind, "res": kind, "u_nom": 35.0, "inverter": True})
    B.net.generators.append(g)
    B.leaf(f"gen:{g.id}", 2, 3)


def _gpp(B: _RK, h: Bus, x, y, k, name, reg) -> None:
    """ГПП 220/6 кВ: две секции 6 кВ с секционным выключателем, двигатели, БСК, реактор и КЛ на РП 6 кВ."""
    s1 = B.bus(f"ГПП {name} 6 с1", 6.0, x + 9, y + 36, 3, region=reg, subscheme=name)
    s2 = B.bus(f"ГПП {name} 6 с2", 6.0, x + 13, y + 36, 3, region=reg, subscheme=name)
    _tap(B.trafo2(h, s1, "gpp", f"Т ГПП {name}", pts=[(x + 10, y + 33)]), 0, 0.0178)  # РПН ±9×1,78 %
    B.branch(s1, s2, "switch", f"СВ 6 ГПП {name}", None, (), r=0.0, x=0.001, extra={"off_from": False})
    sd, ad = B.cat["sd"], B.cat["ad"]
    for j, (e, kind, ax) in enumerate(((sd, "sd", 0.5), (ad, "ad", 1.5))):
        p = e["params"]
        pm = p["p_nom"] * 0.8
        qm = -0.3 * pm if kind == "sd" else pm * math.tan(math.acos(p.get("cos_phi", 0.9)))
        ld = Load(len(B.net.loads) + 1, s2.id, round(pm, 2), round(qm, 2),
                  extra={"object": kind, "label": f"{'СД' if kind == 'sd' else 'АД'} ГПП {name}", "type": e["name"],
                         "u_nom": 6.0, "k_zag": 80.0, "xd2": p.get("x2"), "catalog_ref": str(e["code"]),
                         "region": reg, "site": k})
        B.net.loads.append(ld)
        B.leaf(f"load:{ld.id}", ax, 3)
    B.shunt(s2, 5.0, 6.0, f"БСК ГПП {name}", 2.5, 3, bsk=True)
    _consumer(B, s1, 8.0, "metal" if k in ("ustk", "pavl", "karag", "aktobe") else "mine",
              f"ГПП {name} с1 {INDUSTRY.get(k, 'Горнодобывающее предприятие')}", 2.5, 3, k)
    r = B.bus(f"ГПП {name} 6 за реактором", 6.0, x + 9, y + 44, 2, region=reg, subscheme=name)
    B.branch(s1, r, "reactor", f"Р 6 ГПП {name}", None, [(x + 10, y + 40)], r=0.0, x=0.25,
             extra={"object": "reactor", "type": "РБ-10-1000-0,25", "i_nom": 1000.0, "i_dop_eq": 1000.0})
    rp = B.bus(f"РП 6 {name}", 6.0, x + 9, y + 52, 3, region=reg, subscheme=name)
    B.wire(r, rp, "k6", 1.5, pts=[(x + 10, y + 48)], cable=True)
    _consumer(B, rp, 3.0, "mine", f"РП 6 {name}", 1.5, 3, k)


def main(out_dir: Path) -> None:
    for n in (100, 1000, 2000):
        net = make_rk(n)
        net.layout.pop("_rk_pos", None)
        path = out_dir / f"rk_{n}.ecs.json"
        save_network(net, path)
        print(path.name, len(net.buses), "узлов", len(net.branches), "ветвей", len(net.generators), "ген.")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent)
