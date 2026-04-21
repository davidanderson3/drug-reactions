#!/usr/bin/env python3
import argparse
import csv
import gzip
import os
import subprocess
import sys
from pathlib import Path

from _glp1_reference import DEFAULT_GLP1_REFERENCE_PATH, load_glp1_reference_ingredient_ids
from _paths import repo_path
from _source_requirements import require_sources


def parse_args():
    parser = argparse.ArgumentParser(
        description="Build a GLP-1 OFFSIDES table/report from the fresh FAERS OFFSIDES rerun."
    )
    parser.add_argument(
        "--offsides-in",
        type=Path,
        default=Path(
            repo_path(
                "offsides",
                "data",
                "faers",
                "drug",
                "datasets",
                "drug_2025q3-2025q3_workspace_norm",
                "offsides.csv.gz",
            )
        ),
        help="Fresh OFFSIDES CSV(.gz) from the FAERS rerun.",
    )
    parser.add_argument(
        "--base-out",
        type=Path,
        default=Path(repo_path("outputs", "tables", "offsides_drug_effect_pairs.csv")),
        help="Output base CSV path before SNOMED mapping.",
    )
    parser.add_argument(
        "--mapped-out",
        type=Path,
        default=Path(repo_path("outputs", "tables", "offsides_drug_effect_pairs_snomed.csv")),
        help="Output mapped CSV path after SNOMED mapping.",
    )
    parser.add_argument(
        "--report-out",
        type=Path,
        default=Path(repo_path("outputs", "reports", "offsides.html")),
        help="Output HTML report path.",
    )
    parser.add_argument(
        "--ingredient-ids",
        default="",
        help="Pipe- or comma-delimited ingredient RxCUI list to keep. Defaults to the current GLP-1 reference file.",
    )
    parser.add_argument(
        "--glp1-reference",
        type=Path,
        default=DEFAULT_GLP1_REFERENCE_PATH,
        help="CSV reference file used to derive the default GLP-1 ingredient RxCUIs.",
    )
    parser.add_argument(
        "--title",
        default="MedDRA-SNOMED Mapping Summary - OFFSIDES Reporting Signal Evidence (GLP-1 only)",
        help="HTML report title.",
    )
    parser.add_argument(
        "--examples",
        type=int,
        default=5,
        help="Number of examples per report section.",
    )
    return parser.parse_args()


def parse_ingredient_ids(raw_value: str):
    values = []
    for token in raw_value.replace("|", ",").split(","):
        normalized = token.strip()
        if normalized:
            values.append(normalized)
    return tuple(dict.fromkeys(values))


def open_csv(path: Path):
    if path.suffix == ".gz":
        return gzip.open(path, "rt", newline="", encoding="utf-8")
    return path.open("r", newline="", encoding="utf-8")


def write_base_csv(offsides_in: Path, base_out: Path, allowed_ingredient_ids):
    fieldnames = [
        "ingredient_id",
        "input_drug_names",
        "source_input_rxcuis",
        "source_match_methods",
        "source_combo_input_drug_names",
        "source_co_ingredient_ids",
        "source_co_ingredient_names",
        "ingredient_name",
        "effect_meddra_id",
        "effect_name",
        "product_count",
        "label_count",
        "labels_with_effect_count",
        "label_support_ratio",
        "in_offsides",
        "offsides_supporting_rows",
        "offsides_prr",
        "offsides_prr_error",
        "offsides_mean_reporting_frequency",
        "ensemble_confidence_score",
        "evidence_tier",
        "A",
        "B",
        "C",
        "D",
    ]
    rows_written = 0
    base_out.parent.mkdir(parents=True, exist_ok=True)
    allowed = set(allowed_ingredient_ids)
    with open_csv(offsides_in) as in_handle, base_out.open("w", newline="", encoding="utf-8") as out_handle:
        reader = csv.DictReader(in_handle)
        writer = csv.DictWriter(out_handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in reader:
            ingredient_id = (row.get("drug_rxnorn_id") or "").strip()
            if ingredient_id not in allowed:
                continue
            writer.writerow(
                {
                    "ingredient_id": ingredient_id,
                    "input_drug_names": (row.get("drug_concept_name") or "").strip(),
                    "source_input_rxcuis": ingredient_id,
                    "source_match_methods": "fresh_offsides_faers_workspace_norm",
                    "source_combo_input_drug_names": "",
                    "source_co_ingredient_ids": "",
                    "source_co_ingredient_names": "",
                    "ingredient_name": (row.get("drug_concept_name") or "").strip(),
                    "effect_meddra_id": (row.get("condition_meddra_id") or "").strip(),
                    "effect_name": (row.get("condition_concept_name") or "").strip(),
                    "product_count": "",
                    "label_count": "0",
                    "labels_with_effect_count": "0",
                    "label_support_ratio": "0.000000",
                    "in_offsides": "true",
                    "offsides_supporting_rows": (row.get("A") or "").strip(),
                    "offsides_prr": (row.get("PRR") or "").strip(),
                    "offsides_prr_error": (row.get("PRR_error") or "").strip(),
                    "offsides_mean_reporting_frequency": (row.get("mean_reporting_frequency") or "").strip(),
                    "ensemble_confidence_score": "",
                    "evidence_tier": "offsides_only",
                    "A": (row.get("A") or "").strip(),
                    "B": (row.get("B") or "").strip(),
                    "C": (row.get("C") or "").strip(),
                    "D": (row.get("D") or "").strip(),
                }
            )
            rows_written += 1
    return rows_written


def temp_output_path(path: Path):
    return path.with_name(f".{path.name}.tmp-{os.getpid()}")


def run_mapping_and_report(base_out: Path, mapped_out: Path, report_out: Path, title: str, examples: int):
    tmp_mapped_out = temp_output_path(mapped_out)
    tmp_report_out = temp_output_path(report_out)
    subprocess.run(
        [
            sys.executable,
            repo_path("scripts", "map_drug_effect_pairs_snomed.py"),
            "--in",
            str(base_out),
            "--out",
            str(tmp_mapped_out),
        ],
        check=True,
    )
    subprocess.run(
        [
            sys.executable,
            repo_path("scripts", "build_drug_effect_pairs_snomed_report.py"),
            "--in",
            str(tmp_mapped_out),
            "--out",
            str(tmp_report_out),
            "--title",
            title,
            "--examples",
            str(examples),
        ],
        check=True,
    )
    tmp_mapped_out.replace(mapped_out)
    tmp_report_out.replace(report_out)


def main():
    args = parse_args()
    require_sources(
        "scripts/build_fresh_offsides_glp1_report.py",
        [
            {
                "path": args.offsides_in,
                "label": "Fresh OFFSIDES rerun CSV",
                "source_key": "derived_faers_pairs",
                "flag": "--offsides-in",
            },
        ],
    )
    allowed_ingredient_ids = (
        parse_ingredient_ids(args.ingredient_ids)
        if args.ingredient_ids
        else load_glp1_reference_ingredient_ids(args.glp1_reference)
    )
    tmp_base_out = temp_output_path(args.base_out)
    rows_written = write_base_csv(args.offsides_in, tmp_base_out, allowed_ingredient_ids)
    tmp_base_out.replace(args.base_out)
    run_mapping_and_report(args.base_out, args.mapped_out, args.report_out, args.title, args.examples)
    print(f"Wrote {rows_written} GLP-1 OFFSIDES rows to: {args.base_out}")
    print(f"Wrote mapped GLP-1 OFFSIDES rows to: {args.mapped_out}")
    print(f"Wrote GLP-1 OFFSIDES report to: {args.report_out}")


if __name__ == "__main__":
    main()
