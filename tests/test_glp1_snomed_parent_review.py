import csv
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_glp1_snomed_parent_review import (  # noqa: E402
    build_parent_review,
    write_parent_review_html,
    write_unmapped_snomed_parent_html,
)


class Glp1SnomedParentReviewTests(unittest.TestCase):
    def test_builds_one_review_row_per_source_child_parent(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            paths = root / "paths.csv"
            summary = root / "summary.csv"
            descriptions = root / "description.txt"
            output = root / "review.csv"
            html_output = root / "review.html"

            with paths.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "source_vocab",
                        "source_code",
                        "source_name",
                        "target_vocab",
                        "target_id",
                        "target_name",
                        "node_path",
                        "edge_path",
                    ],
                )
                writer.writeheader()
                for vocab, target_id, target_name in (
                    ("MONDO", "MONDO:1", "Inflammatory bowel disease"),
                    ("HPO", "HP:1", "Colitis"),
                ):
                    writer.writerow(
                        {
                            "source_vocab": "MedDRA",
                            "source_code": "1001",
                            "source_name": "Ulcerative colitis",
                            "target_vocab": vocab,
                            "target_id": target_id,
                            "target_name": target_name,
                            "node_path": (
                                "MedDRA:1001 -> SCTID:2001 -> SCTID:2002 -> "
                                + target_id
                            ),
                            "edge_path": (
                                "accepted-MedDRA-SNOMED:row:exact; count=1 | "
                                "SNOMED:is-a-parent(1-hop); count=1 | target edge"
                            ),
                        }
                    )

            with summary.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "source_vocab",
                        "source_code",
                        "snomed_parent_novel_mondo_targets",
                        "snomed_parent_novel_hpo_targets",
                    ],
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "source_vocab": "MedDRA",
                        "source_code": "1001",
                        "snomed_parent_novel_mondo_targets": "MONDO:1",
                        "snomed_parent_novel_hpo_targets": "",
                    }
                )

            with descriptions.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    delimiter="\t",
                    fieldnames=["active", "conceptId", "typeId", "term"],
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "active": "1",
                            "conceptId": "2001",
                            "typeId": "900000000000003001",
                            "term": "Ulcerative colitis (disorder)",
                        },
                        {
                            "active": "1",
                            "conceptId": "2002",
                            "typeId": "900000000000003001",
                            "term": "Colitis (disorder)",
                        },
                    ]
                )

            self.assertEqual(
                build_parent_review(paths, summary, descriptions, output), 1
            )
            with output.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["parent_snomed_term"], "Colitis")
            self.assertEqual(rows[0]["parent_snomed_semantic_tag"], "disorder")
            self.assertEqual(rows[0]["same_snomed_semantic_tag"], "yes")
            self.assertEqual(rows[0]["snomed_mapping_route"], "accepted_snomed")
            self.assertIn("MONDO:1", rows[0]["novel_mondo_targets_added"])
            self.assertEqual(rows[0]["novel_hpo_targets_added"], "")

            self.assertEqual(write_parent_review_html(output, html_output), 1)
            rendered = html_output.read_text(encoding="utf-8")
            self.assertIn("Original MedDRA string", rendered)
            self.assertIn("Mapped SNOMED string", rendered)
            self.assertIn("Parent SNOMED string", rendered)
            self.assertNotIn("HPO string", rendered)
            self.assertIn("Inflammatory bowel disease", rendered)
            self.assertNotIn("MONDO:1", rendered)
            self.assertNotIn("source_meddra_code", rendered)

    def test_html_checks_all_parents_for_pre_parent_mondo_unmapped_snomed(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            paths = root / "paths.csv"
            summary = root / "summary.csv"
            mapped = root / "mapped.csv"
            relationships = root / "relationships.txt"
            descriptions = root / "descriptions.txt"
            output = root / "review.html"

            with summary.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "source_vocab",
                        "source_code",
                        "maps_to_mondo",
                        "snomed_parent_newly_covers_mondo",
                    ],
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "source_vocab": "SCTID",
                            "source_code": "2001",
                            "maps_to_mondo": "yes",
                            "snomed_parent_newly_covers_mondo": "yes",
                        },
                        {
                            "source_vocab": "SCTID",
                            "source_code": "3001",
                            "maps_to_mondo": "no",
                            "snomed_parent_newly_covers_mondo": "no",
                        },
                        {
                            "source_vocab": "SCTID",
                            "source_code": "4001",
                            "maps_to_mondo": "yes",
                            "snomed_parent_newly_covers_mondo": "no",
                        },
                    ]
                )

            with mapped.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "effect_name",
                        "preferred_mapping_codes",
                        "preferred_mapping_strings",
                    ],
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "effect_name": "Ulcerative colitis",
                            "preferred_mapping_codes": "2001",
                            "preferred_mapping_strings": "Ulcerative colitis (disorder)",
                        },
                        {
                            "effect_name": "Unparented event",
                            "preferred_mapping_codes": "3001",
                            "preferred_mapping_strings": "Unparented mapped finding (finding)",
                        },
                    ]
                )

            with relationships.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    delimiter="\t",
                    fieldnames=["active", "sourceId", "destinationId", "typeId"],
                )
                writer.writeheader()
                for parent in ("2002", "2003"):
                    writer.writerow(
                        {
                            "active": "1",
                            "sourceId": "2001",
                            "destinationId": parent,
                            "typeId": "116680003",
                        }
                    )

            with descriptions.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    delimiter="\t",
                    fieldnames=["active", "conceptId", "typeId", "term"],
                )
                writer.writeheader()
                for code, term in (
                    ("2001", "Ulcerative colitis (disorder)"),
                    ("2002", "Colitis (disorder)"),
                    ("2003", "Inflammatory bowel disease (disorder)"),
                ):
                    writer.writerow(
                        {
                            "active": "1",
                            "conceptId": code,
                            "typeId": "900000000000003001",
                            "term": term,
                        }
                    )

            with paths.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "source_vocab",
                        "source_code",
                        "target_vocab",
                        "target_id",
                        "target_name",
                        "node_path",
                        "edge_path",
                    ],
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "source_vocab": "SCTID",
                        "source_code": "2001",
                        "target_vocab": "MONDO",
                        "target_id": "MONDO:1",
                        "target_name": "colitis",
                        "node_path": "SCTID:2001 -> SCTID:2002 -> MONDO:1",
                        "edge_path": (
                            "SNOMED:is-a-parent(1-hop); count=1 | target edge"
                        ),
                    }
                )

            self.assertEqual(
                write_unmapped_snomed_parent_html(
                    paths,
                    summary,
                    mapped,
                    relationships,
                    descriptions,
                    output,
                ),
                (2, 2, 1),
            )
            rendered = output.read_text(encoding="utf-8")
            self.assertEqual(rendered.count("<th>"), 4)
            self.assertNotIn("HPO string", rendered)
            self.assertEqual(rendered.count("<tr>") - 1, 3)
            self.assertIn("Colitis", rendered)
            self.assertIn("Inflammatory bowel disease", rendered)
            self.assertIn("Unparented event", rendered)
            self.assertIn("Unparented mapped finding", rendered)
            self.assertIn(">colitis</td>", rendered)
            self.assertIn("SNOMED codes reviewed", rendered)
            self.assertIn(
                "Codes gaining MONDO through a listed direct parent", rendered
            )
            self.assertIn("1 (50.0%)", rendered)
            self.assertIn("Active direct parents checked", rendered)


if __name__ == "__main__":
    unittest.main()
