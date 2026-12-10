import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_openfda_label_qa import (  # noqa: E402
    compare_section_presence,
    extract_openfda_presence,
    local_section_presence,
    load_reference_labels,
)


class OpenFdaLabelQaTests(unittest.TestCase):
    def test_local_section_presence_collapses_multiple_concept_types(self):
        presence, type_counts = local_section_presence(
            [
                {"concept_type": "indication"},
                {"concept_type": "adverse_reaction"},
                {"concept_type": "drug_interaction_effect"},
                {"concept_type": "drug_interaction"},
            ]
        )

        self.assertTrue(presence["indications"])
        self.assertTrue(presence["adverse_reactions"])
        self.assertTrue(presence["drug_interactions"])
        self.assertEqual(type_counts["drug_interaction"], 1)
        self.assertEqual(type_counts["drug_interaction_effect"], 1)

    def test_extract_openfda_presence_uses_primary_and_table_fields(self):
        presence = extract_openfda_presence(
            {
                "boxed_warning": ["Boxed warning text"],
                "adverse_reactions_table": ["table row"],
                "pharmacokinetics": ["PK summary"],
                "information_for_patients": ["patient note"],
            }
        )

        self.assertTrue(presence["boxed_warning"])
        self.assertTrue(presence["adverse_reactions"])
        self.assertTrue(presence["clinical_pharmacology"])
        self.assertTrue(presence["patient_counseling"])
        self.assertFalse(presence["contraindications"])

    def test_compare_section_presence_flags_openfda_only_and_local_only(self):
        local_presence = {
            "boxed_warning": False,
            "indications": True,
            "contraindications": False,
            "warnings": True,
            "adverse_reactions": True,
            "drug_interactions": False,
            "use_in_specific_populations": False,
            "overdosage": False,
            "clinical_pharmacology": True,
            "patient_counseling": False,
        }
        openfda_presence = {
            "boxed_warning": True,
            "indications": True,
            "contraindications": False,
            "warnings": False,
            "adverse_reactions": True,
            "drug_interactions": False,
            "use_in_specific_populations": False,
            "overdosage": False,
            "clinical_pharmacology": True,
            "patient_counseling": False,
        }

        comparison, mismatch_count, core_mismatch_count, supplemental_mismatch_count = compare_section_presence(
            local_presence,
            openfda_presence,
        )

        self.assertEqual(comparison["boxed_warning"], "openfda_only")
        self.assertEqual(comparison["warnings"], "local_only")
        self.assertEqual(comparison["indications"], "matched_yes")
        self.assertEqual(mismatch_count, 2)
        self.assertEqual(core_mismatch_count, 2)
        self.assertEqual(supplemental_mismatch_count, 0)

    def test_compare_section_presence_handles_missing_record(self):
        comparison, mismatch_count, core_mismatch_count, supplemental_mismatch_count = compare_section_presence(
            {"indications": True},
            {},
            openfda_available=False,
        )

        self.assertTrue(all(status == "no_openfda_record" for status in comparison.values()))
        self.assertEqual(mismatch_count, 0)
        self.assertEqual(core_mismatch_count, 0)
        self.assertEqual(supplemental_mismatch_count, 0)

    def test_load_reference_labels_prefers_dailymed_title_rows(self):
        labels = load_reference_labels(REPO_ROOT / "data" / "reference" / "glp1_target_drugs.csv")
        by_set_id = {row["set_id"]: row for row in labels}

        byetta = by_set_id["53d03c03-ebf7-418d-88a8-533eabd2ee4f"]

        self.assertEqual(byetta["alias_type"], "dailymed_title")
        self.assertIn("BYETTA", byetta["title"])


if __name__ == "__main__":
    unittest.main()
