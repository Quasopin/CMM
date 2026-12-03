"""Единая модель сети: одни данные для статики и динамики.

Единицы: напряжение кВ, мощность МВт и Мвар, сопротивления Ом,
проводимости мкСм, постоянные времени с, инерция H в с на базе Sном.
"""

from dataclasses import dataclass, field


@dataclass
class Bus:
    id: int
    name: str = ""
    u_nom: float = 110.0
    kind: str = "PQ"  # PQ, PV, SLACK
    u_set: float | None = None  # кВ, для PV и SLACK
    angle_set: float = 0.0  # град, для SLACK
    extra: dict = field(default_factory=dict)  # район, СХН, отметка и другие поля таблиц


@dataclass
class Branch:
    """ЛЭП или трансформатор. Для ЛЭП ratio = 1."""

    id: int
    from_bus: int
    to_bus: int
    r: float
    x: float
    b: float = 0.0
    g: float = 0.0
    ratio: float = 1.0  # Uвн/Uнн для трансформатора
    kind: str = "line"  # line, trafo
    in_service: bool = True
    catalog_ref: str | None = None
    extra: dict = field(default_factory=dict)  # выключатели, Iдоп, период, состояние


@dataclass
class Generator:
    id: int
    bus: int
    p: float
    q_min: float = -9999.0
    q_max: float = 9999.0
    s_nom: float = 100.0
    # динамика, модель классическая или с АРВ
    model: str = "classic"
    xd1: float = 0.3  # переходное xd' о.е.
    h: float = 5.0
    d: float = 0.0
    extra: dict = field(default_factory=dict)  # параметры АРВ, АРЧВ и других моделей
    in_service: bool = True
    catalog_ref: str | None = None


@dataclass
class Load:
    id: int
    bus: int
    p: float
    q: float
    model: str = "const_pq"  # const_pq, const_z, static_char
    extra: dict = field(default_factory=dict)  # коэффициенты статических характеристик
    in_service: bool = True


@dataclass
class Network:
    name: str = ""
    f_nom: float = 50.0
    s_base: float = 100.0
    buses: list[Bus] = field(default_factory=list)
    branches: list[Branch] = field(default_factory=list)
    generators: list[Generator] = field(default_factory=list)
    loads: list[Load] = field(default_factory=list)
    extra: dict = field(default_factory=dict)  # общие данные модели
    # графика схемы: ключ как у заметок, bus:3 → x, y, size, vert; branch:7 → points; gen:2 и load:5 → dx, dy
    layout: dict = field(default_factory=dict)

    def bus(self, bus_id: int) -> Bus:
        return next(b for b in self.buses if b.id == bus_id)
