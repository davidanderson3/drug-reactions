import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from reconcile_faers_mapped_after_meddra_recode import reconcile_rows  # noqa: E402


class ReconcileFaersMappedAfterMeddraRecodeTests(unittest.TestCase):
    def setUp(self):
        self.base_columns = ["ingredient_id", "effect_meddra_id", "effect_name"]
        self.output_columns = self.base_columns + [
            "string_codes",
            "string_strings",
            "cui_codes",
            "cui_strings",
            "meddra_map_codes",
            "meddra_map_strings",
            "snomed_map_codes",
            "snomed_map_strings",
            "ohdsi_codes",
            "ohdsi_strings",
            "mondo_codes",
            "mondo_strings",
            "umls_api_codes",
            "umls_api_strings",
            "pubmedbert_codes",
            "pubmedbert_strings",
            "snomed_broader_codes",
            "snomed_broader_strings",
            "snomed_broader_child_codes",
            "snomed_broader_child_strings",
            "mdr_parent_snomed_code",
            "mdr_parent_snomed_string",
            "preferred_mapping_codes",
            "preferred_mapping_strings",
            "meddra_snomed_mapping_confidence",
            "meddra_snomed_mapping_confidence_score",
            "meddra_snomed_mapping_quality_rating",
            "meddra_snomed_mapping_confidence_basis",
            "mapping_decision",
            "mapping_target_vocab",
            "any_codes",
            "any_strings",
        ]

    def test_wrong_code_same_name_does_not_supply_mapping_template(self):
        base = [{"ingredient_id": "1", "effect_meddra_id": "10010071", "effect_name": "Coma"}]
        old = [{
            "ingredient_id": "1",
            "effect_meddra_id": "10053877",
            "effect_name": "Coma",
            "cui_codes": "123",
            "preferred_mapping_codes": "123",
            "preferred_mapping_strings": "Wrong concept",
            "mapping_decision": "accepted_automatic",
        }]

        rows, copied, reset = reconcile_rows(
            base, old, self.base_columns, self.output_columns, {"123": "Wrong concept"}
        )

        self.assertEqual((copied, reset), (0, 1))
        self.assertEqual(rows[0]["preferred_mapping_codes"], "")
        self.assertEqual(rows[0]["mapping_decision"], "no_retained_snomed_map")

    def test_unchanged_mapping_is_kept_but_ohdsi_is_not_authority(self):
        base = [{"ingredient_id": "1", "effect_meddra_id": "10028813", "effect_name": "Nausea"}]
        old = [{
            **base[0],
            "cui_codes": "422587007",
            "cui_strings": "422587007",
            "ohdsi_codes": "999",
            "ohdsi_strings": "OHDSI concept",
            "preferred_mapping_codes": "422587007",
            "preferred_mapping_strings": "422587007",
            "meddra_snomed_mapping_confidence_score": "0.98",
            "mapping_decision": "accepted_automatic",
        }]

        rows, copied, reset = reconcile_rows(
            base,
            old,
            self.base_columns,
            self.output_columns,
            {"422587007": "Nausea", "999": "OHDSI concept"},
        )

        self.assertEqual((copied, reset), (1, 0))
        self.assertEqual(rows[0]["preferred_mapping_codes"], "422587007")
        self.assertEqual(rows[0]["preferred_mapping_strings"], "Nausea")
        self.assertEqual(rows[0]["ohdsi_codes"], "")

    def test_ohdsi_only_automatic_mapping_is_cleared(self):
        base = [{"ingredient_id": "1", "effect_meddra_id": "10076309", "effect_name": "Product use issue"}]
        old = [{
            **base[0],
            "ohdsi_codes": "116224001",
            "preferred_mapping_codes": "116224001",
            "preferred_mapping_strings": "Complication of procedure",
            "mapping_decision": "accepted_automatic",
        }]

        rows, _copied, _reset = reconcile_rows(
            base,
            old,
            self.base_columns,
            self.output_columns,
            {"116224001": "Complication of procedure"},
        )

        self.assertEqual(rows[0]["preferred_mapping_codes"], "")
        self.assertEqual(rows[0]["ohdsi_codes"], "")

    def test_manual_post_release_code_is_preserved(self):
        base = [{"ingredient_id": "1", "effect_meddra_id": "1001", "effect_name": "Reviewed"}]
        old = [{
            **base[0],
            "preferred_mapping_codes": "1388584008",
            "preferred_mapping_strings": "Gastric dilatation",
            "mapping_decision": "accepted_manual_review",
        }]

        rows, _copied, _reset = reconcile_rows(
            base, old, self.base_columns, self.output_columns, {}
        )

        self.assertEqual(rows[0]["preferred_mapping_codes"], "1388584008")
        self.assertEqual(rows[0]["preferred_mapping_strings"], "Gastric dilatation")


if __name__ == "__main__":
    unittest.main()
