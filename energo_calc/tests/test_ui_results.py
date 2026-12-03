"""Таблицы результатов, экспорт, сценарий динамики и смоук окон в режиме offscreen."""

import os
import tempfile
import unittest
from pathlib import Path

from energo_calc.statics import solve_power_flow
from energo_calc.dynamics import simulate
from energo_calc.tests.test_statics import ieee9
from energo_calc.ui.results import export, tables
from energo_calc.ui.results.scenario import default_scenario, summary


class TestTables(unittest.TestCase):
    def setUp(self):
        self.net = ieee9()
        self.pf = solve_power_flow(self.net)

    def test_nodes_and_branches(self):
        n = tables.node_table(self.net, self.pf)
        self.assertEqual(len(n.rows), len(self.net.buses))
        b = tables.branch_table(self.net, self.pf)
        self.assertEqual(len(b.rows), len(self.net.branches))
        dp = sum(r[9] for r in b.rows if r[9] is not None) + sum(r[12] for r in b.rows if r[12] is not None)
        self.assertIsNone(b.rows[0][17])  # Iдоп не задан, Кз пусто
        self.assertAlmostEqual(dp, self.pf.losses.real, places=6)

    def test_balance_closes(self):
        total = tables.balance_table(self.net, self.pf).rows[0]
        self.assertEqual(total[0], "Сумма")
        self.assertAlmostEqual(total[10], 0.0, places=3)  # Pнб по сети
        self.assertAlmostEqual(total[11], 0.0, places=3)  # Qнб по сети

    def test_regions_and_load_factor(self):
        for b in self.net.buses:
            b.extra["region"] = "Север" if b.id <= 4 else "Юг"
        br = self.net.branches[0]
        br.extra["i_dop"] = 1000.0
        pf = solve_power_flow(self.net)
        t = tables.balance_table(self.net, pf)
        self.assertEqual([r[0] for r in t.rows], ["Сумма", "Север", "Юг"])
        for i in range(1, 12):
            self.assertAlmostEqual(t.rows[0][i], t.rows[1][i] + t.rows[2][i], places=6)
        self.assertAlmostEqual(t.rows[0][10], 0.0, places=3)
        row = tables.branch_table(self.net, pf).rows[0]
        s_f = pf.branch_flows[br.id][0]
        u = self.net.bus(br.from_bus).u_nom
        self.assertAlmostEqual(row[17], abs(s_f) / (3 ** 0.5 * u), places=6)

    def test_node_branches_balance(self):
        for bus in self.net.buses:
            t = tables.node_branches_table(self.net, self.pf, bus.id)
            ld = tables.bus_loads(self.net, self.pf, bus.id)
            self.assertAlmostEqual(sum(r[3] for r in t.rows), ld.real, places=3)

    def test_export(self):
        with tempfile.TemporaryDirectory() as d:
            export.table_to_csv(tables.node_table(self.net, self.pf), Path(d) / "n.csv")
            export.save_report(Path(d) / "r.html", "Отчёт", tables.all_tables(self.net, self.pf),
                               tables.protocol(self.net, self.pf))
            self.assertIn("Баланс мощности", (Path(d) / "r.html").read_text(encoding="utf-8"))

    def test_dynamics_scenario(self):
        res = simulate(self.net, self.pf, default_scenario(self.net), t_end=1.0)
        self.assertIn("устойчивость", summary(res))


class TestWindows(unittest.TestCase):
    def test_smoke(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtWidgets import QApplication
            from energo_calc.ui.results import create_windows
        except ImportError:
            self.skipTest("нет PySide6 или matplotlib")
        app = QApplication.instance() or QApplication([])
        net = ieee9()
        results, dyn = create_windows(lambda: net)
        pf = results.run()
        self.assertTrue(pf.converged)
        self.assertIs(dyn.pf, pf)
        self.assertGreater(results.views[1].rowCount(), 0)
        dyn.fill_default()
        dyn.t_end.setValue(0.5)
        dyn.run()
        self.assertIsNotNone(dyn.result)
        self.assertEqual(len(dyn.figure.axes), 3)
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
