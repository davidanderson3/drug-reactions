import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_faers_meddra_code_summary import build_workbook_rows  # noqa: E402


class BuildFaersMeddraCodeSummaryTests(unittest.TestCase):
    def test_completed_manual_review_is_not_counted_as_unmatched(self):
        mapped_rows = [
            {
                "effect_meddra_id": "1001",
                "effect_name": "Reviewed map",
                "ingredient_names": "semaglutide",
                "faers_case_count": "10",
                "faers_exposed_case_count": "20",
                "preferred_mapping_codes": "111",
                "preferred_mapping_strings": "Reviewed finding",
                "mapping_decision": "accepted_manual_review",
                "mapping_target_vocab": "SNOMEDCT",
            },
            {
                "effect_meddra_id": "1002",
                "effect_name": "Unmatched finding",
                "ingredient_names": "liraglutide",
                "faers_case_count": "8",
                "faers_exposed_case_count": "20",
                "preferred_mapping_codes": "",
                "mapping_decision": "no_retained_snomed_map",
            },
            {
                "effect_meddra_id": "1003",
                "effect_name": "Reviewed no map",
                "ingredient_names": "exenatide",
                "faers_case_count": "6",
                "faers_exposed_case_count": "20",
                "preferred_mapping_codes": "",
                "mapping_decision": "manual_review_no_map",
            },
        ]
        grouped = {
            "1001": [mapped_rows[0]],
            "1002": [mapped_rows[1]],
            "1003": [mapped_rows[2]],
        }

        summary_rows, detail_rows = build_workbook_rows(mapped_rows, grouped, {})
        summary = dict(summary_rows[1:])

        self.assertEqual(summary["Codes with preferred mapping"], "1")
        self.assertEqual(summary["Unmatched codes"], "1")
        self.assertEqual(summary["Codes with manual review accepted"], "1")
        self.assertEqual(summary["Codes with manual review no map"], "1")
        self.assertEqual(len(detail_rows), 4)


if __name__ == "__main__":
    unittest.main()
