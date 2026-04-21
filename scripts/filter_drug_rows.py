#!/usr/bin/env python3
import argparse
import csv
import re
import sys
from pathlib import Path


def parse_args():
    parser = argparse.ArgumentParser(
        description="Filter a drug/effect table down to a target drug list."
    )
    parser.add_argument("--input", required=True, help="Input CSV/TSV path")
    parser.add_argument("--output", required=True, help="Filtered output CSV/TSV path")
    parser.add_argument("--targets", required=True, help="Target drug list CSV path")
    parser.add_argument("--id-column", required=True, help="Input table RxCUI/id column")
    parser.add_argument("--name-column", required=True, help="Input table drug-name column")
    parser.add_argument(
        "--targets-id-column",
        default="RxCUI",
        help="Target list RxCUI column name",
    )
    parser.add_argument(
        "--targets-name-column",
        default="Drug",
        help="Target list drug-name column name",
    )
    parser.add_argument(
        "--input-delimiter",
        default=",",
        help="Input delimiter. Use '\\t' for TSV input.",
    )
    parser.add_argument(
        "--output-delimiter",
        default=",",
        help="Output delimiter. Use '\\t' for TSV output.",
    )
    parser.add_argument(
        "--expand-targets",
        action="store_true",
        help="Resolve the target drug list through the shared drug-matching logic and include expanded ingredient IDs.",
    )
    parser.add_argument(
        "--ingredient-vocab",
        help="Ingredient vocabulary CSV used with --expand-targets.",
    )
    parser.add_argument(
        "--ingredient-to-product",
        help="Ingredient-to-product CSV used with --expand-targets.",
    )
    parser.add_argument(
        "--product-vocab",
        help="Product vocabulary CSV used with --expand-targets.",
    )
    return parser.parse_args()


def decode_delimiter(value: str) -> str:
    return value.encode("utf-8").decode("unicode_escape")


def normalize_name(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def normalize_id(value: str) -> str:
    value = (value or "").strip()
    return value if value.isdigit() else ""


def expanded_target_ids(args) -> set[str]:
    if not args.expand_targets:
        return set()

    if not args.ingredient_vocab or not args.ingredient_to_product or not args.product_vocab:
        raise SystemExit(
            "--expand-targets requires --ingredient-vocab, --ingredient-to-product, and --product-vocab."
        )

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _drug_matching import resolve_drug_list_to_ingredients

    resolution = resolve_drug_list_to_ingredients(
        args.targets,
        args.ingredient_vocab,
        args.ingredient_to_product,
        args.product_vocab,
        rxcui_column=args.targets_id_column,
        label_column=args.targets_name_column,
    )
    return set(resolution["selected_ingredient_ids"])


def main():
    args = parse_args()
    in_path = Path(args.input)
    out_path = Path(args.output)
    targets_path = Path(args.targets)
    input_delimiter = decode_delimiter(args.input_delimiter)
    output_delimiter = decode_delimiter(args.output_delimiter)

    with targets_path.open("r", encoding="utf-8-sig", newline="") as f:
        target_reader = csv.DictReader(f)
        target_rows = list(target_reader)

    target_ids = set()
    target_names = set()
    target_labels = {}
    for row in target_rows:
        target_name = normalize_name(row.get(args.targets_name_column, ""))
        target_id = normalize_id(row.get(args.targets_id_column, ""))
        if target_name:
            target_names.add(target_name)
            target_labels[target_name] = row.get(args.targets_name_column, "").strip()
        if target_id:
            target_ids.add(target_id)
            target_labels[target_id] = row.get(args.targets_name_column, "").strip()

    target_ids.update(expanded_target_ids(args))

    with in_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=input_delimiter)
        fieldnames = reader.fieldnames or []
        rows = list(reader)

    filtered_rows = []
    matched_target_keys = set()
    for row in rows:
        row_id = normalize_id(row.get(args.id_column, ""))
        row_name = normalize_name(row.get(args.name_column, ""))
        if row_id and row_id in target_ids:
            filtered_rows.append(row)
            matched_target_keys.add(row_id)
            if row_name in target_names:
                matched_target_keys.add(row_name)
            continue
        if row_name and row_name in target_names:
            filtered_rows.append(row)
            matched_target_keys.add(row_name)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=output_delimiter)
        writer.writeheader()
        writer.writerows(filtered_rows)

    matched_labels = sorted({target_labels[key] for key in matched_target_keys if key in target_labels})
    unmatched_labels = sorted(
        {
            row.get(args.targets_name_column, "").strip()
            for row in target_rows
            if normalize_id(row.get(args.targets_id_column, "")) not in matched_target_keys
            and normalize_name(row.get(args.targets_name_column, "")) not in matched_target_keys
        }
    )

    print(f"Wrote {len(filtered_rows)} rows to: {out_path}")
    print(f"Matched targets ({len(matched_labels)}): {', '.join(matched_labels) if matched_labels else '(none)'}")
    print(f"Unmatched targets ({len(unmatched_labels)}): {', '.join(unmatched_labels) if unmatched_labels else '(none)'}")


if __name__ == "__main__":
    main()
