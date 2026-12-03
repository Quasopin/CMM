"""Исходные данные расчёта потерь ЭЭ в Network.extra["losses"].

Ключи: period_days число суток периода, method "curves" по суточным графикам или "tau" по времени
наибольших потерь, t_max Тнб в ч за год для метода tau без графиков, curves графики узлов,
feeders головные ветви фидеров, weather_hours часы погоды за год для потерь на корону,
leak удельные потери от токов утечки по изоляторам ВЛ, тыс кВт·ч на км в год по классу напряжения,
own_needs расход на собственные нужды ПС по узлам, МВт·ч за период, meter классы точности учёта.
Графики: ключ id узла строкой или "default", значение {"p": 24 коэффициента, "q": 24 коэффициента}
к нагрузке узла из модели. Branch.extra: length длина ВЛ в км, corona_type марка из CORONA,
region и subscheme для отнесения межрайонной ветви. Bus.extra: region район, subscheme подсхема.
"""

import copy

from ..core.model import Network

HOURS = 24
FLAT = [1.0] * HOURS

# Приказ Минэнерго 326, приложение 1, таблица 4: удельные потери мощности на корону, кВт на км,
# по видам погоды: хорошая, сухой снег, влажная, изморозь
CORONA = {
    "750-5×240": (3.9, 15.5, 55.0, 115.0), "750-4×600": (4.6, 17.5, 65.0, 130.0),
    "500-3×400": (2.4, 9.1, 30.2, 79.2), "500-8×300": (0.1, 0.5, 1.5, 4.5),
    "330-2×400": (0.8, 3.3, 11.0, 33.5),
    "220ст-1×300": (0.3, 1.5, 5.4, 16.5), "220ст/2-1×300": (0.3, 1.4, 5.0, 15.4),
    "220жб-1×300": (0.4, 2.0, 8.1, 24.5), "220жб/2-1×300": (0.4, 1.8, 6.7, 20.5),
    "220-3×500": (0.02, 0.05, 0.27, 0.98),
    "154-1×185": (0.12, 0.35, 1.20, 4.20), "154/2-1×185": (0.09, 0.26, 0.87, 3.06),
    "110ст-1×120": (0.013, 0.04, 0.17, 0.69), "110ст/2-1×120": (0.008, 0.025, 0.13, 0.47),
    "110жб-1×120": (0.018, 0.06, 0.30, 1.10), "110жб/2-1×120": (0.01, 0.035, 0.17, 0.61),
}
WEATHER = ("good", "snow", "wet", "frost")
WEATHER_NAMES = {"good": "Хорошая", "snow": "Сухой снег", "wet": "Влажная", "frost": "Изморозь"}

DEFAULTS = {
    "period_days": 365,
    "method": "curves",
    "t_max": 5000.0,
    "curves": {},
    "feeders": {},
    "weather_hours": {"good": 8760.0, "snow": 0.0, "wet": 0.0, "frost": 0.0},
    "leak": {},
    "own_needs": {},
    "meter": {"tt": 0.5, "tn": 0.5, "line": 0.25, "meter": 1.0},
}


def settings(net: Network) -> dict:
    """Настройки потерь из модели, недостающие ключи дополняются значениями по умолчанию и пишутся в модель."""
    s = net.extra.setdefault("losses", {})
    for k, v in DEFAULTS.items():
        s.setdefault(k, copy.deepcopy(v))
    return s


def bus_curve(net: Network, bus_id: int) -> tuple[list[float], list[float]]:
    """Суточный график узла: свой, иначе общий default, иначе ровный."""
    curves = settings(net)["curves"]
    c = curves.get(str(bus_id)) or curves.get("default") or {}
    p = list(c.get("p") or FLAT)
    q = list(c.get("q") or p)
    if len(p) != HOURS or len(q) != HOURS:
        raise ValueError(f"График узла {bus_id} должен иметь {HOURS} значения")
    return p, q


def set_bus_curve(net: Network, bus_id: int | str, p: list[float], q: list[float] | None = None) -> None:
    settings(net)["curves"][str(bus_id)] = {"p": list(p), "q": list(q if q is not None else p)}


def tau_hours(t_max: float) -> float:
    """Время наибольших потерь за год по эмпирической формуле: τ = (0,124 + Тнб/10⁴)²·8760."""
    return (0.124 + t_max / 1e4) ** 2 * 8760.0


def meter_delta(m: dict) -> float:
    """Предельная относительная погрешность измерительного комплекса, %: δ = 1,1·√(δтт² + δтн² + δл² + δсч²)."""
    return 1.1 * sum(float(m.get(k, 0.0)) ** 2 for k in ("tt", "tn", "line", "meter")) ** 0.5
