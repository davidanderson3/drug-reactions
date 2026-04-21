import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_faers_rxcui_meddra_snomed_mapped import (  # noqa: E402
    apply_manual_parent_fallback_metadata,
    manual_parent_confidence,
    manual_parent_confidence_basis,
    resolve_alias_combined_row,
    resolve_combined_row,
)


class BuildFaersMappedTests(unittest.TestCase):
    def test_manual_parent_confidence_caps_high_to_medium(self):
        self.assertEqual(manual_parent_confidence("high"), ("medium", "0.62"))
        self.assertEqual(manual_parent_confidence("medium"), ("low", "0.48"))
        self.assertEqual(manual_parent_confidence("low"), ("low", "0.32"))

    def test_manual_parent_confidence_basis_mentions_parent_term(self):
        basis = manual_parent_confidence_basis(
            {"parent_term": "Underdose"},
            {"meddra_snomed_mapping_confidence_basis": "MedDRA->SNOMED map; single preferred code retained"},
        )
        self.assertIn("Underdose", basis)
        self.assertIn("parent mapping basis", basis)

    def test_apply_manual_parent_fallback_metadata_sets_lower_confidence(self):
        row = {
            "preferred_mapping_codes": "448152000",
            "preferred_mapping_strings": "Medication dose too low",
            "mdr_parent_meddra_code": "",
            "mdr_parent_meddra_term": "",
            "mdr_parent_meddra_tty": "",
            "mdr_parent_snomed_code": "",
            "mdr_parent_snomed_string": "",
            "mdr_parent_snomed_confidence": "",
            "mdr_parent_snomed_reason": "",
            "meddra_snomed_mapping_confidence": "",
            "meddra_snomed_mapping_confidence_score": "",
            "meddra_snomed_mapping_confidence_basis": "",
            "meddra_snomed_mapping_quality_rating": "",
        }
        apply_manual_parent_fallback_metadata(
            row,
            {"parent_code": "10057362", "parent_term": "Underdose"},
            {
                "meddra_snomed_mapping_confidence": "high",
                "meddra_snomed_mapping_confidence_basis": "MedDRA->SNOMED map; single preferred code retained",
            },
        )
        self.assertEqual(row["mdr_parent_meddra_code"], "10057362")
        self.assertEqual(row["mdr_parent_meddra_term"], "Underdose")
        self.assertEqual(row["mdr_parent_snomed_code"], "448152000")
        self.assertEqual(row["mdr_parent_snomed_confidence"], "medium")
        self.assertEqual(row["meddra_snomed_mapping_confidence"], "medium")
        self.assertEqual(row["meddra_snomed_mapping_confidence_score"], "0.62")
        self.assertEqual(row["meddra_snomed_mapping_quality_rating"], "7")

    def test_resolve_combined_row_prefers_exact_term_row_when_code_row_is_broader(self):
        by_code = {
            "10020564": [
                {
                    "term": "Hyperadrenocorticism",
                    "preferred_mapping_codes": "47270006, 275437005",
                }
            ]
        }
        by_term = {
            "hyperadrenalism": [
                {
                    "term": "Hyperadrenalism",
                    "preferred_mapping_codes": "237744009",
                }
            ]
        }

        resolved = resolve_combined_row("10020564", "Hyperadrenalism", by_code, by_term)

        self.assertEqual(resolved["term"], "Hyperadrenalism")
        self.assertEqual(resolved["preferred_mapping_codes"], "237744009")

    def test_resolve_alias_combined_row_uses_direct_device_failure_alias(self):
        by_code = {
            "10056871": [
                {
                    "term": "Device failure",
                    "preferred_mapping_codes": "1156074004",
                }
            ]
        }
        by_term = {
            "device failure": [
                {
                    "term": "Device failure",
                    "preferred_mapping_codes": "1156074004",
                }
            ]
        }

        resolved = resolve_alias_combined_row("10012587", "Device leakage", by_code, by_term)

        self.assertEqual(resolved["term"], "Device failure")
        self.assertEqual(resolved["preferred_mapping_codes"], "1156074004")


if __name__ == "__main__":
    unittest.main()
