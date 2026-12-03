"""Динамика: машина на шинах бесконечной мощности по заданному режиму и IEEE 9 по режиму из statics."""

import copy
import math
import unittest

from energo_calc.core import Branch, Bus, BusState, Event, Generator, Network, PowerFlowResult
from energo_calc.dynamics import init_state, simulate
from energo_calc.tests.test_statics import ieee9


def smib():
    """Машина 100 МВт через линию x = 0,5 о.е. на шины с H очень большой, режим задан заранее."""
    zb = 110.0**2 / 100.0
    net = Network("SMIB", buses=[Bus(1, kind="PV", u_set=110.0), Bus(2, kind="SLACK", u_set=110.0)],
                  branches=[Branch(1, 1, 2, 0.0, 0.25 * zb), Branch(2, 1, 2, 0.0, 0.25 * zb)],
                  generators=[Generator(1, 1, 100.0, xd1=0.3, h=5.0), Generator(2, 2, -100.0, xd1=1e-3, h=1e6)])
    ang = math.degrees(math.asin(1.0 * 0.125))  # P·x / (U1·U2), две параллельные линии x = 0,125
    pf = PowerFlowResult(True, 1, buses={1: BusState(110.0, ang), 2: BusState(110.0, 0.0)})
    return net, pf


class TestSMIB(unittest.TestCase):
    def setUp(self):
        self.net, self.pf = smib()

    def test_init(self):
        st = init_state(self.net, self.pf)
        self.assertAlmostEqual(st["pm"][1], 1.0, places=6)
        self.assertAlmostEqual(st["pm"][2], -1.0, places=6)

    def test_flat_without_events(self):
        res = simulate(self.net, self.pf, [], t_end=1.0)
        d = res.series["gen:1:delta"]
        self.assertLess(max(d) - min(d), 1e-6)
        self.assertTrue(res.stable)
        self.assertAlmostEqual(res.series["bus:1:u"][-1], 110.0, places=4)

    def test_keys_and_network_unchanged(self):
        before = copy.deepcopy(self.net)
        res = simulate(self.net, self.pf, [Event(0.1, "trip_branch", 2)], t_end=0.5)
        self.assertEqual(self.net, before)
        for k in ("gen:1:delta", "gen:1:omega", "gen:1:slip", "gen:1:pe", "bus:2:u"):
            self.assertEqual(len(res.series[k]), len(res.t))

    def test_fault_clearing(self):
        ok = simulate(self.net, self.pf, [Event(0.1, "short_circuit", 1), Event(0.15, "clear_short", 1)], 3.0)
        bad = simulate(self.net, self.pf, [Event(0.1, "short_circuit", 1), Event(0.6, "clear_short", 1)], 3.0)
        self.assertTrue(ok.stable)
        self.assertFalse(bad.stable)
        i = ok.t.index(0.1) + 1  # точка сразу после КЗ
        self.assertLess(ok.series["bus:1:u"][i], 1.0)

    def test_rk4_convergence(self):
        ev = [Event(0.0, "trip_branch", 2)]
        a = simulate(self.net, self.pf, ev, 1.0, dt=0.01).series["gen:1:delta"][-1]
        b = simulate(self.net, self.pf, ev, 1.0, dt=0.005).series["gen:1:delta"][-1]
        self.assertAlmostEqual(a, b, places=3)


class TestIEEE9(unittest.TestCase):
    """Андерсон–Фуад, пример 2.6: КЗ у узла 7, отключение линии 5–7."""

    def setUp(self):
        from energo_calc.statics import solve_power_flow

        self.net = ieee9()
        for g, (x, h) in zip(self.net.generators, [(0.0608, 23.64), (0.1198, 6.4), (0.1813, 3.01)]):
            g.s_nom, g.xd1, g.h = 100.0, x, h
        self.pf = solve_power_flow(self.net)

    def test_init_emf(self):
        st = init_state(self.net, self.pf)
        ref = {1: (1.0566, 2.2717), 2: (1.0502, 19.7315), 3: (1.0170, 13.1752)}
        for gid, (e, d) in ref.items():
            self.assertAlmostEqual(st["e"][gid], e, places=3)
            self.assertAlmostEqual(math.degrees(st["delta"][gid]), d, delta=0.05)

    def test_stability(self):
        def run(t_cl):
            ev = [Event(0.0, "short_circuit", 7), Event(t_cl, "clear_short", 7), Event(t_cl, "trip_branch", 2)]
            return simulate(self.net, self.pf, ev, t_end=2.0)

        ok = run(0.083)
        self.assertTrue(ok.stable)
        d21 = [a - b for a, b in zip(ok.series["gen:2:delta"], ok.series["gen:1:delta"])]
        self.assertTrue(60 < max(d21) < 90)  # первый размах около 70 градусов
        self.assertFalse(run(0.35).stable)


if __name__ == "__main__":
    unittest.main()


class TestSystemSlack(unittest.TestCase):
    """Сеть 110 кВ: система в балансирующем узле без генератора, станция через ЛЭП. Режим статики сразу в динамику."""

    def net(self):
        from energo_calc.core import Load
        return Network("ЦП и станция", buses=[Bus(1, "ЦП", 110, "SLACK", u_set=110), Bus(2, "ТЭЦ", 110, "PV", u_set=115)],
                       branches=[Branch(1, 1, 2, 0.0, 40.0)],
                       generators=[Generator(1, 2, 80.0, s_nom=100.0, xd1=0.3, h=4.0)],
                       loads=[Load(1, 1, 20.0, 10.0)])

    def test_flat_start(self):
        from energo_calc.statics import solve_power_flow
        net = self.net()
        res = simulate(net, solve_power_flow(net), [], t_end=2.0, dt=0.01)
        d = res.series["gen:1:delta"]
        self.assertLess(max(d) - min(d), 1e-3)
        self.assertNotIn("gen:-1:delta", res.series)
        self.assertEqual(len(net.generators), 1)  # исходная сеть не меняется

    def test_long_fault_unstable(self):
        from energo_calc.statics import solve_power_flow
        net = self.net()
        ev = [Event(0.1, "short_circuit", 2, {}), Event(1.0, "clear_short", 2, {})]
        self.assertFalse(simulate(net, solve_power_flow(net), ev, t_end=3.0, dt=0.01).stable)
