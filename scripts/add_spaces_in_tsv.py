#!/usr/bin/env python3
import argparse
import csv

from _paths import repo_path


def add_spaces(value):
    parts = [part.strip() for part in value.split(",")]
    parts = [part for part in parts if part]
    return ", ".join(parts)


def main():
    parser = argparse.ArgumentParser(
        description="Add spaces after commas in specified TSV columns."
    )
    parser.add_argument(
        "--in",
        dest="in_path",
        default=repo_path("outputs", "tables", "snomed_combined_codes.tsv"),
        help="Input TSV path",
    )
    parser.add_argument(
        "--out",
        default=repo_path("outputs", "tables", "snomed_combined_codes_spaced.tsv"),
        help="Output TSV path",
    )
    parser.add_argument(
        "--columns",
        default="string_codes,cui_codes,meddra_map_codes,snomed_map_codes,ohdsi_codes,preferred_mapping_codes,any_codes",
        help="Comma-separated column names to normalize",
    )
    args = parser.parse_args()

    columns = [name.strip() for name in args.columns.split(",") if name.strip()]
    with open(args.in_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f, delimiter="\t")
        rows = list(reader)

    if not rows:
        raise SystemExit("Input TSV is empty.")

    header = rows[0]
    col_indices = [header.index(name) for name in columns if name in header]

    with open(args.out, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow(header)
        for row in rows[1:]:
            for idx in col_indices:
                if idx < len(row):
                    row[idx] = add_spaces(row[idx])
            writer.writerow(row)


if __name__ == "__main__":
    main()
