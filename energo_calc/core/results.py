"""Результаты расчётов и события. Статика отдаёт PowerFlowResult, динамика берёт его как начальное состояние."""

from dataclasses import dataclass, field


@dataclass
class BusState:
    u: float  # кВ
    angle: float  # град


@dataclass
class PowerFlowResult:
    converged: bool
    iterations: int
    buses: dict[int, BusState] = field(default_factory=dict)
    branch_flows: dict[int, tuple[complex, complex]] = field(default_factory=dict)  # S начала и конца, МВА
    gen_q: dict[int, float] = field(default_factory=dict)  # Мвар
    losses: complex = 0j


@dataclass
class Event:
    """Возмущение в динамике. kind: short_circuit, clear_short, trip_branch, trip_gen, load_step."""

    t: float
    kind: str
    target: int
    params: dict = field(default_factory=dict)


@dataclass
class DynamicResult:
    t: list[float] = field(default_factory=list)
    series: dict[str, list[float]] = field(default_factory=dict)  # ключ вида gen:1:delta, bus:3:u
    stable: bool | None = None
