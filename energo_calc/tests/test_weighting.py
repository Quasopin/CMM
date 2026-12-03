"""Утяжеление режима на схеме IEEE 9."""

import unittest

from energo_calc.statics import Action, WeightingSettings, action_from_dp, run_weighting, validate_actions
from energo_calc.tests.test_statics import ieee9


class TestWeighting(unittest.TestCase):
    def setUp(self):
        self.net = ieee9()

    def test_limit_by_divergence(self):
        before = self.net.loads[0].p
        res = run_weighting(self.net, [Action(5, dp_load=50.0, dq_load=20.0)])
        self.assertIn("не сходится", res.stop_reason)
        self.assertTrue(res.result.converged)
        self.assertGreater(res.k, 2)
        self.assertEqual(self.net.loads[0].p, before)  # исходная сеть не меняется
        self.assertAlmostEqual(res.limit_network.loads[0].p, before + 50.0 * res.k, places=6)

    def test_max_steps_and_trajectory(self):
        s = WeightingSettings(max_steps=3, trajectory=True)
        res = run_weighting(self.net, [Action(5, dp_load=10.0)], s, ctrl_buses=[5], ctrl_branches=[2])
        self.assertEqual(res.steps, 3)
        self.assertEqual(len(res.trajectory), 4)
        u = [t["buses"][5]["u"] for t in res.trajectory]
        self.assertTrue(all(a > b for a, b in zip(u, u[1:])))
        self.assertAlmostEqual(res.trajectory[-1]["buses"][5]["p_load"], 155.0)

    def test_voltage_stop(self):
        res = run_weighting(self.net, [Action(5, dp_load=20.0)], WeightingSettings(u_min=0.95))
        self.assertIn("ниже критического", res.stop_reason)

    def test_current_limit(self):
        s = WeightingSettings(check_current=True)
        res = run_weighting(self.net, [Action(5, dp_load=20.0)], s, i_dop={1: 300.0})
        self.assertIn("Ток", res.stop_reason)
        from energo_calc.statics.weighting import _current
        self.assertLessEqual(_current(res.limit_network, res.result, 1), 300.0)

    def test_validation(self):
        self.assertTrue(validate_actions(self.net, [Action(5, du=1.0)]))
        self.assertTrue(validate_actions(self.net, [Action(2, ddelta=1.0)]))
        self.assertFalse(validate_actions(self.net, [Action(2, du=0.5), Action(1, ddelta=1.0)]))
        self.assertAlmostEqual(action_from_dp(5, 10.0, 0.4).dq_load, 4.0)

    def test_voltage_weighting(self):
        res = run_weighting(self.net, [Action(2, du=0.5)], WeightingSettings(max_steps=2))
        self.assertAlmostEqual(res.limit_network.bus(2).u_set, 1.025 * 18.0 - 1.0)


if __name__ == "__main__":
    unittest.main()
