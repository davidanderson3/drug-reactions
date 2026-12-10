#!/usr/bin/env python3
import argparse
import subprocess
import sys
from pathlib import Path

from _paths import default_mrconso_path, default_mrrel_path, default_snomed_snapshot_root, repo_path
from _source_requirements import require_sources


def parse_args():
    parser = argparse.ArgumentParser(
        description="Rebuild snomed_combined_codes.tsv and derived reports end-to-end."
    )
    parser.add_argument(
        "--codes-out",
        default=repo_path("outputs", "tables", "snomed_combined_codes.tsv"),
        help="Output TSV path",
    )
    parser.add_argument(
        "--spaced-out",
        default=repo_path("outputs", "tables", "snomed_combined_codes_spaced.tsv"),
        help="Output path for spaced TSV",
    )
    parser.add_argument(
        "--coverage-report-out",
        default=repo_path("outputs", "reports", "snomed_combined_coverage_report.txt"),
        help="Coverage report output path",
    )
    parser.add_argument(
        "--summary-report-out",
        default=repo_path("outputs", "reports", "snomed_mapping_summary.html"),
        help="Summary HTML report output path",
    )
    parser.add_argument(
        "--manual-review-updates",
        default=repo_path("outputs", "tables", "manual_review_updates.tsv"),
        help="Manual review update TSV",
    )
    parser.add_argument(
        "--reac",
        default=repo_path("data", "raw", "faers_ascii_2025q3", "ASCII", "REAC25Q3.txt"),
        help="Path to REAC file",
    )
    parser.add_argument(
        "--indi",
        default=repo_path("data", "raw", "faers_ascii_2025q3", "ASCII", "INDI25Q3.txt"),
        help="Path to INDI file",
    )
    parser.add_argument(
        "--mrconso-cache",
        default=repo_path("outputs", "cache", "mrconso_cache.pkl.gz"),
        help="Path to cached MRCONSO synonym index",
    )
    parser.add_argument(
        "--mrconso",
        default=default_mrconso_path(),
        help="Path to MRCONSO.RRF",
    )
    parser.add_argument(
        "--mrrel",
        default=default_mrrel_path(),
        help="Path to MRREL.RRF for MedDRA parent fallback",
    )
    parser.add_argument(
        "--meddra-map",
        default=repo_path("data", "reference", "mappings", "MedDRA - SNOMED Map.csv"),
        help="Path to MedDRA -> SNOMED map CSV",
    )
    parser.add_argument(
        "--snomed-map",
        default=repo_path("data", "reference", "mappings", "SNOMED - MedDRA Map.csv"),
        help="Path to SNOMED -> MedDRA map CSV",
    )
    parser.add_argument(
        "--concept",
        default=repo_path("data", "reference", "ohdsi", "CONCEPT.csv"),
        help="Path to OHDSI CONCEPT.csv",
    )
    parser.add_argument(
        "--concept-synonym",
        default=repo_path("data", "reference", "ohdsi", "CONCEPT_SYNONYM.csv"),
        help="Path to OHDSI CONCEPT_SYNONYM.csv",
    )
    parser.add_argument(
        "--concept-relationship",
        default=repo_path("data", "reference", "ohdsi", "CONCEPT_RELATIONSHIP.csv"),
        help="Path to OHDSI CONCEPT_RELATIONSHIP.csv",
    )
    parser.add_argument(
        "--snapshot-root",
        default=default_snomed_snapshot_root(),
        help="Optional SNOMED RF2 Snapshot root to use instead of OHDSI SNOMED candidates",
    )
    parser.add_argument(
        "--progress-every",
        type=int,
        default=1_000_000,
        help="Progress interval for the base coverage build",
    )
    parser.add_argument(
        "--mdr-parent-min-score",
        type=float,
        default=0.55,
        help="Minimum score for MedDRA parent fallback output",
    )
    parser.add_argument(
        "--skip-suggestions",
        action="store_true",
        help="Skip MedDRA parent fallback suggestion generation",
    )
    parser.add_argument(
        "--skip-manual-review",
        action="store_true",
        help="Skip applying manual review overrides",
    )
    parser.add_argument(
        "--skip-spaced",
        action="store_true",
        help="Skip rebuilding the spaced TSV",
    )
    parser.add_argument(
        "--skip-summary-report",
        action="store_true",
        help="Skip rebuilding the HTML/Markdown summary report",
    )
    return parser.parse_args()


def run_step(args, quiet_stdout=False):
    print("[run]", " ".join(args), file=sys.stderr)
    subprocess.run(
        args,
        check=True,
        stdout=subprocess.DEVNULL if quiet_stdout else None,
    )


def main():
    args = parse_args()
    require_sources(
        "scripts/rebuild_snomed_combined.py",
        [
            {"path": args.reac, "label": "FAERS REAC file", "source_key": "faers_ascii", "flag": "--reac"},
            {"path": args.indi, "label": "FAERS INDI file", "source_key": "faers_ascii", "flag": "--indi"},
            {"path": args.mrconso, "label": "UMLS MRCONSO.RRF", "source_key": "umls_mrconso", "flag": "--mrconso"},
            {"path": args.mrrel, "label": "UMLS MRREL.RRF", "source_key": "umls_mrrel", "flag": "--mrrel"},
            {
                "path": args.meddra_map,
                "label": "MedDRA -> SNOMED map CSV",
                "source_key": "meddra_snomed_map",
                "flag": "--meddra-map",
            },
            {
                "path": args.snomed_map,
                "label": "SNOMED -> MedDRA map CSV",
                "source_key": "snomed_meddra_map",
                "flag": "--snomed-map",
            },
            {"path": args.concept, "label": "OHDSI CONCEPT.csv", "source_key": "ohdsi_vocab", "flag": "--concept"},
            {
                "path": args.concept_synonym,
                "label": "OHDSI CONCEPT_SYNONYM.csv",
                "source_key": "ohdsi_vocab",
                "flag": "--concept-synonym",
            },
            {
                "path": args.concept_relationship,
                "label": "OHDSI CONCEPT_RELATIONSHIP.csv",
                "source_key": "ohdsi_vocab",
                "flag": "--concept-relationship",
            },
            {
                "path": args.manual_review_updates,
                "label": "Manual review updates TSV",
                "source_key": "manual_review_updates",
                "flag": "--manual-review-updates",
            },
        ],
    )
    python = sys.executable

    run_step(
        [
            python,
            repo_path("scripts", "snomed_combined_coverage.py"),
            "--reac",
            args.reac,
            "--indi",
            args.indi,
            "--mrconso-cache",
            args.mrconso_cache,
            "--mrconso",
            args.mrconso,
            "--meddra-map",
            args.meddra_map,
            "--snomed-map",
            args.snomed_map,
            "--ohdsi-concept",
            args.concept,
            "--ohdsi-relationship",
            args.concept_relationship,
            "--progress-every",
            str(args.progress_every),
            "--out",
            args.coverage_report_out,
            "--codes-out",
            args.codes_out,
        ],
        quiet_stdout=True,
    )

    if not args.skip_suggestions:
        suggest_cmd = [
            python,
            repo_path("scripts", "suggest_unmapped_snomed.py"),
            "--in",
            args.codes_out,
            "--out",
            args.codes_out,
            "--concept",
            args.concept,
            "--concept-synonym",
            args.concept_synonym,
            "--mrconso",
            args.mrconso,
            "--mrrel",
            args.mrrel,
            "--limit-unmapped",
            "0",
            "--mdr-parent-min-score",
            str(args.mdr_parent_min_score),
        ]
        if args.snapshot_root:
            suggest_cmd.extend(["--snapshot-root", args.snapshot_root])
        run_step(suggest_cmd)

    if not args.skip_manual_review:
        run_step(
            [
                python,
                repo_path("scripts", "apply_manual_snomed_review.py"),
                "--in",
                args.codes_out,
                "--out",
                args.codes_out,
                "--updates",
                args.manual_review_updates,
                "--concept",
                args.concept,
            ],
            quiet_stdout=True,
        )

    if not args.skip_spaced:
        run_step(
            [
                python,
                repo_path("scripts", "add_spaces_in_tsv.py"),
                "--in",
                args.codes_out,
                "--out",
                args.spaced_out,
            ],
            quiet_stdout=True,
        )

    if not args.skip_summary_report:
        run_step(
            [
                python,
                repo_path("scripts", "snomed_mapping_summary.py"),
                "--in",
                args.codes_out,
                "--out",
                args.summary_report_out,
            ],
            quiet_stdout=True,
        )


if __name__ == "__main__":
    main()
