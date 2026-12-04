"""Генератор синтетической сети 110 кВ для стресс-теста расчёта режима.

Ядро energo_calc не меняется. Параметры ЛЭП берутся из типового справочника через energo_calc.db
(база в памяти, файл проекта не открывается), пересчёт в Ом и мкСм через db.line_rxb.
Плотных матриц N×N здесь нет: только списки объектов модели.

Топология: решётка k×k, все горизонтальные связи и около 30 % вертикальных, то есть сеть
связная и слабо замкнутая, около 1,3 ветви на узел, как у реальной сети.
Балансирующий узел первый, PV-генератор примерно на каждом 20-м узле, нагрузка на остальных.
"""

import math
import os
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from energo_calc.core.model import Branch, Bus, Generator, Load, Network  # noqa: E402
from energo_calc.db import Database, line_rxb  # noqa: E402

U_NOM = 110.0
WIRE = "АС-240/32"
# доля нагрузки, которую покрывают PV-генераторы; остальное и потери идут через балансирующий узел
GEN_SHARE = float(os.environ.get("STRESS_GEN_SHARE", "0.9"))


def line_params() -> dict:
    """Погонные параметры провода 110 кВ из справочника."""
    with Database(":memory:") as db:
        for e in db.catalog_find("line", WIRE):
            if float(e["params"].get("u_nom", 0)) == U_NOM:
                return e["params"]
    raise LookupError(f"Нет {WIRE} {U_NOM} кВ в справочнике")


def make_network(n: int, seed: int = 1, radial: bool = False) -> Network:
    """radial: дерево, у каждой ПС до трёх отходящих ЛЭП, глубина около log3 N; иначе слабо замкнутая решётка."""
    rnd = random.Random(seed)
    lp = line_params()
    k = max(2, math.ceil(math.sqrt(n)))
    net = Network(name=f"stress_{n}")
    for i in range(n):
        net.buses.append(Bus(id=i + 1, name=f"ПС {i + 1}", u_nom=U_NOM))
    s = net.buses[0]
    s.kind, s.u_set = "SLACK", 115.0

    def add_line(a: int, b: int) -> None:
        rxb = line_rxb(lp, rnd.uniform(5.0, 20.0))
        net.branches.append(Branch(id=len(net.branches) + 1, from_bus=a + 1, to_bus=b + 1, **rxb))

    for i in range(n if not radial else 0):
        r, c = divmod(i, k)
        if c + 1 < k and i + 1 < n:
            add_line(i, i + 1)
        if i + k < n and (c == 0 or rnd.random() < 0.3):
            add_line(i, i + k)  # первый столбец целиком, чтобы решётка была связной
    if radial:
        for i in range(1, n):
            add_line((i - 1) // 3, i)

    load_total = 0.0
    for i in range(1, n):
        if i % 20 == 0:
            continue
        p = rnd.uniform(2.0, 6.0)
        load_total += p
        net.loads.append(Load(id=len(net.loads) + 1, bus=i + 1, p=p, q=p * 0.48))
    pv = [i for i in range(1, n) if i % 20 == 0]
    for i in pv:
        b = net.buses[i]
        b.kind, b.u_set = "PV", 114.0
        net.generators.append(Generator(id=len(net.generators) + 1, bus=b.id, p=GEN_SHARE * load_total / max(len(pv), 1),
                                        q_min=-60.0, q_max=60.0, s_nom=125.0))
    return net


if __name__ == "__main__":
    net = make_network(int(sys.argv[1]) if len(sys.argv) > 1 else 100)
    print(len(net.buses), "узлов,", len(net.branches), "ветвей,", len(net.generators), "ген.,", len(net.loads), "нагр.")
