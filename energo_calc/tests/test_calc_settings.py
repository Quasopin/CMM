"""Параметры расчётов: итерации и точность статики, шаг утяжеления, шаг и время динамики из модели."""

import unittest

from energo_calc.core.calc_settings import DEFAULTS, params, settings
from energo_calc.core.io_json import network_from_dict, network_to_dict
from energo_calc.dynamics import simulate
from energo_calc.statics import Action, WeightingSettings, run_weighting, solve_power_flow
from energo_calc.tests.test_statics import ieee9


class TestCalcSettings(unittest.TestCase):
    def setUp(self):
        self.net = ieee9()

    def test_defaults_do_not_touch_model(self):
        self.assertEqual(params(self.net, "pf"), DEFAULTS["pf"])
        solve_power_flow(self.net)
        self.assertNotIn("calc", self.net.extra)

    def test_saved_in_project(self):
        settings(self.net)["pf"]["max_iter"] = 7
        net2 = network_from_dict(network_to_dict(self.net))
        self.assertEqual(params(net2, "pf")["max_iter"], 7)

    def test_max_iter_and_tol(self):
        settings(self.net)["pf"]["max_iter"] = 1
        self.assertFalse(solve_power_flow(self.net).converged)
        settings(self.net)["pf"].update(max_iter=30, tol=1e-3)
        loose = solve_power_flow(self.net)
        settings(self.net)["pf"]["tol"] = 1e-9
        tight = solve_power_flow(self.net)
        self.assertTrue(loose.converged and tight.converged)
        self.assertLess(loose.iterations, tight.iterations)

    def test_method_and_previous_start(self):
        base = solve_power_flow(self.net)
        settings(self.net)["pf"].update(method="newton_limited", step_limit=0.05)
        lim = solve_power_flow(self.net)
        self.assertTrue(lim.converged)
        self.assertAlmostEqual(lim.buses[5].u, base.buses[5].u, places=4)
        settings(self.net)["pf"].update(method="newton", start="previous")
        warm = solve_power_flow(self.net, prev=base)
        self.assertTrue(warm.converged)
        self.assertLess(warm.iterations, base.iterations)
        settings(self.net)["pf"]["method"] = "bad"
        with self.assertRaises(ValueError):
            solve_power_flow(self.net)

    def test_weighting_step_and_halvings(self):
        settings(self.net)["weighting"].update(step=0.5)
        res = run_weighting(self.net, [Action(5, dp_load=10.0)], WeightingSettings(max_steps=2))
        self.assertAlmostEqual(res.k, 1.0)
        settings(self.net)["weighting"].update(step=1.0, max_halvings=2)
        res = run_weighting(self.net, [Action(5, dp_load=50.0, dq_load=20.0)])
        self.assertIn("после 2 делений", res.stop_reason)

    def test_dynamics_time(self):
        pf = solve_power_flow(self.net)
        settings(self.net)["dynamics"].update(t_end=0.5, dt=0.05)
        res = simulate(self.net, pf, [])
        self.assertAlmostEqual(res.t[-1], 0.5)
        self.assertEqual(len(res.t), 11)



try:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
except ImportError:  # нет PySide6
    QApplication = None


@unittest.skipIf(QApplication is None, "нет PySide6")
class TestCalcSettingsUi(unittest.TestCase):
    def test_menu_window_writes_model(self):
        import tempfile
        from pathlib import Path

        from energo_calc.ui.shell import App, MainWindow
        QApplication.instance() or QApplication([])
        app = App(Path(tempfile.mkdtemp()) / "t.db")
        win = MainWindow(app)
        win.load_blocks()
        try:
            self.assertNotIn("tools", win.block_errors, win.block_errors.get("tools"))
            app.set_network(ieee9())
            app._actions["calc.pf_settings"].trigger()
            w = app.show_window("calc_settings").widget()
            w.max_iter.setValue(12)
            w.start.setCurrentIndex(w.start.findData("previous"))
            self.assertEqual(params(app.network, "pf")["max_iter"], 12)
            self.assertEqual(params(app.network, "pf")["start"], "previous")
            self.assertTrue(app.modified)
            app._actions["calc.dyn_settings"].trigger()
            self.assertEqual(w.tabs.currentIndex(), 2)
            w.reset_defaults()
            self.assertEqual(params(app.network, "pf"), DEFAULTS["pf"])
        finally:
            app.database.close()
            win.deleteLater()


if __name__ == "__main__":
    unittest.main()
