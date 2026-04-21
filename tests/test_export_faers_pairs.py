import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from export_faers_rxcui_meddra_snomed_pairs import (  # noqa: E402
    load_snomed_names_from_mrconso,
)


class ExportFaersPairsTests(unittest.TestCase):
    def test_load_snomed_names_from_mrconso_returns_best_name_by_code(self):
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            mrconso_path = tmp_path / "MRCONSO.RRF"
            mrconso_path.write_text(
                "C0000000|ENG|P|L0000000|PF|S0000000|Y|A0000000||SC0000000||SNOMEDCT_US|SY|166891009|Low blood glucose|0|N|256|\n"
                "C0000001|ENG|P|L0000001|PF|S0000001|Y|A0000001||SC0000001||SNOMEDCT_US|PT|166891009|Blood glucose decreased|0|N|256|\n",
                encoding="latin-1",
            )

            names = load_snomed_names_from_mrconso(
                str(mrconso_path),
                {"166891009"},
            )
            self.assertEqual(names["166891009"], "Blood glucose decreased")


if __name__ == "__main__":
    unittest.main()
