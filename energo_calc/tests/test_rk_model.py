"""Проверочная схема ЕЭС РК: целостность файлов rk_100, rk_1000, rk_2000 и сходимость режима."""

from pathlib import Path

import pytest

from energo_calc.core.io_json import load_network
from energo_calc.examples.rk import make_rk
from energo_calc.examples.rk_check import CLASSES, ELEMENT_KINDS, check, inventory
from energo_calc.statics.newton import solve_power_flow

EX = Path(__file__).resolve().parents[1] / "examples"


@pytest.mark.parametrize("n", [100, 1000, 2000])
def test_file_is_whole(n):
    net = load_network(EX / f"rk_{n}.ecs.json")
    assert len(net.buses) >= n
    assert check(net) == []
    inv = inventory(net)
    assert all(inv["kinds"][k] for k in ELEMENT_KINDS)
    assert all(u in inv["classes"] for u in CLASSES)


@pytest.mark.parametrize("n", [100, 1000, 2000])
def test_power_flow_converges(n):
    net = load_network(EX / f"rk_{n}.ecs.json")
    res = solve_power_flow(net)
    assert res.converged
    v = [res.buses[b.id].u / b.u_nom for b in net.buses]
    assert 0.9 < min(v) and max(v) < 1.12


def test_generator_matches_file():
    """Файл rk_100 совпадает с генератором: схему не правили вручную без перевыпуска."""
    a, b = make_rk(100), load_network(EX / "rk_100.ecs.json")
    assert [(x.name, x.u_nom, x.kind) for x in a.buses] == [(x.name, x.u_nom, x.kind) for x in b.buses]
    assert [(x.from_bus, x.to_bus, round(x.x, 6)) for x in a.branches] == \
        [(x.from_bus, x.to_bus, round(x.x, 6)) for x in b.branches]
