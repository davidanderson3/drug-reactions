import sys
import unittest
import csv
import re
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_dailymed_glp1_canonical_concepts as canonical_mod  # noqa: E402
from build_dailymed_glp1_canonical_concepts import (  # noqa: E402
    build_exact_mapping_lookups,
    by_label_output_rows,
    decide_raw_concept,
    dedupe_by_label,
    mapping_for_canonical,
)


class DailyMedGlp1CanonicalConceptTests(unittest.TestCase):
    def test_warning_noise_is_normalized_to_thyroid_c_cell_tumor_risk(self):
        decision = decide_raw_concept("Warnings and precautions", "Mass of body structure")

        self.assertEqual(decision["decision"], "normalize")
        self.assertEqual(decision["canonical_term"], "Risk of thyroid C-cell tumors")
        self.assertEqual(decision["canonical_bucket"], "Warnings and precautions")

    def test_clinical_pharmacology_noise_is_dropped(self):
        decision = decide_raw_concept("Clinical pharmacology", "Glaucoma due to combination of mechanisms")

        self.assertEqual(decision["decision"], "drop")
        self.assertEqual(decision["canonical_term"], "")

    def test_clinical_pharmacology_concepts_are_otherwise_kept(self):
        decision = decide_raw_concept("Clinical pharmacology", "Mechanism of action")

        self.assertEqual(decision["decision"], "keep")
        self.assertEqual(decision["canonical_term"], "Mechanism of action")
        self.assertEqual(decision["canonical_bucket"], "Clinical pharmacology")

    def test_use_in_specific_populations_noise_is_normalized_to_true_heading(self):
        decision = decide_raw_concept("Use in specific populations", "Senile dermatosis")

        self.assertEqual(decision["decision"], "normalize")
        self.assertEqual(decision["canonical_term"], "Geriatric use")
        self.assertEqual(decision["canonical_bucket"], "Use in specific populations")

    def test_adverse_reaction_label_text_is_preserved(self):
        decision = decide_raw_concept("Postmarketing reactions", "Anaphylactic reaction")

        self.assertEqual(decision["decision"], "keep")
        self.assertEqual(decision["canonical_term"], "Anaphylactic reaction")
        self.assertEqual(decision["canonical_bucket"], "Postmarketing reactions")

    def test_by_label_output_exposes_mapping_quality_rating(self):
        rows = [
            {
                "canonical_term": "Nausea",
                "concept_type": "adverse_reaction",
                "resolver_mapping_confidence": "high",
            }
        ]

        output = by_label_output_rows(rows)

        self.assertEqual(output[0]["extracted_term"], "Nausea")
        self.assertEqual(output[0]["mapping_quality_rating"], "high")

    def test_special_safety_finding_label_text_is_preserved(self):
        decision = decide_raw_concept("Special safety findings", "Papillary thyroid cancer")

        self.assertEqual(decision["decision"], "keep")
        self.assertEqual(decision["canonical_term"], "Papillary thyroid cancer")
        self.assertEqual(decision["canonical_bucket"], "Special safety findings")

    def test_dedupe_by_label_merges_sources_for_same_canonical_concept(self):
        rows = [
            {
                "ingredient_id": "1",
                "ingredient_name": "semaglutide",
                "set_id": "abc",
                "label_display_name": "OZEMPIC",
                "label_title": "OZEMPIC [TEST]",
                "canonical_term": "Risk of thyroid C-cell tumors",
                "concept_bucket": "Warnings and precautions",
                "concept_type": "warning_precaution",
                "source_kind": "current_concept",
                "source_term": "Mass of body structure",
                "source_bucket": "Warnings and precautions",
                "supporting_section_numbers": "5",
                "decision_reason": "x",
            },
            {
                "ingredient_id": "1",
                "ingredient_name": "semaglutide",
                "set_id": "abc",
                "label_display_name": "OZEMPIC",
                "label_title": "OZEMPIC [TEST]",
                "canonical_term": "Risk of thyroid C-cell tumors",
                "concept_bucket": "Warnings and precautions",
                "concept_type": "warning_precaution",
                "source_kind": "section_title",
                "source_term": "Risk of Thyroid C-Cell Tumors",
                "source_bucket": "Warnings and precautions",
                "supporting_section_numbers": "5",
                "decision_reason": "y",
            },
        ]

        deduped = dedupe_by_label(rows)

        self.assertEqual(len(deduped), 1)
        self.assertIn("Mass of body structure", deduped[0]["source_terms"])
        self.assertIn("Risk of Thyroid C-Cell Tumors", deduped[0]["source_terms"])
        self.assertIn("current_concept", deduped[0]["source_kinds"])
        self.assertIn("section_title", deduped[0]["source_kinds"])

    def test_generated_canonical_file_has_no_known_noise_terms(self):
        path = REPO_ROOT / "data" / "reference" / "dailymed_glp1_canonical_concepts.csv"
        bad_terms = {
            "Mass of body structure",
            "Neoplasm of thyroid gland",
            "Glaucoma due to combination of mechanisms",
            "Passivity of volitional acts",
            "Senile dermatosis",
            "Locked pediatric trigger thumb",
            "Abnormal liver function",
            "Disorder of lactation",
            "Presentation of pregnancy",
            "Aniridia type 1",
            "Clinical infection",
            "Caffeine use disorder",
        }

        with path.open("r", encoding="utf-8", newline="") as handle:
            canonical_terms = {row["canonical_term"] for row in csv.DictReader(handle)}

        self.assertTrue(bad_terms.isdisjoint(canonical_terms))

    def test_generated_canonical_file_has_no_case_only_duplicates(self):
        path = REPO_ROOT / "data" / "reference" / "dailymed_glp1_canonical_concepts.csv"

        seen = {}
        with path.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                key = (
                    row["concept_bucket"],
                    re.sub(r"[^a-z0-9]+", " ", row["canonical_term"].lower()).strip(),
                )
                seen.setdefault(key, set()).add(row["canonical_term"])

        duplicates = {key: values for key, values in seen.items() if len(values) > 1}
        self.assertEqual(duplicates, {})

    def test_generated_canonical_file_contains_core_reviewed_terms(self):
        path = REPO_ROOT / "data" / "reference" / "dailymed_glp1_canonical_concepts.csv"
        expected = {
            "Risk of thyroid C-cell tumors",
            "Personal or family history of medullary thyroid carcinoma",
            "Serious hypersensitivity to product or components",
            "Never share pen between patients",
            "Oral medications",
            "Increased risk of hypoglycemia with concomitant insulin or insulin secretagogues",
            "Pregnancy",
            "Mechanism of action",
        }

        with path.open("r", encoding="utf-8", newline="") as handle:
            canonical_terms = {row["canonical_term"] for row in csv.DictReader(handle)}

        self.assertTrue(expected.issubset(canonical_terms))

    def test_snomed_mapping_can_fall_back_to_broader_standard_snomed_name(self):
        lookup = build_exact_mapping_lookups(
            [
                {
                    "concept_bucket": "Warnings and precautions",
                    "concept_term": "Risk of Thyroid C-cell Tumors",
                    "target_vocab": "SNOMEDCT_US",
                    "target_code": "1332275004",
                    "mapping_match_type": "approximate",
                    "resolver_string_codes": "",
                    "resolver_string_strings": "",
                    "resolver_cui_codes": "",
                    "resolver_cui_strings": "",
                    "resolver_pubmedbert_codes": "",
                    "resolver_pubmedbert_strings": "",
                    "resolver_preferred_codes": "",
                    "resolver_preferred_strings": "",
                    "resolver_mapping_confidence": "",
                    "resolver_mapping_confidence_score": "",
                    "resolver_mapping_confidence_basis": "",
                },
                {
                    "concept_bucket": "Use in specific populations",
                    "concept_term": "Pregnancy",
                    "target_vocab": "SNOMEDCT_US",
                    "target_code": "77386006",
                    "mapping_match_type": "exact",
                    "resolver_string_codes": "77386006",
                    "resolver_string_strings": "Pregnancy",
                    "resolver_cui_codes": "77386006",
                    "resolver_cui_strings": "Pregnancy",
                    "resolver_pubmedbert_codes": "",
                    "resolver_pubmedbert_strings": "",
                    "resolver_preferred_codes": "77386006",
                    "resolver_preferred_strings": "Pregnancy",
                    "resolver_mapping_confidence": "high",
                    "resolver_mapping_confidence_score": "1.0",
                    "resolver_mapping_confidence_basis": "UMLS",
                },
            ]
        )

        thyroid_mapping = mapping_for_canonical("Warnings and precautions", "Risk of thyroid C-cell tumors", lookup)
        pregnancy_mapping = mapping_for_canonical("Use in specific populations", "Pregnancy", lookup)

        self.assertEqual(thyroid_mapping["target_code"], "255032005")
        self.assertEqual(thyroid_mapping["mapping_basis"], "canonical_broader_snomed_name")
        self.assertEqual(pregnancy_mapping["target_code"], "77386006")

    def test_local_umls_search_only_accepts_single_direct_text_match(self):
        original = canonical_mod.fetch_local_umls_snomed_candidates
        try:
            canonical_mod.fetch_local_umls_snomed_candidates = lambda term: [
                {"code": "123", "name": "Pediatric use"},
                {"code": "999", "name": "Child"},
            ]
            mapping = canonical_mod.mapping_from_local_umls_search("Pediatric use")
        finally:
            canonical_mod.fetch_local_umls_snomed_candidates = original

        self.assertEqual(mapping["target_code"], "123")
        self.assertEqual(mapping["mapping_basis"], "local_umls_search")

    def test_generated_canonical_file_carries_expected_resolver_backed_mappings(self):
        path = REPO_ROOT / "data" / "reference" / "dailymed_glp1_canonical_concepts.csv"

        with path.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))

        by_key = {(row["concept_bucket"], row["canonical_term"]): row for row in rows}

        self.assertEqual(
            by_key[("Drug interactions", "Warfarin")]["target_code"],
            "11289",
        )
        self.assertEqual(
            by_key[("Drug interactions", "Warfarin")]["target_vocab"],
            "RXNORM",
        )
        self.assertEqual(
            by_key[("Use in specific populations", "Pregnancy")]["target_code"],
            "77386006",
        )
        self.assertEqual(
            by_key[("Use in specific populations", "Pregnancy")]["mapping_basis"],
            "raw_exact_term",
        )
        self.assertEqual(
            by_key[("Use in specific populations", "Geriatric use")]["target_code"],
            "271872005",
        )
        self.assertEqual(
            by_key[("Use in specific populations", "Geriatric use")]["mapping_basis"],
            "canonical_broader_snomed_name",
        )
        self.assertEqual(
            by_key[("Use in specific populations", "Pediatric use")]["target_code"],
            "",
        )
        self.assertEqual(
            by_key[("Use in specific populations", "Lactation")]["target_code"],
            "63158009",
        )
        self.assertEqual(
            by_key[("Use in specific populations", "Lactation")]["mapping_basis"],
            "canonical_exact_snomed_name",
        )
        self.assertEqual(
            by_key[("Use in specific populations", "Females and males of reproductive potential")]["target_code"],
            "118183008",
        )
        self.assertEqual(
            by_key[("Use in specific populations", "Females and males of reproductive potential")]["mapping_basis"],
            "canonical_broader_snomed_name",
        )
        self.assertEqual(
            by_key[("Warnings and precautions", "Acute Pancreatitis")]["target_code"],
            "197456007",
        )
        self.assertEqual(
            by_key[
                ("Drug interaction effects", "Increased risk of hypoglycemia with concomitant insulin or insulin secretagogues")
            ]["target_code"],
            "302866003",
        )
        self.assertEqual(
            by_key[
                ("Drug interaction effects", "Increased risk of hypoglycemia with concomitant insulin or insulin secretagogues")
            ]["mapping_basis"],
            "canonical_broader_snomed_name",
        )
        self.assertEqual(
            by_key[("Warnings and precautions", "Risk of thyroid C-cell tumors")]["target_code"],
            "255032005",
        )
        self.assertEqual(
            by_key[("Warnings and precautions", "Risk of thyroid C-cell tumors")]["mapping_basis"],
            "canonical_broader_snomed_name",
        )
        self.assertEqual(
            by_key[("Warnings and precautions", "Acute Kidney Injury Due to Volume Depletion")]["target_code"],
            "14669001",
        )
        self.assertEqual(
            by_key[
                ("Warnings and precautions", "Pulmonary Aspiration During General Anesthesia or Deep Sedation")
            ]["target_code"],
            "68052005",
        )
        self.assertEqual(
            by_key[("Warnings and precautions", "Never share pen between patients")]["target_code"],
            "",
        )
        self.assertEqual(
            by_key[("Contraindications", "Serious hypersensitivity to product or components")]["target_code"],
            "",
        )
        self.assertNotEqual(
            by_key[("Warnings and precautions", "Risk of thyroid C-cell tumors")]["mapping_basis"],
            "explicit_canonical_mapping",
        )


if __name__ == "__main__":
    unittest.main()
