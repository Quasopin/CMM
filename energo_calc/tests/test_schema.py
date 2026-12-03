import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QPointF
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None

from energo_calc.core import Bus, Network, load_network, save_network


@unittest.skipIf(QApplication is None, "нет PySide6")
class TestSchema(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_build_and_roundtrip(self):
        from energo_calc.statics import solve_power_flow
        from energo_calc.ui.schema import SchemaEditor
        ed = SchemaEditor(Network(name="схема"))
        sc = ed.scene
        b1 = sc.add_bus(QPointF(0, 0), QPointF(60, 0), 110)
        b1.kind, b1.u_set = "SLACK", 115.0
        b2 = sc.add_bus(QPointF(0, 100), QPointF(0, 160), 110)
        self.assertTrue(sc.net.layout["bus:2"]["vert"])
        sc.add_branch(1, 2)
        sc.add_leaf("load", 2)
        sc.net.loads[0].p, sc.net.loads[0].q = 40.0, 15.0
        sc.add_leaf("gen", 1)
        sc.rebuild()
        self.assertEqual(set(sc.items_by_key), {"bus:1", "bus:2", "branch:1", "load:1", "gen:1"})
        # перенос узла тянет ветвь и запоминает координаты
        sc.items_by_key["bus:2"].setPos(200, 100)
        self.assertEqual(sc.net.layout["bus:2"]["x"], 20)
        # результаты на схеме
        res = solve_power_flow(sc.net)
        ed.set_result(res)
        self.assertTrue(sc.items_by_key["bus:2"].result_lines())
        self.assertTrue(sc.items_by_key["branch:1"].result_lines())
        ed.grab()
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "n.ecs.json"
            save_network(sc.net, p)
            self.assertEqual(load_network(p).layout["bus:2"]["x"], 20)
        sc.delete("bus:2")
        self.assertEqual(len(sc.net.branches), 0)
        self.assertEqual(len(sc.net.loads), 0)

    def test_notes_and_place_all(self):
        from energo_calc.db import Database
        from energo_calc.ui.schema import SchemaEditor
        net = Network(buses=[Bus(1), Bus(2, u_nom=10)])
        ed = SchemaEditor(net)
        ed.place_all()
        self.assertIn("bus:2", net.layout)
        with tempfile.TemporaryDirectory() as d:
            db = Database(Path(d) / "x.db", seed=False)
            db.add_note("p", "bus:1", "проверить")
            ed.set_notes(db, "p")
            self.assertEqual(ed.scene.notes, {"bus:1": 1})
            ed.grab()
            db.close()


if __name__ == "__main__":
    unittest.main()
