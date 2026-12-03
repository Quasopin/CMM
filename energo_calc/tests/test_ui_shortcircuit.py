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
class ShortCircuitWindowTest(unittest.TestCase):
    def test_window(self):
        from energo_calc.tests.test_shortcircuit import net
        from energo_calc.ui.shell import App, MainWindow
        qa = QApplication.instance() or QApplication([])
        app = App(Path(tempfile.mkdtemp()) / "t.db")
        win = MainWindow(app)
        win.load_blocks()  # без блоков пункт меню открывает окно «в разработке» и тест ждёт его закрытия
        app.set_network(net())
        app.run("calc.sc")
        w = app.subwindow("short_circuit").widget()
        w.bus.setCurrentIndex(1)
        w.run()
        # ручной расчёт: 1,1·110/√3/|2 + j(13,31 + 20)| = 2,09347 кА
        self.assertAlmostEqual(float(w.summary.item(2, 1).text().replace(",", ".")), 2.0935, delta=0.0006)
        self.assertEqual(w.branches.rowCount(), 3)
        w.t_br.item(0, 4).setText("80")
        self.assertEqual(app.network.extra["sc"]["branches"]["1"]["x0"], 80.0)
        w.kind.setCurrentIndex(4)
        w.run()
        w.run_all()
        self.assertEqual(w.all_table.rowCount(), 3)
        app.database.close()
        win.deleteLater()
        qa.processEvents()


if __name__ == "__main__":
    unittest.main()
