import csv
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from export_faers_glp1_four_ingredient_report_counts_with_ids import (  # noqa: E402
    FIELDNAMES,
    format_mondo_mapping,
    load_mondo_meddra_bridge,
)


class ExportFaersGlp1FourIngredientReportCountsWithIdsTests(unittest.TestCase):
    def test_fieldnames_keep_concept_names_before_ids(self):
        self.assertEqual(
            FIELDNAMES,
            [
                "ingredient_name",
                "ingredient_rxcui",
                "adverse_event_name",
                "adverse_event_meddra_id",
                "ingredient_adverse_event_case_count",
                "adverse_event_snomed_ct_names",
                "adverse_event_snomed_ct_ids",
                "adverse_event_mondo_names",
                "adverse_event_mondo_ids",
                "faers_adverse_event_case_count",
            ],
        )

    def test_mondo_bridge_formats_direct_and_umls_routes(self):
        with TemporaryDirectory() as tmpdir:
            paths_csv = Path(tmpdir) / "mondo_meddra_paths.csv"
            with paths_csv.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=["path_kind", "meddra_code", "mondo_id", "mondo_name"],
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "path_kind": "direct_mondo_meddra",
                            "meddra_code": "10012671",
                            "mondo_id": "MONDO:0012819",
                            "mondo_name": "diabetic ketoacidosis",
                        },
                        {
                            "path_kind": "indirect_umls_source_xref",
                            "meddra_code": "10012671",
                            "mondo_id": "MONDO:0012819",
                            "mondo_name": "diabetic ketoacidosis",
                        },
                        {
                            "path_kind": "indirect_umls_source_xref",
                            "meddra_code": "10012671",
                            "mondo_id": "MONDO:9999999",
                            "mondo_name": "example related disease",
                        },
                        {
                            "path_kind": "unsupported_route",
                            "meddra_code": "10012671",
                            "mondo_id": "MONDO:0000000",
                            "mondo_name": "ignored disease",
                        },
                    ]
                )

            bridge = load_mondo_meddra_bridge(paths_csv)
            mapping = format_mondo_mapping(bridge["10012671"])

        self.assertEqual(mapping["adverse_event_mondo_ids"], "MONDO:0012819 | MONDO:9999999")
        self.assertEqual(
            mapping["adverse_event_mondo_names"],
            "diabetic ketoacidosis | example related disease",
        )
        self.assertEqual(
            set(mapping),
            {"adverse_event_mondo_ids", "adverse_event_mondo_names"},
        )


if __name__ == "__main__":
    unittest.main()
