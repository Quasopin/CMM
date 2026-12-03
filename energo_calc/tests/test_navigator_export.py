import os
import tempfile
import unittest
from pathlib import Path

from energo_calc.core import Branch, Bus, BusState, Generator, Load, Network, PowerFlowResult

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication
except ImportError:  # нет PySide6
    QApplication = None
try:
    import ezdxf
except ImportError:
    ezdxf = None


def sample() -> Network:
    n = Network("t")
    n.buses = [Bus(1, "А", 110, "SLACK", 115), Bus(2, "Б", 110, extra={"region": "Север"}), Bus(3, "В", 10),
               Bus(4, "Г", 10)]
    n.branches = [Branch(1, 1, 2, 5, 20, extra={"i_dop": 300}), Branch(2, 2, 3, 1, 40, kind="trafo", ratio=11),
                  Branch(3, 3, 4, 0, 0.001, kind="switch", in_service=False,
                         extra={"off_from": True, "off_to": True})]
    n.generators = [Generator(1, 1, 50)]
    n.loads = [Load(1, 3, 20, 5), Load(2, 4, 1, 0)]
    n.layout = {"bus:1": {"x": 0, "y": 0, "size": 6}, "bus:2": {"x": 20, "y": 0, "size": 6},
                "bus:3": {"x": 20, "y": 15, "size": 6}, "bus:4": {"x": 40, "y": 15, "size": 0}}
    return n


def result() -> PowerFlowResult:
    return PowerFlowResult(True, 3, {1: BusState(115, 0), 2: BusState(110, -2), 3: BusState(10.4, -5)},
                           {1: (60 + 30j, -59 - 28j), 2: (20 + 5j, -20 - 5j)})


class ColoringTest(unittest.TestCase):
    def test_islands_and_modes(self):
        from energo_calc.ui.schema.coloring import branch_loading, element_colors, islands
        n = sample()
        self.assertEqual(islands(n), [[1, 2, 3], [4]])
        c = element_colors(n, None, "islands")
        self.assertEqual(c["bus:4"], "gray")
        self.assertEqual(c["load:2"], "gray")
        self.assertNotEqual(c["bus:1"], "gray")
        k = branch_loading(n, result(), n.branches[0])
        self.assertAlmostEqual(k, abs(59 + 28j) / (3 ** 0.5 * 110) * 1000 / 300, 3)
        self.assertEqual(element_colors(n, result(), "loading")["branch:1"], "red")
        self.assertEqual(element_colors(n, None, "loading")["branch:1"], "silver")
        self.assertEqual(element_colors(n, None, "switches")["branch:3"], "red")


class TreeTest(unittest.TestCase):
    def test_build(self):
        from energo_calc.ui.navigator.tree import build_tree
        roots = {r.text.split(":")[0]: r for r in build_tree(sample(), {1: {"name": "Ф1"}})}
        self.assertEqual(set(roots), {"Районы", "Классы напряжения", "Подсхемы", "Фидеры", "Выключатели"})
        regions = [c.text for c in roots["Районы"].children]
        self.assertIn("Север: 1", regions)
        self.assertEqual(roots["Классы напряжения"].children[0].text, "110 кВ: 2 узлов")
        self.assertEqual(len(roots["Подсхемы"].children), 2)
        fdr = roots["Фидеры"].children[0]
        self.assertEqual(fdr.key, "branch:1")
        self.assertIn("branch:2", [c.key for c in fdr.children])
        self.assertEqual(roots["Выключатели"].children[0].key, "branch:3")


@unittest.skipIf(ezdxf is None, "нет ezdxf")
class DxfTest(unittest.TestCase):
    def test_layers(self):
        from energo_calc.ui.export.dxf import export_dxf
        path = Path(tempfile.mkdtemp()) / "s.dxf"
        cnt = export_dxf(sample(), path, result())
        self.assertEqual(cnt, 10)
        doc = ezdxf.readfile(path)
        layers = {e.dxf.layer for e in doc.modelspace()}
        self.assertEqual(layers, {"Геометрия", "Подписи", "Результаты"})
        export_dxf(sample(), path, result(), layers={"labels": False, "results": False})
        self.assertEqual({e.dxf.layer for e in ezdxf.readfile(path).modelspace()}, {"Геометрия"})


@unittest.skipIf(QApplication is None, "нет PySide6")
class QtTest(unittest.TestCase):
    def setUp(self):
        self.qa = QApplication.instance() or QApplication([])
        self.dir = Path(tempfile.mkdtemp())

    def test_scene_svg_pdf(self):
        from energo_calc.ui.export import export_pdf, export_svg
        from energo_calc.ui.schema import SchemaScene
        sc = SchemaScene(sample())
        sc.result = result()
        sc.show_results = True
        for mode in ("loading", "islands", "switches", "none", "voltage"):
            sc.set_color_mode(mode)
        sc.set_layer("labels", False)
        self.assertFalse(sc.layers["labels"])
        export_svg(sc, self.dir / "s.svg")
        export_pdf(sc, self.dir / "s.pdf")
        self.assertIn("<svg", (self.dir / "s.svg").read_text(encoding="utf-8"))
        self.assertGreater((self.dir / "s.pdf").stat().st_size, 500)
        br = sc.add_branch(1, 2, "switch")
        self.assertEqual(br.kind, "switch")
        sc.toggle(f"branch:{br.id}")
        self.assertTrue(br.extra["off_from"])

    def test_shell_blocks(self):
        from energo_calc.ui.shell import App, MainWindow
        app = App(self.dir / "t.db")
        win = MainWindow(app)
        win.load_blocks()
        try:
            self.assertNotIn("navigator", win.block_errors)
            self.assertNotIn("export", win.block_errors)
            self.assertNotIn("schema", win.block_errors, win.block_errors.get("schema"))
            app.set_network(sample())
            app.action("scheme.color_islands").trigger()
            ed = app.subwindow("scheme").widget()
            self.assertEqual(ed.scene.color_mode, "islands")
            app.action("scheme.layer_results").trigger()
            self.assertFalse(ed.scene.layers["results"])
            from energo_calc.ui.export import export_file
            if __import__("importlib").util.find_spec("ezdxf"):
                export_file(app, str(self.dir / "a.dxf"))
                self.assertTrue((self.dir / "a.dxf").exists())
            export_file(app, str(self.dir / "a.svg"))  # SVG и PDF работают и без ezdxf
            self.assertTrue((self.dir / "a.svg").exists())
            from energo_calc.ui.navigator import Navigator
            nav = win.findChild(Navigator)
            self.assertGreater(nav.tree.topLevelItemCount(), 0)
            app.select("bus:2")
            self.assertEqual(nav.tree.currentItem().data(0, 256), "bus:2")
        finally:
            app.database.close()
            win.deleteLater()


if __name__ == "__main__":
    unittest.main()
