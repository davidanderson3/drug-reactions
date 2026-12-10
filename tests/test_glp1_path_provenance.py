import csv
import sys
import unittest
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_glp1_path_provenance_report import (  # noqa: E402
    EdgeBundle,
    add_directed_edge,
    add_edge,
    build_accepted_meddra_snomed_graph,
    build_kg_mondo_coverage,
    build_hpo_graph,
    build_mrconso_bridge_graph,
    build_mondo_graph,
    build_one_hop_snomed_parent_graph,
    build_strong_alternative_meddra_snomed_graph,
    enumerate_mapping_paths,
    mapping_reachable,
    path_mapping_scope,
    prune_rejected_hpo_edges,
    shortest_mapping_path,
)


class Glp1PathProvenanceTests(unittest.TestCase):
    def test_exact_scope_requires_direct_or_canonical_cui_endpoint_equivalence(self):
        direct = {
            ("SCTID:100", "MONDO:1"): EdgeBundle(
                kinds={"mondo_mapping"},
                predicates={"skos:exactMatch"},
                count=1,
            )
        }
        self.assertEqual(
            path_mapping_scope(["SCTID:100", "MONDO:1"], direct), "exact"
        )

        external = {
            ("SCTID:100", "UMLS:C1"): EdgeBundle(
                kinds={"mrconso"}, ttys={"FN"}, count=1
            ),
            ("UMLS:C1", "mesh:D1"): EdgeBundle(
                kinds={"mrconso_bridge"}, count=1
            ),
            ("mesh:D1", "MONDO:1"): EdgeBundle(
                kinds={"mondo_mapping"},
                predicates={"skos:exactMatch"},
                count=1,
            ),
        }
        self.assertEqual(
            path_mapping_scope(
                ["SCTID:100", "UMLS:C1", "mesh:D1", "MONDO:1"], external
            ),
            "broader_or_related:indirect_external_bridge",
        )

        synonym_cui = {
            ("SCTID:100", "UMLS:C1"): EdgeBundle(
                kinds={"mrconso"}, ttys={"SY"}, count=1
            ),
            ("UMLS:C1", "MONDO:1"): EdgeBundle(
                kinds={"mondo_mapping"},
                predicates={"skos:exactMatch"},
                count=1,
            ),
        }
        self.assertEqual(
            path_mapping_scope(
                ["SCTID:100", "UMLS:C1", "MONDO:1"], synonym_cui
            ),
            "broader_or_related:snomed_synonym_cui",
        )

    def test_strong_alternative_mapping_requires_all_corroboration_gates(self):
        with TemporaryDirectory() as tmpdir:
            mapped = Path(tmpdir) / "mapped.csv"
            fieldnames = [
                "effect_meddra_id",
                "effect_name",
                "preferred_mapping_codes",
                "mapping_decision",
                "mapping_review_equivalency",
            ]
            for code_column, name_column in (
                ("string_codes", "string_strings"),
                ("cui_codes", "cui_strings"),
                ("meddra_map_codes", "meddra_map_strings"),
                ("snomed_map_codes", "snomed_map_strings"),
                ("medgen_codes", "medgen_strings"),
                ("mondo_codes", "mondo_strings"),
            ):
                fieldnames.extend([code_column, name_column])
            with mapped.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=fieldnames)
                writer.writeheader()
                good = {
                    "effect_meddra_id": "1001",
                    "effect_name": "Stress",
                    "preferred_mapping_codes": "2001",
                    "mapping_decision": "accepted_automatic",
                    "mapping_review_equivalency": "",
                }
                for code_column, name_column in (
                    ("string_codes", "string_strings"),
                    ("cui_codes", "cui_strings"),
                    ("meddra_map_codes", "meddra_map_strings"),
                    ("snomed_map_codes", "snomed_map_strings"),
                    ("medgen_codes", "medgen_strings"),
                ):
                    good[code_column] = "2001, 2002, 2003"
                    good[name_column] = "Preferred stress, Stress, Wrong concept"
                good["mondo_codes"] = ""
                good["mondo_strings"] = ""
                writer.writerow(good)

                warned = dict(good)
                warned["effect_meddra_id"] = "1002"
                warned["mapping_decision"] = "accepted_automatic_with_warnings"
                writer.writerow(warned)

            adjacency, bundles, labels, records = (
                build_strong_alternative_meddra_snomed_graph(
                    mapped,
                    {"SCTID:2001", "SCTID:2002", "SCTID:2003"},
                )
            )
            self.assertEqual(adjacency["MedDRA:1001"], {"SCTID:2002"})
            self.assertNotIn("MedDRA:1002", adjacency)
            self.assertEqual(labels["SCTID:2002"], "Stress")
            self.assertEqual(len(records), 1)
            self.assertIn(
                "strong_alternative_mapping",
                bundles[("MedDRA:1001", "SCTID:2002")].kinds,
            )

    def test_accepted_row_mapping_edges_are_directed_and_exact_filter_is_strict(self):
        with TemporaryDirectory() as tmpdir:
            mapped = Path(tmpdir) / "mapped.csv"
            fieldnames = [
                "effect_meddra_id",
                "preferred_mapping_codes",
                "preferred_mapping_strings",
                "mapping_decision",
                "mapping_review_equivalency",
                "meddra_snomed_mapping_confidence_basis",
            ]
            with mapped.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "effect_meddra_id": "1001",
                            "preferred_mapping_codes": "2001",
                            "preferred_mapping_strings": "Exact finding",
                            "mapping_decision": "accepted_automatic",
                            "mapping_review_equivalency": "",
                            "meddra_snomed_mapping_confidence_basis": "same CUI",
                        },
                        {
                            "effect_meddra_id": "1002",
                            "preferred_mapping_codes": "2002",
                            "preferred_mapping_strings": "Broader finding",
                            "mapping_decision": "accepted_manual_review",
                            "mapping_review_equivalency": "Broader",
                            "meddra_snomed_mapping_confidence_basis": "reviewed",
                        },
                        {
                            "effect_meddra_id": "1003",
                            "preferred_mapping_codes": "2003",
                            "preferred_mapping_strings": "Narrower finding",
                            "mapping_decision": "accepted_manual_review",
                            "mapping_review_equivalency": "Narrower",
                            "meddra_snomed_mapping_confidence_basis": "reviewed",
                        },
                        {
                            "effect_meddra_id": "1004",
                            "preferred_mapping_codes": "2004",
                            "preferred_mapping_strings": "Unreviewed finding",
                            "mapping_decision": "review_needed",
                            "mapping_review_equivalency": "",
                            "meddra_snomed_mapping_confidence_basis": "candidate",
                        },
                    ]
                )

            active = {"SCTID:2001", "SCTID:2002", "SCTID:2003", "SCTID:2004"}
            adjacency, bundles, _labels = build_accepted_meddra_snomed_graph(
                mapped, active
            )
            self.assertIn("SCTID:2001", adjacency["MedDRA:1001"])
            self.assertNotIn("MedDRA:1001", adjacency["SCTID:2001"])
            self.assertIn("SCTID:2002", adjacency["MedDRA:1002"])
            self.assertNotIn("MedDRA:1003", adjacency)
            self.assertNotIn("MedDRA:1004", adjacency)
            self.assertEqual(
                bundles[("MedDRA:1002", "SCTID:2002")].predicates,
                {"row:broader"},
            )

            exact_adjacency, _, _ = build_accepted_meddra_snomed_graph(
                mapped, active, exact_only=True
            )
            self.assertIn("SCTID:2001", exact_adjacency["MedDRA:1001"])
            self.assertNotIn("MedDRA:1002", exact_adjacency)

    def test_mrconso_bridge_adds_only_allowed_same_cui_identifiers(self):
        with TemporaryDirectory() as tmpdir:
            mrconso = Path(tmpdir) / "MRCONSO.RRF"
            rows = []
            for cui, sab, code, label in (
                ("C1", "NCI", "C3112", "Calcium"),
                ("C1", "ICD10CM", "E83.5", "Calcium disorder"),
                ("C2", "NCI", "C9999", "Other CUI"),
            ):
                row = [""] * 18
                row[0], row[1], row[11], row[12], row[13], row[14], row[16] = (
                    cui,
                    "ENG",
                    sab,
                    "PT",
                    code,
                    label,
                    "N",
                )
                rows.append("|".join(row))
            mrconso.write_text("\n".join(rows) + "\n", encoding="latin-1")

            adjacency, bundles, labels = build_mrconso_bridge_graph(
                mrconso,
                {"C1"},
                {"NCIT:C3112"},
            )
            self.assertIn("NCIT:C3112", adjacency["UMLS:C1"])
            self.assertNotIn("ICD10CM:E83.5", adjacency["UMLS:C1"])
            self.assertNotIn("UMLS:C2", adjacency)
            self.assertEqual(labels["NCIT:C3112"], "Calcium")
            self.assertIn(
                "mrconso_bridge",
                bundles[("NCIT:C3112", "UMLS:C1")].kinds,
            )

    def test_snomed_parent_edges_are_directed_and_traversal_is_capped_at_one(self):
        with TemporaryDirectory() as tmpdir:
            terminology = Path(tmpdir) / "Terminology"
            terminology.mkdir()
            relationships = terminology / "sct2_Relationship_Snapshot_TEST.txt"
            with relationships.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    delimiter="\t",
                    fieldnames=["active", "sourceId", "destinationId", "typeId"],
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "active": "1",
                            "sourceId": "2001",
                            "destinationId": "2002",
                            "typeId": "116680003",
                        },
                        {
                            "active": "1",
                            "sourceId": "2002",
                            "destinationId": "2003",
                            "typeId": "116680003",
                        },
                        {
                            "active": "1",
                            "sourceId": "2001",
                            "destinationId": "64572001",
                            "typeId": "116680003",
                        },
                    ]
                )
            adjacency, bundles, _, _ = build_one_hop_snomed_parent_graph(
                Path(tmpdir),
                {"SCTID:2001", "SCTID:2002"},
                {"SCTID:2001", "SCTID:2002", "SCTID:2003"},
            )
            add_edge(
                adjacency,
                bundles,
                "SCTID:2003",
                "MONDO:1",
                EdgeBundle(
                    kinds={"mondo_mapping"},
                    predicates={"skos:exactMatch"},
                    count=1,
                ),
            )

            self.assertNotIn("SCTID:2001", adjacency["SCTID:2002"])
            self.assertNotIn("SCTID:64572001", adjacency["SCTID:2001"])
            self.assertNotIn(
                "MONDO:1",
                mapping_reachable(
                    "SCTID:2001", adjacency, {"MONDO:1"}, bundles
                ),
            )
            paths = enumerate_mapping_paths(
                "SCTID:2002",
                {node: tuple(sorted(neighbors)) for node, neighbors in adjacency.items()},
                {"MONDO:1"},
                bundles,
            )
            self.assertEqual(paths, [["SCTID:2002", "SCTID:2003", "MONDO:1"]])
            self.assertEqual(
                path_mapping_scope(paths[0], bundles),
                "broader_or_related:snomed_is_a_1",
            )

    def test_parent_fallback_cannot_fan_out_through_external_bridges(self):
        adjacency = defaultdict(set)
        bundles = {}

        def directed(source, target, kind, predicate=""):
            add_directed_edge(
                adjacency,
                bundles,
                source,
                target,
                EdgeBundle(
                    kinds={kind},
                    predicates={predicate} if predicate else set(),
                    count=1,
                ),
            )

        directed("SCTID:child", "SCTID:parent", "snomed_parent")
        add_edge(
            adjacency,
            bundles,
            "SCTID:parent",
            "UMLS:C1",
            EdgeBundle(kinds={"mrconso"}, ttys={"FN"}, count=1),
        )
        add_edge(
            adjacency,
            bundles,
            "UMLS:C1",
            "NCIT:C3262",
            EdgeBundle(kinds={"mrconso_bridge"}, count=1),
        )
        add_edge(
            adjacency,
            bundles,
            "NCIT:C3262",
            "HP:site_specific_neoplasm",
            EdgeBundle(kinds={"hpo_xref"}, count=1),
        )
        add_edge(
            adjacency,
            bundles,
            "UMLS:C1",
            "HP:generic_neoplasm",
            EdgeBundle(kinds={"hpo_xref"}, count=1),
        )
        targets = {"HP:site_specific_neoplasm", "HP:generic_neoplasm"}

        reachable = mapping_reachable(
            "SCTID:child", adjacency, targets, bundles
        )
        self.assertIn("HP:generic_neoplasm", reachable)
        self.assertNotIn("HP:site_specific_neoplasm", reachable)
        self.assertEqual(
            shortest_mapping_path(
                "SCTID:child",
                "HP:generic_neoplasm",
                adjacency,
                targets,
                bundles,
            ),
            ["SCTID:child", "SCTID:parent", "UMLS:C1", "HP:generic_neoplasm"],
        )

        add_edge(
            adjacency,
            bundles,
            "SCTID:parent",
            "HP:direct_uncorroborated",
            EdgeBundle(kinds={"hpo_xref"}, count=1),
        )
        targets.add("HP:direct_uncorroborated")
        self.assertNotIn(
            "HP:direct_uncorroborated",
            mapping_reachable("SCTID:child", adjacency, targets, bundles),
        )

        add_edge(
            adjacency,
            bundles,
            "SCTID:parent",
            "UMLS:synonym_cui",
            EdgeBundle(kinds={"mrconso"}, ttys={"SY"}, count=1),
        )
        add_edge(
            adjacency,
            bundles,
            "UMLS:synonym_cui",
            "HP:synonym_specialization",
            EdgeBundle(kinds={"hpo_xref"}, count=1),
        )
        targets.add("HP:synonym_specialization")
        self.assertNotIn(
            "HP:synonym_specialization",
            mapping_reachable("SCTID:child", adjacency, targets, bundles),
        )

    def test_parent_to_mondo_respects_sssom_predicate_direction(self):
        adjacency = defaultdict(set)
        bundles = {}
        add_directed_edge(
            adjacency,
            bundles,
            "SCTID:child",
            "SCTID:parent",
            EdgeBundle(kinds={"snomed_parent"}, count=1),
        )
        for suffix, predicate in (
            ("exact", "skos:exactMatch"),
            ("broader_target", "skos:narrowMatch"),
            ("narrower_target", "skos:broadMatch"),
            ("related", "skos:relatedMatch"),
        ):
            add_edge(
                adjacency,
                bundles,
                "SCTID:parent",
                f"MONDO:{suffix}",
                EdgeBundle(
                    kinds={"mondo_mapping"}, predicates={predicate}, count=1
                ),
            )
        targets = {node for node in adjacency if node.startswith("MONDO:")}
        reachable = mapping_reachable(
            "SCTID:child", adjacency, targets, bundles
        )
        self.assertIn("MONDO:exact", reachable)
        self.assertIn("MONDO:broader_target", reachable)
        self.assertNotIn("MONDO:narrower_target", reachable)
        self.assertNotIn("MONDO:related", reachable)

    def test_full_graph_traversal_without_parent_is_unchanged(self):
        adjacency = defaultdict(set)
        bundles = {}
        add_edge(
            adjacency,
            bundles,
            "SCTID:source",
            "UMLS:C1",
            EdgeBundle(kinds={"mrconso"}, count=1),
        )
        add_edge(
            adjacency,
            bundles,
            "UMLS:C1",
            "NCIT:C1",
            EdgeBundle(kinds={"mrconso_bridge"}, count=1),
        )
        add_edge(
            adjacency,
            bundles,
            "NCIT:C1",
            "HP:target",
            EdgeBundle(kinds={"hpo_xref"}, count=1),
        )
        self.assertIn(
            "HP:target",
            mapping_reachable(
                "SCTID:source", adjacency, {"HP:target"}, bundles
            ),
        )

    def test_mondo_graph_excludes_non_exact_mappings(self):
        with TemporaryDirectory() as tmpdir:
            mapping_dir = Path(tmpdir) / "mappings"
            mapping_dir.mkdir()
            path = mapping_dir / "test.sssom.tsv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    delimiter="\t",
                    fieldnames=[
                        "subject_id",
                        "subject_label",
                        "predicate_id",
                        "object_id",
                        "object_label",
                        "mapping_justification",
                    ],
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "subject_id": "MONDO:0000001",
                            "subject_label": "Exact disease",
                            "predicate_id": "skos:exactMatch",
                            "object_id": "UMLS:C0000001",
                            "object_label": "Exact concept",
                            "mapping_justification": "semapv:ManualMappingCuration",
                        },
                        {
                            "subject_id": "MONDO:0000002",
                            "subject_label": "Broad disease",
                            "predicate_id": "skos:broadMatch",
                            "object_id": "UMLS:C0000002",
                            "object_label": "Broad concept",
                            "mapping_justification": "semapv:ManualMappingCuration",
                        },
                    ]
                )

            adjacency, _bundles, _labels, records = build_mondo_graph(
                mapping_dir,
                Path(tmpdir) / "missing-mondo.obo",
                exact_only=True,
            )

            self.assertIn("MONDO:0000001", adjacency["UMLS:C0000001"])
            self.assertNotIn("UMLS:C0000002", adjacency)
            self.assertNotIn("UMLS:C0000002", records["object_to_mondo"])

            expanded_adjacency, _, _, expanded_records = build_mondo_graph(
                mapping_dir,
                Path(tmpdir) / "missing-mondo.obo",
            )
            self.assertIn("MONDO:0000002", expanded_adjacency["UMLS:C0000002"])
            self.assertEqual(
                expanded_records["object_to_mondo"]["UMLS:C0000002"][0]["predicate"],
                "skos:broadMatch",
            )

    def test_hpo_reused_xrefs_resolve_only_to_one_broadest_term(self):
        with TemporaryDirectory() as tmpdir:
            hpo = Path(tmpdir) / "hp.obo"
            hpo.write_text(
                """format-version: 1.2

[Term]
id: HP:1
name: Neoplasm
xref: NCIT:C3262

[Term]
id: HP:2
name: Organ neoplasm
xref: NCIT:C3262
is_a: HP:1 ! Neoplasm

[Term]
id: HP:3
name: Unrelated one
xref: NCIT:AMBIGUOUS

[Term]
id: HP:4
name: Unrelated two
xref: NCIT:AMBIGUOUS

[Term]
id: HP:5
name: Unique phenotype
xref: SCTID:123

[Term]
id: HP:0012425
name: Stercoral ulcer
xref: UMLS:C0267491
""",
                encoding="utf-8",
            )
            allowed = {
                "NCIT:C3262",
                "NCIT:AMBIGUOUS",
                "SCTID:123",
                "UMLS:C0267491",
            }
            adjacency, bundles, _ = build_hpo_graph(hpo, allowed)
            self.assertIn("HP:1", adjacency["NCIT:C3262"])
            self.assertNotIn("HP:2", adjacency["NCIT:C3262"])
            self.assertNotIn("NCIT:AMBIGUOUS", adjacency)
            self.assertIn("HP:5", adjacency["SCTID:123"])
            self.assertNotIn("UMLS:C0267491", adjacency)
            self.assertIn(
                "hpo:unsafeXrefRejected",
                bundles[("HP:0012425", "UMLS:C0267491")].predicates,
            )
            self.assertEqual(
                bundles[("HP:1", "NCIT:C3262")].predicates,
                {"hpo:reusedXrefResolvedToBroadest"},
            )
            self.assertIn(
                "hpo:unsafeXrefRejected",
                bundles[("HP:2", "NCIT:C3262")].predicates,
            )
            add_edge(
                adjacency,
                bundles,
                "HP:2",
                "NCIT:C3262",
                EdgeBundle(kinds={"medgen_mapping"}, count=1),
            )
            prune_rejected_hpo_edges(adjacency, bundles)
            self.assertNotIn("HP:2", adjacency["NCIT:C3262"])

            exact_adjacency, _, _ = build_hpo_graph(
                hpo, allowed, exact_only=True
            )
            self.assertNotIn("NCIT:C3262", exact_adjacency)
            self.assertIn("HP:5", exact_adjacency["SCTID:123"])

    def test_kg_coverage_reports_overall_and_incremental_medgen_counts(self):
        metrics, rows = build_kg_mondo_coverage(
            {"NCBI_KG": {"MONDO:1": "One", "MONDO:2": "Two"}},
            {"MONDO:1": {"1001"}, "MONDO:2": {"1002"}},
            {"MONDO:1": {"1001"}},
        )

        metric_map = dict(metrics)
        self.assertEqual(metric_map["ncbi_kg_mondo_ids_total"], 2)
        self.assertEqual(metric_map["ncbi_kg_mapped_from_min5_meddra"], 2)
        self.assertEqual(metric_map["ncbi_kg_coverage_pct"], "100.0%")
        self.assertEqual(metric_map["ncbi_kg_newly_mapped_via_medgen"], 1)
        self.assertEqual(
            {row["mondo_id"] for row in rows if row["new_via_medgen"] == "yes"},
            {"MONDO:2"},
        )


if __name__ == "__main__":
    unittest.main()
