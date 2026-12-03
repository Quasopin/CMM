import os
import tempfile
import unittest

from energo_calc.core import Branch, Bus, Generator, Load, Network, network_from_dict, network_to_dict
from energo_calc.db import Database
from energo_calc.ui.tables import logic as L


def net():
    n = Network(name="t")
    n.buses = [Bus(1, "А", 110, "SLACK", 115), Bus(2, "Б", 110), Bus(3, "В", 10.5)]
    n.branches = [Branch(1, 1, 2, 5, 20, 100), Branch(2, 2, 3, 1, 30, 0, ratio=110 / 10.5, kind="trafo")]
    n.loads = [Load(1, 2, 10, 5)]
    return n


def col(cols, key):
    return next(c for c in cols if c.key == key)


class TablesLogic(unittest.TestCase):
    def setUp(self):
        self.n = net()
        self.c = L.Ctx(self.n, pick_bus=lambda t: 2)

    def test_bus_load_sum_and_own_load(self):
        b = self.n.bus(2)
        L.write(col(L.BUS_COLS, "p_load"), self.c, b, "25,5")
        self.assertAlmostEqual(col(L.BUS_COLS, "p_load").get(self.c, b), 25.5)
        self.assertEqual(len(self.n.loads), 2)
        self.assertEqual(self.n.loads[0].p, 10)

    def test_kw_units(self):
        L.apply_common(self.n, {**L.common(self.n), "power_unit": "кВт и квар"})
        b = self.n.bus(2)
        self.assertEqual(L.show(col(L.BUS_COLS, "p_load"), self.c, b), "10000")
        self.assertIn("кВт", L.title_of(col(L.BUS_COLS, "p_load"), self.c))

    def test_u_fix_makes_pv_with_limits(self):
        b = self.n.bus(3)
        L.write(col(L.BUS_COLS, "u_set"), self.c, b, "10,8")
        self.assertEqual((b.kind, b.u_set), ("PV", 10.8))
        self.assertEqual(self.n.generators[0].q_min, -9999.0)

    def test_slack_unique(self):
        L.write(col(L.BUS_COLS, "schn"), self.c, self.n.bus(2), "БУ")
        self.assertEqual([b.kind for b in self.n.buses].count("SLACK"), 1)
        self.assertEqual(self.n.bus(2).kind, "SLACK")

    def test_renumber(self):
        with self.assertRaises(L.TableError):
            L.renumber_bus(self.n, 2, 1)
        L.renumber_bus(self.n, 2, 20)
        self.assertEqual((self.n.branches[0].to_bus, self.n.loads[0].bus), (20, 20))

    def test_branch_self_loop_and_switch(self):
        br = self.n.branches[0]
        with self.assertRaises(L.TableError):
            L.write(col(L.BRANCH_COLS, "to_name"), self.c, br, "1")
        L.write(col(L.BRANCH_COLS, "kind"), self.c, br, "Выключатель")
        L.write(col(L.BRANCH_COLS, "off_from"), self.c, br, None)
        self.assertEqual((br.extra["off_to"], br.in_service), (True, False))

    def test_kt(self):
        br = self.n.branches[1]
        self.assertAlmostEqual(col(L.BRANCH_COLS, "kt").get(self.c, br), 10.5 / 110)

    def test_load_current_cos(self):
        ld = Load(5, 3, 5, 4, extra={"object": "load"})
        self.n.loads.append(ld)
        self.assertAlmostEqual(L.get_i(self.c, ld), 352.1, 1)
        L.set_cos(self.c, ld, "1")
        self.assertAlmostEqual(ld.q, 0.0)

    def test_gen_catalog_and_k_zag(self):
        with tempfile.TemporaryDirectory() as d:
            db = Database(os.path.join(d, "x.db"))
            self.c.db = db
            g = L.add_gen(self.c)
            names = [n for n, _ in L.gen_types(self.c)]
            self.assertTrue(names)
            name = next(x for x in names if db.catalog_find("gen", x)[0]["params"]["u_nom"] != 110)
            L.write(col(L.GEN_COLS, "type"), self.c, g, name)
            p_nom = g.extra["p_nom"]
            self.assertEqual(g.p, p_nom)
            self.assertEqual(self.n.bus(2).u_nom, g.extra["u_nom"])
            L.write(col(L.GEN_COLS, "k_zag"), self.c, g, "50")
            self.assertAlmostEqual(g.p, p_nom / 2)
            db.close()

    def test_reactors_and_motors(self):
        r = L.add_reactor(self.c)
        L.write(col(L.REACTOR_COLS, "x"), self.c, r, "0,17")
        self.assertEqual((r.kind, r.x), ("reactor", 0.17))
        L.delete_reactor(self.c, r)
        self.assertEqual(len(self.n.buses), 3)
        sh = L.add_load_obj("shunt_reactor")(self.c)
        L.write(col(L.SHUNT_COLS, "s_nom"), self.c, sh, "20")
        L.write(col(L.SHUNT_COLS, "one_phase"), self.c, sh, None)
        self.assertEqual((sh.model, sh.q), ("const_z", 60.0))
        ad = L.add_load_obj("ad")(self.c)
        self.assertIn(ad, L.TABLES["async_motors"].rows(self.n))
        self.assertNotIn(ad, L.TABLES["loads"].rows(self.n))

    def test_extra_saved(self):
        L.write(col(L.BUS_COLS, "region"), self.c, self.n.bus(1), "Север")
        n2 = network_from_dict(network_to_dict(self.n))
        self.assertEqual(n2.bus(1).extra["region"], "Север")

    def test_all_tables_show(self):
        L.add_gen(self.c)
        for t in L.TABLES.values():
            for o in t.rows(self.n):
                for c in t.cols:
                    L.show(c, self.c, o)
                    self.assertNotIn("(", L.title_of(c, self.c))


@unittest.skipUnless(__import__("importlib").util.find_spec("PySide6"), "нет PySide6")
class TablesQt(unittest.TestCase):
    def test_forms_open(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from energo_calc.ui.tables import FORMS, open_form
        app = QApplication.instance() or QApplication([])
        n = net()
        for key in FORMS:
            w = open_form(key, n)
            w.show()
            if key != "common":
                w.turn()
                w.turn()
            w.close()
        f = open_form("buses", n)
        m = f.model
        self.assertTrue(m.setData(m.index(1, [c.key for c in L.BUS_COLS].index("u_nom")), "220"))
        self.assertEqual(n.bus(2).u_nom, 220)
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
