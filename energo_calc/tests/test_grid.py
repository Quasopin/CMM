import os
import tempfile
import unittest

from energo_calc.tests.test_ui_tables import net
from energo_calc.ui.tables import grid as G
from energo_calc.ui.tables import logic as L


def idx(spec, key):
    return [c.key for c in spec.cols].index(key)


class GridLogic(unittest.TestCase):
    def setUp(self):
        self.n = net()
        self.c = L.Ctx(self.n, pick_bus=lambda t: None)

    def test_fmt_keeps_integer_zeros(self):
        from energo_calc.ui.results.export import fmt as fe
        from energo_calc.ui.tools.context import fmt as ft
        for f in (L.fmt, fe, ft):  # целое без дробной части не теряет нули: 8760 ч, 110 кВ
            self.assertEqual([f(8760.0, 0), f(110.0, 3), f(100.0, 0)], ["8760", "110", "100"])
        self.assertEqual(L.fmt(15.75, 3), "15,75")

    def test_tsv(self):
        self.assertEqual(G.parse_tsv("1\t2\r\n3\t4\r\n"), [["1", "2"], ["3", "4"]])
        self.assertEqual(G.to_tsv([["a", ""], ["b", "c"]]), "a\t\nb\tc")

    def test_paste_block_adds_rows_without_dialog(self):
        spec = L.TABLES["generators"]
        c0 = idx(spec, "bus_name")
        changed, errors = G.write_block(spec, self.c, 0, c0, [["2"], ["3"]])
        self.assertTrue(changed, errors)
        self.assertEqual([g.bus for g in self.n.generators], [2, 3])
        self.assertEqual(len(self.n.buses), 3)

    def test_paste_branches_no_orphan_bus(self):
        spec = L.TABLES["branches"]
        f, x = idx(spec, "from_name"), idx(spec, "x")
        block = [["1", "3"] + [""] * (x - f - 2) + ["7,5"]]
        changed, errors = G.write_block(spec, self.c, 2, f, block)
        self.assertEqual(errors, [])
        br = self.n.branches[-1]
        self.assertEqual((br.from_bus, br.to_bus, br.x), (1, 3, 7.5))
        self.assertEqual(len(self.n.buses), 3)

    def test_errors_collected_and_bool(self):
        spec = L.TABLES["buses"]
        u = idx(spec, "u_nom")
        changed, errors = G.write_block(spec, self.c, 0, u, [["abc"], ["35"]])
        self.assertEqual(len(errors), 1)
        self.assertEqual(self.n.bus(2).u_nom, 35)
        m = idx(spec, "mark")
        G.write_block(spec, self.c, 0, m, [["√"]])
        self.assertTrue(self.n.bus(1).extra.get("mark"))

    def test_fill_down(self):
        spec = L.TABLES["buses"]
        u = idx(spec, "u_nom")
        G.fill_down(spec, self.c, [(0, u), (1, u), (2, u)])
        self.assertEqual({b.u_nom for b in self.n.buses}, {110})

    def test_branch_catalog_type_and_length(self):
        from energo_calc.db import Database
        db = Database(":memory:")
        c = L.Ctx(self.n, db=db)
        spec = L.TABLES["branches"]
        br = self.n.branches[0]
        names = [n for n, _ in L.branch_types(c, br)]
        self.assertTrue(names)
        L.write(L.TABLES["branches"].cols[idx(spec, "length")], c, br, "10")
        L.write(spec.cols[idx(spec, "btype")], c, br, names[0])
        x10 = br.x
        L.write(spec.cols[idx(spec, "length")], c, br, "20")
        self.assertAlmostEqual(br.x, 2 * x10)
        self.assertIsNotNone(br.catalog_ref)

    def test_trafo_passport(self):
        from energo_calc.db import Database
        c = L.Ctx(self.n, db=Database(":memory:"))
        spec = L.TABLES["trafos"]
        tr = spec.rows(self.n)[0]
        name = [n for n, _ in L.branch_types(c, tr)][0]
        L.write(spec.cols[idx(spec, "btype")], c, tr, name)
        self.assertTrue(tr.extra.get("s_nom"))
        x0 = tr.x
        L.write(spec.cols[idx(spec, "uk")], c, tr, str(tr.extra["uk"] * 2))
        self.assertGreater(tr.x, x0 * 1.5)
        self.assertEqual(len(L.TABLES["lines"].rows(self.n)), 1)

    @unittest.skipUnless(__import__("importlib").util.find_spec("openpyxl"), "нет openpyxl")
    def test_foreign_excel(self):
        from openpyxl import Workbook
        wb = Workbook()
        wb.active.title = "Сводка"
        ws = wb.create_sheet("Линии")
        ws["A1"] = "Перечень линий"
        ws.merge_cells("A1:F1")
        ws.append([])
        ws.append(["№ п/п", "Начало", "Конец", "Длина", "R", "X", "P нагр"])
        ws.append(["", "", "", "км", "Ом", "Ом", "кВт"])
        ws.append([1, "1", "3", "12,5", 3.05, "5,35", 100])
        ws.append([2, "А", "В", "", 1.9, 3.4, None])
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "f.xlsx")
            wb.save(path)
            n, errors = G.import_xlsx(L.TABLES["branches"], self.c, path)
        self.assertEqual((n, errors), (2, []))
        self.assertEqual([(b.from_bus, b.to_bus, b.x) for b in self.n.branches[2:]], [(1, 3, 5.35), (1, 3, 3.4)])
        self.assertEqual(self.n.branches[2].extra["length"], 12.5)
        self.assertAlmostEqual(G.unit_factor(L.BUS_COLS[5], self.c, "P нагр, кВт"), 0.001)

    @unittest.skipUnless(__import__("importlib").util.find_spec("openpyxl"), "нет openpyxl")
    def test_import_whole_book(self):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Узлы"
        ws.append(["Номер", "Название", "Uном, кВ", "Pн, МВт", "Qн, Мвар"])
        ws.append([10, "ПС Новая", 110, 5, 2])
        ws.append([11, "РП Новый", 10, "1,5", 0.5])
        ws.append(["Выполнено в программе"])
        ws.merge_cells("A4:E4")
        wb2 = wb.create_sheet("Ветви")
        wb2.append(["Начало", "Конец", "R, Ом", "X, Ом", "Kт"])
        wb2.append([10, 11, 1.2, 30, 0.091])
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "all.xlsx")
            wb.save(path)
            counts, errors = G.import_book(self.c, path)
        self.assertEqual(errors, [])
        self.assertEqual(list(counts.values()), [2, 1])
        self.assertEqual([b.id for b in self.n.buses][-2:], [10, 11])
        self.assertEqual((self.n.branches[-1].from_bus, self.n.branches[-1].to_bus), (10, 11))

    def test_problem_highlight(self):
        spec = L.TABLES["branches"]
        br = self.n.branches[0]
        self.assertEqual(L.problem(spec.cols[idx(spec, "x")], self.c, br), "")
        br.r = br.x = 0
        self.assertTrue(L.problem(spec.cols[idx(spec, "x")], self.c, br))
        self.assertEqual(L.frozen_count(spec), 3)

    @unittest.skipUnless(__import__("importlib").util.find_spec("openpyxl"), "нет openpyxl")
    def test_xlsx_round_trip(self):
        spec = L.TABLES["buses"]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "b.xlsx")
            self.assertEqual(G.export_xlsx(spec, self.c, path), 3)
            from openpyxl import load_workbook
            wb = load_workbook(path)
            ws = wb.active
            ws.cell(3, 1 + 1 + idx(spec, "name")).value = "Новый"
            row = [None] * (1 + len(spec.cols))
            row[0], row[1 + idx(spec, "name")], row[1 + idx(spec, "u_nom")] = "9", "Девять", 10
            ws.append(row)
            wb.save(path)
            n, errors = G.import_xlsx(spec, self.c, path)
        self.assertEqual(n, 4, errors)
        self.assertEqual(self.n.bus(2).name, "Новый")
        self.assertEqual(self.n.bus(2).u_nom, 110)
        self.assertEqual((self.n.bus(9).name, self.n.bus(9).u_nom), ("Девять", 10))


@unittest.skipUnless(__import__("importlib").util.find_spec("PySide6"), "нет PySide6")
class GridQt(unittest.TestCase):
    def test_copy_paste_and_enter(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from energo_calc.ui.tables import open_form
        app = QApplication.instance() or QApplication([])
        n = net()
        f = open_form("loads", n)
        self.assertFalse(f.model.vertical)
        f = open_form("buses", n)
        f.show()
        u = idx(f.spec, "u_nom")
        f.view.select_block(0, u, 1, u)
        f.copy_row()
        self.assertEqual(QGuiApplication.clipboard().text(), "110\n110")
        QGuiApplication.clipboard().setText("35\n10\n6")
        f.view.select_block(0, u, 0, u)
        f.paste_row()
        self.assertEqual([b.u_nom for b in n.buses][:3], [35, 10, 6])
        self.assertEqual(len(n.buses), 3)
        f.sort_by(u)
        self.assertEqual([o.u_nom for o in f.model.objects()], [6, 10, 35])
        self.assertEqual([b.id for b in n.buses], [1, 2, 3])
        f.view.select_block(0, u, 0, u)
        QGuiApplication.clipboard().setText("7")
        f.paste_row()
        self.assertEqual(n.bus(3).u_nom, 7)
        f.sort_by(u)
        f.sort_by(u)
        self.assertIsNone(f.model.sort_col)
        f.view.setCurrentIndex(f.model.index(0, u))
        QTest.keyClick(f.view, Qt.Key_Return)
        self.assertEqual(f.view.currentIndex().row(), 1)
        f.close()
        app.processEvents()

    @unittest.skipUnless(__import__("importlib").util.find_spec("openpyxl"), "нет openpyxl")
    def test_filter_and_excel_link(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from openpyxl import load_workbook
        from energo_calc.ui.tables import excel_link, open_form
        app = QApplication.instance() or QApplication([])  # noqa: F841
        n = net()
        f = open_form("buses", n)
        name = idx(f.spec, "name")
        first = L.show(f.spec.cols[name], f.ctx, n.buses[0])
        f.filter.setText(first)
        self.assertEqual(f.model.objects(), [n.buses[0]])
        self.assertEqual(f.model.rowCount(), 2)
        f.filter.clear()
        self.assertEqual(len(f.model.objects()), len(n.buses))
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "link.xlsx")
            G.export_book(f.ctx, path)
            got = []
            link = excel_link.ExcelLink(f.ctx, path, interval=100000)
            link.loaded.connect(lambda k, e: got.append((k, e)))
            wb = load_workbook(path)
            ws = wb[L.TABLES["buses"].title[:31]]
            ws.cell(2, 2 + name).value = "Из Excel"
            wb.save(path)
            os.utime(path, (link.mtime + 5, link.mtime + 5))
            link.check()
        self.assertEqual(got[0][1], [])
        self.assertEqual(n.buses[0].name, "Из Excel")
        self.assertEqual(len(n.buses), 3)
        f.close()


if __name__ == "__main__":
    unittest.main()
