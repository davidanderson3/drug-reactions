import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from snomed_combined_coverage import lexical_lookup_key, lexical_token_set_key, preferred_mapping_codes  # noqa: E402


class SnomedCombinedCoverageTests(unittest.TestCase):
    def test_lexical_lookup_key_normalizes_anaesthesia_spelling(self):
        self.assertEqual(
            lexical_lookup_key("Delayed recovery from anaesthesia"),
            lexical_lookup_key("Delayed recovery from anesthesia"),
        )

    def test_lexical_lookup_key_applies_basic_stemming_for_longer_words(self):
        self.assertEqual(
            lexical_token_set_key("Sensitive skin"),
            lexical_token_set_key("Skin sensitivity"),
        )

    def test_preferred_mapping_collapses_duplicate_labels(self):
        preferred = preferred_mapping_codes(
            "Blood glucose increased",
            {
                "cui": {"144198007", "166924009"},
                "string": set(),
                "meddra_map": set(),
                "snomed_map": set(),
                "ohdsi": set(),
            },
            {
                "144198007": ("Blood glucose raised NOS",),
                "166924009": ("Blood glucose raised NOS",),
            },
            {
                "144198007": {
                    "concept_name": "Blood glucose raised NOS",
                    "domain_id": "Measurement",
                    "concept_class_id": "Clinical Finding",
                    "standard_concept": "S",
                },
                "166924009": {
                    "concept_name": "Blood glucose raised NOS",
                    "domain_id": "Measurement",
                    "concept_class_id": "Clinical Finding",
                    "standard_concept": "S",
                },
            },
        )

        self.assertEqual(preferred, {"144198007"})

    def test_preferred_mapping_prefers_disorder_over_finding_for_same_label(self):
        preferred = preferred_mapping_codes(
            "Hypersensitivity",
            {
                "cui": {"91232002", "257550005", "106190000"},
                "string": set(),
                "meddra_map": set(),
                "snomed_map": set(),
                "ohdsi": set(),
            },
            {
                "91232002": ("Hypersensitivity",),
                "257550005": ("Hypersensitivity",),
                "106190000": ("Hypersensitivity",),
            },
            {
                "91232002": {
                    "concept_name": "Hypersensitivity",
                    "domain_id": "Observation",
                    "concept_class_id": "Clinical Finding",
                    "standard_concept": "S",
                },
                "257550005": {
                    "concept_name": "Hypersensitivity",
                    "domain_id": "Observation",
                    "concept_class_id": "Qualifier Value",
                    "standard_concept": "S",
                },
                "106190000": {
                    "concept_name": "Hypersensitivity",
                    "domain_id": "Condition",
                    "concept_class_id": "Disorder",
                    "standard_concept": "S",
                },
            },
        )

        self.assertEqual(preferred, {"106190000"})

    def test_preferred_mapping_collapses_after_type_preference(self):
        preferred = preferred_mapping_codes(
            "Rash",
            {
                "cui": {"1806006", "112625008", "139684003", "267183006"},
                "string": set(),
                "meddra_map": set(),
                "snomed_map": set(),
                "ohdsi": set(),
            },
            {
                "1806006": ("Eruption",),
                "112625008": ("Cutaneous eruption",),
                "139684003": ("(Rash) or (C/O a rash)",),
                "267183006": ("(Rash) or (C/O a rash)",),
            },
            {
                "1806006": {
                    "concept_name": "Eruption",
                    "domain_id": "Observation",
                    "concept_class_id": "Morph Abnormality",
                    "standard_concept": "S",
                },
                "112625008": {
                    "concept_name": "Cutaneous eruption",
                    "domain_id": "Observation",
                    "concept_class_id": "Morph Abnormality",
                    "standard_concept": "S",
                },
                "139684003": {
                    "concept_name": "(Rash) or (C/O a rash)",
                    "domain_id": "Observation",
                    "concept_class_id": "Clinical Finding",
                    "standard_concept": "S",
                },
                "267183006": {
                    "concept_name": "(Rash) or (C/O a rash)",
                    "domain_id": "Observation",
                    "concept_class_id": "Clinical Finding",
                    "standard_concept": "S",
                },
            },
        )

        self.assertEqual(preferred, {"139684003"})

    def test_preferred_mapping_can_use_umls_api_when_stronger_sources_absent(self):
        preferred = preferred_mapping_codes(
            "Hypophagia",
            {
                "cui": set(),
                "string": set(),
                "meddra_map": set(),
                "snomed_map": set(),
                "umls_api": {"44169009", "54840006", "249519007"},
                "ohdsi": set(),
            },
            {
                "44169009": (("Hypophagia", "preferred"),),
                "54840006": (("Loss of appetite", "preferred"),),
                "249519007": (("Reduced intake", "preferred"),),
            },
            {
                "44169009": {
                    "concept_name": "Hypophagia",
                    "domain_id": "Condition",
                    "concept_class_id": "Disorder",
                    "standard_concept": "S",
                },
                "54840006": {
                    "concept_name": "Loss of appetite",
                    "domain_id": "Condition",
                    "concept_class_id": "Disorder",
                    "standard_concept": "S",
                },
                "249519007": {
                    "concept_name": "Reduced intake",
                    "domain_id": "Observation",
                    "concept_class_id": "Clinical Finding",
                    "standard_concept": "S",
                },
            },
        )

        self.assertEqual(preferred, {"44169009"})

    def test_preferred_mapping_collapses_semantic_family_synonyms(self):
        preferred = preferred_mapping_codes(
            "Death",
            {
                "cui": {"140067002", "140074007", "162851009", "397709008", "399347008"},
                "string": set(),
                "meddra_map": set(),
                "snomed_map": set(),
                "ohdsi": set(),
            },
            {
                "140067002": (("O/E - dead", "preferred"),),
                "140074007": (("O/E - dead NOS", "preferred"),),
                "162851009": (("Died", "preferred"),),
                "397709008": (("Patient died", "preferred"),),
                "399347008": (("Dead", "preferred"),),
            },
            {
                "140067002": {"concept_name": "O/E - dead", "domain_id": "Observation", "concept_class_id": "Clinical Finding", "standard_concept": "S"},
                "140074007": {"concept_name": "O/E - dead NOS", "domain_id": "Observation", "concept_class_id": "Clinical Finding", "standard_concept": "S"},
                "162851009": {"concept_name": "Died", "domain_id": "Observation", "concept_class_id": "Clinical Finding", "standard_concept": "S"},
                "397709008": {"concept_name": "Patient died", "domain_id": "Observation", "concept_class_id": "Clinical Finding", "standard_concept": "S"},
                "399347008": {"concept_name": "Dead", "domain_id": "Observation", "concept_class_id": "Clinical Finding", "standard_concept": "S"},
            },
        )

        self.assertEqual(preferred, {"399347008"})

    def test_preferred_mapping_penalizes_generic_wrapper_labels(self):
        preferred = preferred_mapping_codes(
            "Food aversion",
            {
                "cui": set(),
                "string": set(),
                "meddra_map": set(),
                "snomed_map": set(),
                "umls_api": {"248135001", "289143000"},
                "ohdsi": set(),
            },
            {
                "248135001": (("Aversion to particular food", "preferred"),),
                "289143000": (("Finding of food aversion and cravings", "preferred"),),
            },
            {
                "248135001": {"concept_name": "Aversion to particular food", "domain_id": "Condition", "concept_class_id": "Disorder", "standard_concept": "S"},
                "289143000": {"concept_name": "Finding of food aversion and cravings", "domain_id": "Observation", "concept_class_id": "Clinical Finding", "standard_concept": "S"},
            },
        )

        self.assertEqual(preferred, {"248135001"})

    def test_preferred_mapping_filters_bad_fit_local_umls_candidates(self):
        preferred = preferred_mapping_codes(
            "Pancreatic enzymes increased",
            {
                "cui": set(),
                "string": set(),
                "meddra_map": set(),
                "snomed_map": set(),
                "umls_api": {"25374005", "53619000", "119292006"},
                "ohdsi": set(),
            },
            {
                "25374005": (("Gastroenteritis", "preferred"),),
                "53619000": (("Disorder of digestive system", "preferred"),),
                "119292006": (("Disorder of gastrointestinal tract", "preferred"),),
            },
            {
                "25374005": {"concept_name": "Gastroenteritis", "domain_id": "Condition", "concept_class_id": "Disorder", "standard_concept": "S"},
                "53619000": {"concept_name": "Disorder of digestive system", "domain_id": "Condition", "concept_class_id": "Disorder", "standard_concept": "S"},
                "119292006": {"concept_name": "Disorder of gastrointestinal tract", "domain_id": "Condition", "concept_class_id": "Disorder", "standard_concept": "S"},
            },
        )

        self.assertEqual(preferred, set())

    def test_preferred_mapping_resolves_true_subtype_axis_ambiguity(self):
        preferred = preferred_mapping_codes(
            "Pneumatosis intestinalis",
            {
                "cui": set(),
                "string": set(),
                "meddra_map": set(),
                "snomed_map": set(),
                "umls_api": {"721656007", "721675002"},
                "ohdsi": set(),
            },
            {
                "721656007": (("Pneumatosis intestinalis of small intestine", "preferred"),),
                "721675002": (("Pneumatosis intestinalis of large intestine", "preferred"),),
            },
            {
                "721656007": {"concept_name": "Pneumatosis intestinalis of small intestine", "domain_id": "Condition", "concept_class_id": "Disorder", "standard_concept": "S"},
                "721675002": {"concept_name": "Pneumatosis intestinalis of large intestine", "domain_id": "Condition", "concept_class_id": "Disorder", "standard_concept": "S"},
            },
        )

        self.assertEqual(preferred, {"721656007"})

    def test_preferred_mapping_prefers_active_standard_code_over_deprecated_duplicates(self):
        preferred = preferred_mapping_codes(
            "Hospitalisation",
            {
                "cui": {"393141008", "394092008", "394656005"},
                "string": set(),
                "meddra_map": set(),
                "snomed_map": set(),
                "ohdsi": set(),
            },
            {
                "393141008": (("Inpatient care", "preferred"),),
                "394092008": (("Inpatient care", "preferred"),),
                "394656005": (("Inpatient care", "preferred"),),
            },
            {
                "393141008": {
                    "concept_name": "Inpatient care",
                    "domain_id": "Observation",
                    "concept_class_id": "Procedure",
                    "standard_concept": "",
                    "invalid_reason": "U",
                },
                "394092008": {
                    "concept_name": "Inpatient care",
                    "domain_id": "Observation",
                    "concept_class_id": "Procedure",
                    "standard_concept": "",
                    "invalid_reason": "U",
                },
                "394656005": {
                    "concept_name": "Inpatient care",
                    "domain_id": "Observation",
                    "concept_class_id": "Procedure",
                    "standard_concept": "S",
                    "invalid_reason": "",
                },
            },
        )

        self.assertEqual(preferred, {"394656005"})

    def test_preferred_mapping_prefers_exact_preferred_label_over_narrow_synonym_match(self):
        preferred = preferred_mapping_codes(
            "Discomfort",
            {
                "cui": {"87128005", "247347003"},
                "string": {"87128005", "247347003"},
                "meddra_map": set(),
                "snomed_map": set(),
                "ohdsi": set(),
            },
            {
                "87128005": (
                    ("Sensory discomfort", "preferred"),
                    ("Discomfort", "synonym"),
                ),
                "247347003": (("Discomfort", "preferred"),),
            },
            {
                "87128005": {
                    "concept_name": "Sensory discomfort",
                    "domain_id": "Condition",
                    "concept_class_id": "Clinical Finding",
                    "standard_concept": "S",
                    "invalid_reason": "",
                },
                "247347003": {
                    "concept_name": "Discomfort",
                    "domain_id": "Condition",
                    "concept_class_id": "Clinical Finding",
                    "standard_concept": "S",
                    "invalid_reason": "",
                },
            },
        )

        self.assertEqual(preferred, {"247347003"})

    def test_preferred_mapping_prefers_curated_meddra_map_over_string_only_subtype(self):
        preferred = preferred_mapping_codes(
            "Papillary thyroid cancer",
            {
                "cui": set(),
                "string": {"4797003"},
                "meddra_map": {"255029007"},
                "snomed_map": set(),
                "ohdsi": set(),
            },
            {
                "4797003": (("Papillary adenocarcinoma", "preferred"),),
                "255029007": (("Papillary thyroid carcinoma", "preferred"),),
            },
            {
                "4797003": {
                    "concept_name": "Papillary adenocarcinoma",
                    "domain_id": "Condition",
                    "concept_class_id": "Disorder",
                    "standard_concept": "S",
                    "invalid_reason": "",
                },
                "255029007": {
                    "concept_name": "Papillary thyroid carcinoma",
                    "domain_id": "Condition",
                    "concept_class_id": "Disorder",
                    "standard_concept": "S",
                    "invalid_reason": "",
                },
            },
        )

        self.assertEqual(preferred, {"255029007"})


if __name__ == "__main__":
    unittest.main()
