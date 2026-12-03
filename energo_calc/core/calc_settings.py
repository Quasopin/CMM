"""Параметры расчётов в Network.extra["calc"], сохраняются в файле проекта вместе с сетью.

Разделы:
- pf установившийся режим: method метод, max_iter максимальное число итераций, tol точность по небалансу
  мощности в о.е. на базе net.s_base, start начальное приближение, max_switch предел переводов PV-узлов в PQ,
  step_limit предельное приращение модуля в о.е. и угла в рад за итерацию для метода с ограничением шага;
- weighting утяжеление: step начальный шаг параметра утяжеления, max_halvings предел делений шага,
  safety_steps предел числа шагов, если в окне утяжеления задан ноль;
- dynamics динамика: dt шаг интегрирования, с, t_end время расчёта, с.
Расчёты читают значения через params и сеть не меняют; окно параметров пишет через settings.
"""

import copy

from .model import Network

METHODS = {"newton": "Ньютон–Рафсон", "newton_limited": "Ньютон–Рафсон с ограничением шага"}
STARTS = {"flat": "Плоский старт", "previous": "По предыдущему расчёту"}

DEFAULTS = {
    "pf": {"method": "newton", "max_iter": 30, "tol": 1e-6, "start": "flat", "max_switch": 10, "step_limit": 0.3},
    "weighting": {"step": 1.0, "max_halvings": 10, "safety_steps": 1000},
    "dynamics": {"dt": 0.01, "t_end": 5.0},
}


def settings(net: Network) -> dict:
    """Параметры из модели, недостающие ключи дополняются значениями по умолчанию и пишутся в модель."""
    s = net.extra.setdefault("calc", {})
    for sec, vals in DEFAULTS.items():
        d = s.setdefault(sec, {})
        for k, v in vals.items():
            d.setdefault(k, copy.deepcopy(v))
    return s


def params(net: Network | None, section: str) -> dict:
    """Копия раздела с значениями по умолчанию для отсутствующих ключей. Модель не меняется."""
    out = dict(DEFAULTS[section])
    if net is not None:
        out.update((net.extra.get("calc") or {}).get(section) or {})
    return out
