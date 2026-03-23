#!/usr/bin/env python3
import argparse
import csv
import sys

from _cache_utils import load_or_build_gzip_pickle
from _paths import repo_path


PREFERRED_MAPPING_COLUMN = "preferred_mapping_codes"
ANY_CODES_COLUMN = "any_codes"
LEGACY_LLM_COLUMNS = [
    "llm_suggested_snomed_code",
    "llm_suggested_snomed_string",
    "llm_suggested_snomed_confidence",
    "llm_suggested_snomed_reason",
]
MDR_PARENT_COLUMNS = [
    "mdr_parent_snomed_code",
    "mdr_parent_snomed_string",
    "mdr_parent_snomed_confidence",
    "mdr_parent_snomed_reason",
    "mdr_parent_meddra_code",
    "mdr_parent_meddra_term",
    "mdr_parent_meddra_tty",
]
ACCEPTED_REASONS = {
    "EXACT_MATCH",
    "SYNONYM_MATCH",
    "ACCEPTABLE_GENERALIZATION",
    "ACCEPTABLE_SITE_VARIANT",
}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Apply accepted manual SNOMED review updates to snomed_combined_codes.tsv."
    )
    parser.add_argument(
        "--in",
        dest="in_path",
        default=repo_path("outputs", "tables", "snomed_combined_codes.tsv"),
        help="Input TSV path",
    )
    parser.add_argument(
        "--out",
        dest="out_path",
        default=repo_path("outputs", "tables", "snomed_combined_codes.tsv"),
        help="Output TSV path",
    )
    parser.add_argument(
        "--updates",
        default=repo_path("outputs", "tables", "manual_review_updates.tsv"),
        help="Manual review update TSV",
    )
    parser.add_argument(
        "--concept",
        default=repo_path("data", "reference", "ohdsi", "CONCEPT.csv"),
        help="OHDSI CONCEPT.csv path",
    )
    parser.add_argument(
        "--concept-name-cache",
        default=repo_path("outputs", "cache", "ohdsi_snomed_name_index.pkl.gz"),
        help="Cache path for SNOMED code metadata lookup",
    )
    return parser.parse_args()


def configure_csv_limits():
    limit = sys.maxsize
    while True:
        try:
            csv.field_size_limit(limit)
            return
        except OverflowError:
            limit //= 10


def parse_concept_raw_line(line):
    line = line.rstrip("\n")
    if "\t" not in line:
        return None
    concept_id, rest = line.split("\t", 1)
    parts = rest.rsplit("\t", 8)
    if len(parts) != 9:
        return None
    return {
        "concept_id": concept_id.strip(),
        "concept_name": parts[0].strip(),
        "domain_id": parts[1].strip(),
        "vocabulary_id": parts[2].strip(),
        "concept_class_id": parts[3].strip(),
        "standard_concept": parts[4].strip(),
        "concept_code": parts[5].strip(),
        "valid_start_date": parts[6].strip(),
        "valid_end_date": parts[7].strip(),
        "invalid_reason": parts[8].strip(),
    }


def best_meta_choice(current, candidate):
    if current is None:
        return candidate
    if candidate["score"] > current["score"]:
        return candidate
    return current


def build_snomed_meta_index(concept_path):
    meta_by_code = {}
    with open(concept_path, "r", encoding="utf-8", newline="") as f:
        next(f, None)
        for line in f:
            row = parse_concept_raw_line(line)
            if row is None or row["vocabulary_id"] != "SNOMED":
                continue
            code = row["concept_code"]
            if not code:
                continue
            candidate = {
                "standard_concept": row["standard_concept"],
                "invalid_reason": row["invalid_reason"],
                "score": (
                    2 if row["standard_concept"] == "S" else 0,
                    1 if not row["invalid_reason"] else 0,
                ),
            }
            meta_by_code[code] = best_meta_choice(meta_by_code.get(code), candidate)
    return meta_by_code


def load_snomed_meta_index(concept_path, cache_path):
    payload = load_or_build_gzip_pickle(
        cache_path,
        [concept_path],
        lambda: {"meta_by_code": build_snomed_meta_index(concept_path)},
    )
    meta_by_code = payload.get("meta_by_code", {})
    if meta_by_code:
        return meta_by_code
    return build_snomed_meta_index(concept_path)


def is_allowed_snomed_code(meta):
    return bool(meta) and meta.get("standard_concept") == "S" and not meta.get("invalid_reason")


def load_manual_updates(path):
    updates = {}
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            key = ((row.get("type") or "").strip(), row.get("term") or "")
            if key in updates:
                raise SystemExit(f"Duplicate manual review update: {key}")
            updates[key] = {
                "code": (row.get("code") or "").strip(),
                "confidence": (row.get("confidence") or "").strip(),
                "reason": (row.get("reason") or "").strip(),
            }
    return updates


def parse_code_list(value):
    return {part.strip() for part in (value or "").split(",") if part.strip()}


def format_codes(codes):
    if not codes:
        return ""
    return ", ".join(sorted(codes, key=lambda code: (len(code), code)))


def apply_accepted_update(row, update, meta_by_code):
    code = update["code"]
    if not code:
        return False
    if not is_allowed_snomed_code(meta_by_code.get(code)):
        return False

    row[PREFERRED_MAPPING_COLUMN] = code
    any_codes = parse_code_list(row.get(ANY_CODES_COLUMN, ""))
    any_codes.add(code)
    row[ANY_CODES_COLUMN] = format_codes(any_codes)
    for column_name in MDR_PARENT_COLUMNS:
        if column_name in row:
            row[column_name] = ""
    return True


def drop_legacy_llm_fields(row):
    had_values = any((row.get(column) or "").strip() for column in LEGACY_LLM_COLUMNS)
    for column in LEGACY_LLM_COLUMNS:
        row.pop(column, None)
    return had_values


def main():
    args = parse_args()
    configure_csv_limits()
    updates = load_manual_updates(args.updates)
    meta_by_code = load_snomed_meta_index(args.concept, args.concept_name_cache)

    with open(args.in_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        rows = list(reader)
        fieldnames = list(reader.fieldnames or [])

    if not rows:
        raise SystemExit("Input TSV is empty.")

    fieldnames = [name for name in fieldnames if name not in LEGACY_LLM_COLUMNS]
    for required_column in (PREFERRED_MAPPING_COLUMN, ANY_CODES_COLUMN):
        if required_column not in fieldnames:
            fieldnames.append(required_column)

    applied = 0
    invalid_codes = 0
    removed_legacy_rows = 0
    for row in rows:
        if drop_legacy_llm_fields(row):
            removed_legacy_rows += 1

        key = ((row.get("type") or "").strip(), row.get("term") or "")
        update = updates.get(key)
        if update is None or update["reason"] not in ACCEPTED_REASONS:
            continue
        if apply_accepted_update(row, update, meta_by_code):
            applied += 1
        else:
            invalid_codes += 1

    with open(args.out_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)

    print(f"Applied {applied} accepted manual review mappings to {args.out_path}.")
    print(f"Removed legacy llm_suggested data from {removed_legacy_rows} rows.")
    print(f"Skipped {invalid_codes} accepted manual updates with non-standard or missing SNOMED codes.")


if __name__ == "__main__":
    main()
