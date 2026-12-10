import csv
import sys
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_drug_effect_pairs_snomed_report import (  # noqa: E402
    aggregate_unmatched_rows_by_meddra,
    apply_local_umls_only_confidence_floor,
    build_top_faers_reactions_by_ingredient,
    classify_no_match_reason,
    collect_unmatched_candidate_details,
    collect_ranked_example_row,
    collected_example_rows,
    empty_example_collector,
    filter_display_unmatched_candidates,
    long_word_synonym_query_specs,
    mapping_quality_rating_value,
    mapping_source_example_cells,
    mapping_source_example_headers,
    preferred_mapping_count,
    pick_rows,
    render_all_unmatched_pairs_section_html,
    render_combined_mapping_examples_table,
    render_mapping_source_section_html,
    render_mapping_source_summary_table,
    render_summary_metrics_table,
    render_top_faers_reactions_table,
    render_unmatched_recovery_section_html,
    render_unmatched_reason_summary_html,
    render_worst_mappings_section,
    load_bridge_coverage_summary,
    load_bridge_coverage_summary_from_rows,
    row_matches_mapping_source,
    row_is_unmatched,
    source_support_summary,
    unmatched_recovery_recommendation,
    write_unmatched_choice_file,
)


class DrugEffectPairsReportTests(unittest.TestCase):
    def test_manual_review_dispositions_are_not_counted_as_unmatched(self):
        self.assertFalse(
            row_is_unmatched(
                {
                    "preferred_mapping_codes": "",
                    "mapping_decision": "manual_review_no_map",
                }
            )
        )
        self.assertFalse(
            row_is_unmatched(
                {
                    "preferred_mapping_codes": "",
                    "mapping_decision": "manual_review_wrong_vocabulary",
                }
            )
        )
        self.assertTrue(
            row_is_unmatched(
                {
                    "preferred_mapping_codes": "",
                    "mapping_decision": "no_retained_snomed_map",
                }
            )
        )

    def test_apply_local_umls_only_confidence_floor_demotes_non_exactish_local_umls_only_row(self):
        adjusted_rows, adjusted_row_count, adjusted_concept_count = apply_local_umls_only_confidence_floor(
            [
                {
                    "effect_meddra_id": "10074902",
                    "effect_name": "Expired product administered",
                    "preferred_mapping_codes": "1290616008",
                    "preferred_mapping_strings": "Vaccine product expired",
                    "umls_api_codes": "1290616008",
                    "meddra_snomed_mapping_confidence_score": "0.73",
                    "meddra_snomed_mapping_confidence_basis": "Local UMLS search; single preferred code retained",
                }
            ],
            0.70,
        )

        self.assertEqual(adjusted_row_count, 1)
        self.assertEqual(adjusted_concept_count, 1)
        self.assertEqual(adjusted_rows[0]["preferred_mapping_codes"], "")
        self.assertEqual(adjusted_rows[0]["meddra_snomed_mapping_confidence"], "none")
        self.assertIn("failed exact-ish preferred-label check", adjusted_rows[0]["meddra_snomed_mapping_confidence_basis"])

    def test_filter_display_unmatched_candidates_keeps_thresholded_rows_then_backfills_to_three(self):
        candidates = [
            {"code": "1", "name": "Top above threshold", "lexical_score": 0.62},
            {"code": "2", "name": "Second below threshold", "lexical_score": 0.31},
            {"code": "3", "name": "Third below threshold", "lexical_score": 0.28},
            {"code": "4", "name": "Fourth below threshold", "lexical_score": 0.22},
        ]

        filtered = filter_display_unmatched_candidates(candidates)

        self.assertEqual([candidate["code"] for candidate in filtered], ["1", "2", "3"])

    def test_filter_display_unmatched_candidates_can_return_more_than_three_when_scores_clear_threshold(self):
        candidates = [
            {"code": str(index), "name": f"Candidate {index}", "lexical_score": score}
            for index, score in enumerate([0.91, 0.84, 0.79, 0.66, 0.58, 0.41, 0.39], start=1)
        ]

        filtered = filter_display_unmatched_candidates(candidates)

        self.assertEqual([candidate["code"] for candidate in filtered], ["1", "2", "3", "4", "5"])

    def test_collect_unmatched_candidate_details_does_not_backfill_with_one_word_fragments(self):
        import gzip
        import build_drug_effect_pairs_snomed_report as mod
        import pickle
        from types import SimpleNamespace

        original = mod.local_umls_top_snomed_candidates
        with tempfile.NamedTemporaryFile(suffix=".pkl.gz") as tmp:
            with gzip.open(tmp.name, "wb") as f:
                pickle.dump(
                    {
                        "candidates": (
                            {
                                "c1": {
                                    "code": "1",
                                    "name": "Off label finding",
                                    "names": ["Off label finding"],
                                    "token_union": {"off", "label", "finding"},
                                },
                                "c2": {
                                    "code": "2",
                                    "name": "Off",
                                    "names": ["Off"],
                                    "token_union": {"off"},
                                },
                                "c3": {
                                    "code": "3",
                                    "name": "Use",
                                    "names": ["Use"],
                                    "token_union": {"use"},
                                },
                            },
                            {"off": 1.0, "label": 1.5, "finding": 0.8, "use": 1.0},
                            {"off": {"c1", "c2"}, "label": {"c1"}, "finding": {"c1"}, "use": {"c3"}},
                        )
                    },
                    f,
                )

            try:
                mod.local_umls_top_snomed_candidates = lambda *args, **kwargs: []
                details = collect_unmatched_candidate_details(
                    [{"effect_meddra_id": "1001", "effect_name": "Off label use"}],
                    SimpleNamespace(candidate_cache=tmp.name, unmatched_candidate_reranker="off"),
                )
            finally:
                mod.local_umls_top_snomed_candidates = original

        self.assertEqual(
            [candidate["code"] for candidate in details[("1001", "Off label use")]],
            [],
        )

    def test_collect_unmatched_candidate_details_blocks_overgeneral_single_word_and_direction_only_candidates(self):
        import gzip
        import pickle
        from types import SimpleNamespace

        with tempfile.NamedTemporaryFile(suffix=".pkl.gz") as tmp:
            with gzip.open(tmp.name, "wb") as f:
                pickle.dump(
                    {
                        "candidates": (
                            {
                                "c1": {
                                    "code": "1",
                                    "name": "Increased by",
                                    "names": ["Increased by"],
                                    "token_union": {"increased", "by"},
                                },
                                "c2": {
                                    "code": "2",
                                    "name": "Increased hemoglobin",
                                    "names": ["Increased hemoglobin"],
                                    "token_union": {"increased", "hemoglobin"},
                                },
                                "c3": {
                                    "code": "3",
                                    "name": "Hemoglobin increased",
                                    "names": ["Hemoglobin increased"],
                                    "token_union": {"hemoglobin", "increased"},
                                },
                            },
                            {"increased": 1.0, "hemoglobin": 1.2, "by": 0.2},
                            {"increased": {"c1", "c2", "c3"}, "hemoglobin": {"c2", "c3"}, "by": {"c1"}},
                        )
                    },
                    f,
                )

            details = collect_unmatched_candidate_details(
                [{"effect_meddra_id": "1001", "effect_name": "Glycosylated haemoglobin increased"}],
                SimpleNamespace(candidate_cache=tmp.name, unmatched_candidate_reranker="off"),
            )

        names = [candidate["name"] for candidate in details[("1001", "Glycosylated haemoglobin increased")]]
        self.assertNotIn("Increased by", names)

    def test_collect_unmatched_candidate_details_uses_stricter_product_event_path(self):
        import gzip
        import build_drug_effect_pairs_snomed_report as mod
        import pickle
        import tempfile
        from types import SimpleNamespace

        original = mod.local_umls_top_snomed_candidates
        with tempfile.NamedTemporaryFile(suffix=".pkl.gz") as tmp:
            with gzip.open(tmp.name, "wb") as f:
                pickle.dump(
                    {
                        "candidates": (
                            {
                                "c1": {
                                    "code": "1",
                                    "name": "Ability to get off a bed",
                                    "names": ["Ability to get off a bed"],
                                    "token_union": {"ability", "get", "off", "bed"},
                                },
                                "c2": {
                                    "code": "2",
                                    "name": "Off-label medication use",
                                    "names": ["Off-label medication use"],
                                    "token_union": {"off", "label", "medication", "use"},
                                },
                                "c3": {
                                    "code": "3",
                                    "name": "Drug used for unapproved indication",
                                    "names": ["Drug used for unapproved indication"],
                                    "token_union": {"drug", "used", "unapproved", "indication"},
                                },
                            },
                            {"ability": 1.0, "get": 1.0, "off": 1.0, "bed": 1.0, "label": 1.2, "medication": 1.5, "use": 0.5, "drug": 1.2, "unapproved": 1.4, "indication": 1.3},
                            {"ability": {"c1"}, "get": {"c1"}, "off": {"c1", "c2"}, "bed": {"c1"}, "label": {"c2"}, "medication": {"c2"}, "use": {"c2"}, "drug": {"c3"}, "unapproved": {"c3"}, "indication": {"c3"}},
                        )
                    },
                    f,
                )

            try:
                mod.local_umls_top_snomed_candidates = lambda *args, **kwargs: []
                details = collect_unmatched_candidate_details(
                    [{"effect_meddra_id": "10053762", "effect_name": "Off label use"}],
                    SimpleNamespace(candidate_cache=tmp.name, unmatched_candidate_reranker="off"),
                )
            finally:
                mod.local_umls_top_snomed_candidates = original

        names = [candidate["name"] for candidate in details[("10053762", "Off label use")]]
        self.assertIn("Off-label medication use", names)
        self.assertNotIn("Ability to get off a bed", names)

    def test_collect_unmatched_candidate_details_adds_drop_one_word_and_us_spelling_queries(self):
        import gzip
        import build_drug_effect_pairs_snomed_report as mod
        import pickle
        import tempfile
        from types import SimpleNamespace

        original = mod.local_umls_top_snomed_candidates
        with tempfile.NamedTemporaryFile(suffix=".pkl.gz") as tmp:
            with gzip.open(tmp.name, "wb") as f:
                pickle.dump(
                    {
                        "candidates": (
                            {
                                "c1": {
                                    "code": "1",
                                    "name": "Decreased xanthine",
                                    "names": ["Decreased xanthine"],
                                    "token_union": {"decreased", "xanthine"},
                                },
                                "c2": {
                                    "code": "2",
                                    "name": "Glycosylated hemoglobin",
                                    "names": ["Glycosylated hemoglobin"],
                                    "token_union": {"glycosylated", "hemoglobin"},
                                },
                                "c3": {
                                    "code": "3",
                                    "name": "Hemoglobin decreased",
                                    "names": ["Hemoglobin decreased"],
                                    "token_union": {"hemoglobin", "decreased"},
                                },
                            },
                            {"decreased": 1.0, "xanthine": 1.0, "glycosylated": 2.0, "hemoglobin": 2.0},
                            {"decreased": {"c1", "c3"}, "xanthine": {"c1"}, "glycosylated": {"c2"}, "hemoglobin": {"c2", "c3"}},
                        )
                    },
                    f,
                )

            try:
                mod.local_umls_top_snomed_candidates = lambda *args, **kwargs: []
                details = collect_unmatched_candidate_details(
                    [{"effect_meddra_id": "10018482", "effect_name": "Glycosylated haemoglobin decreased"}],
                    SimpleNamespace(candidate_cache=tmp.name, unmatched_candidate_reranker="off"),
                )
            finally:
                mod.local_umls_top_snomed_candidates = original

        candidates = details[("10018482", "Glycosylated haemoglobin decreased")]
        candidate_names = [candidate["name"] for candidate in candidates]
        self.assertIn("Glycosylated hemoglobin", candidate_names)
        self.assertIn("Hemoglobin decreased", candidate_names)
        self.assertTrue(
            any(
                "query_drop_one_word_query" in candidate["sources"]
                or "query_us_spelling_query" in candidate["sources"]
                for candidate in candidates
            )
        )

    def test_long_word_synonym_query_specs_can_expand_from_umls_token_synonyms(self):
        import build_drug_effect_pairs_snomed_report as mod

        original = mod.load_umls_long_word_query_synonyms
        try:
            mod.load_umls_long_word_query_synonyms = lambda _path: {"glycosylate": ["glycated"]}
            specs = long_word_synonym_query_specs(
                "Glycosylated haemoglobin decreased",
                "/tmp/fake-mrconso.rrf",
            )
        finally:
            mod.load_umls_long_word_query_synonyms = original

        terms = [spec["term"] for spec in specs if spec["source"] == "umls_word_synonym_query"]
        self.assertIn("Glycated haemoglobin decreased", terms)

    def test_long_word_synonym_query_specs_can_expand_from_general_thesaurus(self):
        specs = long_word_synonym_query_specs("Sensitive skin", "")

        by_source = {(spec["term"], spec["source"]) for spec in specs}
        self.assertIn(("Sensitivity skin", "general_thesaurus_query"), by_source)
        self.assertIn(("skin sensitivity", "general_thesaurus_query"), by_source)

    def test_long_word_synonym_query_specs_allow_shorter_general_thesaurus_replacements(self):
        specs = long_word_synonym_query_specs("Ocular discomfort", "")

        by_source = {(spec["term"], spec["source"]) for spec in specs}
        self.assertIn(("Ocular pain", "general_thesaurus_query"), by_source)

    def test_collect_unmatched_candidate_details_adds_medical_condition_rewrite_queries(self):
        import gzip
        import build_drug_effect_pairs_snomed_report as mod
        import pickle
        import tempfile
        from types import SimpleNamespace

        original = mod.local_umls_top_snomed_candidates
        with tempfile.NamedTemporaryFile(suffix=".pkl.gz") as tmp:
            with gzip.open(tmp.name, "wb") as f:
                pickle.dump(
                    {
                        "candidates": (
                            {
                                "c1": {
                                    "code": "1",
                                    "name": "Mood disorder due to a general medical condition (disorder)",
                                    "names": ["Mood disorder due to a general medical condition (disorder)"],
                                    "token_union": {
                                        "mood",
                                        "disorder",
                                        "due",
                                        "to",
                                        "general",
                                        "medical",
                                        "condition",
                                    },
                                },
                                "c2": {
                                    "code": "2",
                                    "name": "Sleep disorder",
                                    "names": ["Sleep disorder"],
                                    "token_union": {"sleep", "disorder"},
                                },
                                "c3": {
                                    "code": "3",
                                    "name": "Anxiety disorder due to a general medical condition (disorder)",
                                    "names": ["Anxiety disorder due to a general medical condition (disorder)"],
                                    "token_union": {
                                        "anxiety",
                                        "disorder",
                                        "due",
                                        "to",
                                        "general",
                                        "medical",
                                        "condition",
                                    },
                                },
                            },
                            {
                                "sleep": 2.0,
                                "disorder": 1.0,
                                "mood": 1.5,
                                "anxiety": 1.5,
                                "general": 0.5,
                                "medical": 0.5,
                                "condition": 0.5,
                            },
                            {
                                "sleep": {"c2"},
                                "disorder": {"c1", "c2", "c3"},
                                "mood": {"c1"},
                                "anxiety": {"c3"},
                                "general": {"c1", "c3"},
                                "medical": {"c1", "c3"},
                                "condition": {"c1", "c3"},
                            },
                        )
                    },
                    f,
                )

            try:
                mod.local_umls_top_snomed_candidates = lambda *args, **kwargs: []
                details = collect_unmatched_candidate_details(
                    [{"effect_meddra_id": "10063910", "effect_name": "Sleep disorder due to a general medical condition"}],
                    SimpleNamespace(candidate_cache=tmp.name, unmatched_candidate_reranker="off"),
                )
            finally:
                mod.local_umls_top_snomed_candidates = original

        candidates = details[("10063910", "Sleep disorder due to a general medical condition")]
        by_name = {candidate["name"]: candidate for candidate in candidates}
        self.assertIn("Sleep disorder", by_name)
        self.assertIn("query_medical_condition_rewrite", by_name["Sleep disorder"]["sources"])

    def test_collect_unmatched_candidate_details_learns_exact_saved_selection(self):
        import gzip
        import pickle
        import tempfile
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as tmpdir:
            choice_path = Path(tmpdir) / "choices.tsv"
            choice_path.write_text(
                "\t".join(
                    [
                        "Drugs",
                        "effect_meddra_id",
                        "effect_name",
                        "unmatched_pair_count",
                        "faers_case_count",
                        "likely_reason_no_match",
                        "selected_candidate_rank",
                        "selected_candidate_code",
                        "selected_candidate_name",
                        "selection_notes",
                    ]
                )
                + "\n"
                + "\t".join(
                    [
                        "semaglutide",
                        "1001",
                        "Alpha effect",
                        "1",
                        "1",
                        "Lexical / representation gap",
                        "2",
                        "222",
                        "Alpha syndrome",
                        "",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            with tempfile.NamedTemporaryFile(suffix=".pkl.gz") as tmp:
                with gzip.open(tmp.name, "wb") as f:
                    pickle.dump(
                        {
                            "candidates": (
                                {
                                    "c1": {
                                        "code": "111",
                                        "name": "Alpha condition",
                                        "names": ["Alpha condition"],
                                        "token_union": {"alpha", "condition"},
                                    },
                                    "c2": {
                                        "code": "222",
                                        "name": "Alpha syndrome",
                                        "names": ["Alpha syndrome"],
                                        "token_union": {"alpha", "syndrome"},
                                    },
                                },
                                {"alpha": 1.0, "condition": 1.0, "syndrome": 1.0},
                                {"alpha": {"c1", "c2"}, "condition": {"c1"}, "syndrome": {"c2"}},
                            )
                        },
                        f,
                    )

                details = collect_unmatched_candidate_details(
                    [{"effect_meddra_id": "1001", "effect_name": "Alpha effect"}],
                    SimpleNamespace(
                        candidate_cache=tmp.name,
                        unmatched_candidate_reranker="off",
                        unmatched_choice_out=str(choice_path),
                    ),
                )

        candidates = details[("1001", "Alpha effect")]
        self.assertEqual(candidates[0]["code"], "222")
        self.assertIn("manual_selection_exact", candidates[0]["sources"])

    def test_collect_unmatched_candidate_details_keeps_exact_saved_selection_even_if_not_regenerated(self):
        import gzip
        import pickle
        import tempfile
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as tmpdir:
            choice_path = Path(tmpdir) / "choices.tsv"
            choice_path.write_text(
                "\t".join(
                    [
                        "Drugs",
                        "effect_meddra_id",
                        "effect_name",
                        "unmatched_pair_count",
                        "faers_case_count",
                        "likely_reason_no_match",
                        "selected_candidate_rank",
                        "selected_candidate_code",
                        "selected_candidate_name",
                        "selection_notes",
                    ]
                )
                + "\n"
                + "\t".join(
                    [
                        "semaglutide",
                        "1001",
                        "Alpha effect",
                        "1",
                        "1",
                        "Lexical / representation gap",
                        "1",
                        "999",
                        "Manual Alpha pick",
                        "",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            with tempfile.NamedTemporaryFile(suffix=".pkl.gz") as tmp:
                with gzip.open(tmp.name, "wb") as f:
                    pickle.dump(
                        {
                            "candidates": (
                                {
                                    "c1": {
                                        "code": "111",
                                        "name": "Alpha condition",
                                        "names": ["Alpha condition"],
                                        "token_union": {"alpha", "condition"},
                                    },
                                },
                                {"alpha": 1.0, "condition": 1.0},
                                {"alpha": {"c1"}, "condition": {"c1"}},
                            )
                        },
                        f,
                    )

                details = collect_unmatched_candidate_details(
                    [{"effect_meddra_id": "1001", "effect_name": "Alpha effect"}],
                    SimpleNamespace(
                        candidate_cache=tmp.name,
                        unmatched_candidate_reranker="off",
                        unmatched_choice_out=str(choice_path),
                    ),
                )

        candidates = details[("1001", "Alpha effect")]
        self.assertEqual(candidates[0]["code"], "999")
        self.assertEqual(candidates[0]["name"], "Manual Alpha pick")
        self.assertIn("manual_selection_exact", candidates[0]["sources"])

    def test_collect_unmatched_candidate_details_learns_from_similar_saved_selections(self):
        import gzip
        import build_drug_effect_pairs_snomed_report as mod
        import pickle
        import tempfile
        from types import SimpleNamespace

        original = mod.local_umls_top_snomed_candidates
        with tempfile.TemporaryDirectory() as tmpdir:
            choice_path = Path(tmpdir) / "choices.tsv"
            choice_path.write_text(
                "\t".join(
                    [
                        "Drugs",
                        "effect_meddra_id",
                        "effect_name",
                        "unmatched_pair_count",
                        "faers_case_count",
                        "likely_reason_no_match",
                        "selected_candidate_rank",
                        "selected_candidate_code",
                        "selected_candidate_name",
                        "selection_notes",
                    ]
                )
                + "\n"
                + "\t".join(
                    [
                        "semaglutide",
                        "1002",
                        "Injection site discharge",
                        "1",
                        "1",
                        "Compound site / lesion wording",
                        "2",
                        "222",
                        "Injection site disorder",
                        "",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            with tempfile.NamedTemporaryFile(suffix=".pkl.gz") as tmp:
                with gzip.open(tmp.name, "wb") as f:
                    pickle.dump(
                        {
                            "candidates": (
                                {
                                    "c1": {
                                        "code": "111",
                                        "name": "Injection site warmth",
                                        "names": ["Injection site warmth"],
                                        "token_union": {"injection", "site", "warmth"},
                                    },
                                    "c2": {
                                        "code": "222",
                                        "name": "Injection site disorder",
                                        "names": ["Injection site disorder"],
                                        "token_union": {"injection", "site", "disorder"},
                                    },
                                },
                                {"injection": 1.0, "site": 1.0, "warmth": 2.0, "disorder": 0.5},
                                {"injection": {"c1", "c2"}, "site": {"c1", "c2"}, "warmth": {"c1"}, "disorder": {"c2"}},
                            )
                        },
                        f,
                    )

                try:
                    mod.local_umls_top_snomed_candidates = lambda *args, **kwargs: []
                    details = collect_unmatched_candidate_details(
                        [{"effect_meddra_id": "1003", "effect_name": "Injection site warmth"}],
                        SimpleNamespace(
                            candidate_cache=tmp.name,
                            unmatched_candidate_reranker="off",
                            unmatched_choice_out=str(choice_path),
                        ),
                    )
                finally:
                    mod.local_umls_top_snomed_candidates = original

        candidates = details[("1003", "Injection site warmth")]
        self.assertEqual(candidates[0]["code"], "222")
        self.assertIn("manual_selection_learning", candidates[0]["sources"])

    def test_render_all_unmatched_pairs_section_can_promote_multiple_pubmedbert_winners(self):
        import gzip
        import build_drug_effect_pairs_snomed_report as mod
        import pickle
        import tempfile
        from types import SimpleNamespace

        original_local = mod.local_umls_top_snomed_candidates
        original_available = mod.pubmedbert_available
        original_rerank = mod.rerank_candidate_specs_with_pubmedbert
        with tempfile.NamedTemporaryFile(suffix=".pkl.gz") as tmp:
            with gzip.open(tmp.name, "wb") as f:
                pickle.dump(
                    {
                        "candidates": (
                            {
                                "c1": {
                                    "code": "1",
                                    "name": "Injection site disorder",
                                    "names": ["Injection site disorder"],
                                    "token_union": {"injection", "site", "disorder"},
                                },
                                "c2": {
                                    "code": "2",
                                    "name": "Injection site abscess",
                                    "names": ["Injection site abscess"],
                                    "token_union": {"injection", "site", "abscess"},
                                },
                                "c3": {
                                    "code": "3",
                                    "name": "Injection site hemorrhage",
                                    "names": ["Injection site hemorrhage"],
                                    "token_union": {"injection", "site", "hemorrhage"},
                                },
                            },
                            {"injection": 1.0, "site": 1.0, "disorder": 1.0, "abscess": 1.0, "hemorrhage": 1.0},
                            {"injection": {"c1", "c2", "c3"}, "site": {"c1", "c2", "c3"}, "disorder": {"c1"}, "abscess": {"c2"}, "hemorrhage": {"c3"}},
                        )
                    },
                    f,
                )

            try:
                mod.local_umls_top_snomed_candidates = lambda *args, **kwargs: []
                mod.pubmedbert_available = lambda *args, **kwargs: True
                mod.rerank_candidate_specs_with_pubmedbert = lambda *args, **kwargs: {
                    0: [
                        {
                            "code": "2",
                            "name": "Injection site abscess",
                            "semantic_score": 0.97,
                            "combined_score": 0.91,
                        },
                        {
                            "code": "3",
                            "name": "Injection site hemorrhage",
                            "semantic_score": 0.96,
                            "combined_score": 0.90,
                        },
                    ]
                }
                html = render_all_unmatched_pairs_section_html(
                    [
                        {
                            "ingredient_name": "semaglutide",
                            "effect_meddra_id": "10065600",
                            "effect_name": "Injection site discharge",
                            "faers_case_count": "158",
                            "max_incidence_per_1000": "11.1",
                            "max_multiple_of_avg": "2.20",
                            "meddra_snomed_mapping_confidence_basis": "No retained MedDRA-SNOMED mapping",
                        }
                    ],
                    "ingredient_name",
                    "",
                    SimpleNamespace(
                        candidate_cache=tmp.name,
                        unmatched_candidate_reranker="pubmedbert",
                        pubmedbert_python="/tmp/python",
                        pubmedbert_model="/tmp/model",
                        unmatched_pubmedbert_candidate_limit=5,
                    ),
                    choice_file_name="choices.tsv",
                )
            finally:
                mod.local_umls_top_snomed_candidates = original_local
                mod.pubmedbert_available = original_available
                mod.rerank_candidate_specs_with_pubmedbert = original_rerank

        self.assertLess(html.index("Injection site abscess"), html.index("Injection site disorder"))
        self.assertLess(html.index("Injection site hemorrhage"), html.index("Injection site disorder"))

    def test_collect_unmatched_candidate_details_reorders_full_shortlist_by_pubmedbert_scores(self):
        import gzip
        import build_drug_effect_pairs_snomed_report as mod
        import pickle
        import tempfile
        from types import SimpleNamespace

        original_local = mod.local_umls_top_snomed_candidates
        original_available = mod.pubmedbert_available
        original_rerank = mod.rerank_candidate_specs_with_pubmedbert
        with tempfile.NamedTemporaryFile(suffix=".pkl.gz") as tmp:
            with gzip.open(tmp.name, "wb") as f:
                pickle.dump(
                    {
                        "candidates": (
                            {
                                "c1": {
                                    "code": "1",
                                    "name": "Dose timing issue",
                                    "names": ["Dose timing issue"],
                                    "token_union": {"dose", "timing", "issue"},
                                },
                                "c2": {
                                    "code": "2",
                                    "name": "Drug dose omission",
                                    "names": ["Drug dose omission"],
                                    "token_union": {"drug", "dose", "omission"},
                                },
                                "c3": {
                                    "code": "3",
                                    "name": "Delayed drug dose",
                                    "names": ["Delayed drug dose"],
                                    "token_union": {"delayed", "drug", "dose"},
                                },
                            },
                            {"dose": 1.0, "timing": 1.0, "issue": 1.0, "drug": 1.0, "omission": 1.0, "delayed": 1.0},
                            {"dose": {"c1", "c2", "c3"}, "timing": {"c1"}, "issue": {"c1"}, "drug": {"c2", "c3"}, "omission": {"c2"}, "delayed": {"c3"}},
                        )
                    },
                    f,
                )

            try:
                mod.local_umls_top_snomed_candidates = lambda *args, **kwargs: []
                mod.pubmedbert_available = lambda *args, **kwargs: True
                mod.rerank_candidate_specs_with_pubmedbert = lambda *args, **kwargs: {
                    0: [
                        {
                            "code": "2",
                            "name": "Drug dose omission",
                            "semantic_score": 0.98,
                            "combined_score": 0.85,
                            "semantic_model_names": ["sapbert", "pubmedbert"],
                        },
                        {
                            "code": "3",
                            "name": "Delayed drug dose",
                            "semantic_score": 0.97,
                            "combined_score": 0.74,
                            "semantic_model_names": ["sapbert", "pubmedbert"],
                        },
                        {
                            "code": "1",
                            "name": "Dose timing issue",
                            "semantic_score": 0.65,
                            "combined_score": 0.72,
                            "semantic_model_names": ["sapbert", "pubmedbert"],
                        },
                    ]
                }
                details = collect_unmatched_candidate_details(
                    [{"effect_meddra_id": "1001", "effect_name": "Drug dose omission by device"}],
                    SimpleNamespace(
                        candidate_cache=tmp.name,
                        unmatched_candidate_reranker="pubmedbert",
                        pubmedbert_python="/tmp/python",
                        pubmedbert_model="/tmp/model",
                        unmatched_pubmedbert_candidate_limit=5,
                    ),
                )
            finally:
                mod.local_umls_top_snomed_candidates = original_local
                mod.pubmedbert_available = original_available
                mod.rerank_candidate_specs_with_pubmedbert = original_rerank

        candidates = details[("1001", "Drug dose omission by device")]
        self.assertEqual([candidate["code"] for candidate in candidates[:2]], ["2", "3"])
        self.assertEqual(candidates[0]["sources"][0], "sapbert")
        self.assertIn("sapbert", candidates[0]["sources"])
        self.assertIn("pubmedbert", candidates[0]["sources"])
        self.assertEqual(candidates[1]["sources"][0], "sapbert")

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

    def test_top_faers_reactions_are_ranked_by_pooled_incidence_ratio_then_incidence(self):
        ranked = build_top_faers_reactions_by_ingredient(
            [
                {
                    "ingredient_name": "semaglutide",
                    "effect_name": "High cases lower enrichment",
                    "faers_case_count": "30",
                    "faers_exposed_case_count": "100",
                    "meddra_snomed_mapping_confidence_score": "0.90",
                },
                {
                    "ingredient_name": "semaglutide",
                    "effect_name": "Lower cases higher enrichment",
                    "faers_case_count": "20",
                    "faers_exposed_case_count": "100",
                    "meddra_snomed_mapping_confidence_score": "0.90",
                },
                {
                    "ingredient_name": "semaglutide",
                    "effect_name": "Same enrichment higher incidence",
                    "faers_case_count": "40",
                    "faers_exposed_case_count": "100",
                    "meddra_snomed_mapping_confidence_score": "0.90",
                },
                {
                    "ingredient_name": "liraglutide",
                    "effect_name": "High cases lower enrichment",
                    "faers_case_count": "15",
                    "faers_exposed_case_count": "100",
                },
                {
                    "ingredient_name": "liraglutide",
                    "effect_name": "Lower cases higher enrichment",
                    "faers_case_count": "5",
                    "faers_exposed_case_count": "100",
                },
                {
                    "ingredient_name": "liraglutide",
                    "effect_name": "Same enrichment higher incidence",
                    "faers_case_count": "10",
                    "faers_exposed_case_count": "100",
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

    def test_top_faers_reactions_select_highest_case_rows_then_sort_by_relative_to_avg(self):
        ranked = build_top_faers_reactions_by_ingredient(
            [
                {
                    "ingredient_name": "semaglutide",
                    "effect_name": "High cases lower enrichment",
                    "faers_case_count": "100",
                    "faers_exposed_case_count": "100",
                },
                {
                    "ingredient_name": "semaglutide",
                    "effect_name": "Middle cases highest enrichment",
                    "faers_case_count": "50",
                    "faers_exposed_case_count": "100",
                },
                {
                    "ingredient_name": "semaglutide",
                    "effect_name": "Low cases extreme enrichment",
                    "faers_case_count": "1",
                    "faers_exposed_case_count": "100",
                },
            ]
            + [
                {
                    "ingredient_name": "semaglutide",
                    "effect_name": f" filler {index:02d}",
                    "faers_case_count": str(49 - index),
                    "faers_exposed_case_count": "100",
                }
                for index in range(9)
            ]
            + [
                {
                    "ingredient_name": "liraglutide",
                    "effect_name": "High cases lower enrichment",
                    "faers_case_count": "50",
                    "faers_exposed_case_count": "100",
                },
                {
                    "ingredient_name": "liraglutide",
                    "effect_name": "Middle cases highest enrichment",
                    "faers_case_count": "5",
                    "faers_exposed_case_count": "100",
                },
                {
                    "ingredient_name": "liraglutide",
                    "effect_name": "Low cases extreme enrichment",
                    "faers_case_count": "0",
                    "faers_exposed_case_count": "100",
                },
            ]
            + [
                {
                    "ingredient_name": "liraglutide",
                    "effect_name": f" filler {index:02d}",
                    "faers_case_count": str(49 - index),
                    "faers_exposed_case_count": "100",
                }
                for index in range(9)
            ],
            "ingredient_name",
        )

        self.assertEqual(
            [row["effect_name"] for row in ranked["semaglutide"][:2]],
            [
                "Middle cases highest enrichment",
                "High cases lower enrichment",
            ],
        )
        self.assertNotIn(
            "Low cases extreme enrichment",
            [row["effect_name"] for row in ranked["semaglutide"]],
        )

    def test_render_top_faers_reactions_table_uses_highest_case_rows_per_ingredient(self):
        html = render_top_faers_reactions_table(
            [
                {
                    "ingredient_name": "semaglutide",
                    "effect_name": "High cases lower enrichment",
                    "faers_case_count": "100",
                    "faers_exposed_case_count": "100",
                    "preferred_mapping_codes": "123",
                },
                {
                    "ingredient_name": "semaglutide",
                    "effect_name": "Middle cases highest enrichment",
                    "faers_case_count": "50",
                    "faers_exposed_case_count": "100",
                    "preferred_mapping_codes": "456",
                },
                {
                    "ingredient_name": "semaglutide",
                    "effect_name": "Low cases extreme enrichment",
                    "faers_case_count": "1",
                    "faers_exposed_case_count": "100",
                    "preferred_mapping_codes": "789",
                },
                {
                    "ingredient_name": "liraglutide",
                    "effect_name": "High cases lower enrichment",
                    "faers_case_count": "50",
                    "faers_exposed_case_count": "100",
                    "preferred_mapping_codes": "123",
                },
                {
                    "ingredient_name": "liraglutide",
                    "effect_name": "Middle cases highest enrichment",
                    "faers_case_count": "5",
                    "faers_exposed_case_count": "100",
                    "preferred_mapping_codes": "456",
                },
                {
                    "ingredient_name": "liraglutide",
                    "effect_name": "Low cases extreme enrichment",
                    "faers_case_count": "0",
                    "faers_exposed_case_count": "100",
                    "preferred_mapping_codes": "789",
                },
            ],
            "ingredient_name",
        )

        self.assertIn("Middle cases highest enrichment", html)
        self.assertIn("High cases lower enrichment", html)
        self.assertIn("Low cases extreme enrichment", html)
        self.assertIn("should be reviewed before being treated as a stable comparative estimate", html)
        self.assertIn("Estimated incidence ratio compared to other GLP-1s", html)
        self.assertNotIn("Relative to avg", html)
        self.assertNotIn("Max incidence / 1,000", html)
        self.assertNotIn("Incidence / 1,000", html)
        self.assertNotIn("Other GLP-1s / 1,000", html)
        self.assertIn(">Inf<", html)

    def test_render_top_faers_reactions_table_rounds_estimated_incidence_ratio_to_two_decimals(self):
        html = render_top_faers_reactions_table(
            [
                {
                    "ingredient_name": "semaglutide",
                    "effect_name": "Rounded incidence",
                    "faers_case_count": "271",
                    "faers_exposed_case_count": "25000",
                    "preferred_mapping_codes": "123",
                },
                {
                    "ingredient_name": "liraglutide",
                    "effect_name": "Rounded incidence",
                    "faers_case_count": "5",
                    "faers_exposed_case_count": "1000",
                    "preferred_mapping_codes": "456",
                },
            ],
            "ingredient_name",
        )

        self.assertIn(">2.17<", html)
        self.assertNotIn(">2.166<", html)

    def test_render_top_faers_reactions_table_excludes_ingredients_with_too_few_reports(self):
        html = render_top_faers_reactions_table(
            [
                {
                    "ingredient_name": "semaglutide",
                    "effect_name": "Nausea",
                    "faers_case_count": "100",
                    "faers_exposed_case_count": "100",
                    "preferred_mapping_codes": "123",
                },
                {
                    "ingredient_name": "lixisenatide",
                    "effect_name": "Fatigue",
                    "faers_case_count": "2",
                    "faers_exposed_case_count": "2",
                    "preferred_mapping_codes": "456",
                },
            ],
            "ingredient_name",
        )

        self.assertIn("For <code>lixisenatide</code>, there were too few reports for meaningful analysis", html)
        self.assertIn("semaglutide", html)
        self.assertIn("Nausea", html)
        self.assertNotIn("<td><code>lixisenatide</code></td>", html)
        self.assertNotIn("Fatigue", html)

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

    def test_manual_source_requires_manual_mapping_decision(self):
        automatic_row_with_legacy_basis = {
            "preferred_mapping_codes": "123",
            "mapping_decision": "accepted_automatic",
            "meddra_snomed_mapping_confidence_basis": "Manual review override; single preferred code retained",
        }
        reviewed_row = {
            "preferred_mapping_codes": "123",
            "mapping_decision": "accepted_manual_review",
        }

        self.assertFalse(row_matches_mapping_source(automatic_row_with_legacy_basis, "manual_review"))
        self.assertTrue(row_matches_mapping_source(reviewed_row, "manual_review"))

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

    def test_mondo_source_is_reported_only_for_retained_mondo_codes(self):
        retained_row = {
            "effect_meddra_id": "10028813",
            "effect_name": "Nausea",
            "mondo_codes": "1234567",
            "mondo_mapping_sources": "direct_meddra | umls_from_meddra",
            "preferred_mapping_codes": "422587007",
        }
        non_retained_row = {
            "effect_meddra_id": "10028814",
            "effect_name": "Vomiting",
            "mondo_codes": "",
            "mondo_mapping_sources": "direct_meddra | umls_from_meddra",
            "preferred_mapping_codes": "422400008",
        }

        self.assertTrue(row_matches_mapping_source(retained_row, "mondo"))
        self.assertFalse(row_matches_mapping_source(non_retained_row, "mondo"))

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
        self.assertNotIn("mapping_basis", html)
        self.assertNotIn("supporting_sources", html)

    def test_render_worst_mappings_section_leaves_manual_parent_fallback_support_blank(self):
        html = render_worst_mappings_section(
            [
                {
                    "ingredient_name": "semaglutide",
                    "effect_meddra_id": "10063829",
                    "effect_name": "Device malfunction",
                    "preferred_mapping_codes": "1156074004",
                    "preferred_mapping_strings": "Device failure",
                    "meddra_snomed_mapping_confidence": "low",
                    "meddra_snomed_mapping_confidence_score": "0.32",
                    "meddra_snomed_mapping_quality_rating": "4",
                    "meddra_snomed_mapping_confidence_basis": "Manual broader MedDRA parent fallback to Device failure",
                    "supporting_drug_rows": "131",
                    "mdr_parent_snomed_code": "1156074004",
                },
            ],
            "ingredient_name",
            5,
        )

        self.assertIn("Device malfunction", html)
        self.assertNotIn("MedDRA parent fallback suggestion</code>", html)
        self.assertNotIn("supporting_sources", html)

    def test_mapping_source_summary_table_excludes_mdr_parent_fallback(self):
        html = render_mapping_source_summary_table(
            {
                "text_match_codes": 10,
                "umls_api_codes": 0,
                "meddra_map_codes": 0,
                "snomed_map_codes": 0,
                "snomed_broader_codes": 1,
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
                "snomed_broader_codes": 1,
                "ohdsi_codes": 0,
                "pubmedbert_codes": 0,
                "mdr_parent_fallback": 0,
            },
        )

        self.assertNotIn("MedDRA parent fallback suggestions", html)
        self.assertNotIn("PubMedBERT disambiguation", html)
        self.assertNotIn("SNOMED broader concept fallback", html)
        self.assertNotIn("<td>OHDSI</td>", html)
        self.assertIn("Total MedDRA concepts", html)
        self.assertNotIn("<em>n/a</em>", html)

    def test_load_bridge_coverage_summary_uses_source_prefixes_for_hpo_closure(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            bridge_path = Path(tmpdir) / "bridge.csv"
            with bridge_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "meddra_code",
                        "source_prefix",
                        "source_prefixes",
                        "source_sabs",
                    ],
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "meddra_code": "1001",
                        "source_prefix": "UMLS",
                        "source_prefixes": "UMLS | HP | SCTID",
                        "source_sabs": "MDR | HPO | SNOMEDCT_US",
                    }
                )
                writer.writerow(
                    {
                        "meddra_code": "1002",
                        "source_prefix": "UMLS",
                        "source_prefixes": "UMLS | SCTID",
                        "source_sabs": "MDR | SNOMEDCT_US",
                    }
                )

            summary = load_bridge_coverage_summary(bridge_path, "meddra_code", {"1001", "1002"})

        self.assertEqual(summary["bridge_codes"], {"1001", "1002"})
        self.assertEqual(summary["hpo_codes"], {"1001"})
        self.assertEqual(summary["source_prefix_codes"]["HP"], {"1001"})
        self.assertEqual(summary["source_prefix_codes"]["UMLS"], {"1001", "1002"})

    def test_load_bridge_coverage_summary_reads_provenance_summary_schema(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            bridge_path = Path(tmpdir) / "summary.csv"
            with bridge_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "source_vocab",
                        "source_code",
                        "source_name",
                        "path_count",
                        "mondo_path_count",
                        "hpo_path_count",
                        "maps_to_mondo",
                        "maps_to_hpo",
                        "maps_to_both",
                        "mondo_target_count",
                        "hpo_target_count",
                        "mondo_min_hops",
                        "hpo_min_hops",
                    ],
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "source_vocab": "MedDRA",
                        "source_code": "1001",
                        "source_name": "Alpha",
                        "path_count": "3",
                        "mondo_path_count": "2",
                        "hpo_path_count": "1",
                        "maps_to_mondo": "yes",
                        "maps_to_hpo": "yes",
                        "maps_to_both": "yes",
                        "mondo_target_count": "1",
                        "hpo_target_count": "1",
                        "mondo_min_hops": "2",
                        "hpo_min_hops": "3",
                    }
                )
                writer.writerow(
                    {
                        "source_vocab": "MedDRA",
                        "source_code": "1002",
                        "source_name": "Beta",
                        "path_count": "0",
                        "mondo_path_count": "0",
                        "hpo_path_count": "0",
                        "maps_to_mondo": "no",
                        "maps_to_hpo": "no",
                        "maps_to_both": "no",
                        "mondo_target_count": "0",
                        "hpo_target_count": "0",
                        "mondo_min_hops": "",
                        "hpo_min_hops": "",
                    }
                )
                writer.writerow(
                    {
                        "source_vocab": "SCTID",
                        "source_code": "2001",
                        "source_name": "Gamma",
                        "path_count": "2",
                        "mondo_path_count": "1",
                        "hpo_path_count": "1",
                        "maps_to_mondo": "yes",
                        "maps_to_hpo": "yes",
                        "maps_to_both": "yes",
                        "mondo_target_count": "1",
                        "hpo_target_count": "1",
                        "mondo_min_hops": "1",
                        "hpo_min_hops": "2",
                    }
                )

            meddra_summary = load_bridge_coverage_summary(bridge_path, "meddra_code", {"1001", "1002"})
            snomed_summary = load_bridge_coverage_summary(bridge_path, "snomed_code", {"2001"})

        self.assertEqual(meddra_summary["bridge_codes"], {"1001"})
        self.assertEqual(meddra_summary["hpo_codes"], {"1001"})
        self.assertEqual(meddra_summary["source_prefix_codes"]["MONDO"], {"1001"})
        self.assertEqual(meddra_summary["source_prefix_codes"]["HP"], {"1001"})
        self.assertEqual(snomed_summary["bridge_codes"], {"2001"})
        self.assertEqual(snomed_summary["hpo_codes"], {"2001"})

    def test_load_bridge_coverage_summary_from_rows_tracks_hpo_only_rows(self):
        rows = [
            {
                "effect_meddra_id": "1001",
                "preferred_mapping_codes": "11111",
                "mondo_codes": "11111",
                "mondo_ids": "MONDO:1",
                "mondo_mapping_sources": "direct_meddra | hpo_xref_from_meddra",
            },
            {
                "effect_meddra_id": "1002",
                "preferred_mapping_codes": "22222",
                "mondo_codes": "",
                "mondo_ids": "",
                "mondo_mapping_sources": "hpo_xref_from_meddra",
            },
        ]

        summary = load_bridge_coverage_summary_from_rows(rows, "effect_meddra_id", {"1001", "1002"})

        self.assertEqual(summary["bridge_codes"], {"1001"})
        self.assertEqual(summary["hpo_codes"], {"1001", "1002"})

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

        self.assertIn("How to interpret", html)
        self.assertIn("Product / medication-use event", html)
        self.assertIn("describes how a product was used", html)
        self.assertIn("Laboratory / result expression", html)
        self.assertIn("test-result or assay-result phrase", html)

    def test_render_summary_metrics_table_includes_percentages(self):
        html = render_summary_metrics_table(
            total_concepts=3007,
            preferred_concepts=2372,
            multiple_preferred_concepts=11,
            unmatched_concepts=635,
        )

        self.assertIn("Unique MedDRA codes", html)
        self.assertIn("Share of total codes", html)
        self.assertIn("2372", html)
        self.assertIn("78.9%", html)
        self.assertIn("11", html)
        self.assertIn("0.4%", html)
        self.assertIn("Codes with multiple preferred mappings", html)
        self.assertIn("635", html)
        self.assertIn("21.1%", html)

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

        self.assertIn("All Unmatched MedDRA Codes (2)", html)
        self.assertIn("semaglutide", html)
        self.assertIn("tirzepatide", html)
        self.assertIn("Alpha", html)
        self.assertIn("Beta", html)
        self.assertIn("Unmatched pairs", html)
        self.assertNotIn("Max pair FAERS cases", html)
        self.assertNotIn("Max incidence / 1,000", html)
        self.assertNotIn("Max relative to avg", html)
        self.assertLess(html.index("Alpha"), html.index("Beta"))
        self.assertNotIn("mapping_basis", html)

    def test_aggregate_unmatched_rows_by_meddra_collapses_multiple_pairs_into_one_row(self):
        aggregated = aggregate_unmatched_rows_by_meddra(
            [
                {
                    "ingredient_name": "semaglutide",
                    "effect_meddra_id": "1001",
                    "effect_name": "Alpha",
                    "faers_case_count": "3",
                    "max_incidence_per_1000": "1.25",
                    "max_multiple_of_avg": "2.50",
                },
                {
                    "ingredient_name": "tirzepatide",
                    "effect_meddra_id": "1001",
                    "effect_name": "Alpha",
                    "faers_case_count": "5",
                    "max_incidence_per_1000": "2.10",
                    "max_multiple_of_avg": "1.40",
                },
            ],
            "ingredient_name",
            "",
        )

        self.assertEqual(len(aggregated), 1)
        self.assertEqual(aggregated[0]["unmatched_pair_count"], "2")
        self.assertEqual(aggregated[0]["faers_case_count"], "5")
        self.assertEqual(aggregated[0]["ingredient_name"], "tirzepatide, semaglutide")

    def test_render_all_unmatched_pairs_section_renders_one_row_per_unmatched_meddra_code(self):
        aggregated = aggregate_unmatched_rows_by_meddra(
            [
                {
                    "ingredient_name": "semaglutide",
                    "effect_meddra_id": "1001",
                    "effect_name": "Alpha",
                    "faers_case_count": "3",
                    "max_incidence_per_1000": "1.25",
                    "max_multiple_of_avg": "2.50",
                },
                {
                    "ingredient_name": "tirzepatide",
                    "effect_meddra_id": "1001",
                    "effect_name": "Alpha",
                    "faers_case_count": "5",
                    "max_incidence_per_1000": "2.10",
                    "max_multiple_of_avg": "1.40",
                },
            ],
            "ingredient_name",
            "",
        )

        html = render_all_unmatched_pairs_section_html(
            aggregated,
            "ingredient_name",
            "",
        )

        self.assertIn("All Unmatched MedDRA Codes (1)", html)
        self.assertEqual(
            html.count(
                "<tr><td><code>Alpha</code></td><td><code>1001</code></td><td><code>tirzepatide, semaglutide</code></td>"
            ),
            1,
        )
        self.assertIn(">2<", html)

    def test_write_unmatched_choice_file_preserves_existing_selection_by_meddra_code(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            choice_path = Path(tmpdir) / "choices.tsv"
            choice_path.write_text(
                "\t".join(
                    [
                        "Drug",
                        "effect_meddra_id",
                        "effect_name",
                        "unmatched_pair_count",
                        "faers_case_count",
                        "likely_reason_no_match",
                        "selected_candidate_rank",
                        "selected_candidate_code",
                        "selected_candidate_name",
                        "selection_notes",
                    ]
                )
                + "\n"
                + "\t".join(
                    [
                        "semaglutide, tirzepatide",
                        "1001",
                        "Alpha",
                        "2",
                        "5",
                        "Lexical / representation gap",
                        "2",
                        "222",
                        "Candidate B",
                        "keep",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            write_unmatched_choice_file(
                choice_path,
                [
                    {
                        "ingredient_name": "tirzepatide, semaglutide",
                        "effect_meddra_id": "1001",
                        "effect_name": "Alpha",
                        "unmatched_pair_count": "2",
                        "faers_case_count": "5",
                    }
                ],
                "ingredient_name",
                {
                    ("1001", "Alpha"): [
                        {"code": "111", "name": "Candidate A", "sources": ["lexical"]},
                        {"code": "222", "name": "Candidate B", "sources": ["pubmedbert"]},
                    ]
                },
            )

            with choice_path.open("r", encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle, delimiter="\t")
                rows = list(reader)
                fieldnames = reader.fieldnames or []

        self.assertEqual(fieldnames[0], "Drugs")
        self.assertEqual(rows[0]["selected_candidate_code"], "222")
        self.assertEqual(rows[0]["selected_candidate_name"], "Candidate B")
        self.assertEqual(rows[0]["selection_notes"], "keep")

    def test_render_all_unmatched_pairs_section_renders_plain_candidate_list(self):
        import gzip
        import build_drug_effect_pairs_snomed_report as mod
        import pickle
        import tempfile
        from types import SimpleNamespace

        original = mod.local_umls_top_snomed_candidates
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
                                },
                                "c2": {
                                    "code": "15188001",
                                    "name": "Hearing disorder",
                                    "names": ["Hearing disorder"],
                                    "token_union": {"hearing", "disorder"},
                                },
                            },
                            {"hearing": 1.0, "disability": 2.0, "disorder": 1.0},
                            {"hearing": {"c1", "c2"}, "disability": {"c1"}, "disorder": {"c2"}},
                        )
                    },
                    f,
                )

            try:
                def fake_local_umls_top_snomed_candidates(*args, **kwargs):
                    return [
                        {"code": "888", "name": "Local candidate"},
                        {"code": "197501000000104", "name": "Hearing disability"},
                        {"code": "15188001", "name": "Hearing disorder"},
                    ]

                mod.local_umls_top_snomed_candidates = fake_local_umls_top_snomed_candidates
                html = render_all_unmatched_pairs_section_html(
                    [
                        {
                            "ingredient_name": "semaglutide",
                            "effect_meddra_id": "10053194",
                            "effect_name": "Hearing disability",
                            "faers_case_count": "3",
                            "max_incidence_per_1000": "1.25",
                            "max_multiple_of_avg": "2.50",
                            "meddra_snomed_mapping_confidence_basis": "No retained MedDRA-SNOMED mapping",
                        }
                    ],
                    "ingredient_name",
                    "",
                    SimpleNamespace(candidate_cache=tmp.name),
                    choice_file_name="choices.tsv",
                )
            finally:
                mod.local_umls_top_snomed_candidates = original

        self.assertIn("Top 5 SNOMED candidate names", html)
        self.assertIn("<th>effect_name</th><th>effect_meddra_id</th><th>Drugs</th>", html)
        self.assertNotIn("data-row-key=", html)
        self.assertNotIn("Export JSON", html)
        self.assertNotIn("Import JSON", html)
        self.assertNotIn("type=\"checkbox\"", html)
        self.assertNotIn("unmatched-choice-notes", html)
        self.assertIn("Hearing disability", html)
        self.assertIn("Local candidate", html)
        self.assertIn("Hearing disorder", html)
        self.assertLess(html.index("Hearing disability"), html.index("Local candidate"))
        self.assertNotIn("choices.tsv", html)
        self.assertNotIn("unmatched-choice-meta", html)
        self.assertIn('https://uts.nlm.nih.gov/uts/umls/vocabulary/SNOMEDCT_US/', html)

    def test_render_all_unmatched_pairs_section_renders_rewrite_eligible_candidates(self):
        import build_drug_effect_pairs_snomed_report as mod
        from types import SimpleNamespace

        original = mod.local_umls_top_snomed_candidates
        try:
            def fake_local_umls_top_snomed_candidates(term, *args, **kwargs):
                normalized = " ".join((term or "").split()).lower()
                if normalized == "product use in unapproved indication":
                    return [{"code": "111", "name": "Abnormal urinary product"}]
                if normalized == "drug use for unapproved indication":
                    return [{"code": "222", "name": "Drug use for unapproved indication"}]
                return []

            mod.local_umls_top_snomed_candidates = fake_local_umls_top_snomed_candidates
            html = render_all_unmatched_pairs_section_html(
                [
                    {
                        "ingredient_name": "semaglutide",
                        "effect_meddra_id": "10076476",
                        "effect_name": "Product use in unapproved indication",
                        "faers_case_count": "3",
                        "max_incidence_per_1000": "1.25",
                        "max_multiple_of_avg": "2.50",
                        "meddra_snomed_mapping_confidence_basis": "No retained MedDRA-SNOMED mapping",
                    }
                ],
                "ingredient_name",
                "",
                SimpleNamespace(candidate_cache=""),
                choice_file_name="choices.tsv",
            )
        finally:
            mod.local_umls_top_snomed_candidates = original

        self.assertIn("Abnormal urinary product", html)

    def test_render_all_unmatched_pairs_section_can_promote_pubmedbert_winner(self):
        import gzip
        import build_drug_effect_pairs_snomed_report as mod
        import pickle
        import tempfile
        from types import SimpleNamespace

        original_local = mod.local_umls_top_snomed_candidates
        original_available = mod.pubmedbert_available
        original_rerank = mod.rerank_candidate_specs_with_pubmedbert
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
                                },
                                "c2": {
                                    "code": "15188001",
                                    "name": "Hearing disorder",
                                    "names": ["Hearing disorder"],
                                    "token_union": {"hearing", "disorder"},
                                },
                            },
                            {"hearing": 1.0, "disability": 2.0, "disorder": 1.0},
                            {"hearing": {"c1", "c2"}, "disability": {"c1"}, "disorder": {"c2"}},
                        )
                    },
                    f,
                )

            try:
                def fake_local_umls_top_snomed_candidates(*args, **kwargs):
                    return [
                        {"code": "888", "name": "Local candidate"},
                        {"code": "197501000000104", "name": "Hearing disability"},
                        {"code": "15188001", "name": "Hearing disorder"},
                    ]

                mod.local_umls_top_snomed_candidates = fake_local_umls_top_snomed_candidates
                mod.pubmedbert_available = lambda *args, **kwargs: True
                mod.rerank_candidate_specs_with_pubmedbert = lambda *args, **kwargs: {
                    0: {
                        "code": "15188001",
                        "name": "Hearing disorder",
                        "semantic_score": 0.97,
                        "combined_score": 0.91,
                        "semantic_model_names": ["sapbert", "pubmedbert"],
                    }
                }
                html = render_all_unmatched_pairs_section_html(
                    [
                        {
                            "ingredient_name": "semaglutide",
                            "effect_meddra_id": "10053194",
                            "effect_name": "Hearing disability",
                            "faers_case_count": "3",
                            "max_incidence_per_1000": "1.25",
                            "max_multiple_of_avg": "2.50",
                            "meddra_snomed_mapping_confidence_basis": "No retained MedDRA-SNOMED mapping",
                        }
                    ],
                    "ingredient_name",
                    "",
                    SimpleNamespace(
                        candidate_cache=tmp.name,
                        unmatched_candidate_reranker="pubmedbert",
                        pubmedbert_python="/tmp/python",
                        pubmedbert_model="/tmp/model",
                        unmatched_pubmedbert_candidate_limit=5,
                    ),
                    choice_file_name="choices.tsv",
                )
            finally:
                mod.local_umls_top_snomed_candidates = original_local
                mod.pubmedbert_available = original_available
                mod.rerank_candidate_specs_with_pubmedbert = original_rerank

        self.assertLess(html.index("Hearing disorder"), html.rindex("Hearing disability"))

    def test_render_all_unmatched_pairs_section_can_promote_pubmedbert_winner_outside_top_ten(self):
        import build_drug_effect_pairs_snomed_report as mod
        from types import SimpleNamespace

        original_local = mod.local_umls_top_snomed_candidates
        original_available = mod.pubmedbert_available
        original_rerank = mod.rerank_candidate_specs_with_pubmedbert
        try:
            def fake_local_umls_top_snomed_candidates(*args, **kwargs):
                return [
                    {"code": f"c{index:02d}", "name": f"Hearing candidate {index:02d}"}
                    for index in range(1, 13)
                ]

            mod.local_umls_top_snomed_candidates = fake_local_umls_top_snomed_candidates
            mod.pubmedbert_available = lambda *args, **kwargs: True
            mod.rerank_candidate_specs_with_pubmedbert = lambda *args, **kwargs: {
                0: {
                    "code": "c11",
                    "name": "Hearing candidate 11",
                    "semantic_score": 0.98,
                    "combined_score": 0.94,
                    "semantic_model_names": ["sapbert", "pubmedbert"],
                }
            }
            html = render_all_unmatched_pairs_section_html(
                [
                    {
                        "ingredient_name": "semaglutide",
                        "effect_meddra_id": "10053194",
                        "effect_name": "Hearing disability",
                        "faers_case_count": "3",
                        "max_incidence_per_1000": "1.25",
                        "max_multiple_of_avg": "2.50",
                        "meddra_snomed_mapping_confidence_basis": "No retained MedDRA-SNOMED mapping",
                    }
                ],
                "ingredient_name",
                "",
                SimpleNamespace(
                    candidate_cache="",
                    unmatched_candidate_reranker="pubmedbert",
                    pubmedbert_python="/tmp/python",
                    pubmedbert_model="/tmp/model",
                    unmatched_pubmedbert_candidate_limit=12,
                ),
                choice_file_name="choices.tsv",
            )
        finally:
            mod.local_umls_top_snomed_candidates = original_local
            mod.pubmedbert_available = original_available
            mod.rerank_candidate_specs_with_pubmedbert = original_rerank

        self.assertIn("Hearing candidate 11", html)
        self.assertNotIn("combined 0.940", html)
        self.assertLess(html.index("Hearing candidate 11"), html.index("Hearing candidate 01"))

    def test_render_all_unmatched_pairs_section_can_build_candidates_from_mrconso(self):
        from types import SimpleNamespace

        def mrconso_row(cui, sab, tty, code, term, suppress="N"):
            row = [""] * 18
            row[0] = cui
            row[1] = "ENG"
            row[11] = sab
            row[12] = tty
            row[13] = code
            row[14] = term
            row[16] = suppress
            return "|".join(row)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmpdir_path = Path(tmpdir)
            candidate_cache = tmpdir_path / "snomed_candidates.pkl.gz"
            mrconso_path = tmpdir_path / "MRCONSO.RRF"
            mrconso_path.write_text(
                "\n".join(
                    [
                        mrconso_row("C1", "SNOMEDCT_US", "PT", "12345", "Injection site discharge"),
                        mrconso_row("C1", "SNOMEDCT_US", "FN", "12345", "Injection site discharge (finding)"),
                        mrconso_row("C2", "SNOMEDCT_US", "PT", "99999", "Hearing disability"),
                    ]
                )
                + "\n",
                encoding="latin-1",
            )

            html = render_all_unmatched_pairs_section_html(
                [
                    {
                        "ingredient_name": "semaglutide",
                        "effect_meddra_id": "10065600",
                        "effect_name": "Injection site discharge",
                        "faers_case_count": "158",
                        "max_incidence_per_1000": "11.1",
                        "max_multiple_of_avg": "2.20",
                        "meddra_snomed_mapping_confidence_basis": "No retained MedDRA-SNOMED mapping",
                    }
                ],
                "ingredient_name",
                "",
                SimpleNamespace(
                    candidate_cache=str(candidate_cache),
                    mrconso=str(mrconso_path),
                    unmatched_candidate_reranker="off",
                ),
                choice_file_name="choices.tsv",
            )

        self.assertIn("Injection site discharge", html)
        self.assertIn("12345", html)

    def test_render_combined_mapping_examples_table_includes_retained_mdr_parent_rows(self):
        fallback_row = {
            "ingredient_name": "semaglutide",
            "effect_meddra_id": "10063829",
            "effect_name": "Device malfunction",
            "preferred_mapping_codes": "1156074004",
            "preferred_mapping_strings": "Device failure",
            "mdr_parent_snomed_code": "1156074004",
            "mdr_parent_snomed_string": "Device failure",
            "meddra_snomed_mapping_confidence_basis": "Manual broader MedDRA parent fallback to Device failure",
            "meddra_snomed_mapping_quality_rating": "7",
        }

        html = render_combined_mapping_examples_table(
            {
                "text_match_codes": [],
                "umls_api_codes": [],
                "meddra_map_codes": [],
                "snomed_map_codes": [],
                "snomed_broader_codes": [],
                "ohdsi_codes": [],
                "pubmedbert_codes": [],
                "mdr_parent_fallback": [],
            },
            [fallback_row],
            5,
            "ingredient_name",
            "",
        )

        self.assertIn("Device malfunction", html)
        self.assertIn("Device failure", html)
        self.assertIn("MedDRA parent fallback suggestion only", html)

if __name__ == "__main__":
    unittest.main()
