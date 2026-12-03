"""Ручной пример: система 1000 МВА чисто индуктивная, ЛЭП 110 кВ R = 2 Ом, X = 20 Ом, X0 = 60 Ом."""

import math
import unittest

from energo_calc.core import Branch, Bus, Network
from energo_calc.shortcircuit import ScModel, earth_fault, sc_data, short_circuit, thermal_ok

C, U = 1.1, 110.0
ZS = complex(0, C * U**2 / 1000)  # 13,31 Ом


def net():
    n = Network(buses=[Bus(1, "А", U, "SLACK", u_set=U), Bus(2, "Б", U), Bus(3, "В", 10.0)],
                branches=[Branch(1, 1, 2, 2.0, 20.0), Branch(2, 2, 3, 0.5, 40.0, kind="trafo", ratio=110 / 10)])
    d = sc_data(n)
    d["systems"]["1"] = {"sk": 1000.0, "x_r": 1e9}
    d["branches"]["1"] = {"x0": 60.0}
    return n


class ShortCircuitTest(unittest.TestCase):
    def test_three_phase(self):
        r = short_circuit(net(), 2, "3")
        z1 = ZS + complex(2, 20)
        ik = C * U / math.sqrt(3) / abs(z1)
        self.assertAlmostEqual(r.ik, ik, 3)
        self.assertAlmostEqual(r.ik, 2.0935, 3)
        ta = z1.imag / (2 * math.pi * 50 * z1.real)
        self.assertAlmostEqual(r.ta, ta, 4)
        self.assertAlmostEqual(r.ip, math.sqrt(2) * (1 + math.exp(-0.01 / ta)) * ik, 3)
        self.assertAlmostEqual(r.bk, ik**2 * (0.2 + ta), 3)
        line = next(b for b in r.branches if b["key"] == "branch:1")
        self.assertAlmostEqual(line["imax"], ik, 3)

    def test_two_phase(self):
        m = ScModel(net())
        self.assertAlmostEqual(m.fault(2, "2").ik, math.sqrt(3) / 2 * m.fault(2, "3").ik, 4)

    def test_single_phase(self):
        r = short_circuit(net(), 2, "1")
        # нулевая последовательность: система и ЛЭП параллельно с заземлённой обмоткой YN трансформатора
        z0 = 1 / (1 / (ZS + complex(2, 60)) + 1 / complex(0.5, 40))
        z1 = ZS + complex(2, 20)
        ik = math.sqrt(3) * C * U / abs(2 * z1 + z0)
        self.assertAlmostEqual(r.ik, ik, 3)
        self.assertAlmostEqual(r.z0.imag, z0.imag, 3)

    def test_two_phase_ground_and_isolated(self):
        r = short_circuit(net(), 2, "11")
        self.assertGreater(r.i3i0, 0)
        r = short_circuit(net(), 3, "1")
        self.assertIsNone(r.z0)
        self.assertAlmostEqual(r.ik, 0.0, 6)
        self.assertTrue(r.warnings)

    def test_earth_fault(self):
        n = Network(buses=[Bus(1, u_nom=10.0), Bus(2, u_nom=10.0), Bus(3, u_nom=110.0)],
                    branches=[Branch(1, 1, 2, 1, 1, b=100.0), Branch(2, 3, 1, 1, 1, kind="trafo")])
        e = earth_fault(n, 2)
        self.assertAlmostEqual(e.ic, math.sqrt(3) * 10 * 100e-3, 6)
        self.assertEqual(e.buses, [1, 2])
        self.assertFalse(e.need_compensation)

    def test_thermal(self):
        self.assertTrue(thermal_ok(400, 20, 1))
        self.assertFalse(thermal_ok(401, 20, 1))


if __name__ == "__main__":
    unittest.main()
