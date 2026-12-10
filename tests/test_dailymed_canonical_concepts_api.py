import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_dailymed_canonical_concepts_api import (  # noqa: E402
    build_label_payload,
    build_label_review_prompt,
    build_bucket_final_payloads,
    build_bucket_shard_payloads,
    extract_output_text,
    merge_label_reviews,
)


class DailyMedCanonicalConceptsApiTests(unittest.TestCase):
    def test_build_label_payload_groups_sections_and_current_concepts(self):
        reference_entry = {
            "ingredient_id": "123",
            "ingredient_name": "semaglutide",
            "set_id": "abc",
            "title": "OZEMPIC (SEMAGLUTIDE) INJECTION, SOLUTION [TEST]",
        }
        label_sections = [
            {
                "section_number": "5",
                "section_title": "Warnings and Precautions",
                "subsection_title": "Acute Pancreatitis",
                "text": "Warn about pancreatitis.",
            },
            {
                "section_number": "8",
                "section_title": "Use in Specific Populations",
                "subsection_title": "Pregnancy",
                "text": "Pregnancy risk summary.",
            },
        ]
        label_concepts = [
            {
                "concept_bucket": "Warnings and precautions",
                "concept_term": "Acute Pancreatitis",
            },
            {
                "concept_bucket": "Warnings and precautions",
                "concept_term": "Acute Pancreatitis",
            },
            {
                "concept_bucket": "Use in specific populations",
                "concept_term": "Pregnancy",
            },
        ]

        payload = build_label_payload(reference_entry, label_sections, label_concepts)

        self.assertEqual(payload["ingredient_name"], "semaglutide")
        self.assertEqual(payload["set_id"], "abc")
        self.assertEqual(len(payload["sections"]), 2)
        self.assertEqual(
            payload["current_concepts_by_bucket"],
            {
                "Use in specific populations": ["Pregnancy"],
                "Warnings and precautions": ["Acute Pancreatitis"],
            },
        )

    def test_build_label_review_prompt_includes_sections_and_current_concepts(self):
        payload = {
            "ingredient_id": "123",
            "ingredient_name": "semaglutide",
            "set_id": "abc",
            "label_display_name": "OZEMPIC / OZEMPIC (SEMAGLUTIDE) INJECTION, SOLUTION",
            "label_title": "OZEMPIC (SEMAGLUTIDE) INJECTION, SOLUTION [TEST]",
            "current_concepts_by_bucket": {
                "Warnings and precautions": ["Acute Pancreatitis"],
            },
            "sections": [
                {
                    "section_number": "5",
                    "section_title": "Warnings and Precautions",
                    "subsection_title": "Acute Pancreatitis",
                    "text": "Observe patients for pancreatitis.",
                }
            ],
        }

        prompt = build_label_review_prompt(payload)

        self.assertIn("Allowed concept buckets:", prompt)
        self.assertIn("Acute Pancreatitis", prompt)
        self.assertIn("Observe patients for pancreatitis.", prompt)
        self.assertIn(payload["set_id"], prompt)

    def test_extract_output_text_prefers_output_text_and_falls_back_to_message_content(self):
        self.assertEqual(
            extract_output_text({"output_text": '{"ok": true}'}),
            '{"ok": true}',
        )
        self.assertEqual(
            extract_output_text(
                {
                    "output": [
                        {
                            "type": "message",
                            "content": [{"type": "output_text", "text": '{"ok": true}'}],
                        }
                    ]
                }
            ),
            '{"ok": true}',
        )

    def test_merge_label_reviews_dedupes_same_canonical_concept_across_labels(self):
        merged = merge_label_reviews(
            [
                {
                    "label_display_name": "Label A",
                    "set_id": "a",
                    "concepts": [
                        {
                            "canonical_term": "Risk of thyroid C-cell tumors",
                            "concept_bucket": "Warnings and precautions",
                            "concept_type": "warning_precaution",
                            "evidence_section_number": "5",
                            "evidence_section_title": "Risk of Thyroid C-Cell Tumors",
                            "source_terms": ["Mass of body structure", "Risk of Thyroid C-Cell Tumors"],
                            "decision_reason": "Normalized noisy mapping to the actual warning concept.",
                            "confidence": "high",
                        }
                    ],
                },
                {
                    "label_display_name": "Label B",
                    "set_id": "b",
                    "concepts": [
                        {
                            "canonical_term": "Risk of thyroid C-cell tumors",
                            "concept_bucket": "Warnings and precautions",
                            "concept_type": "warning_precaution",
                            "evidence_section_number": "1",
                            "evidence_section_title": "WARNING: RISK OF THYROID C-CELL TUMORS",
                            "source_terms": ["Neoplasm of thyroid gland"],
                            "decision_reason": "Same concept retained from boxed warning evidence.",
                            "confidence": "medium",
                        }
                    ],
                },
            ]
        )

        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["canonical_term"], "Risk of thyroid C-cell tumors")
        self.assertEqual(merged[0]["label_count"], 2)
        self.assertIn("Label A", merged[0]["labels"])
        self.assertIn("Label B", merged[0]["labels"])
        self.assertIn("Mass of body structure", merged[0]["source_terms"])
        self.assertIn("Neoplasm of thyroid gland", merged[0]["source_terms"])

    def test_build_bucket_shard_payloads_chunks_large_bucket(self):
        merged_rows = []
        for index in range(5):
            merged_rows.append(
                {
                    "canonical_term": f"Concept {index}",
                    "concept_bucket": "Warnings and precautions",
                    "concept_type": "warning_precaution",
                    "label_count": "3",
                    "labels": "Label A | Label B | Label C",
                    "set_ids": "a | b | c",
                    "evidence_sections": "5|Warnings and Precautions",
                    "source_terms": "Source A | Source B",
                    "confidence_levels": "high",
                    "decision_reasons": "Reason",
                }
            )

        payloads = build_bucket_shard_payloads(merged_rows, shard_size=2, sample_limit=2)

        self.assertEqual(len(payloads), 3)
        self.assertEqual(payloads[0][0], "Warnings and precautions__part_1")
        self.assertEqual(len(payloads[0][1]["candidate_concepts"]), 2)
        self.assertEqual(len(payloads[2][1]["candidate_concepts"]), 1)

    def test_build_bucket_final_payloads_dedupes_candidates_within_bucket(self):
        shard_rows = [
            {
                "canonical_term": "Risk of thyroid C-cell tumors",
                "concept_bucket": "Warnings and precautions",
                "concept_type": "warning_precaution",
                "label_count": 8,
                "source_terms": "Mass of body structure | Risk of Thyroid C-Cell Tumors",
                "confidence_levels": "high",
                "decision_reasons": "Reason 1",
            },
            {
                "canonical_term": "Risk of thyroid C-cell tumors",
                "concept_bucket": "Warnings and precautions",
                "concept_type": "warning_precaution",
                "label_count": 12,
                "source_terms": "Neoplasm of thyroid gland",
                "confidence_levels": "medium",
                "decision_reasons": "Reason 2",
            },
        ]

        payloads = build_bucket_final_payloads(shard_rows, sample_limit=10)

        self.assertEqual(len(payloads), 1)
        self.assertEqual(payloads[0][0], "Warnings and precautions")
        concepts = payloads[0][1]["candidate_concepts"]
        self.assertEqual(len(concepts), 1)
        self.assertEqual(concepts[0]["label_count"], 12)
        self.assertIn("Mass of body structure", concepts[0]["source_terms"])
        self.assertIn("Neoplasm of thyroid gland", concepts[0]["source_terms"])


if __name__ == "__main__":
    unittest.main()
