import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from export_cross_kg_mondo_snomed_mappings import (  # noqa: E402
    EXPORT_SPECS,
    OUTPUT_FIELDS,
    add_one_hop_mondo_parent_pairs,
    collapse_bridge_paths,
    orient_pair,
    readable_scope,
    select_coverage_pairs,
    validate_load_ready_pairs,
    write_html,
    write_summary_html,
    write_workbook,
)


class ExportCrossKgMondoSnomedMappingsTests(unittest.TestCase):
    def test_mapping_outputs_omit_evidence_sources_column(self):
        self.assertNotIn("evidence_sources", OUTPUT_FIELDS)
        self.assertNotIn("coverage_scope", OUTPUT_FIELDS)
        self.assertNotIn("mapping_predicates", OUTPUT_FIELDS)
        self.assertNotIn("relationship_label", OUTPUT_FIELDS)
        self.assertIn("mapping_basis", OUTPUT_FIELDS)

    def test_export_specs_include_both_real_kg_forward_directions(self):
        keys = {spec["key"] for spec in EXPORT_SPECS}

        self.assertEqual(len(EXPORT_SPECS), 6)
        self.assertIn("real_kg_snomed_to_cell_kg_mondo", keys)
        self.assertIn("real_kg_snomed_to_ncbi_kg_mondo", keys)

    def test_bridge_pair_prefers_exact_evidence(self):
        rows = [
            {
                "mondo_id": "MONDO:1",
                "mondo_name": "One",
                "snomed_code": "100",
                "snomed_preferred_name": "Finding one",
                "snomed_suppress_flags": "N",
                "predicate_label": "closeMatch",
                "path_kind": "indirect_umls_source_xref",
                "mapping_file": "close.tsv",
                "path_description": "long approximate path",
            },
            {
                "mondo_id": "MONDO:1",
                "mondo_name": "One",
                "snomed_code": "100",
                "snomed_preferred_name": "Finding one",
                "snomed_suppress_flags": "N",
                "predicate_label": "exactMatch",
                "path_kind": "direct_mondo_snomed",
                "mapping_file": "exact.tsv",
                "path_description": "exact path",
            },
        ]

        pairs = collapse_bridge_paths(rows, {"MONDO:1"})

        self.assertEqual(pairs[("MONDO:1", "100")]["mapping_basis"], "exact")
        self.assertEqual(pairs[("MONDO:1", "100")]["mapping_path"], "exact path")
        self.assertEqual(
            pairs[("MONDO:1", "100")]["mapping_predicates"],
            "closeMatch | exactMatch",
        )

    def test_bridge_pair_uses_code_level_pt_instead_of_joining_synonym(self):
        rows = [
            {
                "mondo_id": "MONDO:1",
                "mondo_name": "Adrenocortical insufficiency",
                "snomed_code": "386584007",
                "snomed_preferred_name": "Adrenal insufficiency",
                "snomed_ttys": "SY",
                "snomed_suppress_flags": "N",
                "predicate_label": "exactMatch",
                "path_kind": "direct_mondo_snomed",
                "mapping_file": "exact.tsv",
                "path_description": "synonym path",
            },
            {
                "mondo_id": "MONDO:2",
                "mondo_name": "A second mapped concept",
                "snomed_code": "386584007",
                "snomed_preferred_name": "Adrenal cortical hypofunction",
                "snomed_ttys": "FN | PT | SY",
                "snomed_suppress_flags": "N",
                "predicate_label": "exactMatch",
                "path_kind": "direct_mondo_snomed",
                "mapping_file": "exact.tsv",
                "path_description": "preferred-term path",
            },
        ]

        pairs = collapse_bridge_paths(rows, {"MONDO:1"})

        self.assertEqual(
            pairs[("MONDO:1", "386584007")]["snomed_name"],
            "Adrenal cortical hypofunction",
        )
        self.assertNotIn(("MONDO:2", "386584007"), pairs)

    def test_one_hop_mondo_parent_is_approximate_and_not_stacked(self):
        seed = collapse_bridge_paths(
            [
                {
                    "mondo_id": "MONDO:grandparent",
                    "mondo_name": "Grandparent",
                    "snomed_code": "100",
                    "snomed_preferred_name": "Finding one",
                    "snomed_suppress_flags": "N",
                    "predicate_label": "exactMatch",
                    "path_kind": "direct_mondo_snomed",
                    "mapping_file": "exact.tsv",
                    "path_description": "exact path",
                }
            ]
        )
        parents = {
            "MONDO:child": {"MONDO:parent"},
            "MONDO:parent": {"MONDO:grandparent"},
        }

        expanded = add_one_hop_mondo_parent_pairs(
            {},
            {"MONDO:child", "MONDO:parent"},
            parents,
            {"MONDO:child": "Child", "MONDO:parent": "Parent"},
            seed_pairs=seed,
        )

        parent = expanded[("MONDO:parent", "100")]
        self.assertEqual(parent["mapping_basis"], "approximate")
        self.assertEqual(parent["coverage_scope"], "one_hop_mondo_parent")
        self.assertEqual(parent["mapped_mondo_parent_id"], "MONDO:grandparent")
        self.assertNotIn(("MONDO:child", "100"), expanded)

    def test_unmapped_kg_mondo_uses_exact_parent_bridge(self):
        seed = collapse_bridge_paths(
            [
                {
                    "mondo_id": "MONDO:external_parent",
                    "mondo_name": "External parent",
                    "snomed_code": "100",
                    "snomed_preferred_name": "Finding one",
                    "snomed_suppress_flags": "N",
                    "predicate_label": "exactMatch",
                    "path_kind": "direct_mondo_snomed",
                    "mapping_file": "exact.tsv",
                    "path_description": "exact path",
                }
            ]
        )

        expanded = add_one_hop_mondo_parent_pairs(
            {},
            {"MONDO:kg_child"},
            {"MONDO:kg_child": {"MONDO:external_parent"}},
            {"MONDO:kg_child": "KG child"},
            seed_pairs=seed,
        )

        self.assertIn(("MONDO:kg_child", "100"), expanded)
        self.assertEqual(
            expanded[("MONDO:kg_child", "100")]["mapping_basis"],
            "approximate",
        )
        self.assertEqual(
            expanded[("MONDO:kg_child", "100")]["mapped_mondo_parent_id"],
            "MONDO:external_parent",
        )

    def test_indirect_exact_predicate_is_only_an_approximate_endpoint_map(self):
        pairs = collapse_bridge_paths(
            [
                {
                    "mondo_id": "MONDO:1",
                    "mondo_name": "Disease",
                    "snomed_code": "100",
                    "snomed_preferred_name": "Finding",
                    "snomed_suppress_flags": "N",
                    "predicate_label": "exactMatch",
                    "path_kind": "indirect_umls_source_xref",
                    "mapping_file": "exact.tsv",
                    "path_description": "MONDO:1 -> mesh:D1 -> UMLS:C1 -> SCTID:100",
                }
            ]
        )

        self.assertEqual(pairs[("MONDO:1", "100")]["mapping_basis"], "approximate")

    def test_bridge_collapse_rejects_inactive_and_reviewed_pairs(self):
        rows = [
            {
                "mondo_id": "MONDO:inactive_snomed",
                "snomed_code": "100",
                "snomed_suppress_flags": "O",
                "predicate_label": "exactMatch",
                "path_kind": "direct_mondo_snomed",
            },
            {
                "mondo_id": "MONDO:excluded",
                "snomed_code": "200",
                "snomed_suppress_flags": "N",
                "predicate_label": "exactMatch",
                "path_kind": "direct_mondo_snomed",
            },
        ]

        pairs = collapse_bridge_paths(
            rows, exclusions={("MONDO:excluded", "200")}
        )

        self.assertEqual(pairs, {})

    def test_mondo_parent_is_not_checked_when_kg_concept_has_direct_map(self):
        rows = [
            {
                "mondo_id": "MONDO:child",
                "mondo_name": "Child",
                "snomed_code": "100",
                "snomed_preferred_name": "Direct finding",
                "snomed_suppress_flags": "N",
                "predicate_label": "exactMatch",
                "path_kind": "direct_mondo_snomed",
                "mapping_file": "exact.tsv",
                "path_description": "child direct path",
            },
            {
                "mondo_id": "MONDO:parent",
                "mondo_name": "Parent",
                "snomed_code": "200",
                "snomed_preferred_name": "Parent finding",
                "snomed_suppress_flags": "N",
                "predicate_label": "exactMatch",
                "path_kind": "direct_mondo_snomed",
                "mapping_file": "exact.tsv",
                "path_description": "parent direct path",
            },
        ]
        seeds = collapse_bridge_paths(rows)
        direct = {
            key: row for key, row in seeds.items() if key[0] == "MONDO:child"
        }

        expanded = add_one_hop_mondo_parent_pairs(
            direct,
            {"MONDO:child"},
            {"MONDO:child": {"MONDO:parent"}},
            {"MONDO:child": "Child", "MONDO:parent": "Parent"},
            seed_pairs=seeds,
        )

        self.assertIn(("MONDO:child", "100"), expanded)
        self.assertNotIn(("MONDO:child", "200"), expanded)
        self.assertEqual(len(expanded), 1)

    def test_mondo_parent_fallback_requires_direct_exact_parent_bridge(self):
        seed = collapse_bridge_paths(
            [
                {
                    "mondo_id": "MONDO:parent",
                    "mondo_name": "Parent",
                    "snomed_code": "100",
                    "snomed_preferred_name": "Finding",
                    "snomed_suppress_flags": "N",
                    "predicate_label": "exactMatch",
                    "path_kind": "indirect_umls_source_xref",
                    "mapping_file": "exact.tsv",
                    "path_description": "indirect path",
                }
            ]
        )

        expanded = add_one_hop_mondo_parent_pairs(
            {},
            {"MONDO:child"},
            {"MONDO:child": {"MONDO:parent"}},
            {"MONDO:child": "Child", "MONDO:parent": "Parent"},
            seed_pairs=seed,
        )

        self.assertEqual(expanded, {})

    def test_load_ready_validation_requires_active_status_and_provenance(self):
        base = {
            "mondo_id": "MONDO:1",
            "snomed_code": "100",
            "snomed_suppress_flags": "N",
            "mapping_path": "MONDO:1 -> SCTID:100",
        }
        validate_load_ready_pairs([base], set(), "test")

        with self.assertRaisesRegex(ValueError, "Inactive or unverified"):
            validate_load_ready_pairs(
                [{**base, "snomed_suppress_flags": "O"}], set(), "test"
            )
        with self.assertRaisesRegex(ValueError, "without provenance"):
            validate_load_ready_pairs(
                [{**base, "mapping_path": ""}], set(), "test"
            )

    def test_directional_export_uses_mapping_basis_without_relationship_label(self):
        pair = {
            "snomed_code": "100",
            "snomed_name": "Finding one",
            "mondo_id": "MONDO:1",
            "mondo_name": "One",
            "mapping_basis": "approximate",
            "coverage_scope": "one_hop_snomed_parent",
            "real_kg_source_set": "FAERS | CPRD",
            "hierarchy_child_snomed_code": "100",
            "hierarchy_child_snomed_name": "Finding one",
            "snomed_parent_code": "200",
            "snomed_parent_name": "Finding parent",
            "mapped_mondo_parent_id": "",
            "mapped_mondo_parent_name": "",
            "mapping_predicates": "SNOMED CT is-a (one hop)",
            "evidence_sources": "RF2",
            "mapping_path": "SCTID:100 -> SCTID:200 -> MONDO:1",
            "snomed_suppress_flags": "",
        }

        row = orient_pair(pair, "mondo_to_snomed", "NCBI_KG")

        self.assertEqual(row["subject_id"], "MONDO:1")
        self.assertEqual(row["object_id"], "SCTID:100")
        self.assertNotIn("relationship_label", row)
        self.assertEqual(row["mapping_basis"], "approximate")
        self.assertEqual(row["real_kg_snomed_code"], "100")

    def test_parent_rows_only_cover_new_directional_denominator_ids(self):
        def pair(code, mondo, scope):
            return {
                "snomed_code": code,
                "mondo_id": mondo,
                "coverage_scope": scope,
            }

        rows = [
            pair("100", "MONDO:1", "pre_parent"),
            pair("100", "MONDO:2", "one_hop_snomed_parent"),
            pair("200", "MONDO:1", "one_hop_snomed_parent"),
            pair("200", "MONDO:2", "one_hop_snomed_parent"),
        ]
        snomed_spec = {
            "direct_scope": "pre_parent",
            "denominator_kind": "snomed",
        }
        mondo_spec = {
            "direct_scope": "pre_parent",
            "denominator_kind": "mondo",
        }

        by_snomed = select_coverage_pairs(
            rows, snomed_spec, {"MONDO:1", "MONDO:2"}
        )
        by_mondo = select_coverage_pairs(
            rows, mondo_spec, {"MONDO:1", "MONDO:2"}
        )

        self.assertEqual(
            {(row["snomed_code"], row["mondo_id"]) for row in by_snomed},
            {("100", "MONDO:1"), ("200", "MONDO:1"), ("200", "MONDO:2")},
        )
        self.assertEqual(
            {(row["snomed_code"], row["mondo_id"]) for row in by_mondo},
            {("100", "MONDO:1"), ("100", "MONDO:2"), ("200", "MONDO:2")},
        )

    def test_html_reports_include_coverage_downloads_and_escaped_rows(self):
        spec = {
            "key": "example_mapping",
            "title": "Example MONDO to SNOMED",
            "dataset": "entire_snomed",
            "direction": "mondo_to_snomed",
            "denominator_kind": "mondo",
            "direct_scope": "direct_bridge",
            "expanded_scope": "one_hop_mondo_parent",
            "kg_source": "CELL_KG",
        }
        coverage = [
            {
                "file_key": "example_mapping",
                "title": spec["title"],
                "kg_source": "CELL_KG",
                "scope": "direct_bridge",
                "mapped_ids": "1",
                "denominator": "2",
                "percent": "50.0%",
                "relationship_rows": "1",
                "exact_map_rows": "1",
                "approximate_map_rows": "0",
            }
        ]
        row = {
            "subject_id": "MONDO:1",
            "subject_name": "A & B <disease>",
            "mapping_basis": "exact",
            "object_id": "SCTID:100",
        }
        with TemporaryDirectory() as tmpdir:
            report = Path(tmpdir) / "example_mapping.html"
            summary = Path(tmpdir) / "mapping_coverage_summary.html"
            write_html(report, [row], coverage, spec)
            html = report.read_text(encoding="utf-8")
            self.assertIn("50.0%", html)
            self.assertIn("example_mapping.xlsx", html)
            self.assertIn("A &amp; B &lt;disease&gt;", html)
            self.assertNotIn("relationship label", html)
            self.assertIn("mapping basis", html)
            self.assertIn(
                "Checked only when a KG MONDO identifier has no direct SNOMED CT mapping",
                html,
            )
            self.assertNotIn("REAL-KG union", html)
            self.assertNotIn("FAERS mapping paths", html)

            full_coverage = []
            for index, export_spec in enumerate(EXPORT_SPECS):
                full_coverage.append(
                    {
                        **coverage[0],
                        "file_key": export_spec["key"],
                        "title": export_spec["title"],
                        "scope": export_spec["direct_scope"],
                        "mapped_ids": str(index + 1),
                    }
                )
            write_summary_html(summary, full_coverage)
            summary_html = summary.read_text(encoding="utf-8")
            self.assertIn("Cross-KG MONDO/SNOMED coverage", summary_html)
            self.assertIn("real_kg_snomed_to_cell_kg_mondo.html", summary_html)
            self.assertIn("real_kg_snomed_to_ncbi_kg_mondo.html", summary_html)

    def test_reverse_real_kg_scope_names_the_side_with_the_snomed_parent(self):
        spec = {
            "dataset": "real_kg",
            "direction": "mondo_to_snomed",
        }

        self.assertEqual(
            readable_scope("one_hop_snomed_parent", spec),
            "After one-hop SNOMED parent on REAL-KG side",
        )

    def test_workbook_coverage_values_are_numeric(self):
        spec = {
            "key": "example_mapping",
            "title": "Example MONDO to SNOMED",
            "dataset": "entire_snomed",
            "direction": "mondo_to_snomed",
            "denominator_kind": "mondo",
            "direct_scope": "direct_bridge",
            "expanded_scope": "one_hop_mondo_parent",
            "kg_source": "CELL_KG",
        }
        coverage = [
            {
                "file_key": "example_mapping",
                "title": spec["title"],
                "kg_source": "CELL_KG",
                "scope": "direct_bridge",
                "mapped_ids": "1",
                "denominator": "2",
                "percent": "50.0%",
                "relationship_rows": "1",
                "exact_map_rows": "1",
                "approximate_map_rows": "0",
            }
        ]
        with TemporaryDirectory() as tmpdir:
            report = Path(tmpdir) / "example_mapping.xlsx"
            write_workbook(report, [], coverage, spec)
            from openpyxl import load_workbook

            workbook = load_workbook(report, data_only=True)
            mapping_headers = [cell.value for cell in workbook["Mappings"][1]]
            self.assertNotIn("relationship_label", mapping_headers)
            self.assertIn("mapping_basis", mapping_headers)
            coverage_sheet = workbook["Coverage"]
            self.assertEqual(coverage_sheet["E5"].value, 1)
            self.assertEqual(coverage_sheet["F5"].value, 2)
            self.assertEqual(coverage_sheet["G5"].value, 0.5)


if __name__ == "__main__":
    unittest.main()
