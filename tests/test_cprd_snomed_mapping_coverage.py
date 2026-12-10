import gzip
import pickle
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_cprd_snomed_mapping_coverage import (  # noqa: E402
    direct_mondo_mappings_for_seeds,
    load_umls_indexes,
    parse_cprd_snomed,
)


class CprdSnomedMappingCoverageTests(unittest.TestCase):
    def test_load_umls_indexes_returns_snomed_and_meddra_reverse_indexes(self):
        with TemporaryDirectory() as tmpdir:
            cache = Path(tmpdir) / "mrconso.pkl.gz"
            with gzip.open(cache, "wb") as handle:
                pickle.dump(
                    {
                        "snomed_by_cui": {
                            "C1": [{"code": "100", "str": "Finding"}]
                        },
                        "mdr_by_cui": {
                            "C1": [{"code": "200", "str": "Reaction"}]
                        },
                    },
                    handle,
                )

            indexes = load_umls_indexes(cache)

        self.assertEqual(indexes[2]["100"], {"C1"})
        self.assertEqual(indexes[3]["200"], {"C1"})

    def test_mondo_target_is_terminal_and_cannot_fan_out_through_shared_xref(self):
        index = {
            "object_to_mondo": {
                "SCTID:100": [{"mondo_id": "MONDO:1", "predicate": "exactMatch"}],
                "ICD9:shared": [
                    {"mondo_id": "MONDO:1", "predicate": "hasDbXref"},
                    {"mondo_id": "MONDO:2", "predicate": "hasDbXref"},
                ],
            },
            "mondo_to_objects": {
                "MONDO:1": [
                    {"object_id": "SCTID:100"},
                    {"object_id": "ICD9:shared"},
                ],
                "MONDO:2": [{"object_id": "ICD9:shared"}],
            },
        }

        mappings = direct_mondo_mappings_for_seeds({"SCTID:100"}, index)

        self.assertEqual(set(mappings), {"MONDO:1"})

    def test_parses_plain_and_csv_quoted_rows_and_deduplicates_codes(self):
        with TemporaryDirectory() as tmpdir:
            source = Path(tmpdir) / "CPRD.txt"
            source.write_text(
                "SNOMED-CT 10509002: Acute bronchitis\n"
                "SNOMED-CT 10509002: Acute bronchitis\n"
                '"SNOMED-CT 275297005: Diarrhea and vomiting, symptom"\n',
                encoding="utf-8",
            )
            parsed = parse_cprd_snomed(source)

        self.assertEqual(
            parsed,
            {
                "10509002": "Acute bronchitis",
                "275297005": "Diarrhea and vomiting, symptom",
            },
        )


if __name__ == "__main__":
    unittest.main()
