import csv
import tempfile
import unittest
import zipfile
from pathlib import Path


from scripts.build_mapping_workbook import read_rows, write_xlsx


class BuildMappingWorkbookTests(unittest.TestCase):
    def test_csv_input_can_be_written_as_xlsx(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = Path(tmpdir) / "unmatched.csv"
            xlsx_path = Path(tmpdir) / "unmatched.xlsx"
            with csv_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["effect_meddra_id", "effect_name"])
                writer.writerow(["1001", "Alpha, beta"])

            rows = read_rows(csv_path, delimiter=",")
            write_xlsx(xlsx_path, "unmatched_suggestions", rows)

            self.assertEqual(rows[1], ["1001", "Alpha, beta"])
            with zipfile.ZipFile(xlsx_path) as workbook:
                sheet = workbook.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertIn("Alpha, beta", sheet)


if __name__ == "__main__":
    unittest.main()
