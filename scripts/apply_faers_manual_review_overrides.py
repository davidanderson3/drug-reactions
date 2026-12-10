#!/usr/bin/env python3
import argparse
import csv
import sys
from pathlib import Path

from _faers_manual_review import (
    DEFAULT_MANUAL_REVIEW_CACHE,
    DEFAULT_MANUAL_REVIEW_OVERRIDES,
    DEFAULT_MANUAL_WORKBOOK,
    load_manual_review_map_cached,
)
from _paths import default_mrconso_path


FALLBACK_COLUMNS = (
    "snomed_broader_codes",
    "snomed_broader_strings",
    "snomed_broader_confidence",
    "snomed_broader_reason",
    "snomed_broader_child_codes",
    "snomed_broader_child_strings",
    "mdr_parent_snomed_code",
    "mdr_parent_snomed_string",
    "mdr_parent_snomed_confidence",
    "mdr_parent_snomed_reason",
    "mdr_parent_meddra_code",
    "mdr_parent_meddra_term",
    "mdr_parent_meddra_tty",
)


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Apply unresolved reviewed FAERS MedDRA-to-SNOMED decisions to an existing mapped CSV "
            "without rebuilding unrelated automatic mappings."
        )
    )
    parser.add_argument("--in", dest="in_path", required=True, help="Existing mapped CSV")
    parser.add_argument("--out", dest="out_path", required=True, help="Updated mapped CSV")
    parser.add_argument("--mrconso", default=str(default_mrconso_path()), help="UMLS MRCONSO.RRF")
    parser.add_argument("--manual-mapping-xlsx", default=DEFAULT_MANUAL_WORKBOOK)
    parser.add_argument("--manual-review-overrides", default=DEFAULT_MANUAL_REVIEW_OVERRIDES)
    parser.add_argument("--manual-review-cache", default=DEFAULT_MANUAL_REVIEW_CACHE)
    return parser.parse_args()


def active_umls_snomed_codes(mrconso_path, target_codes):
    field_limit = sys.maxsize
    while True:
        try:
            csv.field_size_limit(field_limit)
            break
        except OverflowError:
            field_limit //= 10
    target_codes = {str(code).strip() for code in target_codes if str(code).strip()}
    found = set()
    if not target_codes:
        return found
    with Path(mrconso_path).open("r", encoding="latin-1", errors="replace", newline="") as handle:
        reader = csv.reader(handle, delimiter="|")
        for row in reader:
            if len(row) < 17 or row[11] != "SNOMEDCT_US" or row[16] != "N":
                continue
            matched = target_codes.intersection((row[9].strip(), row[13].strip()))
            found.update(matched)
            if found == target_codes:
                break
    return found


def split_pipe(value):
    return [part.strip() for part in (value or "").split("|") if part.strip()]


def append_unique_pipe(value, item):
    values = split_pipe(value)
    if item and item not in values:
        values.append(item)
    return " | ".join(values)


def remove_pipe_value(value, item):
    return " | ".join(part for part in split_pipe(value) if part != item)


def append_unique_comma(value, item):
    existing = (value or "").strip()
    if not existing:
        return item
    if item and item not in existing:
        return f"{existing}, {item}"
    return existing


def parse_codes(value):
    return {part.strip() for part in (value or "").split(",") if part.strip()}


def format_codes(codes):
    return ", ".join(sorted(codes, key=lambda code: (len(code), code)))


def apply_manual_review_to_row(row, review, active_snomed_codes):
    target_vocab = (review.get("manual_target_vocab") or "SNOMEDCT").strip() or "SNOMEDCT"
    target_code = (review.get("manual_target_code") or "").strip()
    target_name = (review.get("manual_target_name") or target_code).strip() or target_code

    # The latest manual decision is authoritative even when the row was
    # already marked as manually reviewed. This is important when a reviewer
    # changes a target or explicitly records No Map/wrong vocabulary.
    if target_vocab != "SNOMEDCT" or not target_code:
        row["preferred_mapping_codes"] = ""
        row["preferred_mapping_strings"] = ""
        row["meddra_snomed_mapping_confidence"] = "none"
        row["meddra_snomed_mapping_confidence_score"] = "0.00"
        row["meddra_snomed_mapping_quality_rating"] = "0"
        row["meddra_snomed_mapping_confidence_basis"] = "Manual review disposition; no SNOMED mapping retained"
        row["mapping_decision"] = (
            "manual_review_wrong_vocabulary"
            if target_vocab != "SNOMEDCT"
            else "manual_review_no_map"
        )
        row["mapping_target_vocab"] = target_vocab
        row["mapping_review_equivalency"] = review.get("manual_review_equivalency", "")
        row["mapping_review_comment"] = review.get("manual_review_comment", "")
        row["mapping_review_automap_issue"] = review.get("manual_review_automap_issue", "")
        row["mapping_guardrail_flags"] = remove_pipe_value(
            row.get("mapping_guardrail_flags"),
            "manual_review_target_not_in_umls",
        )
        for column in FALLBACK_COLUMNS:
            if column in row:
                row[column] = ""
        return True

    row["preferred_mapping_codes"] = target_code
    row["preferred_mapping_strings"] = target_name
    row["meddra_snomed_mapping_confidence"] = "high"
    row["meddra_snomed_mapping_confidence_score"] = "0.97"
    row["meddra_snomed_mapping_quality_rating"] = "10"
    row["meddra_snomed_mapping_confidence_basis"] = (
        "Manual review override; single preferred code retained"
    )
    row["mapping_decision"] = "accepted_manual_review"
    row["mapping_target_vocab"] = "SNOMEDCT"
    row["mapping_review_equivalency"] = review.get("manual_review_equivalency", "")
    row["mapping_review_comment"] = review.get("manual_review_comment", "")
    row["mapping_review_automap_issue"] = review.get("manual_review_automap_issue", "")
    if target_code not in active_snomed_codes:
        row["mapping_guardrail_flags"] = append_unique_pipe(
            row.get("mapping_guardrail_flags"),
            "manual_review_target_not_in_umls",
        )
    else:
        row["mapping_guardrail_flags"] = remove_pipe_value(
            row.get("mapping_guardrail_flags"),
            "manual_review_target_not_in_umls",
        )

    any_codes = parse_codes(row.get("any_codes"))
    any_codes.add(target_code)
    row["any_codes"] = format_codes(any_codes)
    row["any_strings"] = append_unique_comma(row.get("any_strings"), target_name)
    for column in FALLBACK_COLUMNS:
        if column in row:
            row[column] = ""
    return True


def main():
    args = parse_args()
    manual_map = load_manual_review_map_cached(
        args.manual_review_cache,
        args.manual_mapping_xlsx,
        args.manual_review_overrides,
    )
    target_codes = {
        review.get("manual_target_code", "")
        for review in manual_map.values()
        if (review.get("manual_target_vocab") or "SNOMEDCT").strip() == "SNOMEDCT"
    }
    active_codes = active_umls_snomed_codes(args.mrconso, target_codes)

    with Path(args.in_path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)

    updated_rows = 0
    updated_codes = set()
    for row in rows:
        meddra_code = (row.get("effect_meddra_id") or "").strip()
        review = manual_map.get(meddra_code)
        if review and apply_manual_review_to_row(row, review, active_codes):
            updated_rows += 1
            updated_codes.add(meddra_code)

    out_path = Path(args.out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(
        f"Applied current manual reviews to {updated_rows} rows across "
        f"{len(updated_codes)} MedDRA concepts; wrote {out_path}."
    )


if __name__ == "__main__":
    main()
