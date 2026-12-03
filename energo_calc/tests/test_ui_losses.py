"""Окно потерь в оболочке: регистрация, расчёт, правка графика и сохранение в модель."""

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication
except ImportError:  # нет PySide6
    QApplication = None


@unittest.skipIf(QApplication is None, "нет PySide6")
class LossesWindowTest(unittest.TestCase):
    def setUp(self):
        from energo_calc.ui.shell import App, MainWindow
        from energo_calc.tests.test_losses import net9
        self.qa = QApplication.instance() or QApplication([])
        self.dir = Path(tempfile.mkdtemp())
        self.app = App(self.dir / "t.db")
        self.win = MainWindow(self.app)
        self.win.load_blocks()
        self.assertNotIn("losses", self.win.block_errors, self.win.block_errors.get("losses"))
        self.app.set_network(net9())

    def tearDown(self):
        self.app.database.close()
        self.win.deleteLater()

    def test_calc_and_edit(self):
        self.app.action("calc.energy_losses").trigger()
        w = self.app.show_window("losses").widget()
        self.assertEqual(w.branches.rowCount(), len(self.app.network.branches))
        self.assertGreater(w.balances.rowCount(), 2)
        self.assertEqual(w.tech.rowCount(), 8)
        self.assertEqual(w.tech.item(7, 0).text(), "Технологические потери")
        w.tabs.setCurrentIndex(1)
        w.curve.item(0, 1).setText("0,5")
        self.assertEqual(self.app.network.extra["losses"]["curves"]["default"]["p"][0], 0.5)
        w.method.setCurrentIndex(1)
        self.assertEqual(self.app.network.extra["losses"]["method"], "tau")
        w.calculate()
        self.assertIn("τ", w.info.text())
        w.grab()

    def test_menu_items(self):
        for aid in ("res.energy_losses", "res.energy_balance", "res.tech_losses", "cat.load_curves"):
            self.app.action(aid).trigger()
        self.assertIsNotNone(self.app.show_window("losses"))


if __name__ == "__main__":
    unittest.main()
