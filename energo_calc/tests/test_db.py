import sqlite3
import tempfile
import unittest
from pathlib import Path

from energo_calc.db import Database, gen_fields, line_rxb, trafo_rxgb


class TestDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "p.db"
        self.db = Database(self.path)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_notes(self):
        a = self.db.add_note("P", "bus:3", "проверить уставку")
        b = self.db.add_note("P", "branch:7", "перегруз в ремонте", important=True, tag="режим")
        self.db.add_note("Q", "bus:3", "чужой проект")
        self.assertEqual([n["id"] for n in self.db.notes("P")], [b, a])
        self.assertEqual(len(self.db.notes("P", "bus:3")), 1)
        self.assertEqual([n["id"] for n in self.db.important("P")], [b])
        self.assertEqual(len(self.db.notes("P", text="уставк")), 1)
        self.assertTrue(self.db.mark_important(a))
        self.assertTrue(self.db.update_note(a, text="готово", tag="проверено"))
        self.assertEqual(self.db.note(a)["text"], "готово")
        self.assertEqual(self.db.rename_object("P", "bus:3", "bus:5"), 1)
        self.assertEqual(self.db.objects_with_notes("P"), {"bus:5": 1, "branch:7": 1})
        self.assertTrue(self.db.delete_note(a))
        self.assertIsNone(self.db.note(a))

    def test_old_schema_upgraded(self):
        p = Path(self.tmp.name) / "old.db"
        con = sqlite3.connect(p)
        con.execute("CREATE TABLE notes(id INTEGER PRIMARY KEY, project TEXT, object TEXT, text TEXT, created TEXT)")
        con.execute("INSERT INTO notes(project, object, text) VALUES('P','bus:1','старая')")
        con.commit()
        con.close()
        with Database(p, seed=False) as db:
            self.assertFalse(db.notes("P")[0]["important"])

    def test_catalog(self):
        self.assertGreater(len(self.db.catalog_find("line")), 20)
        self.assertGreater(len(self.db.catalog_find("trafo", "тдтн")), 3)
        g = self.db.catalog_get("gen:ТВФ-63-2")
        self.assertAlmostEqual(g["params"]["s_nom"], 78.75)
        self.db.catalog_put("line:мой", "line", "мой провод", {"r0": 1.0, "x0": 0.4, "b0": 2.0})
        self.assertEqual(self.db.seed_catalog(), 0)
        with self.assertRaises(ValueError):
            self.db.catalog_put("x", "cable", "x", {})

    def test_conversions(self):
        line = line_rxb(self.db.catalog_get("line:АС-120/19-110")["params"], 10, circuits=2)
        self.assertAlmostEqual(line["r"], 1.22)
        self.assertAlmostEqual(line["b"], 53.2)
        t = trafo_rxgb(self.db.catalog_get("trafo:ТДН-16000/110")["params"])
        self.assertAlmostEqual(t["r"], 4.39, places=2)
        self.assertAlmostEqual(t["x"], 86.7, places=1)
        self.assertAlmostEqual(t["ratio"], 115 / 11)
        f = gen_fields(self.db.catalog_get("gen:ТГВ-200-2М")["params"])
        self.assertEqual(f["p"], 200.0)
        self.assertIn("xd", f["extra"])

    def test_dynamics_catalog(self):
        g = self.db.catalog_get("gen:ТВВ-320-2")["params"]
        for k in ("xq", "xq2", "x2", "xl", "ra", "td02", "ta", "tj", "source"):
            self.assertIn(k, g)
        self.assertAlmostEqual(g["tj"], 2 * g["h"])
        self.assertLess(g["xl"], g["xd2"])
        for kind in ("exc", "gov", "load", "motor", "norm"):
            rows = self.db.catalog_find(kind)
            self.assertGreater(len(rows), 2, kind)
            self.assertTrue(all(r["params"].get("source") for r in rows), kind)
        schn = self.db.catalog_get("load:СХН-110")["params"]
        self.assertAlmostEqual(schn["a0"] + schn["a1"] + schn["a2"], 1.0)
        self.assertAlmostEqual(schn["b0"] + schn["b1"] + schn["b2"], 1.0)

    def test_dynamics_added_to_old_base(self):
        p = Path(self.tmp.name) / "old_cat.db"
        with Database(p) as db:
            db.catalog_delete("load:const_z")
            db.con.execute("PRAGMA user_version = 0")
            db.catalog_put("gen:ТВФ-63-2", "gen", "ТВФ-63-2", {"p_nom": 63.0, "s_nom": 78.75, "xd1": 0.25, "h": 4.0,
                                                              "xd": 2.0, "xd2": 0.14, "code": 3001})
        with Database(p) as db:
            g = db.catalog_get("gen:ТВФ-63-2")["params"]
            self.assertEqual(g["xd1"], 0.25)
            self.assertIn("xq", g)
            self.assertIsNotNone(db.catalog_get("load:const_z"))
            db.catalog_delete("load:const_z")
        with Database(p) as db:
            self.assertIsNone(db.catalog_get("load:const_z"))

    def test_web_catalog_added_to_old_base(self):
        p = Path(self.tmp.name) / "old_web.db"
        with Database(p) as db:
            db.catalog_delete("trafo:ТД-80000/220")
            db.catalog_delete("load:const_z")
            db.con.execute("PRAGMA user_version = 1")
        with Database(p) as db:
            e = db.catalog_get("trafo:ТД-80000/220")
            self.assertIn("ГОСТ 17544-85", e["params"]["source"])
            self.assertIsNone(db.catalog_get("load:const_z"))
            self.assertTrue(all("source" in m["params"] for m in db.catalog_find("motor", "АЗМ")))


if __name__ == "__main__":
    unittest.main()
