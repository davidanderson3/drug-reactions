#!/usr/bin/env python3
import argparse
import csv
import subprocess
import sys
from pathlib import Path

from build_drugs_label_offsides_report import canonicalize_effect_name, is_non_reaction_effect
from _glp1_reference import DEFAULT_GLP1_REFERENCE_PATH, load_glp1_reference_ingredient_ids
from _paths import repo_path
from _source_requirements import require_sources


def parse_args():
    parser = argparse.ArgumentParser(
        description="Split combined nSIDES outputs into separate OnSIDES and OFFSIDES tables and HTML reports."
    )
    parser.add_argument(
        "--base-in",
        type=Path,
        default=repo_path("nSIDES for REAL-KG", "drug_effect_pairs.csv"),
        help="Combined base CSV before SNOMED mapping.",
    )
    parser.add_argument(
        "--mapped-in",
        type=Path,
        default=repo_path("nSIDES for REAL-KG", "drug_effect_pairs_snomed.csv"),
        help="Combined CSV after SNOMED mapping.",
    )
    parser.add_argument(
        "--onsides-base-out",
        type=Path,
        default=repo_path("outputs", "tables", "onsides_drug_effect_pairs.csv"),
        help="Output CSV for OnSIDES-only rows before SNOMED mapping.",
    )
    parser.add_argument(
        "--offsides-base-out",
        type=Path,
        default=repo_path("outputs", "tables", "offsides_drug_effect_pairs.csv"),
        help="Output CSV for OFFSIDES-supported rows before SNOMED mapping.",
    )
    parser.add_argument(
        "--onsides-mapped-out",
        type=Path,
        default=repo_path("outputs", "tables", "onsides_drug_effect_pairs_snomed.csv"),
        help="Output CSV for OnSIDES-only rows after SNOMED mapping.",
    )
    parser.add_argument(
        "--offsides-mapped-out",
        type=Path,
        default=repo_path("outputs", "tables", "offsides_drug_effect_pairs_snomed.csv"),
        help="Output CSV for OFFSIDES-supported rows after SNOMED mapping.",
    )
    parser.add_argument(
        "--glp1-onsides-mapped-out",
        type=Path,
        default=repo_path("outputs", "tables", "glp1_target_onsides_snomed.csv"),
        help="Optional GLP-1 named output CSV for OnSIDES-only rows after SNOMED mapping.",
    )
    parser.add_argument(
        "--glp1-offsides-mapped-out",
        type=Path,
        default=repo_path("outputs", "tables", "glp1_target_offsides_snomed.csv"),
        help="Optional GLP-1 named output CSV for OFFSIDES-supported rows after SNOMED mapping.",
    )
    parser.add_argument(
        "--onsides-report-out",
        type=Path,
        default=repo_path("outputs", "reports", "dailymed_GLP-1_reactions.html"),
        help="Output HTML report for OnSIDES rows.",
    )
    parser.add_argument(
        "--offsides-report-out",
        type=Path,
        default=repo_path("outputs", "reports", "offsides.html"),
        help="Output HTML report for OFFSIDES rows.",
    )
    parser.add_argument(
        "--examples",
        type=int,
        default=5,
        help="Number of examples per section in each HTML report.",
    )
    parser.add_argument(
        "--delimiter",
        default=",",
        help="CSV delimiter for both input files.",
    )
    parser.add_argument(
        "--preset",
        choices=("all", "glp1"),
        default="all",
        help="Optional predefined ingredient filter.",
    )
    parser.add_argument(
        "--ingredient-ids",
        default="",
        help="Optional comma- or pipe-delimited ingredient RxCUI list to keep.",
    )
    parser.add_argument(
        "--glp1-reference",
        type=Path,
        default=DEFAULT_GLP1_REFERENCE_PATH,
        help="CSV reference file used to derive the GLP-1 preset ingredient RxCUIs.",
    )
    return parser.parse_args()


def as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def has_label_support(row):
    label_count = row.get("labels_with_effect_count", "")
    try:
        return int(label_count or 0) > 0
    except ValueError:
        support_ratio = as_float(row.get("label_support_ratio", ""))
        return support_ratio is not None and support_ratio > 0.0


def in_offsides(row):
    return (row.get("in_offsides", "") or "").strip().lower() == "true"


def read_rows(path: Path, delimiter: str):
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter=delimiter)
        return reader.fieldnames or [], list(reader)


def parse_ingredient_ids(raw_value: str):
    values = []
    for token in raw_value.replace("|", ",").split(","):
        normalized = token.strip()
        if normalized:
            values.append(normalized)
    return tuple(dict.fromkeys(values))


def filter_rows(rows, allowed_ingredient_ids):
    if not allowed_ingredient_ids:
        return list(rows)
    allowed = set(allowed_ingredient_ids)
    return [row for row in rows if (row.get("ingredient_id") or "").strip() in allowed]


def sanitize_reaction_rows(rows):
    sanitized = []
    skipped_non_reaction = 0
    skipped_blank_name = 0
    for row in rows:
        effect_id = (row.get("effect_meddra_id") or "").strip()
        effect_name = canonicalize_effect_name(effect_id, row.get("effect_name") or "")
        if not effect_name:
            skipped_blank_name += 1
            continue
        label_section_group = (row.get("label_section_group") or "").strip()
        if label_section_group in ("", "adverse_reactions") and is_non_reaction_effect(effect_id, effect_name):
            skipped_non_reaction += 1
            continue
        normalized_row = dict(row)
        normalized_row["effect_name"] = effect_name
        sanitized.append(normalized_row)
    return sanitized, skipped_non_reaction, skipped_blank_name


def write_rows(path: Path, fieldnames, rows, delimiter: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


def render_report(
    in_path: Path,
    out_path: Path,
    title: str,
    examples: int,
    delimiter: str,
    drug_summary_mode: str = "matched",
    reference_counts_path: Path = None,
):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            sys.executable,
            str(repo_path("scripts", "build_drug_effect_pairs_snomed_report.py")),
            "--in",
            str(in_path),
            "--out",
            str(out_path),
            "--title",
            title,
            "--examples",
            str(examples),
            "--delimiter",
            delimiter,
            "--manual-unmatched-section",
            "none",
            "--drug-summary-mode",
            drug_summary_mode,
            *(["--reference-counts", str(reference_counts_path)] if reference_counts_path else []),
        ],
        check=True,
    )


def main():
    args = parse_args()
    delimiter = args.delimiter.encode("utf-8").decode("unicode_escape")
    allowed_ingredient_ids = list(parse_ingredient_ids(args.ingredient_ids))
    if args.preset == "glp1":
        allowed_ingredient_ids.extend(load_glp1_reference_ingredient_ids(args.glp1_reference))
    allowed_ingredient_ids = tuple(dict.fromkeys(allowed_ingredient_ids))

    require_sources(
        "scripts/build_nsides_source_reports.py",
        [
            {
                "path": args.base_in,
                "label": "Combined nSIDES base pair CSV",
                "source_key": "derived_nsides_pairs",
                "flag": "--base-in",
            },
            {
                "path": args.mapped_in,
                "label": "Combined nSIDES SNOMED-mapped pair CSV",
                "source_key": "derived_nsides_pairs",
                "flag": "--mapped-in",
            },
        ],
    )

    base_fieldnames, base_rows = read_rows(args.base_in, delimiter)
    mapped_fieldnames, mapped_rows = read_rows(args.mapped_in, delimiter)
    base_rows = filter_rows(base_rows, allowed_ingredient_ids)
    mapped_rows = filter_rows(mapped_rows, allowed_ingredient_ids)
    base_rows, skipped_base_non_reaction, skipped_base_blank = sanitize_reaction_rows(base_rows)
    mapped_rows, skipped_mapped_non_reaction, skipped_mapped_blank = sanitize_reaction_rows(mapped_rows)

    onsides_base_rows = [row for row in base_rows if has_label_support(row)]
    offsides_base_rows = [row for row in base_rows if in_offsides(row)]
    onsides_mapped_rows = [row for row in mapped_rows if has_label_support(row)]
    offsides_mapped_rows = [row for row in mapped_rows if in_offsides(row)]

    write_rows(args.onsides_base_out, base_fieldnames, onsides_base_rows, delimiter)
    write_rows(args.offsides_base_out, base_fieldnames, offsides_base_rows, delimiter)
    write_rows(args.onsides_mapped_out, mapped_fieldnames, onsides_mapped_rows, delimiter)
    write_rows(args.offsides_mapped_out, mapped_fieldnames, offsides_mapped_rows, delimiter)
    if args.preset == "glp1":
        write_rows(args.glp1_onsides_mapped_out, mapped_fieldnames, onsides_mapped_rows, delimiter)
        write_rows(args.glp1_offsides_mapped_out, mapped_fieldnames, offsides_mapped_rows, delimiter)

    render_report(
        args.onsides_mapped_out,
        args.onsides_report_out,
        "MedDRA-SNOMED Mapping Summary - OnSIDES Label Evidence"
        + (" (GLP-1 only)" if args.preset == "glp1" else ""),
        args.examples,
        delimiter,
        "reactions",
        args.glp1_reference if args.preset == "glp1" else None,
    )
    render_report(
        args.offsides_mapped_out,
        args.offsides_report_out,
        "MedDRA-SNOMED Mapping Summary - OFFSIDES Reporting Signal Evidence"
        + (" (GLP-1 only)" if args.preset == "glp1" else ""),
        args.examples,
        delimiter,
        "matched",
        args.glp1_reference if args.preset == "glp1" else None,
    )

    print(f"Wrote {len(onsides_base_rows)} OnSIDES base rows to: {args.onsides_base_out}")
    print(f"Wrote {len(offsides_base_rows)} OFFSIDES base rows to: {args.offsides_base_out}")
    print(f"Wrote {len(onsides_mapped_rows)} OnSIDES mapped rows to: {args.onsides_mapped_out}")
    print(f"Wrote {len(offsides_mapped_rows)} OFFSIDES mapped rows to: {args.offsides_mapped_out}")
    print(
        "Sanitized base rows: "
        f"skipped_non_reaction={skipped_base_non_reaction}, skipped_blank_effect_name={skipped_base_blank}"
    )
    print(
        "Sanitized mapped rows: "
        f"skipped_non_reaction={skipped_mapped_non_reaction}, skipped_blank_effect_name={skipped_mapped_blank}"
    )
    print(f"Wrote OnSIDES report to: {args.onsides_report_out}")
    print(f"Wrote OFFSIDES report to: {args.offsides_report_out}")


if __name__ == "__main__":
    main()
