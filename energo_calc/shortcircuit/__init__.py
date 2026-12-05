"""Расчёт токов КЗ методом симметричных составляющих по ГОСТ Р 52735 и IEC 60909.

Эквивалентный источник c·Uном/√3 в месте КЗ, нагрузки и поперечные проводимости не учитываются.
Виды КЗ: "3" трёхфазное, "2" двухфазное B-C, "1" однофазное A, "11" двухфазное B-C на землю.
Ток замыкания на землю в сети с изолированной нейтралью: earth_fault по ёмкости электрически связанной сети.

Данные нулевой последовательности и источников лежат в Network.extra["sc"], всё необязательно:
- "branches": {"7": {"r0": Ом, "x0": Ом, "b0": мкСм, "conn": "YNd11"}}; по умолчанию ЛЭП x0 = 3·x1,
  r0 = r1, b0 = b; трансформатор r0, x0 как в прямой, схема YNd: заземлена нейтраль стороны from_bus;
- "gens": {"2": {"x2": о.е., "x0": о.е., "x_r": 20}}; x'' из Generator.extra["xd2"], иначе xd1; x2 по умолчанию
  из Generator.extra["x2"], иначе x''; x0 нет — нейтраль изолирована;
- "systems": {"1": {"sk": МВА, "x_r": 10, "x0_x1": 1.0}}; узел SLACK без генератора и без записи — система 10000 МВА.
Сопротивления ветвей приведены к стороне from_bus, как в statics и dynamics.ybus.
Токи ветвей даны со стороны from_bus. Фазовый сдвиг групп соединения не учитывается: фазные токи за трансформатором Y/Д приблизительные, I1, I2, 3I0 точные.
"""

import cmath
import math
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp

from ..core import Network

KINDS = {"3": "Трёхфазное", "2": "Двухфазное", "1": "Однофазное", "11": "Двухфазное на землю"}
DEFAULTS = {"c": 1.1, "t_off": 0.2, "tau": 0.05, "zf": 0.0, "x0_x1_line": 3.0, "sk_default": 10000.0}
A = cmath.rect(1, 2 * math.pi / 3)
EPS = 1e-9  # о.е., связь каждого узла с землёй, чтобы матрица не была вырожденной
Z_OPEN = 1e4  # о.е., выше этого путь тока нулевой последовательности считается разорванным

__all__ = ["KINDS", "DEFAULTS", "ScModel", "ScResult", "EarthFault", "earth_fault", "sc_data", "short_circuit",
           "thermal_ok"]


def sc_data(net: Network) -> dict:
    """Раздел Network.extra["sc"] с подразделами, создаётся при первом обращении."""
    d = net.extra.setdefault("sc", {})
    for k in ("branches", "gens", "systems"):
        d.setdefault(k, {})
    return d


def _conn(s: str) -> tuple[bool, bool]:
    """Заземлены ли нейтрали сторон from и to по схеме соединения: YNd11, YNyn0, Dyn11, YNa."""
    s = s.strip().lower().rstrip("0123456789")
    sides = []
    for _ in range(2):
        for p in ("yn", "y", "d", "a"):
            if s.startswith(p):
                sides.append(p in ("yn", "a"))
                s = s[len(p):]
                break
        else:
            sides.append(False)
    return sides[0], sides[1]


@dataclass
class ScResult:
    bus: int
    kind: str
    u_nom: float
    ik: float  # Iп0 в месте КЗ, кА: фазный ток, для однофазного 3I0, для двухфазного на землю наибольший фазный
    i1: float
    i2: float
    i3i0: float
    phases: dict  # a, b, c, кА
    z1: complex  # Ом
    z2: complex
    z0: complex | None  # None: нет пути нулевой последовательности
    ta: float  # с
    kud: float
    ip: float  # ударный ток, кА
    ia_tau: float  # апериодическая составляющая в момент tau, кА
    bk: float  # тепловой импульс, кА²·с
    branches: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class EarthFault:
    bus: int
    u_nom: float
    ic: float  # А
    b_total: float  # мкСм
    buses: list[int]
    limit: float | None  # А, по ПУЭ 1.2.16
    need_compensation: bool


def thermal_ok(bk: float, i_th: float, t_th: float) -> bool:
    """Термическая стойкость: Bк ≤ Iтер²·tтер, токи в кА, время в с."""
    return bk <= i_th**2 * t_th


class ScModel:
    """Схемы прямой, обратной и нулевой последовательностей. Y разреженные, LU раскладывается один раз,
    столбцы Z = Y⁻¹ считаются по запросу для узла КЗ и кэшируются."""

    def __init__(self, net: Network, **settings):
        self.net = net
        self.s = {**DEFAULTS, **net.extra.get("sc", {}).get("settings", {}), **settings}
        self.data = net.extra.get("sc", {})
        self.idx = {b.id: i for i, b in enumerate(net.buses)}
        self.warnings: list[str] = []
        self.elements: list[tuple] = []  # (ключ, имя, i, j, y1, y2, y0, t, u_base_from)
        self._build()
        self._lu = {}
        self._zcol: dict[tuple[str, int], np.ndarray] = {}

    def _pu(self, bus_id: int) -> float:
        return self.net.bus(bus_id).u_nom ** 2 / self.net.s_base

    def _build(self) -> None:
        net, sb = self.net, self.net.s_base
        n = len(net.buses)
        self._n = n
        self._coo = {q: ([], [], []) for q in "120"}
        for q in "120":
            for i in range(n):
                self._add(q, i, i, EPS)
        bd = self.data.get("branches", {})
        for br in net.branches:
            if not br.in_service:
                continue
            i, j = self.idx[br.from_bus], self.idx[br.to_bus]
            zb = self._pu(br.from_bus)
            z1 = complex(br.r, br.x) / zb
            d = bd.get(str(br.id), {})
            name = f"{net.bus(br.from_bus).name or br.from_bus} - {net.bus(br.to_bus).name or br.to_bus}"
            if br.kind == "trafo":
                t = br.ratio * net.bus(br.to_bus).u_nom / net.bus(br.from_bus).u_nom
                z0 = complex(d.get("r0", br.r), d.get("x0", br.x)) / zb
                gf, gt = _conn(d.get("conn", "YNd"))
                y1 = 1 / z1
                self._series("1", i, j, y1, t)
                self._series("2", i, j, y1, t)
                if gf and gt:
                    self._series("0", i, j, 1 / z0, t)
                    mode0 = "series"
                elif gf:
                    self._add("0", i, i, 1 / z0)
                    mode0 = "from"
                elif gt:
                    self._add("0", j, j, t * t / z0)
                    mode0 = "to"
                else:
                    mode0 = "open"
                self.elements.append((f"branch:{br.id}", name, i, j, y1, 1 / z0, t, br.from_bus, mode0))
            else:
                # ЛЭП x0 = 3·x1 по умолчанию; реактор и выключатель — x0 = x1, у них нет взаимоиндукции фаз через землю
                k0 = self.s["x0_x1_line"] if br.kind == "line" else 1.0
                z0 = complex(d.get("r0", br.r), d.get("x0", br.x * k0)) / zb
                y1 = 1 / z1
                for q, yy in (("1", y1), ("2", y1), ("0", 1 / z0)):
                    self._series(q, i, j, yy, 1.0)
                self.elements.append((f"branch:{br.id}", name, i, j, y1, 1 / z0, 1.0, br.from_bus, "series"))
        gd = self.data.get("gens", {})
        gen_buses = set()
        from ..dynamics import is_node_placeholder
        slack = {b.id for b in net.buses if b.kind.upper() == "SLACK"}
        for g in net.generators:
            if not g.in_service:
                continue
            if g.bus in slack and is_node_placeholder(g):  # генерация узла БУ из таблицы: это система, не машина
                continue
            k = self.idx[g.bus]
            gen_buses.add(g.bus)
            d = gd.get(str(g.id), {})
            x2s = g.extra.get("xd2")
            if x2s is None:
                x2s = g.xd1
                self.warnings.append(f"Генератор {g.id}: нет Xd'', взято Xd'")
            k_pu = sb / g.s_nom
            xr = d.get("x_r", 20.0 if g.s_nom >= 100 else 1 / 0.07)
            y1 = 1 / (complex(x2s / xr, x2s) * k_pu)
            x2 = d.get("x2", g.extra.get("x2", x2s))  # Z2 по паспортному x2 машины, иначе x''d
            y2 = 1 / (complex(x2 / xr, x2) * k_pu)
            y0 = 1 / (complex(d["x0"] / xr, d["x0"]) * k_pu) if d.get("x0") else 0j
            self._source(f"gen:{g.id}", f"Генератор {g.id}", k, y1, y2, y0, g.bus)
        systems = dict(self.data.get("systems", {}))
        for b in net.buses:
            if b.kind.upper() == "SLACK" and b.id not in gen_buses and str(b.id) not in systems:
                systems[str(b.id)] = {"sk": self.s["sk_default"]}
                self.warnings.append(f"Узел {b.id}: нет мощности КЗ системы, принято {self.s['sk_default']:g} МВА")
        for key, d in systems.items():
            bid = int(key)
            if bid not in self.idx or not d.get("sk"):
                continue
            xr = d.get("x_r", 10.0)
            zs = self.s["c"] * sb / d["sk"]  # Zq = c·Uном²/S''к
            z1 = zs * complex(1, xr) / math.hypot(1, xr)
            y0 = 1 / (z1 * d.get("x0_x1", 1.0)) if d.get("x0_x1", 1.0) > 0 else 0j
            self._source(f"sys:{bid}", f"Система в узле {net.bus(bid).name or bid}", self.idx[bid], 1 / z1, 1 / z1,
                         y0, bid)

    def _add(self, q: str, i: int, j: int, v: complex) -> None:
        r, c, d = self._coo[q]
        r.append(i)
        c.append(j)
        d.append(v)

    def _series(self, q: str, i: int, j: int, ys: complex, t: float) -> None:
        self._add(q, i, i, ys)
        self._add(q, j, j, ys * t * t)
        self._add(q, i, j, -ys * t)
        self._add(q, j, i, -ys * t)

    def _source(self, key, name, k, y1, y2, y0, bus) -> None:
        for q, yy in (("1", y1), ("2", y2), ("0", y0)):
            self._add(q, k, k, yy)
        self.elements.append((key, name, k, None, (y1, y2), y0, 1.0, bus, "source"))

    @property
    def y(self) -> dict[str, sp.csr_matrix]:
        """Разреженные Y последовательностей, csr complex128."""
        n = self._n
        return {q: sp.coo_matrix((np.asarray(d, dtype=np.complex128), (r, c)), shape=(n, n)).tocsr()
                for q, (r, c, d) in self._coo.items()}

    def zcol(self, q: str, k: int) -> np.ndarray:
        """Столбец k матрицы Z = Y⁻¹ последовательности q."""
        key = (q, k)
        if key not in self._zcol:
            if q not in self._lu:
                from ..dynamics.ybus import Factor
                r, c, d = self._coo[q]
                self._lu[q] = Factor(sp.coo_matrix((np.asarray(d, dtype=np.complex128), (r, c)),
                                                   shape=(self._n, self._n)))
            self._zcol[key] = self._lu[q].column(k)
        return self._zcol[key]

    def z(self, q: str) -> list[list[complex]]:
        """Полная Z = Y⁻¹, плотная: дорого на больших схемах, расчёт КЗ её не использует."""
        n = self._n
        cols = [self.zcol(q, k) for k in range(n)]
        return [[complex(cols[j][i]) for j in range(n)] for i in range(n)]

    def fault(self, bus_id: int, kind: str = "3", zf: float | None = None) -> ScResult:
        if kind not in KINDS:
            raise ValueError(f"Неизвестный вид КЗ {kind}")
        s, net = self.s, self.net
        k = self.idx[bus_id]
        b = net.bus(bus_id)
        zb = self._pu(bus_id)
        ib = net.s_base / (math.sqrt(3) * b.u_nom)  # кА
        c = s["c"]
        zf_pu = (s["zf"] if zf is None else zf) / zb
        zc = {q: self.zcol(q, k) for q in "120"}
        z1, z2 = complex(zc["1"][k]), complex(zc["2"][k])
        z0 = complex(zc["0"][k])
        warn = list(self.warnings)
        open0 = abs(z0) > Z_OPEN
        if open0 and kind in ("1", "11"):
            warn.append("Нет заземлённых нейтралей: ток однофазного КЗ равен ёмкостному току, см. замыкание на землю")
        if abs(z1) > Z_OPEN:
            raise ValueError(f"Узел {bus_id} не связан с источниками")
        if kind == "3":
            i1, i2, i0 = c / (z1 + zf_pu), 0j, 0j
        elif kind == "2":
            i1 = c / (z1 + z2 + zf_pu)
            i2, i0 = -i1, 0j
        elif kind == "1":
            i1 = 0j if open0 else c / (z1 + z2 + z0 + 3 * zf_pu)
            i2 = i0 = i1
        else:
            if open0:
                i1 = c / (z1 + z2)
                i2, i0 = -i1, 0j
            else:
                z0f = z0 + 3 * zf_pu
                i1 = c / (z1 + z2 * z0f / (z2 + z0f))
                i2 = -i1 * z0f / (z2 + z0f)
                i0 = -i1 * z2 / (z2 + z0f)
        seq = {"1": i1, "2": i2, "0": i0}
        ph = _phases(i0, i1, i2)
        phases = {p: abs(v) * ib for p, v in zip("abc", ph)}
        ik = {"3": phases["a"], "2": phases["b"], "1": abs(3 * i0) * ib, "11": max(phases["b"], phases["c"])}[kind]
        # ГОСТ Р 52735: Ta = X/(ωR) эквивалентной схемы, Kуд = 1 + e^(-0,01/Ta), iуд = √2·Kуд·Iп0
        zk = z1 if kind in ("3", "2") else z1 + z2 + (0 if open0 else z0)
        w = 2 * math.pi * net.f_nom
        ta = zk.imag / (w * zk.real) if zk.real > 0 else 1.0
        kud = 1 + math.exp(-0.01 / ta) if ta > 0 else 1.0
        tau, t_off = s["tau"], s["t_off"]
        res = ScResult(
            bus=bus_id, kind=kind, u_nom=b.u_nom, ik=ik, i1=abs(i1) * ib, i2=abs(i2) * ib, i3i0=abs(3 * i0) * ib,
            phases=phases, z1=z1 * zb, z2=z2 * zb, z0=None if open0 else z0 * zb, ta=ta, kud=kud,
            ip=math.sqrt(2) * kud * ik, ia_tau=math.sqrt(2) * ik * math.exp(-tau / ta) if ta > 0 else 0.0,
            bk=ik**2 * (t_off + ta), warnings=warn,
        )
        dv = {q: [complex(v) for v in -zc[q] * seq[q]] for q in "120"}
        for key, name, i, j, y1, y0, t, base_bus, mode in self.elements:
            if mode == "source":
                cur = {"1": -y1[0] * dv["1"][i], "2": -y1[1] * dv["2"][i], "0": -y0 * dv["0"][i]}
            else:
                cur = {q: y1 * (dv[q][i] - t * dv[q][j]) for q in "12"}
                cur["0"] = {"series": y0 * (dv["0"][i] - t * dv["0"][j]), "from": y0 * dv["0"][i]}.get(mode, 0j)
            ibb = net.s_base / (math.sqrt(3) * net.bus(base_bus).u_nom)
            pa, pb, pc = (abs(v) * ibb for v in _phases(cur["0"], cur["1"], cur["2"]))
            res.branches.append({
                "key": key, "name": name, "u_nom": net.bus(base_bus).u_nom,
                "i1": abs(cur["1"]) * ibb, "i2": abs(cur["2"]) * ibb, "i3i0": abs(3 * cur["0"]) * ibb,
                "ia": pa, "ib": pb, "ic": pc, "imax": max(pa, pb, pc),
            })
        return res


def _phases(i0: complex, i1: complex, i2: complex) -> tuple[complex, complex, complex]:
    return i0 + i1 + i2, i0 + A * A * i1 + A * i2, i0 + A * i1 + A * A * i2


def short_circuit(net: Network, bus_id: int, kind: str = "3", **settings) -> ScResult:
    """КЗ в одном узле. Для серии расчётов строить ScModel один раз."""
    return ScModel(net, **settings).fault(bus_id, kind)


def _pue_limit(u: float) -> float | None:
    """Допустимый ёмкостный ток без компенсации по ПУЭ 1.2.16, А."""
    for u_max, lim in ((6.6, 30.0), (11.0, 20.0), (22.0, 15.0), (38.5, 10.0)):
        if u <= u_max:
            return lim
    return None


def earth_fault(net: Network, bus_id: int) -> EarthFault:
    """Ёмкостный ток замыкания на землю: Iс = √3·Uном·ΣB0, сеть одного напряжения, связанная ЛЭП без трансформаторов."""
    bd = net.extra.get("sc", {}).get("branches", {})
    area, todo = {bus_id}, [bus_id]
    lines = [br for br in net.branches if br.in_service and br.kind != "trafo"]
    while todo:
        cur = todo.pop()
        for br in lines:
            for a, b in ((br.from_bus, br.to_bus), (br.to_bus, br.from_bus)):
                if a == cur and b not in area:
                    area.add(b)
                    todo.append(b)
    b_total = sum(bd.get(str(br.id), {}).get("b0", br.b) for br in lines if br.from_bus in area)
    u = net.bus(bus_id).u_nom
    ic = math.sqrt(3) * u * b_total * 1e-3
    lim = _pue_limit(u)
    return EarthFault(bus_id, u, ic, b_total, sorted(area), lim, lim is not None and ic > lim)
