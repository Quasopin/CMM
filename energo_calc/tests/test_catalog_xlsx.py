import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

from energo_calc.db import Database
from energo_calc.db.catalog_xlsx import INFO_SHEET, SHEETS, export_xlsx, import_xlsx, read_xlsx


class CatalogXlsxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.db = Database(self.dir / "a.db")
        self.xlsx = self.dir / "справочник.xlsx"

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _all(self, db):
        rows = map(db._entry, db.con.execute("SELECT * FROM catalog"))
        return {e["ref"]: (e["kind"], e["name"], e["params"]) for e in rows}

    def test_roundtrip(self):
        n = export_xlsx(self.db, self.xlsx)
        wb = load_workbook(self.xlsx)
        self.assertEqual(wb.sheetnames, [INFO_SHEET] + [s[0] for s in SHEETS])
        for ws in wb.worksheets:
            for c in ws[1]:
                self.assertNotIn("(", str(c.value or ""))
        self.assertGreater(wb["Автотрансформаторы"].max_row, 1)
        entries, errors = read_xlsx(self.xlsx)
        self.assertEqual(errors, [])
        self.assertEqual(len(entries), n)
        other = Database(self.dir / "b.db", seed=False)
        import_xlsx(other, self.xlsx)
        a, b = self._all(self.db), self._all(other)
        self.assertEqual(set(a), set(b))
        for ref, (kind, name, params) in a.items():
            p2 = b[ref][2]
            self.assertEqual((kind, name), b[ref][:2])
            for k, v in params.items():
                self.assertEqual(p2.get(k), v, f"{ref} {k}")
        other.close()

    def test_edit_and_errors(self):
        export_xlsx(self.db, self.xlsx)
        wb = load_workbook(self.xlsx)
        ws = wb["Провода и кабели"]
        head = [c.value for c in ws[1]]
        ws.cell(2, head.index("r0, Ом/км") + 1, "0,5")
        ws.append([None, "АС-300/39", 110, 0.098, 0.429, 2.7, 710])
        ws.append([None, "Ошибочный", 110, "abc", 0.4, 2.7, 700])
        ws.append([None, None, 110, 0.1, 0.4, 2.7, 700])
        wr = wb["Реакторы"]
        wr.append([None, "РБ-10-1000-0,45", 10, 1000, 0.45, None, 4.0])
        wb.save(self.xlsx)
        code = ws.cell(2, 1).value
        n, errors = import_xlsx(self.db, self.xlsx, partial=False)
        self.assertEqual(n, 0)
        self.assertEqual(len(errors), 2)
        self.assertIn("строка", errors[0])
        n, errors = import_xlsx(self.db, self.xlsx)
        self.assertEqual(self.db.catalog_by_code(code)["params"]["r0"], 0.5)
        self.assertIsNotNone(self.db.catalog_get("line:АС-300/39-110"))
        self.assertEqual(self.db.catalog_get("reactor:РБ-10-1000-0,45")["params"]["x"], 0.45)


if __name__ == "__main__":
    unittest.main()
