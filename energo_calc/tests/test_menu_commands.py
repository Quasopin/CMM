"""Пункты меню, доделанные в блоке ui.commands: логика без Qt и то, что ни один пункт не остался заглушкой."""

import os
import tempfile
import unittest
from pathlib import Path

from energo_calc.core.model import Branch, Bus, Load, Network

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def feeder_net() -> Network:
    """Шины 10 кВ, линия, ТП 10/0,4 кВ 0,4 МВА и ТП 0,63 МВА."""
    net = Network(buses=[Bus(1, u_nom=10, kind="SLACK", u_set=10.5), Bus(2, u_nom=10), Bus(3, u_nom=0.4),
                         Bus(4, u_nom=10), Bus(5, u_nom=0.4)])
    net.branches = [Branch(1, 1, 2, 0.5, 0.4), Branch(2, 2, 3, 0.01, 0.06, ratio=25, kind="trafo", extra={"s_nom": 0.4}),
                    Branch(3, 2, 4, 0.3, 0.2), Branch(4, 4, 5, 0.005, 0.04, ratio=25, kind="trafo",
                                                         extra={"s_nom": 0.63})]
    net.loads = [Load(1, 3, 0.2, 0.1), Load(2, 5, 0.3, 0.15)]
    return net


class FeederDailyTest(unittest.TestCase):
    def test_umin_umax_by_curve(self):
        from energo_calc.losses.settings import set_bus_curve
        from energo_calc.statics.feeder_daily import feeder_daily
        net = feeder_net()
        curve = [0.5] * 12 + [1.0] * 12
        set_bus_curve(net, 1, curve)
        res = feeder_daily(net, 1, 10.5, 0.6, 0.3)
        self.assertEqual({r.bus for r in res.buses}, {2, 3, 4, 5})
        r5 = next(r for r in res.buses if r.bus == 5)
        self.assertLess(r5.u_min, r5.u_max)
        self.assertGreater(r5.h_min, 12)  # наименьшее напряжение в часы наибольшей нагрузки
        self.assertLessEqual(r5.h_max, 12)
        self.assertGreater(res.dp_hours[20], res.dp_hours[2])

    def test_kt(self):
        from energo_calc.statics.feeder_daily import apply_kt, determine_kt
        net = feeder_net()
        res = determine_kt(net, 1, 10.5, 0.6, 0.3)
        self.assertAlmostEqual(res.s_nom, 1.03)
        self.assertTrue(0.62 < res.kt < 0.6516, res.kt)  # 0,6 МВт минус потери на 1,03·0,894
        apply_kt(net, res)
        self.assertAlmostEqual(net.loads[0].p, res.kt * 0.4 * res.cos)
        self.assertEqual(net.loads[1].bus, 5)


class ModelOpsTest(unittest.TestCase):
    def test_check_renumber_compare(self):
        import copy
        from energo_calc.ui.commands import model_ops
        net = feeder_net()
        net.layout["bus:3"] = {"x": 1, "y": 2}
        self.assertFalse([p for p in model_ops.check_model(net) if p[0] == "ошибка"])
        old = copy.deepcopy(net)
        mapping = model_ops.renumber(net, start=10, step=10, by="voltage")
        self.assertEqual(net.layout[f"bus:{mapping[3]}"], {"x": 1, "y": 2})
        self.assertEqual({b.id for b in net.buses}, {10, 20, 30, 40, 50})
        self.assertTrue(all(br.from_bus in mapping.values() for br in net.branches))
        self.assertTrue(model_ops.compare(old, net).rows)
        net.buses.append(Bus(99))
        self.assertTrue(any("99" in p[2] for p in model_ops.check_model(net)))

    def test_area_results(self):
        from energo_calc.statics import solve_power_flow
        from energo_calc.ui.commands import model_ops
        net = feeder_net()
        for b in net.buses:
            b.extra["region"] = "А" if b.id < 4 else "Б"
        pf = solve_power_flow(net)
        flows = model_ops.area_flows(net, pf)
        self.assertEqual(len(flows.rows), 1)
        self.assertAlmostEqual(flows.rows[0][3], pf.branch_flows[3][0].real)
        lt = model_ops.losses_structure(net, pf)
        total = next(r for r in lt.rows if r[1] == "Всего")
        self.assertAlmostEqual(total[2], pf.losses.real, places=6)
        self.assertEqual(len(model_ops.area_levels(net, pf).rows), 4)


try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None


@unittest.skipIf(QApplication is None, "нет PySide6")
class NoStubsTest(unittest.TestCase):
    def test_every_menu_item_has_handler(self):
        from energo_calc.ui.shell import App, MainWindow
        QApplication.instance() or QApplication([])
        app = App(Path(tempfile.mkdtemp()) / "t.db")
        win = MainWindow(app)
        win.load_blocks()
        self.assertFalse(win.block_errors, win.block_errors)
        missing = [k for k, a in app._actions.items() if not app.has_handler(k) and not k.startswith("svc.theme")]
        self.assertEqual(missing, [])
        app.database.close()
        win.deleteLater()


if __name__ == "__main__":
    unittest.main()
