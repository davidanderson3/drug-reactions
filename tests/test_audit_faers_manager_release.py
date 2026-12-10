import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from audit_faers_manager_release import audit_rows  # noqa: E402


class AuditFaersManagerReleaseTests(unittest.TestCase):
    def test_clean_umls_mapping_passes(self):
        rows = [{
            "ingredient_id": "1",
            "effect_meddra_id": "10028813",
            "effect_name": "Nausea",
            "preferred_mapping_codes": "422587007",
            "preferred_mapping_strings": "Nausea",
            "cui_codes": "422587007",
            "mapping_decision": "accepted_automatic",
            "ohdsi_codes": "",
        }]

        errors, warnings, metrics = audit_rows(
            rows,
            {"10028813": {"nausea"}},
            {"422587007": {"Nausea"}},
        )

        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])
        self.assertEqual(metrics["preferred_rows"], 1)

    def test_semantic_release_blockers_are_detected(self):
        rows = [{
            "ingredient_id": "1",
            "effect_meddra_id": "10033610",
            "effect_name": "Pancreatic carcinoma metastatic",
            "preferred_mapping_codes": "372003004",
            "preferred_mapping_strings": "Primary malignant neoplasm of pancreas",
            "mapping_decision": "accepted_automatic",
            "ohdsi_codes": "116224001",
        }]

        errors, _warnings, _metrics = audit_rows(
            rows,
            {"10033610": {"pancreatic carcinoma metastatic"}},
            {"372003004": {"Primary malignant neoplasm of pancreas"}},
        )

        self.assertTrue(any("OHDSI" in error for error in errors))
        self.assertTrue(any("metastatic" in error for error in errors))

    def test_reviewed_post_release_code_is_warning_not_error(self):
        rows = [{
            "ingredient_id": "1",
            "effect_meddra_id": "10017779",
            "effect_name": "Gastric dilatation",
            "preferred_mapping_codes": "1388584008",
            "preferred_mapping_strings": "Gastric dilatation",
            "mapping_decision": "accepted_manual_review",
            "ohdsi_codes": "",
        }]

        errors, warnings, metrics = audit_rows(
            rows,
            {"10017779": {"gastric dilatation"}},
            {},
        )

        self.assertEqual(errors, [])
        self.assertEqual(metrics["manual_post_release_codes"], 1)
        self.assertIn("1388584008", warnings[0])

    def test_multiple_display_names_for_one_meddra_code_are_rejected(self):
        rows = [
            {
                "ingredient_id": "1",
                "effect_meddra_id": "10083622",
                "effect_name": "Attention deficit hyperactivity disorder",
                "preferred_mapping_codes": "",
                "mapping_decision": "no_retained_snomed_map",
                "ohdsi_codes": "",
            },
            {
                "ingredient_id": "2",
                "effect_meddra_id": "10083622",
                "effect_name": "Attention deficit/hyperactivity disorder",
                "preferred_mapping_codes": "",
                "mapping_decision": "no_retained_snomed_map",
                "ohdsi_codes": "",
            },
        ]

        errors, _warnings, _metrics = audit_rows(
            rows,
            {"10083622": {"attention deficit hyperactivity disorder"}},
            {},
        )

        self.assertTrue(any("multiple effect names" in error for error in errors))


if __name__ == "__main__":
    unittest.main()
