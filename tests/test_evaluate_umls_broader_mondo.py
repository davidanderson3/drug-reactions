import csv
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from evaluate_umls_broader_mondo import load_broader_relations  # noqa: E402


class EvaluateUmlsBroaderMondoTests(unittest.TestCase):
    def test_mrrel_broader_direction_is_right_to_left_chd_or_rn(self):
        with TemporaryDirectory() as tmpdir:
            mrrel = Path(tmpdir) / "MRREL.RRF"
            rows = [
                ("C1", "PAR", "C2"),
                ("C3", "CHD", "C1"),
                ("C1", "RB", "C4"),
                ("C5", "RN", "C1"),
                ("C1", "CHD", "C6"),
                ("C1", "RO", "C6"),
            ]
            with mrrel.open("w", encoding="latin-1", newline="") as handle:
                for index, (cui1, rel, cui2) in enumerate(rows):
                    fields = [""] * 16
                    fields[0] = cui1
                    fields[3] = rel
                    fields[4] = cui2
                    fields[7] = "inverse_isa" if rel in {"PAR", "CHD"} else ""
                    fields[8] = f"R{index}"
                    fields[10] = "TEST"
                    fields[14] = "N"
                    handle.write("|".join(fields) + "|\n")

            relations = load_broader_relations(mrrel, {"C1"})
            self.assertEqual(
                set(relations),
                {("C1", "C3"), ("C1", "C5")},
            )
            self.assertNotIn(("C1", "C2"), relations)
            self.assertNotIn(("C1", "C4"), relations)
            self.assertNotIn(("C6", "C1"), relations)


if __name__ == "__main__":
    unittest.main()
