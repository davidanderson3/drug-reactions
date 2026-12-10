import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from apply_faers_manual_review_overrides import apply_manual_review_to_row  # noqa: E402


class ApplyFaersManualReviewOverridesTests(unittest.TestCase):
    def test_applies_reviewed_sctid_and_preserves_umls_disagreement_as_guardrail(self):
        row = {
            "mapping_decision": "no_retained_snomed_map",
            "mapping_guardrail_flags": "",
            "any_codes": "111",
            "any_strings": "Existing concept",
            "mdr_parent_snomed_code": "222",
        }
        review = {
            "manual_target_vocab": "SNOMEDCT",
            "manual_target_code": "999",
            "manual_target_name": "Reviewed concept",
            "manual_review_equivalency": "Equivalent",
            "manual_review_comment": "Reviewed",
            "manual_review_automap_issue": "",
        }

        changed = apply_manual_review_to_row(row, review, active_snomed_codes=set())

        self.assertTrue(changed)
        self.assertEqual(row["preferred_mapping_codes"], "999")
        self.assertEqual(row["mapping_decision"], "accepted_manual_review")
        self.assertIn("manual_review_target_not_in_umls", row["mapping_guardrail_flags"])
        self.assertEqual(row["mdr_parent_snomed_code"], "")

    def test_latest_review_replaces_stale_accepted_manual_target(self):
        row = {
            "mapping_decision": "accepted_manual_review",
            "preferred_mapping_codes": "111",
            "preferred_mapping_strings": "Old target",
            "mapping_guardrail_flags": "manual_review_target_not_in_umls",
            "any_codes": "111",
            "any_strings": "Old target",
        }
        review = {
            "manual_target_vocab": "SNOMEDCT",
            "manual_target_code": "222",
            "manual_target_name": "Current target",
        }

        changed = apply_manual_review_to_row(row, review, active_snomed_codes={"222"})

        self.assertTrue(changed)
        self.assertEqual(row["preferred_mapping_codes"], "222")
        self.assertEqual(row["preferred_mapping_strings"], "Current target")
        self.assertNotIn("manual_review_target_not_in_umls", row["mapping_guardrail_flags"])

    def test_no_map_review_clears_existing_automatic_mapping(self):
        row = {
            "mapping_decision": "accepted_automatic",
            "preferred_mapping_codes": "116224001",
            "preferred_mapping_strings": "Complication of procedure",
            "mapping_guardrail_flags": "manual_review_target_not_in_umls | other_flag",
            "mdr_parent_snomed_code": "222",
        }
        review = {
            "manual_target_vocab": "SNOMEDCT",
            "manual_target_code": "",
            "manual_target_name": "",
            "manual_review_comment": "No sufficiently specific SNOMED concept.",
        }

        changed = apply_manual_review_to_row(row, review, active_snomed_codes=set())

        self.assertTrue(changed)
        self.assertEqual(row["preferred_mapping_codes"], "")
        self.assertEqual(row["mapping_decision"], "manual_review_no_map")
        self.assertEqual(row["meddra_snomed_mapping_confidence_score"], "0.00")
        self.assertEqual(row["mdr_parent_snomed_code"], "")
        self.assertEqual(row["mapping_guardrail_flags"], "other_flag")

    def test_wrong_vocabulary_review_is_a_completed_manual_disposition(self):
        row = {
            "mapping_decision": "accepted_automatic",
            "preferred_mapping_codes": "999",
            "preferred_mapping_strings": "Not a measurement code",
        }
        review = {
            "manual_target_vocab": "LOINC",
            "manual_target_code": "1234-5",
            "manual_target_name": "Measurement",
        }

        apply_manual_review_to_row(row, review, active_snomed_codes=set())

        self.assertEqual(row["preferred_mapping_codes"], "")
        self.assertEqual(row["mapping_decision"], "manual_review_wrong_vocabulary")
        self.assertEqual(row["mapping_target_vocab"], "LOINC")


if __name__ == "__main__":
    unittest.main()
