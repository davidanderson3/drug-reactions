import sys
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from repair_faers_umls_false_unmatched import (  # noqa: E402
    apply_repairs,
    choose_repairs,
    collect_unmatched_concepts,
    migrate_legacy_lab_guardrails,
    scan_umls,
)


def mrconso_row(cui, sab, code, name, tty="PT", is_pref="Y"):
    fields = [
        cui,
        "ENG",
        "P",
        "L1",
        "PF",
        "S1",
        is_pref,
        "A1",
        "",
        code,
        "",
        sab,
        tty,
        code,
        name,
        "0",
        "N",
        "",
    ]
    return "|".join(fields) + "|\n"


class RepairFaersUmlsFalseUnmatchedTests(unittest.TestCase):
    def test_repairs_lab_evidence_same_cui_and_exact_term_matches(self):
        rows = [
            {
                "effect_meddra_id": "1001",
                "effect_name": "Blood glucose increased",
                "preferred_mapping_codes": "",
                "mapping_decision": "wrong_vocabulary_for_snomed",
                "mapping_target_vocab": "LOINC",
                "mapping_guardrail_flags": "lab_qualitative_result_wrong_vocabulary",
                "string_codes": "111",
                "cui_codes": "111",
                "meddra_map_codes": "",
                "snomed_map_codes": "",
                "mondo_codes": "",
                "umls_api_codes": "",
                "any_codes": "111",
                "any_strings": "High glucose level in blood",
            },
            {
                "effect_meddra_id": "1002",
                "effect_name": "Malignant neoplasm progression",
                "preferred_mapping_codes": "",
                "mapping_decision": "no_retained_snomed_map",
                "mapping_guardrail_flags": "",
                "string_codes": "",
                "cui_codes": "",
                "meddra_map_codes": "",
                "snomed_map_codes": "",
                "mondo_codes": "",
                "umls_api_codes": "",
                "any_codes": "",
                "any_strings": "",
            },
            {
                "effect_meddra_id": "1003",
                "effect_name": "Glycosylated haemoglobin",
                "preferred_mapping_codes": "",
                "mapping_decision": "no_retained_snomed_map",
                "mapping_guardrail_flags": "",
                "string_codes": "",
                "cui_codes": "",
                "meddra_map_codes": "",
                "snomed_map_codes": "",
                "mondo_codes": "",
                "umls_api_codes": "",
                "any_codes": "",
                "any_strings": "",
            },
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            mrconso = Path(tmpdir) / "MRCONSO.RRF"
            mrconso.write_text(
                "".join(
                    [
                        mrconso_row("C1", "MDR", "1001", "Blood glucose increased"),
                        mrconso_row("C9", "SNOMEDCT_US", "111", "High glucose level in blood"),
                        mrconso_row("C2", "MDR", "1002", "Malignant neoplasm progression"),
                        mrconso_row("C2", "SNOMEDCT_US", "222", "Malignant neoplasm progression"),
                        mrconso_row("C3", "MDR", "1003", "Glycosylated haemoglobin"),
                        mrconso_row("C4", "SNOMEDCT_US", "333", "Glycosylated hemoglobin"),
                    ]
                ),
                encoding="latin-1",
            )
            grouped = collect_unmatched_concepts(rows)
            umls = scan_umls(mrconso, grouped)
            repairs = choose_repairs(grouped, umls)
            repaired_rows = apply_repairs(rows, repairs, umls)

        self.assertEqual(repaired_rows, 3)
        self.assertEqual(rows[0]["preferred_mapping_codes"], "111")
        self.assertEqual(rows[0]["mapping_target_vocab"], "SNOMEDCT")
        self.assertEqual(rows[0]["mapping_guardrail_flags"], "lab_qualitative_result_context")
        self.assertEqual(rows[1]["preferred_mapping_codes"], "222")
        self.assertEqual(rows[1]["meddra_snomed_mapping_confidence_basis"], "UMLS MedDRA/SNOMED same CUI")
        self.assertEqual(rows[2]["preferred_mapping_codes"], "333")
        self.assertEqual(rows[2]["meddra_snomed_mapping_confidence_basis"], "UMLS exact SNOMED term")

    def test_unresolved_legacy_lab_guardrail_becomes_review_needed(self):
        rows = [
            {
                "effect_name": "Enzyme level increased",
                "preferred_mapping_codes": "",
                "mapping_decision": "wrong_vocabulary_for_snomed",
                "mapping_target_vocab": "LOINC",
                "mapping_guardrail_flags": "lab_qualitative_result_wrong_vocabulary",
            },
            {
                "effect_name": "Blood glucose increased",
                "preferred_mapping_codes": "111",
                "mapping_decision": "accepted_manual_review",
                "mapping_target_vocab": "SNOMEDCT",
                "mapping_guardrail_flags": "lab_qualitative_result_wrong_vocabulary",
            },
        ]

        migrated = migrate_legacy_lab_guardrails(rows)

        self.assertEqual(migrated, 2)
        self.assertEqual(rows[0]["mapping_decision"], "review_needed")
        self.assertEqual(rows[0]["mapping_target_vocab"], "")
        self.assertEqual(rows[0]["mapping_guardrail_flags"], "lab_qualitative_result_context")
        self.assertEqual(rows[1]["mapping_decision"], "accepted_manual_review")
        self.assertEqual(rows[1]["mapping_guardrail_flags"], "lab_qualitative_result_context")


if __name__ == "__main__":
    unittest.main()
