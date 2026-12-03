"""Фидер 10 кВ: дерево, кольцо, режим по отпуску."""

import unittest

from energo_calc.core import Branch, Bus, Load, Network
from energo_calc.statics import FeederRingError, feeder_regime, feeder_summary, feeder_tree


def feeder_net() -> Network:
    buses = [Bus(1, u_nom=10, kind="SLACK", u_set=10.5), Bus(2, u_nom=10), Bus(3, u_nom=10), Bus(4, u_nom=0.4),
             Bus(5, u_nom=10)]
    branches = [Branch(1, 1, 2, 1.2, 0.8), Branch(2, 2, 3, 0.6, 0.4), Branch(3, 3, 4, 5.5, 22.0, g=8.0, b=50.0,
                ratio=25.0, kind="trafo"), Branch(4, 2, 5, 0.9, 0.6)]
    loads = [Load(1, 4, 0.3, 0.1), Load(2, 5, 0.6, 0.2)]
    return Network("Фидер", buses=buses, branches=branches, loads=loads)


class TestFeeders(unittest.TestCase):
    def test_tree(self):
        net = feeder_net()
        el = feeder_tree(net, 1)
        self.assertEqual({e.branch.id for e in el}, {1, 2, 3, 4})
        s = feeder_summary(el, {1: {"length": 2.0}, 4: {"length": 1.5, "cable": True}, 3: {"s_nom": 0.4}})
        self.assertEqual((s["n_trafo"], s["l_overhead"], s["l_cable"], s["s_trafo"]), (1, 2.0, 1.5, 0.4))

    def test_ring(self):
        net = feeder_net()
        net.branches.append(Branch(5, 3, 5, 1.0, 1.0))
        with self.assertRaises(FeederRingError):
            feeder_tree(net, 1)

    def test_regime(self):
        res = feeder_regime(feeder_net(), 1, 10.5, 1.0, 0.35)
        head = res.elements[0]
        self.assertAlmostEqual(head.p, 1.0, places=6)
        self.assertAlmostEqual(head.q, 0.35, places=6)
        self.assertGreater(res.dp_var, 0)
        self.assertGreater(res.dp_const, 0)
        self.assertLess(res.u_bus[3], 10.5)
        self.assertTrue(0.36 < res.u_bus[4] < 0.42)
        self.assertIsNone(res.shortage)

    def test_shortage(self):
        res = feeder_regime(feeder_net(), 1, 10.5, 0.0001, 0.35)
        self.assertIsNotNone(res.shortage)


if __name__ == "__main__":
    unittest.main()
