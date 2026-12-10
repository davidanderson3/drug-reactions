import csv
import gzip
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from _medgen_mapping import (  # noqa: E402
    collect_medgen_bridge_ids_by_cui,
    load_medgen_cui_index,
    medgen_external_id_variants,
    medgen_mapping_for_cuis,
)
from build_glp1_path_provenance_report import (  # noqa: E402
    build_kg_mondo_coverage,
    build_medgen_graph,
    enumerate_mapping_paths,
    load_kg_mondo_ids,
    mapping_reachable,
    edge_key,
    short_edge_label,
)


def write_medgen(path, rows):
    with gzip.open(path, "wt", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["#CUI_or_CN_id", "pref_name", "source_id", "source", ""],
            delimiter="|",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "": ""})


class MedGenMappingTests(unittest.TestCase):
    def test_loads_snomed_hpo_mondo_and_medgen_uid_for_same_cui(self):
        with TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "MedGenIDMappings.txt.gz"
            write_medgen(
                path,
                [
                    {"#CUI_or_CN_id": "C0000001", "pref_name": "Example", "source_id": "12345", "source": "SNOMEDCT_US"},
                    {"#CUI_or_CN_id": "C0000001", "pref_name": "Example", "source_id": "HP:0000001", "source": "HPO"},
                    {"#CUI_or_CN_id": "C0000001", "pref_name": "Example", "source_id": "MONDO:0000001", "source": "MONDO"},
                    {"#CUI_or_CN_id": "C0000001", "pref_name": "Example", "source_id": "987", "source": "MedGen"},
                    {"#CUI_or_CN_id": "C0000002", "pref_name": "Other", "source_id": "67890", "source": "SNOMEDCT_US"},
                ],
            )

            index = load_medgen_cui_index(path, target_cuis={"C0000001"})

            self.assertEqual(set(index), {"C0000001"})
            self.assertEqual(index["C0000001"]["snomed_codes"], {"12345"})
            self.assertEqual(index["C0000001"]["hpo_ids"], {"HP:0000001"})
            self.assertEqual(index["C0000001"]["mondo_ids"], {"MONDO:0000001"})
            self.assertEqual(index["C0000001"]["medgen_uids"], {"987"})
            self.assertEqual(
                index["C0000001"]["external_ids"],
                {"SCTID:12345", "HP:0000001", "MONDO:0000001", "MEDGEN:987"},
            )

    def test_normalizes_only_concept_level_medgen_cross_identifiers(self):
        self.assertEqual(medgen_external_id_variants("MeSH", "D003085"), {"mesh:D003085"})
        self.assertEqual(medgen_external_id_variants("OMIM", "200100"), {"OMIM:200100"})
        self.assertEqual(
            medgen_external_id_variants("OMIM Phenotypic Series", "PS200600"),
            set(),
        )
        self.assertEqual(
            medgen_external_id_variants("Orphanet", "Orphanet_14"),
            {"Orphanet:14"},
        )
        self.assertEqual(
            medgen_external_id_variants("GARD", "5"),
            {"GARD:5", "GARD:0000005"},
        )

    def test_does_not_treat_omim_allelic_variants_as_equivalent_concepts(self):
        self.assertEqual(
            medgen_external_id_variants("OMIM allelic variant", "516000.0005"),
            set(),
        )
        self.assertEqual(
            medgen_external_id_variants("OMIM included", "104300"),
            set(),
        )

    def test_excludes_curated_medgen_associations_without_dropping_the_cui(self):
        with TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "MedGenIDMappings.txt.gz"
            write_medgen(
                path,
                [
                    {"#CUI_or_CN_id": "C0241137", "pref_name": "Pallor", "source_id": "Orphanet_163921", "source": "Orphanet"},
                    {"#CUI_or_CN_id": "C0241137", "pref_name": "Pallor", "source_id": "HP:0000980", "source": "HPO"},
                    {"#CUI_or_CN_id": "C0151723", "pref_name": "Hypomagnesemia", "source_id": "2906", "source": "GARD"},
                    {"#CUI_or_CN_id": "C0151723", "pref_name": "Hypomagnesemia", "source_id": "HP:0002917", "source": "HPO"},
                ],
            )

            index = load_medgen_cui_index(path)

            self.assertEqual(index["C0241137"]["external_ids"], {"HP:0000980"})
            self.assertEqual(index["C0151723"]["external_ids"], {"HP:0002917"})

    def test_mapping_routes_cannot_cross_a_shared_identifier_between_cuis(self):
        adjacency = {
            "MedDRA:parkinson": {"UMLS:C0030567"},
            "UMLS:C0030567": {"MedDRA:parkinson", "OMIM:516000.0005"},
            "OMIM:516000.0005": {"UMLS:C0030567", "UMLS:C0002395"},
            "UMLS:C0002395": {"OMIM:516000.0005", "MONDO:alzheimer"},
            "MONDO:alzheimer": {"UMLS:C0002395"},
        }
        targets = {"MONDO:alzheimer"}

        self.assertNotIn(
            "MONDO:alzheimer",
            mapping_reachable("MedDRA:parkinson", adjacency, targets),
        )
        self.assertEqual(
            enumerate_mapping_paths(
                "MedDRA:parkinson",
                {node: tuple(sorted(neighbors)) for node, neighbors in adjacency.items()},
                targets,
            ),
            [],
        )

    def test_mapping_routes_stop_at_hpo_and_mondo_targets(self):
        adjacency = {
            "MedDRA:alzheimer": {"UMLS:C0002395"},
            "UMLS:C0002395": {"MedDRA:alzheimer", "HP:0002511"},
            "HP:0002511": {"UMLS:C0002395", "UMLS:C1863051"},
            "UMLS:C1863051": {"HP:0002511", "MONDO:0007089"},
            "MONDO:0007089": {"UMLS:C1863051"},
        }
        targets = {"HP:0002511", "MONDO:0007089"}
        reachable = mapping_reachable("MedDRA:alzheimer", adjacency, targets)

        self.assertIn("HP:0002511", reachable)
        self.assertNotIn("MONDO:0007089", reachable)

    def test_only_umls_active_snomed_codes_are_retained(self):
        medgen_index = {
            "C0000001": {
                "pref_names": {"Example"},
                "snomed_codes": {"12345", "99999"},
                "hpo_ids": {"HP:0000001"},
                "mondo_ids": {"MONDO:0000001"},
                "medgen_uids": {"987"},
            }
        }

        mapping = medgen_mapping_for_cuis(
            {"C0000001"},
            medgen_index,
            known_snomed_codes={"12345"},
            snomed_name_by_code={"12345": "Example disorder"},
            source_file="MedGenIDMappings.txt.gz",
        )

        self.assertEqual(mapping["medgen_codes"], "12345")
        self.assertEqual(mapping["medgen_strings"], "Example disorder")
        self.assertEqual(mapping["medgen_unverified_snomed_codes"], "99999")
        self.assertEqual(mapping["medgen_cuis"], "C0000001")
        self.assertEqual(mapping["medgen_uids"], "987")
        self.assertEqual(mapping["medgen_mondo_ids"], "MONDO:0000001")
        self.assertEqual(mapping["medgen_hpo_ids"], "HP:0000001")
        self.assertIn("MedGen:SNOMEDCT_US:12345", mapping["medgen_mapping_routes"])

    def test_collects_only_bridge_ids_present_in_mondo_index(self):
        medgen_index = {
            "C0000001": {
                "pref_names": {"Example"},
                "snomed_codes": {"12345"},
                "hpo_ids": {"HP:0000001", "HP:9999999"},
                "mondo_ids": {"MONDO:0000001", "MONDO:9999999"},
                "medgen_uids": {"987", "654"},
                "external_ids": {
                    "SCTID:12345",
                    "HP:0000001",
                    "HP:9999999",
                    "MONDO:0000001",
                    "MONDO:9999999",
                    "MEDGEN:987",
                    "MEDGEN:654",
                },
            }
        }
        mondo_index = {
            "object_to_mondo": {
                "MEDGEN:987": [{}],
                "HP:0000001": [{}],
            },
            "mondo_to_objects": {"MONDO:0000001": [{}]},
        }

        external, mondo, hpo = collect_medgen_bridge_ids_by_cui(medgen_index, mondo_index)

        self.assertEqual(external, {"C0000001": {"MEDGEN:987", "HP:0000001"}})
        self.assertEqual(mondo, {"C0000001": {"MONDO:0000001"}})
        self.assertEqual(hpo, {"C0000001": {"HP:0000001", "HP:9999999"}})

    def test_kg_coverage_reports_overall_baseline_and_incremental_medgen(self):
        with TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "NCBI_KG_MONDO.csv"
            path.write_text(
                "Mondo ID\nMONDO:0000001\nMONDO:0000002\nMONDO:0000002\nMONDO:0000003\n",
                encoding="utf-8",
            )
            mondo_ids = load_kg_mondo_ids(path)
            metrics, rows = build_kg_mondo_coverage(
                {"NCBI_KG": mondo_ids},
                {
                    "MONDO:0000001": {"10000001"},
                    "MONDO:0000002": {"10000002"},
                },
                {"MONDO:0000001": {"10000001"}},
            )

            self.assertEqual(len(mondo_ids), 3)
            values = dict(metrics)
            self.assertEqual(values["ncbi_kg_mondo_ids_total"], 3)
            self.assertEqual(values["ncbi_kg_mapped_from_min5_meddra"], 2)
            self.assertEqual(values["ncbi_kg_coverage_pct"], "66.7%")
            self.assertEqual(values["ncbi_kg_newly_mapped_via_medgen"], 1)
            row_by_id = {row["mondo_id"]: row for row in rows}
            self.assertEqual(row_by_id["MONDO:0000002"]["new_via_medgen"], "yes")

    def test_path_graph_exposes_medgen_uid_mondo_hpo_and_snomed_edges(self):
        with TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "MedGenIDMappings.txt.gz"
            write_medgen(
                path,
                [
                    {"#CUI_or_CN_id": "C0000001", "pref_name": "Example", "source_id": "12345", "source": "SNOMEDCT_US"},
                    {"#CUI_or_CN_id": "C0000001", "pref_name": "Example", "source_id": "HP:0000001", "source": "HPO"},
                    {"#CUI_or_CN_id": "C0000001", "pref_name": "Example", "source_id": "MONDO:0000001", "source": "MONDO"},
                    {"#CUI_or_CN_id": "C0000001", "pref_name": "Example", "source_id": "987", "source": "MedGen"},
                ],
            )

            adjacency, bundles, labels, _index = build_medgen_graph(path, {"C0000001"})

            self.assertEqual(
                adjacency["UMLS:C0000001"],
                {"SCTID:12345", "HP:0000001", "MONDO:0000001", "MEDGEN:987"},
            )
            self.assertEqual(labels["MEDGEN:987"], "Example")
            bundle = bundles[edge_key("UMLS:C0000001", "MEDGEN:987")]
            self.assertEqual(short_edge_label(bundle), "MedGen:MedGen")


if __name__ == "__main__":
    unittest.main()
