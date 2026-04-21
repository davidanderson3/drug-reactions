import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_drug_effect_pairs_snomed_report import (  # noqa: E402
    build_top_faers_reactions_by_ingredient,
    classify_no_match_reason,
    collect_ranked_example_row,
    collected_example_rows,
    empty_example_collector,
    mapping_quality_rating_value,
    mapping_source_example_cells,
    mapping_source_example_headers,
    preferred_mapping_count,
    pick_rows,
    render_all_unmatched_pairs_section_html,
    render_mapping_source_section_html,
    render_mapping_source_summary_table,
    render_summary_metrics_table,
    render_unmatched_local_umls_section_html,
    render_unmatched_recovery_section_html,
    render_unmatched_reason_summary_html,
    render_worst_mappings_section,
    row_matches_mapping_source,
    source_support_summary,
    unmatched_recovery_recommendation,
)


class DrugEffectPairsReportTests(unittest.TestCase):
    def test_unmatched_recovery_recommendation_auto_accepts_near_exact_match(self):
        recommendation = unmatched_recovery_recommendation(
            "Hearing disability",
            {"code": "197501000000104", "name": "Hearing disability", "score": 1.0, "reason": ""},
        )

        self.assertEqual(recommendation["status"], "auto_accept")
        self.assertEqual(recommendation["status_label"], "Auto-accept")

    def test_unmatched_recovery_recommendation_blocks_procedure_and_admin_context(self):
        recommendation = unmatched_recovery_recommendation(
            "Faecal disimpaction",
            {
                "code": "385707008",
                "name": "Faecal disimpaction education",
                "score": 0.825,
                "reason": "MATCH_ADDS_EXTRA_CONTEXT",
            },
        )

        self.assertEqual(recommendation["status"], "none")

    def test_unmatched_recovery_recommendation_allows_review_for_slightly_broader_match(self):
        recommendation = unmatched_recovery_recommendation(
            "Capripox viral infection",
            {
                "code": "34014006",
                "name": "Viral infection",
                "score": 0.840,
                "reason": "KEY_TERM_MISSING_IN_MATCH",
            },
        )

        self.assertEqual(recommendation["status"], "review")
        self.assertIn("slightly broader", recommendation["basis"])

    def test_top_faers_reactions_are_ranked_by_relative_to_avg_then_incidence(self):
        ranked = build_top_faers_reactions_by_ingredient(
            [
                {
                    "ingredient_name": "semaglutide",
                    "effect_name": "High cases lower enrichment",
                    "faers_case_count": "100",
                    "max_incidence_per_1000": "10.0",
                    "max_multiple_of_avg": "2.0",
                    "meddra_snomed_mapping_confidence_score": "0.90",
                },
                {
                    "ingredient_name": "semaglutide",
                    "effect_name": "Lower cases higher enrichment",
                    "faers_case_count": "20",
                    "max_incidence_per_1000": "6.0",
                    "max_multiple_of_avg": "5.0",
                    "meddra_snomed_mapping_confidence_score": "0.90",
                },
                {
                    "ingredient_name": "semaglutide",
                    "effect_name": "Same enrichment higher incidence",
                    "faers_case_count": "5",
                    "max_incidence_per_1000": "8.0",
                    "max_multiple_of_avg": "5.0",
                    "meddra_snomed_mapping_confidence_score": "0.90",
                },
            ],
            "ingredient_name",
        )

        self.assertEqual(
            [row["effect_name"] for row in ranked["semaglutide"][:3]],
            [
                "Same enrichment higher incidence",
                "Lower cases higher enrichment",
                "High cases lower enrichment",
            ],
        )

    def test_classify_no_match_reason_marks_injection_site_terms_as_compound_site_wording(self):
        category, _reason = classify_no_match_reason({"effect_name": "Injection site discharge"})
        self.assertEqual(category, "Compound site / lesion wording")

        category, _reason = classify_no_match_reason({"effect_name": "Injection site injury"})
        self.assertEqual(category, "Compound site / lesion wording")

    def test_classify_no_match_reason_marks_device_use_terms_as_product_events(self):
        for term in [
            "Wrong technique in device usage process",
            "Device use issue",
            "Drug dose titration not performed",
            "Needle issue",
        ]:
            category, _reason = classify_no_match_reason({"effect_name": term})
            self.assertEqual(category, "Product / medication-use event")

    def test_classify_no_match_reason_requires_lab_signal_not_just_result_word(self):
        category, _reason = classify_no_match_reason({"effect_name": "Therapeutic product effect decreased"})
        self.assertEqual(category, "Lexical / representation gap")

        category, _reason = classify_no_match_reason({"effect_name": "Glycosylated haemoglobin increased"})
        self.assertEqual(category, "Laboratory / result expression")

        category, _reason = classify_no_match_reason({"effect_name": "Lipase increased"})
        self.assertEqual(category, "Laboratory / result expression")

        category, _reason = classify_no_match_reason({"effect_name": "Drug screen positive"})
        self.assertEqual(category, "Laboratory / result expression")

    def test_classify_no_match_reason_prefers_product_quality_over_generic_present_wording(self):
        category, _reason = classify_no_match_reason({"effect_name": "Product residue present"})
        self.assertEqual(category, "Product / medication-use event")

    def test_preferred_mapping_count_supports_pipe_delimited_codes(self):
        row = {
            "preferred_mapping_codes": "111 | 222 | 333",
        }

        self.assertEqual(preferred_mapping_count(row), 3)

    def test_local_umls_source_is_reported_as_direct_mapping_source(self):
        row = {
            "ingredient_name": "semaglutide",
            "effect_meddra_id": "10021097",
            "effect_name": "Hypoglycemia",
            "umls_api_codes": "302866003",
            "umls_api_strings": "Hypoglycemia",
            "preferred_mapping_codes": "302866003",
            "preferred_mapping_strings": "Hypoglycemia",
            "meddra_snomed_mapping_confidence_score": "0.73",
            "evidence_tier": "both",
        }

        headers = mapping_source_example_headers(
            "umls_api_codes",
            "ingredient_name",
            "evidence_tier",
        )
        cells = mapping_source_example_cells(
            row,
            "umls_api_codes",
            "ingredient_name",
            "evidence_tier",
        )

        self.assertTrue(row_matches_mapping_source(row, "umls_api_codes"))
        self.assertIn("source_codes", headers)
        self.assertIn("source_strings", headers)
        self.assertIn("mapping_quality_rating", headers)
        self.assertIn("302866003", cells)
        self.assertIn("Hypoglycemia", cells)
        self.assertIn("8", cells)

    def test_unretained_local_umls_signal_is_not_reported_as_mapping_source(self):
        row = {
            "ingredient_name": "tirzepatide",
            "effect_meddra_id": "10040904",
            "effect_name": "Skin odour abnormal",
            "umls_api_codes": "81917002 | 301340007 | 363813002",
            "umls_api_strings": "Body odor | Body odor finding | Body odor",
            "preferred_mapping_codes": "",
            "preferred_mapping_strings": "",
        }

        self.assertFalse(row_matches_mapping_source(row, "umls_api_codes"))

    def test_mapping_quality_rating_uses_explicit_value_or_score_fallback(self):
        explicit_row = {
            "meddra_snomed_mapping_quality_rating": "9",
            "meddra_snomed_mapping_confidence_score": "0.68",
        }
        derived_row = {
            "meddra_snomed_mapping_confidence_score": "0.68",
        }

        self.assertEqual(mapping_quality_rating_value(explicit_row), "9")
        self.assertEqual(mapping_quality_rating_value(derived_row), "7")

    def test_snomed_broader_source_is_reported_when_retained(self):
        row = {
            "ingredient_name": "semaglutide",
            "effect_meddra_id": "10000123",
            "effect_name": "Food craving",
            "snomed_broader_codes": "248132003",
            "snomed_broader_strings": "Craving for food or drink",
            "preferred_mapping_codes": "248132003",
            "preferred_mapping_strings": "Craving for food or drink",
        }

        headers = mapping_source_example_headers(
            "snomed_broader_codes",
            "ingredient_name",
            "evidence_tier",
        )
        cells = mapping_source_example_cells(
            row,
            "snomed_broader_codes",
            "ingredient_name",
            "evidence_tier",
        )

        self.assertTrue(row_matches_mapping_source(row, "snomed_broader_codes"))
        self.assertIn("source_codes", headers)
        self.assertIn("248132003", cells)
        self.assertIn("Craving for food or drink", cells)

    def test_pubmedbert_is_only_reported_when_it_is_final_retained_source(self):
        row = {
            "effect_meddra_id": "10000001",
            "effect_name": "Decreased appetite",
            "pubmedbert_codes": "79365001",
            "preferred_mapping_codes": "64379006",
            "meddra_snomed_mapping_confidence_basis": "UMLS CUI synonymy with 4 supporting source signals; single preferred code retained",
        }
        self.assertFalse(row_matches_mapping_source(row, "pubmedbert_codes"))

        retained_row = {
            "effect_meddra_id": "10000002",
            "effect_name": "Off label use",
            "pubmedbert_codes": "285214007",
            "preferred_mapping_codes": "285214007",
            "meddra_snomed_mapping_confidence_basis": "PubMedBERT semantic similarity; single preferred code retained",
        }
        self.assertTrue(row_matches_mapping_source(retained_row, "pubmedbert_codes"))

    def test_manual_parent_fallback_row_does_not_claim_direct_supporting_sources(self):
        row = {
            "effect_meddra_id": "10063829",
            "effect_name": "Device malfunction",
            "preferred_mapping_codes": "1156074004",
            "preferred_mapping_strings": "Device failure",
            "mdr_parent_snomed_code": "1156074004",
            "string_codes": "397839006, 1156074004",
            "cui_codes": "397839006, 1156074004",
            "meddra_map_codes": "1156074004",
            "snomed_map_codes": "1156074004",
            "meddra_snomed_mapping_confidence_basis": "Manual broader MedDRA parent fallback to Device failure",
        }

        self.assertFalse(row_matches_mapping_source(row, "text_match_codes"))
        self.assertFalse(row_matches_mapping_source(row, "meddra_map_codes"))
        self.assertFalse(row_matches_mapping_source(row, "snomed_map_codes"))
        self.assertTrue(row_matches_mapping_source(row, "mdr_parent_fallback"))
        self.assertEqual(source_support_summary(row), "MedDRA parent fallback suggestion")

    def test_bounded_example_collector_matches_pick_rows_behavior(self):
        rows = [
            {
                "ingredient_name": "semaglutide",
                "effect_meddra_id": "1",
                "effect_name": "Alpha",
                "umls_api_codes": "101",
                "evidence_tier": "label",
            },
            {
                "ingredient_name": "semaglutide",
                "effect_meddra_id": "2",
                "effect_name": "Beta",
                "umls_api_codes": "102",
                "evidence_tier": "both",
            },
            {
                "ingredient_name": "semaglutide",
                "effect_meddra_id": "3",
                "effect_name": "Gamma",
                "umls_api_codes": "103",
                "evidence_tier": "literature",
            },
            {
                "ingredient_name": "semaglutide",
                "effect_meddra_id": "4",
                "effect_name": "Delta",
                "umls_api_codes": "104",
                "evidence_tier": "label",
            },
        ]

        collector = empty_example_collector(2)
        for row in rows:
            collect_ranked_example_row(
                collector,
                row,
                "umls_api_codes",
                "ingredient_name",
                "evidence_tier",
            )

        self.assertEqual(
            collected_example_rows(collector, "evidence_tier"),
            pick_rows(rows, 2, "umls_api_codes", "ingredient_name", "evidence_tier"),
        )

    def test_render_worst_mappings_section_orders_lowest_confidence_first(self):
        html = render_worst_mappings_section(
            [
                {
                    "ingredient_name": "semaglutide",
                    "effect_meddra_id": "1001",
                    "effect_name": "Low confidence term",
                    "preferred_mapping_codes": "111",
                    "preferred_mapping_strings": "Low concept",
                    "meddra_snomed_mapping_confidence": "low",
                    "meddra_snomed_mapping_confidence_score": "0.32",
                    "meddra_snomed_mapping_quality_rating": "4",
                    "meddra_snomed_mapping_confidence_basis": "Manual broader fallback",
                    "supporting_drug_rows": "50",
                    "meddra_map_codes": "111",
                    "meddra_map_strings": "Low concept",
                },
                {
                    "ingredient_name": "semaglutide",
                    "effect_meddra_id": "1002",
                    "effect_name": "Higher confidence term",
                    "preferred_mapping_codes": "222",
                    "preferred_mapping_strings": "Higher concept",
                    "meddra_snomed_mapping_confidence": "high",
                    "meddra_snomed_mapping_confidence_score": "0.96",
                    "meddra_snomed_mapping_quality_rating": "10",
                    "meddra_snomed_mapping_confidence_basis": "MedDRA->SNOMED map",
                    "supporting_drug_rows": "500",
                    "meddra_map_codes": "222",
                    "meddra_map_strings": "Higher concept",
                },
            ],
            "ingredient_name",
            5,
        )

        self.assertIn("Weakest Retained Mappings", html)
        self.assertLess(html.index("Low confidence term"), html.index("Higher confidence term"))
        self.assertIn("mapping_basis", html)

    def test_mapping_source_summary_table_includes_mdr_parent_fallback(self):
        html = render_mapping_source_summary_table(
            {
                "text_match_codes": 10,
                "umls_api_codes": 0,
                "meddra_map_codes": 0,
                "snomed_map_codes": 0,
                "snomed_broader_codes": 0,
                "ohdsi_codes": 0,
                "pubmedbert_codes": 0,
                "mdr_parent_fallback": 3,
            },
            20,
            {
                "text_match_codes": 4,
                "umls_api_codes": 0,
                "meddra_map_codes": 0,
                "snomed_map_codes": 0,
                "snomed_broader_codes": 0,
                "ohdsi_codes": 0,
                "pubmedbert_codes": 0,
                "mdr_parent_fallback": 0,
            },
        )

        self.assertIn("MedDRA parent fallback suggestions", html)
        self.assertIn("<em>n/a</em>", html)

    def test_render_mapping_source_section_html_renders_snomed_broader_section(self):
        html = render_mapping_source_section_html(
            "snomed_broader_codes",
            {
                "text_match_codes": 0,
                "umls_api_codes": 0,
                "meddra_map_codes": 0,
                "snomed_map_codes": 0,
                "snomed_broader_codes": 2,
                "ohdsi_codes": 0,
                "pubmedbert_codes": 0,
                "mdr_parent_fallback": 0,
                "preferred_mapping_single": 0,
                "preferred_mapping_multiple": 0,
            },
            {
                "snomed_broader_codes": (
                    [
                        "Drug",
                        "effect_meddra_id",
                        "effect_name",
                        "source_codes",
                        "source_strings",
                        "preferred_mapping_codes",
                        "preferred_mapping_strings",
                        "mapping_quality_rating",
                    ],
                    [
                        [
                            "semaglutide",
                            "10000123",
                            "Food craving",
                            "248132003",
                            "Craving for food or drink",
                            "248132003",
                            "Craving for food or drink",
                            "7",
                        ]
                    ],
                ),
            },
            20,
        )

        self.assertIn("SNOMED broader concept fallback (2 pairs)", html)
        self.assertIn("Craving for food or drink", html)
        self.assertIn("Share of total pairs:</strong> 10.0%", html)

    def test_render_mapping_source_section_html_renders_local_umls_section(self):
        html = render_mapping_source_section_html(
            "umls_api_codes",
            {
                "text_match_codes": 0,
                "umls_api_codes": 3,
                "meddra_map_codes": 0,
                "snomed_map_codes": 0,
                "snomed_broader_codes": 0,
                "ohdsi_codes": 0,
                "pubmedbert_codes": 0,
                "mdr_parent_fallback": 0,
                "preferred_mapping_single": 0,
                "preferred_mapping_multiple": 0,
            },
            {
                "umls_api_codes": (
                    [
                        "Drug",
                        "effect_meddra_id",
                        "effect_name",
                        "source_codes",
                        "source_strings",
                        "preferred_mapping_codes",
                        "preferred_mapping_strings",
                        "mapping_quality_rating",
                    ],
                    [
                        [
                            "semaglutide",
                            "10021097",
                            "Hypoglycemia",
                            "302866003",
                            "Hypoglycemia",
                            "302866003",
                            "Hypoglycemia",
                            "8",
                        ]
                    ],
                ),
            },
            20,
        )

        self.assertIn("Local UMLS search (3 pairs)", html)
        self.assertIn("Hypoglycemia", html)
        self.assertIn("Share of total pairs:</strong> 15.0%", html)

    def test_render_unmatched_reason_summary_includes_bucket_explanations(self):
        html = render_unmatched_reason_summary_html(
            2,
            [
                {"effect_name": "Off label use"},
                {"effect_name": "Blood glucose fluctuation"},
            ],
        )

        self.assertIn("How to interpret these buckets", html)
        self.assertIn("Product / medication-use event", html)
        self.assertIn("describes how a product was used", html)
        self.assertIn("Laboratory / result expression", html)
        self.assertIn("test-result or assay-result phrase", html)

    def test_render_summary_metrics_table_includes_percentages(self):
        html = render_summary_metrics_table(
            total_rows=5237,
            preferred_rows=4324,
            multiple_preferred_rows=18,
            unmatched_rows=913,
        )

        self.assertIn("Share of total", html)
        self.assertIn("4324", html)
        self.assertIn("82.6%", html)
        self.assertIn("18", html)
        self.assertIn("0.3%", html)
        self.assertIn("913", html)
        self.assertIn("17.4%", html)

    def test_render_unmatched_recovery_section_renders_policy_summary(self):
        import gzip
        import pickle
        import tempfile
        from types import SimpleNamespace

        with tempfile.NamedTemporaryFile(suffix=".pkl.gz") as tmp:
            with gzip.open(tmp.name, "wb") as f:
                pickle.dump(
                    {
                        "candidates": (
                            {
                                "c1": {
                                    "code": "197501000000104",
                                    "name": "Hearing disability",
                                    "names": ["Hearing disability"],
                                    "token_union": {"hearing", "disability"},
                                }
                            },
                            {"hearing": 2.0, "disability": 2.0},
                            {"hearing": {"c1"}, "disability": {"c1"}},
                        )
                    },
                    f,
                )
            html = render_unmatched_recovery_section_html(
                total_unmatched_rows=1,
                unique_unmatched_rows=1,
                unmatched_rows=[
                    {
                        "ingredient_name": "semaglutide",
                        "effect_meddra_id": "10053194",
                        "effect_name": "Hearing disability",
                    }
                ],
                ingredient_column="ingredient_name",
                args=SimpleNamespace(candidate_cache=tmp.name),
            )

        self.assertIn("Recoverable Unmatched Suggestions", html)
        self.assertIn("Auto-accept candidate", html)
        self.assertIn("Hearing disability", html)

    def test_render_all_unmatched_pairs_section_lists_all_rows(self):
        html = render_all_unmatched_pairs_section_html(
            [
                {
                    "ingredient_name": "semaglutide",
                    "effect_meddra_id": "1001",
                    "effect_name": "Alpha",
                    "faers_case_count": "3",
                    "max_incidence_per_1000": "1.25",
                    "max_multiple_of_avg": "2.50",
                    "meddra_snomed_mapping_confidence_basis": "No retained MedDRA-SNOMED mapping",
                },
                {
                    "ingredient_name": "tirzepatide",
                    "effect_meddra_id": "1002",
                    "effect_name": "Beta",
                    "faers_case_count": "1",
                    "max_incidence_per_1000": "0.50",
                    "max_multiple_of_avg": "1.20",
                    "meddra_snomed_mapping_confidence_basis": "No retained MedDRA-SNOMED mapping",
                },
            ],
            "ingredient_name",
            "",
        )

        self.assertIn("All Unmatched Pairs (2)", html)
        self.assertIn("semaglutide", html)
        self.assertIn("tirzepatide", html)
        self.assertIn("Alpha", html)
        self.assertIn("Beta", html)

    def test_render_unmatched_local_umls_section_shows_top_snomed_results(self):
        from types import SimpleNamespace
        import build_drug_effect_pairs_snomed_report as mod

        original = mod.local_umls_top_snomed_candidates
        try:
            def fake_local_umls_top_snomed_candidates(*args, **kwargs):
                return [
                    {"code": "111", "name": "Candidate one"},
                    {"code": "222", "name": "Candidate two"},
                ]

            mod.local_umls_top_snomed_candidates = fake_local_umls_top_snomed_candidates
            html = render_unmatched_local_umls_section_html(
                [
                    {
                        "ingredient_name": "semaglutide",
                        "effect_meddra_id": "1001",
                        "effect_name": "Alpha",
                    }
                ],
                "ingredient_name",
                SimpleNamespace(
                    local_umls_search_url="http://localhost:3000/api/search",
                    local_umls_search_limit=25,
                    local_umls_search_timeout=2.0,
                ),
            )
        finally:
            mod.local_umls_top_snomed_candidates = original

        self.assertIn("Local UMLS SNOMED Results For Unmatched Pairs", html)
        self.assertIn("Candidate one", html)
        self.assertIn("Candidate two", html)
        self.assertIn("ok", html)


if __name__ == "__main__":
    unittest.main()
