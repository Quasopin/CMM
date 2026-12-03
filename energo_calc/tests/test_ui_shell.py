import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication, QLabel
except ImportError:  # нет PySide6
    QApplication = None


@unittest.skipIf(QApplication is None, "нет PySide6")
class ShellTest(unittest.TestCase):
    def setUp(self):
        from energo_calc.ui.shell import App, MainWindow
        self.qa = QApplication.instance() or QApplication([])
        self.dir = Path(tempfile.mkdtemp())
        self.app = App(self.dir / "t.db")
        self.win = MainWindow(self.app)

    def tearDown(self):
        self.app.database.close()
        self.win.deleteLater()

    def test_unique_shortcuts(self):
        keys = [a.shortcut().toString() for a in self.app._actions.values() if not a.shortcut().isEmpty()]
        self.assertEqual(len(keys), len(set(keys)))

    def test_save_open(self):
        from energo_calc.core.model import Bus, Network
        self.app.network.buses.append(Bus(1, kind="SLACK", u_set=110))
        self.app.mark_modified()
        path = self.dir / "m.ecs.json"
        self.assertTrue(self.win._write(path))
        self.assertFalse(self.app.modified)
        self.app.set_network(Network())
        self.assertTrue(self.win.file_open(str(path)))
        self.assertEqual(len(self.app.network.buses), 1)

    def test_register_window_and_layout(self):
        def make(app):
            w = QLabel("t")
            w.setProperty("window_kind", "table")
            return w
        self.app.register_window("nodes", "Таблица узлов", make, "data.nodes")
        self.app.run("data.nodes")
        self.assertIsNotNone(self.app.subwindow("nodes"))
        self.win.apply_layout("Таблицы узлов и ветвей")
        self.assertEqual(self.win._edit_kind, "table")


if __name__ == "__main__":
    unittest.main()
