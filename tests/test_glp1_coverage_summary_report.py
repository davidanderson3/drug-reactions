import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_glp1_coverage_summary_report import write_report  # noqa: E402


class Glp1CoverageSummaryReportTests(unittest.TestCase):
    def test_report_contains_direct_coverage_and_medgen_additions_without_partitions(self):
        metrics = {
            "selected_meddra_codes": "2097",
            "meddra_maps_to_mondo": "706",
            "meddra_maps_to_hpo": "852",
            "meddra_maps_to_mondo_exact": "697",
            "meddra_maps_to_hpo_exact": "849",
            "meddra_maps_to_mondo_broader_only": "9",
            "meddra_maps_to_hpo_broader_only": "3",
            "meddra_with_additional_active_snomed_via_medgen": "0",
            "meddra_newly_maps_to_active_snomed_via_medgen": "0",
            "meddra_novel_active_snomed_target_pairs_via_medgen": "0",
            "meddra_new_exact_snomed_target_pairs_via_medgen": "0",
            "meddra_with_additional_mondo_targets_via_medgen": "103",
            "meddra_newly_maps_to_mondo_via_medgen": "52",
            "meddra_novel_mondo_target_pairs_via_medgen": "106",
            "meddra_new_exact_mondo_target_pairs_via_medgen": "104",
            "meddra_with_additional_hpo_targets_via_medgen": "158",
            "meddra_newly_maps_to_hpo_via_medgen": "149",
            "meddra_novel_hpo_target_pairs_via_medgen": "158",
            "meddra_new_exact_hpo_target_pairs_via_medgen": "158",
            "meddra_with_additional_mondo_targets_via_one_hop_snomed_parent": "225",
            "meddra_newly_maps_to_mondo_via_one_hop_snomed_parent": "200",
            "meddra_novel_mondo_target_pairs_via_one_hop_snomed_parent": "300",
            "meddra_with_additional_hpo_targets_via_one_hop_snomed_parent": "247",
            "meddra_newly_maps_to_hpo_via_one_hop_snomed_parent": "220",
            "meddra_novel_hpo_target_pairs_via_one_hop_snomed_parent": "350",
            "strong_alternative_snomed_mappings_retained": "12",
            "meddra_codes_with_strong_alternative_snomed_mappings": "12",
            "meddra_with_additional_mondo_targets_via_strong_alternative_snomed": "4",
            "meddra_newly_maps_to_mondo_via_strong_alternative_snomed": "2",
            "meddra_novel_mondo_target_pairs_via_strong_alternative_snomed": "4",
            "meddra_with_additional_hpo_targets_via_strong_alternative_snomed": "0",
            "meddra_newly_maps_to_hpo_via_strong_alternative_snomed": "0",
            "meddra_novel_hpo_target_pairs_via_strong_alternative_snomed": "0",
            "meddra_with_additional_mondo_targets_via_strong_alternative_snomed_parent": "4",
            "meddra_newly_maps_to_mondo_via_strong_alternative_snomed_parent": "2",
            "meddra_novel_mondo_target_pairs_via_strong_alternative_snomed_parent": "4",
            "meddra_with_additional_hpo_targets_via_strong_alternative_snomed_parent": "0",
            "meddra_newly_maps_to_hpo_via_strong_alternative_snomed_parent": "0",
            "meddra_novel_hpo_target_pairs_via_strong_alternative_snomed_parent": "0",
            "selected_snomed_codes": "1813",
            "snomed_maps_to_mondo": "703",
            "snomed_maps_to_hpo": "840",
            "snomed_maps_to_mondo_exact": "695",
            "snomed_maps_to_hpo_exact": "838",
            "snomed_maps_to_mondo_broader_only": "8",
            "snomed_maps_to_hpo_broader_only": "2",
            "ncbi_kg_mondo_ids_total": "3042",
            "ncbi_kg_mapped_from_min5_meddra": "111",
            "ncbi_kg_mondo_ids_mapped_exact": "110",
            "ncbi_kg_mondo_ids_mapped_broader_only": "1",
            "ncbi_kg_mapped_without_medgen": "102",
            "ncbi_kg_newly_mapped_via_medgen": "9",
            "cell_kg_mondo_ids_total": "5053",
            "cell_kg_mapped_from_min5_meddra": "536",
            "cell_kg_mondo_ids_mapped_exact": "527",
            "cell_kg_mondo_ids_mapped_broader_only": "9",
            "cell_kg_mapped_without_medgen": "490",
            "cell_kg_newly_mapped_via_medgen": "46",
            "min5_meddra_mapped_mondo_ids_total": "769",
            "min5_meddra_mapped_mondo_ids_in_cell_kg": "536",
            "min5_meddra_mapped_mondo_ids_in_ncbi_kg": "111",
        }
        cprd_metrics = {
            "cprd_snomed_codes_total": "280",
            "cprd_snomed_codes_active_in_umls": "239",
            "cprd_snomed_codes_map_to_meddra": "199",
            "cprd_snomed_codes_map_to_mondo": "81",
            "cprd_snomed_codes_map_to_mondo_exact": "79",
            "cprd_snomed_codes_map_to_mondo_broader_only": "2",
        }
        with TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "coverage.html"
            write_report(output, metrics, cprd_metrics, "AdverseEvents_v2.txt")
            content = output.read_text(encoding="utf-8")

        self.assertIn("Coverage Added by MedGen", content)
        self.assertIn("Broader Coverage Added by One-Hop SNOMED Parents", content)
        self.assertIn("Coverage from Strong Alternative SNOMED Mappings", content)
        self.assertIn("12 alternative active SNOMED CT mappings", content)
        self.assertIn("4</td><td>2</td><td>0.1%</td><td>4</td><td>4", content)
        self.assertIn("225</td><td>200</td><td>9.5%</td><td>300</td><td>28.3%", content)
        self.assertIn("247</td><td>220</td><td>10.5%</td><td>350</td><td>25.8%", content)
        self.assertIn("103</td><td>52</td><td>2.5%</td><td>106</td><td>104</td><td>2</td><td>7.4%", content)
        self.assertIn("158</td><td>149</td><td>7.1%</td><td>158</td><td>158</td><td>0</td><td>17.5%", content)
        self.assertIn("769 distinct MONDO IDs mapped", content)
        self.assertIn("536 (69.7%) are included in CELL_KG", content)
        self.assertIn("111 (14.4%) are included in NCBI_KG", content)
        self.assertIn("199 (71.1%) map to MedDRA", content)
        self.assertIn("81 (28.9%) map to MONDO", content)
        self.assertIn("AdverseEvents_v2.txt contains 280 distinct SNOMED CT codes", content)
        self.assertNotIn("Maps to both", content)
        self.assertNotIn("Included in both", content)
        self.assertNotIn("Included in either", content)
        self.assertNotIn("neither", content.lower())
        self.assertNotIn("<td>MONDO only</td>", content)
        self.assertNotIn("<td>HPO only</td>", content)
        self.assertNotIn("<td>MedDRA only</td>", content)
        self.assertNotIn("Path Totals", content)
        self.assertNotIn("Source Inventory", content)


if __name__ == "__main__":
    unittest.main()
