import sys
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_dailymed_label_concepts_cache import split_warning_terms  # noqa: E402
from build_dailymed_label_concepts_report import (  # noqa: E402
    is_displayable_concept_row,
    load_canonical_concepts,
    render_term,
)
from snomed_combined_coverage import load_active_snomedct_us_codes_cached  # noqa: E402


class DailyMedLabelConceptRegressionTests(unittest.TestCase):
    def test_missing_mrconso_errors_when_active_snomed_cache_must_be_rebuilt(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_mrconso = Path(tmpdir) / "missing" / "MRCONSO.RRF"
            cache_path = Path(tmpdir) / "active_snomedct_us_codes.pkl.gz"

            with self.assertRaises(SystemExit) as excinfo:
                load_active_snomedct_us_codes_cached(str(missing_mrconso), str(cache_path))

            self.assertIn("MRCONSO.RRF is required", str(excinfo.exception))

    def test_exenatide_warning_headings_are_discoverable_from_cached_full_label_rows(self):
        path = REPO_ROOT / "outputs" / "cache" / "dailymed_full_label_sections.csv"
        expected = {
            "Acute Pancreatitis",
            "Never Share an Exenatide Injection Pen Between Patients",
            "Hypoglycemia with Concomitant Use of Insulin Secretagogues or Insulin",
            "Acute Kidney Injury Due to Volume Depletion",
            "Severe Gastrointestinal Adverse Reactions",
            "Immunogenicity",
            "Hypersensitivity",
            "Drug-Induced Thrombocytopenia",
            "Acute Gallbladder Disease",
            "Pulmonary Aspiration During General Anesthesia or Deep Sedation",
        }

        found = set()
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in __import__("csv").DictReader(handle):
                if row.get("set_id") != "e6cb5c8f-e97f-4a6a-95a4-939fd2393949":
                    continue
                if row.get("section_number") != "5":
                    continue
                warning_terms, safety_instruction_terms = split_warning_terms(row)
                found.update(warning_terms)
                found.update(safety_instruction_terms)

        self.assertEqual(found, expected)

    def test_split_warning_terms_keeps_section5_heading_concepts(self):
        row = {
            "section_title": "Warnings and Precautions",
            "subsection_title": "5.4 Acute Kidney Injury Due to Volume Depletion",
        }

        warning_terms, safety_instruction_terms = split_warning_terms(row)

        self.assertEqual(warning_terms, ["Acute Kidney Injury Due to Volume Depletion"])
        self.assertEqual(safety_instruction_terms, [])

    def test_split_warning_terms_keeps_never_share_instruction(self):
        row = {
            "section_title": "Warnings and Precautions",
            "subsection_title": "5.2 Never Share an Exenatide Injection Pen Between Patients",
        }

        warning_terms, safety_instruction_terms = split_warning_terms(row)

        self.assertEqual(warning_terms, [])
        self.assertEqual(
            safety_instruction_terms,
            ["Never Share an Exenatide Injection Pen Between Patients"],
        )

    def test_report_keeps_curated_special_safety_rows_without_literal_source_text_match(self):
        row = {
            "source_cache": "dailymed_adverse_reactions",
            "section_number": "6",
            "section_title": "Adverse Reactions",
            "concept_type": "adverse_reaction",
            "target_vocab": "SNOMEDCT_US",
            "target_code": "35024006",
            "concept_term": "Immunogenicity",
            "source_subsection_title": "",
            "source_text": "clinical trials experience ... postmarketing experience ...",
            "resolver_preferred_codes": "",
        }

        self.assertTrue(is_displayable_concept_row(row))

    def test_report_still_hides_noisy_full_label_snomed_rows_without_explicit_text_match(self):
        row = {
            "source_cache": "dailymed_full_label_sections",
            "section_number": "5",
            "section_title": "Warnings and Precautions",
            "concept_type": "warning_precaution",
            "target_vocab": "SNOMEDCT_US",
            "target_code": "300848003",
            "concept_term": "Mass of body structure",
            "source_subsection_title": "Risk of Thyroid C-cell Tumors",
            "source_text": "Patients should be monitored for symptoms of thyroid tumors.",
            "resolver_preferred_codes": "300848003",
        }

        self.assertFalse(is_displayable_concept_row(row))

    def test_report_can_overlay_reviewed_canonical_concepts(self):
        canonical_path = REPO_ROOT / "outputs" / "reviews" / "drug_label_glp-1_reactions_indications.csv"
        raw_path = REPO_ROOT / "outputs" / "cache" / "dailymed_label_concepts.csv"

        with raw_path.open("r", encoding="utf-8-sig", newline="") as handle:
            raw_rows = [row for row in __import__("csv").DictReader(handle) if is_displayable_concept_row(row)]

        canonical_rows = load_canonical_concepts(canonical_path, raw_rows)

        byetta = next(
            row
            for row in canonical_rows
            if row["set_id"] == "53d03c03-ebf7-418d-88a8-533eabd2ee4f"
            and row["concept_term"] == "Never share pen between patients"
        )

        self.assertEqual(byetta["section_title"], "Warnings and Precautions")
        self.assertEqual(byetta["concept_bucket"], "Warnings and precautions")
        self.assertTrue(byetta["label_url"].startswith("https://dailymed.nlm.nih.gov/"))

        risk_row = next(
            row
            for row in canonical_rows
            if row["concept_term"] == "Risk of thyroid C-cell tumors"
            and row["concept_bucket"] == "Warnings and precautions"
        )

        self.assertEqual(risk_row["target_vocab"], "SNOMEDCT_US")
        self.assertEqual(risk_row["target_code"], "255032005")

        pregnancy_row = next(
            row
            for row in canonical_rows
            if row["concept_term"] == "Pregnancy"
            and row["concept_bucket"] == "Use in specific populations"
        )

        self.assertEqual(pregnancy_row["target_vocab"], "SNOMEDCT_US")
        self.assertEqual(pregnancy_row["target_code"], "77386006")

        lactation_row = next(
            row
            for row in canonical_rows
            if row["concept_term"] == "Lactation"
            and row["concept_bucket"] == "Use in specific populations"
        )

        self.assertEqual(lactation_row["target_vocab"], "SNOMEDCT_US")
        self.assertEqual(lactation_row["target_code"], "63158009")

    def test_unmapped_drug_interaction_terms_render_as_plain_text(self):
        html = render_term(
            {
                "concept_term": "Oral medications",
                "target_code": "",
                "target_vocab": "",
                "concept_type": "drug_interaction",
            }
        )

        self.assertEqual(html, "Oral medications")


if __name__ == "__main__":
    unittest.main()
