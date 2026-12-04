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

    def _click(self, ed, x, y, button=None):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        QTest.mouseClick(ed.view.viewport(), button or Qt.LeftButton, Qt.NoModifier, ed.view.mapFromScene(QPointF(x, y)))

    def test_draw_with_mouse_and_calc(self):
        """Шина, линия, трансформатор, нагрузка мышью; после вставки снова выбор; режим считается."""
        from PySide6.QtCore import Qt
        from energo_calc.statics import solve_power_flow
        from energo_calc.ui.schema import SchemaEditor
        ed = SchemaEditor(Network(name="мышь"))
        ed.resize(900, 700)
        ed.show()
        sc = ed.scene
        ed.view.centerOn(200, 200)
        ed.set_tool("bus")
        self._click(ed, 100, 0)
        self._click(ed, 300, 0)
        self.assertEqual(sc.tool, "select")
        self.assertEqual(sc.selected_key(), "bus:1")
        sc.net.buses[0].kind, sc.net.buses[0].u_set = "SLACK", 115.0
        ed.set_tool("line")  # узел начала уже выделен
        self._click(ed, 200, 150)  # пустое место: новый узел конца
        self.assertEqual(sc.tool, "select")
        self.assertEqual([(b.kind, b.from_bus, b.to_bus) for b in sc.net.branches], [("line", 1, 2)])
        sc.select_key("bus:2")
        ed.set_tool("trafo")
        self._click(ed, 400, 400, Qt.RightButton)  # правая кнопка отменяет вставку
        self.assertEqual(sc.tool, "select")
        self.assertEqual(len(sc.net.branches), 1)
        sc.select_key("bus:2")
        ed.set_tool("trafo")
        self._click(ed, 200, 300)
        self.assertEqual(sc.net.bus(3).u_nom, 10.0)
        self.assertEqual(sc.net.branches[-1].kind, "trafo")
        sc.clearSelection()
        ed.set_tool("load")
        self._click(ed, 210, 300)
        self.assertEqual(sc.tool, "select")
        sc.net.loads[0].p, sc.net.loads[0].q = 20.0, 8.0
        res = solve_power_flow(sc.net)
        self.assertTrue(res.converged)
        self.assertLess(res.buses[3].u, 10.5)
        # трёхобмоточный: звезда и три ветви, одна отмена убирает всё вместе с новыми узлами
        n_bus, n_br = len(sc.net.buses), len(sc.net.branches)
        sc.select_key("bus:1")
        ed.set_tool("trafo3")
        self._click(ed, 500, 150)
        self._click(ed, 650, 150)
        star = sc.net.buses[-1]
        self.assertEqual(star.extra["star"], "trafo3")
        self.assertEqual(len(sc.net.branches), n_br + 3)
        self.assertTrue(solve_power_flow(sc.net).converged)
        ed.run_command("undo")
        self.assertEqual((len(sc.net.buses), len(sc.net.branches)), (n_bus, n_br))
        ed.run_command("redo")
        self.assertEqual(len(sc.net.branches), n_br + 3)
        ed.grab()

    def test_hotkeys_rotate_copy_undo(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from energo_calc.ui.schema import SchemaEditor
        ed = SchemaEditor(Network())
        sc = ed.scene
        sc.add_bus(QPointF(0, 0), QPointF(60, 0), 110)
        sc.add_leaf("load", 1)
        sc.select_key("bus:1")
        QTest.keyClick(ed.view, Qt.Key_R)  # шина поворачивается вокруг середины вместе с нагрузкой
        self.assertEqual(sc.net.layout["bus:1"], {"x": 3, "y": -3, "size": 6, "vert": True})
        self.assertEqual((sc.net.layout["load:1"]["dx"], sc.net.layout["load:1"]["dy"]), (-4, 0))
        QTest.keyClick(ed.view, Qt.Key_Z, Qt.ControlModifier)
        self.assertFalse(sc.net.layout["bus:1"]["vert"])
        self.assertEqual(sc.net.layout["load:1"]["dy"], 4)
        sc.select_key("load:1")
        QTest.keyClick(ed.view, Qt.Key_H)
        QTest.keyClick(ed.view, Qt.Key_V)
        self.assertEqual(sc.net.layout["load:1"]["dy"], -4)
        QTest.keyClick(ed.view, Qt.Key_A, Qt.ControlModifier)
        QTest.keyClick(ed.view, Qt.Key_D, Qt.ControlModifier)  # копия рядом с новыми номерами
        self.assertEqual((len(sc.net.buses), len(sc.net.loads)), (2, 2))
        self.assertEqual(sc.net.layout["bus:2"]["x"], sc.net.layout["bus:1"]["x"] + 4)
        sc.delete_keys(["bus:2"])
        self.assertEqual(len(sc.net.loads), 1)
        QTest.keyClick(ed.view, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(len(sc.net.loads), 2)
        QTest.keyClick(ed.view, Qt.Key_Escape)
        self.assertFalse(sc.selectedItems())

    def test_fit_buses(self):
        """Длинная шина с двумя присоединениями укорачивается до шести клеток, нагрузка смотрит вниз."""
        from energo_calc.ui.schema import SchemaScene
        from energo_calc.ui.schema.items import GRID
        sc = SchemaScene(Network())
        sc.add_bus(QPointF(0, 0), QPointF(300, 0), 110)
        sc.add_bus(QPointF(250, 200), QPointF(550, 200), 110)
        sc.add_branch(1, 2)
        sc.add_leaf("load", 2)
        self.assertEqual(sc.fit_all_buses(), 2)
        b2 = sc.items_by_key["bus:2"]
        self.assertEqual(b2.length(), 6 * GRID)
        br = sc.items_by_key["branch:1"]
        self.assertEqual(round(br._pts[0].x()), round(br._pts[-1].x()))  # линия прямая
        lf = sc.items_by_key["load:1"]
        self.assertNotEqual(round(lf.lay["ax"] * GRID), round(b2.mapFromScene(br._pts[-1]).x()))
        sc.undo()
        self.assertEqual(sc.net.layout["bus:2"]["size"], 30)

    def test_drag_line_segment(self):
        """Участок линии тянется мышью поперёк себя, конец скользит по шине; Ctrl+Z возвращает."""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from energo_calc.ui.schema import SchemaEditor
        ed = SchemaEditor(Network())
        ed.resize(900, 700)
        ed.show()
        sc = ed.scene
        sc.add_bus(QPointF(0, 0), QPointF(200, 0), 110)
        sc.add_bus(QPointF(0, 200), QPointF(200, 200), 110)
        sc.add_branch(1, 2)
        ed.view.centerOn(100, 100)
        br = sc.items_by_key["branch:1"]
        x0 = br._pts[0].x()
        vp = ed.view.viewport()
        at = lambda x, y: ed.view.mapFromScene(QPointF(x, y))  # noqa: E731
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, at(x0, 60))
        QTest.mouseMove(vp, at(x0 + 30, 60))
        QTest.mouseMove(vp, at(x0 + 60, 60))
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, at(x0 + 60, 60))
        br = sc.items_by_key["branch:1"]
        self.assertEqual({round(p.x()) for p in br._pts}, {round(x0 + 60)})  # линия сдвинута целиком
        self.assertEqual(len(sc.net.buses), 2)
        ed.run_command("undo")
        self.assertEqual(round(sc.items_by_key["branch:1"]._pts[0].x()), round(x0))

    def test_text_layers_and_declutter(self):
        """Слои текста включают параметр на всей схеме; надписи раздвигаются, чтобы не лежать на чужих элементах."""
        from energo_calc.ui.schema import SchemaScene
        from energo_calc.ui.schema.labels import _hits, default_text_layers
        net = Network(buses=[Bus(1, name="ПС А"), Bus(2, name="ПС Б"), Bus(3, name="ПС В")])
        # шины вплотную: надпись над правым концом шины 1 ложится на шину 2
        net.layout = {"bus:1": {"x": 0, "y": 2, "size": 6}, "bus:2": {"x": 0, "y": 0, "size": 6},
                      "bus:3": {"x": 30, "y": 0, "size": 6}}
        sc = SchemaScene(net)
        sc.text_layers = default_text_layers()  # без сохранённого выбора пользователя
        sc.refresh()
        lb = sc.items_by_key["bus:1"].label
        self.assertEqual(lb.lines(), ["1 ПС А"])
        sc.text_layers.update({"bus.num": False, "bus.unom": True})
        sc.refresh()
        self.assertEqual(lb.lines(), ["ПС А", "110 кВ"])
        self.assertEqual(_hits(lb), 0)
        self.assertEqual(sc.items_by_key["bus:3"].label.lines(), ["ПС В", "110 кВ"])
        # слой выключает параметр и там, где он задан в окне «Надпись»
        net.layout["bus:3"]["label"] = {"fields": ["num", "unom"]}
        sc.text_layers["bus.unom"] = False
        sc.refresh()
        self.assertEqual(sc.items_by_key["bus:3"].label.lines(), [])


if __name__ == "__main__":
    unittest.main()
