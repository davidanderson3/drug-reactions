#!/usr/bin/env python3
import argparse
import csv
from pathlib import Path


def parse_args():
    parser = argparse.ArgumentParser(
        description="Filter a mapped FAERS table down to rows with a minimum case count."
    )
    parser.add_argument("--in", dest="in_path", required=True, help="Input mapped CSV path")
    parser.add_argument("--out", dest="out_path", required=True, help="Filtered output CSV path")
    parser.add_argument(
        "--min-case-count",
        type=int,
        default=5,
        help="Minimum faers_case_count required to keep a row.",
    )
    parser.add_argument(
        "--case-count-column",
        default="faers_case_count",
        help="Column containing the case count used for filtering.",
    )
    return parser.parse_args()


def parse_case_count(value):
    try:
        return int(float((value or "").strip() or 0))
    except ValueError:
        return 0


def main():
    args = parse_args()
    in_path = Path(args.in_path)
    out_path = Path(args.out_path)

    with in_path.open("r", encoding="utf-8", newline="") as f_in:
        reader = csv.DictReader(f_in)
        fieldnames = reader.fieldnames or []
        rows = [
            row
            for row in reader
            if parse_case_count(row.get(args.case_count_column)) >= int(args.min_case_count)
        ]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as f_out:
        writer = csv.DictWriter(f_out, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(
        f"Wrote {len(rows)} rows to {out_path} "
        f"with {args.case_count_column}>={int(args.min_case_count)}"
    )


if __name__ == "__main__":
    main()
