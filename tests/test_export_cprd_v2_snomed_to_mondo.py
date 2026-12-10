import csv
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import load_workbook


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from export_cprd_v2_snomed_to_mondo import (  # noqa: E402
    build_direct_pairs,
    build_metrics,
    build_parent_pairs,
    load_parent_targets,
    orient_pair,
    write_html,
    write_workbook,
)


def coverage_row(code, *, exact="", broader="", active="yes"):
    return {
        "cprd_snomed_code": code,
        "cprd_snomed_name": f"Finding {code}",
        "active_in_umls_snomedct_us": active,
        "exact_mondo_ids": exact,
        "exact_mondo_mapping_paths": (
            f"SCTID:{code} --skos:exactMatch--> {exact}" if exact else ""
        ),
        "broader_or_related_mondo_ids": broader,
        "broader_or_related_mondo_mapping_paths": (
            f"SCTID:{code} --skos:relatedMatch--> {broader}" if broader else ""
        ),
        "mondo_ids": " | ".join(value for value in (exact, broader) if value),
    }


class CprdBidirectionalMappingTests(unittest.TestCase):
    def test_direct_pairs_label_exact_approximate_and_skip_inactive_or_excluded(self):
        cprd = {
            "100": coverage_row("100", exact="MONDO:1"),
            "200": coverage_row("200", broader="MONDO:2"),
            "300": coverage_row("300", exact="MONDO:3", active="no"),
            "400": coverage_row("400", exact="MONDO:4"),
        }
        pairs = build_direct_pairs(
            cprd,
            {"MONDO:1": "One", "MONDO:2": "Two", "MONDO:4": "Four"},
            {("MONDO:4", "400")},
        )

        self.assertEqual(len(pairs), 2)
        by_code = {row["snomed_code"]: row for row in pairs}
        self.assertEqual(by_code["100"]["relationship_label"], "exact map")
        self.assertEqual(by_code["200"]["relationship_label"], "approximate map")

    def test_parent_targets_are_cprd_only_and_only_for_unmapped_codes(self):
        rows = [
            {
                "snomed_code": "100",
                "source_set": "CPRD",
                "mapped_mondo_origin": "snomed_parent",
                "mapped_mondo_id": "MONDO:1",
            },
            {
                "snomed_code": "200",
                "source_set": "Both",
                "mapped_mondo_origin": "snomed_parent",
                "mapped_mondo_id": "MONDO:2",
            },
            {
                "snomed_code": "300",
                "source_set": "FAERS",
                "mapped_mondo_origin": "snomed_parent",
                "mapped_mondo_id": "MONDO:3",
            },
        ]
        with TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "parents.csv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            targets = load_parent_targets(
                path,
                {"100", "200", "300"},
                {"100"},
                set(),
            )

        self.assertEqual(dict(targets), {"200": {"MONDO:2"}})

    def test_parent_pair_is_approximate_and_records_snomed_parent(self):
        cprd = {"100": coverage_row("100")}
        details = [
            {
                "_source_snomed_code": "100",
                "child_snomed_code": "100",
                "child_snomed_string": "Child finding",
                "parent_snomed_code": "200",
                "parent_snomed_string": "Parent finding",
                "cell_kg_mondo_id": "MONDO:1",
                "mondo_string": "Disease",
            }
        ]

        pairs = build_parent_pairs(details, cprd, set(), {"MONDO:1": "Disease"}, set())

        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["relationship_label"], "approximate map")
        self.assertEqual(pairs[0]["snomed_parent_code"], "200")
        self.assertIn("SCTID:100 -> SCTID:200", pairs[0]["mapping_path"])

    def test_workbook_and_html_are_cprd_only_snomed_to_mondo_reports(self):
        cprd = {
            "100": coverage_row("100", exact="MONDO:1"),
            "200": coverage_row("200"),
        }
        pairs = build_direct_pairs(cprd, {"MONDO:1": "Disease"}, set())
        metrics = build_metrics(cprd, pairs)
        forward = [orient_pair(pairs[0])]
        unmapped = [
            {
                "cprd_snomed_code": "200",
                "cprd_snomed_name": "Finding 200",
                "active_in_umls_snomedct_us": "yes",
            }
        ]
        with TemporaryDirectory() as tmpdir:
            xlsx = Path(tmpdir) / "report.xlsx"
            html = Path(tmpdir) / "report.html"
            write_workbook(xlsx, forward, unmapped, metrics)
            write_html(html, forward, unmapped, metrics)

            workbook = load_workbook(xlsx, read_only=True, data_only=True)
            self.assertEqual(
                workbook.sheetnames,
                ["SNOMED to MONDO", "Unmapped CPRD", "Coverage"],
            )
            workbook.close()
            report = html.read_text(encoding="utf-8")
            self.assertIn("CPRD v2 SNOMED CT → MONDO mappings", report)
            self.assertIn("CPRD AdverseEvents_v2 only", report)
            self.assertIn("SNOMED CT → MONDO", report)
            self.assertNotIn("MONDO → CPRD SNOMED CT", report)
            self.assertNotIn("Methods", report)
            self.assertNotIn("Download spreadsheet", report)
            self.assertNotIn("href=", report)
            self.assertNotIn("outputs/reports/", report)


if __name__ == "__main__":
    unittest.main()
