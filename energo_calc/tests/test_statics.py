"""Статика на схеме IEEE 9 узлов, эталон Андерсон–Фуад."""

import unittest

from energo_calc.core import Branch, Bus, Generator, Load, Network
from energo_calc.statics import slack_p, solve_power_flow

ZB = 230.0 ** 2 / 100.0  # Ом на 230 кВ и 100 МВА


def ieee9() -> Network:
    gen_kv = {1: 16.5, 2: 18.0, 3: 13.8}
    buses = [Bus(1, u_nom=16.5, kind="SLACK", u_set=1.04 * 16.5),
             Bus(2, u_nom=18.0, kind="PV", u_set=1.025 * 18.0),
             Bus(3, u_nom=13.8, kind="PV", u_set=1.025 * 13.8)]
    buses += [Bus(i, u_nom=230.0) for i in range(4, 10)]
    lines = [(4, 5, 0.010, 0.085, 0.176), (5, 7, 0.032, 0.161, 0.306), (4, 6, 0.017, 0.092, 0.158),
             (6, 9, 0.039, 0.170, 0.358), (7, 8, 0.0085, 0.072, 0.149), (8, 9, 0.0119, 0.1008, 0.209)]
    branches = [Branch(k + 1, f, t, r * ZB, x * ZB, b=b / ZB * 1e6) for k, (f, t, r, x, b) in enumerate(lines)]
    # трансформаторы: начало на стороне 230 кВ, сопротивление приведено к 230 кВ
    for k, (hv, lv, x) in enumerate([(4, 1, 0.0576), (7, 2, 0.0625), (9, 3, 0.0586)]):
        branches.append(Branch(10 + k, hv, lv, 0.0, x * ZB, ratio=230.0 / gen_kv[lv], kind="trafo"))
    gens = [Generator(1, 1, 0.0), Generator(2, 2, 163.0), Generator(3, 3, 85.0)]
    loads = [Load(1, 5, 125.0, 50.0), Load(2, 6, 90.0, 30.0), Load(3, 8, 100.0, 35.0)]
    return Network("IEEE 9", buses=buses, branches=branches, generators=gens, loads=loads)


# узел: (U о.е., угол град)
REF = {1: (1.04, 0.0), 2: (1.025, 9.280), 3: (1.025, 4.665), 4: (1.0258, -2.217), 5: (0.9956, -3.989),
       6: (1.0127, -3.687), 7: (1.0258, 3.720), 8: (1.0159, 0.728), 9: (1.0324, 1.967)}


class TestIEEE9(unittest.TestCase):
    def setUp(self):
        self.net = ieee9()
        self.res = solve_power_flow(self.net)

    def test_voltages(self):
        self.assertTrue(self.res.converged)
        self.assertLessEqual(self.res.iterations, 6)
        for bid, (u, a) in REF.items():
            st = self.res.buses[bid]
            self.assertAlmostEqual(st.u / self.net.bus(bid).u_nom, u, delta=2e-4, msg=f"U{bid}")
            self.assertAlmostEqual(st.angle, a, delta=2e-3, msg=f"угол {bid}")

    def test_powers(self):
        self.assertAlmostEqual(slack_p(self.net, self.res), 71.64, delta=0.01)
        for gid, q in {1: 27.05, 2: 6.65, 3: -10.86}.items():
            self.assertAlmostEqual(self.res.gen_q[gid], q, delta=0.01)
        self.assertAlmostEqual(self.res.losses.real, 4.64, delta=0.01)
        s_f, s_t = self.res.branch_flows[10]  # трансформатор 4-1
        self.assertAlmostEqual(s_t.real, 71.64, delta=0.01)  # мощность, втекающая в ветвь с конца

    def test_network_unchanged(self):
        self.assertEqual(self.net.bus(2).kind, "PV")
        self.assertEqual(ieee9(), self.net)

    def test_q_limit_switches_pv(self):
        self.net.generators[1].q_max = 0.0
        res = solve_power_flow(self.net)
        self.assertTrue(res.converged)
        self.assertAlmostEqual(res.gen_q[2], 0.0, delta=1e-3)
        self.assertLess(res.buses[2].u / 18.0, 1.025)


if __name__ == "__main__":
    unittest.main()


class TrafoNoLoadTest(unittest.TestCase):
    """ТДН-16000/110 на холостом ходу потребляет ΔPх и ΔQх = Iх·Sном/100, ручной расчёт."""

    def test_no_load_losses(self):
        from energo_calc.db import trafo_rxgb
        t = trafo_rxgb({"s_nom": 16, "u_hv": 115, "u_lv": 11, "pk": 85, "uk": 10.5, "px": 19, "ix": 0.7})
        net = Network(name="тр")
        net.buses = [Bus(1, u_nom=110, kind="SLACK", u_set=115), Bus(2, u_nom=10)]
        net.branches = [Branch(1, 1, 2, t["r"], t["x"], g=t["g"], b=t["b"], ratio=t["ratio"], kind="trafo")]
        s_f, _ = solve_power_flow(net).branch_flows[1]
        self.assertAlmostEqual(s_f.real, 0.019, places=5)
        self.assertAlmostEqual(s_f.imag, 0.112, places=5)
