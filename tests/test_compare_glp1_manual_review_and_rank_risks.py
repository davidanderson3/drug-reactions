import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from compare_glp1_manual_review_and_rank_risks import (  # noqa: E402
    compare_review_and_mapping,
    rank_suspicious_successes,
    suggest_better_mapping,
)


class CompareGlp1ManualReviewAndRankRisksTests(unittest.TestCase):
    def test_rank_suspicious_successes_excludes_manual_review_codes_and_decisions(self):
        mapped_by_code = {
            "1001": [
                {
                    "effect_meddra_id": "1001",
                    "effect_name": "Candidate one",
                    "preferred_mapping_codes": "111",
                    "preferred_mapping_strings": "Match one",
                    "mapping_decision": "accepted_automatic",
                    "mapping_guardrail_flags": "",
                    "meddra_snomed_mapping_confidence_score": "0.95",
                    "faers_case_count": "5",
                }
            ],
            "1002": [
                {
                    "effect_meddra_id": "1002",
                    "effect_name": "Manual review accepted",
                    "preferred_mapping_codes": "222",
                    "preferred_mapping_strings": "Match two",
                    "mapping_decision": "accepted_manual_review",
                    "mapping_guardrail_flags": "",
                    "meddra_snomed_mapping_confidence_score": "0.95",
                    "faers_case_count": "4",
                }
            ],
            "1003": [
                {
                    "effect_meddra_id": "1003",
                    "effect_name": "Manual review flagged",
                    "preferred_mapping_codes": "333",
                    "preferred_mapping_strings": "Match three",
                    "mapping_decision": "manual_review_wrong_vocabulary",
                    "mapping_guardrail_flags": "",
                    "meddra_snomed_mapping_confidence_score": "0.95",
                    "faers_case_count": "3",
                }
            ],
            "1004": [
                {
                    "effect_meddra_id": "1004",
                    "effect_name": "Excluded by code",
                    "preferred_mapping_codes": "444",
                    "preferred_mapping_strings": "Match four",
                    "mapping_decision": "accepted_automatic",
                    "mapping_guardrail_flags": "",
                    "meddra_snomed_mapping_confidence_score": "0.95",
                    "faers_case_count": "2",
                }
            ],
        }

        ranked = rank_suspicious_successes(mapped_by_code, excluded_codes={"1004"})
        self.assertEqual([row["effect_meddra_id"] for row in ranked], ["1001"])

    def test_suggestion_rejects_depression_motion_homonym(self):
        row = {
            "effect_name": "Depression",
            "preferred_mapping_codes": "111",
            "preferred_mapping_strings": "Depressive disorder",
            "any_codes": "111, 255339005",
            "any_strings": "Depressive disorder, Depression - motion",
        }

        code, name, reason = suggest_better_mapping(row)

        self.assertEqual((code, name, reason), ("", "", ""))

    def test_comparison_uses_latest_no_map_override(self):
        comparison = compare_review_and_mapping(
            {"1001": {"SCTID": "111"}},
            {
                "1001": [
                    {
                        "preferred_mapping_codes": "",
                        "mapping_decision": "manual_review_no_map",
                    }
                ]
            },
            {
                "1001": {
                    "manual_target_vocab": "SNOMEDCT",
                    "manual_target_code": "",
                }
            },
        )

        self.assertEqual(comparison["matched"], 1)
        self.assertEqual(comparison["mismatched"], 0)
        self.assertEqual(comparison["no_map"], 1)


if __name__ == "__main__":
    unittest.main()
