#!/usr/bin/env python3
"""Reattach stable mappings after correcting FAERS MedDRA code/name identity.

The expensive FAERS count rebuild and the terminology mapper are intentionally
separate here. Exact MedDRA code/name concepts keep their prior mapping
evidence; recoded/new concepts are left for the focused UMLS repair step.
OHDSI-only evidence is never retained as mapping authority.
"""

import argparse
import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from _paths import default_mrconso_path


SNOMED_CODE_NAME_COLUMNS = (
    ("string_codes", "string_strings"),
    ("cui_codes", "cui_strings"),
    ("meddra_map_codes", "meddra_map_strings"),
    ("snomed_map_codes", "snomed_map_strings"),
    ("mondo_codes", "mondo_strings"),
    ("umls_api_codes", "umls_api_strings"),
    ("pubmedbert_codes", "pubmedbert_strings"),
    ("snomed_broader_codes", "snomed_broader_strings"),
    ("snomed_broader_child_codes", "snomed_broader_child_strings"),
    ("mdr_parent_snomed_code", "mdr_parent_snomed_string"),
)

AUTOMATIC_SUPPORT_COLUMNS = (
    ("string_codes", "UMLS/String text match"),
    ("cui_codes", "UMLS CUI synonymy"),
    ("meddra_map_codes", "MedDRA-to-SNOMED map"),
    ("snomed_map_codes", "SNOMED-to-MedDRA map"),
    ("mondo_codes", "MONDO exact xref"),
    ("umls_api_codes", "Local UMLS search"),
    ("pubmedbert_codes", "PubMedBERT disambiguation"),
)


def normalize_term(value):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).split())


def split_codes(value):
    return {
        part.strip()
        for part in re.split(r"\s*[,|]\s*", (value or "").strip())
        if part.strip()
    }


def format_codes(codes):
    return ", ".join(sorted(set(codes), key=lambda code: (len(code), code)))


def format_names(codes, names_by_code, fallback_names=None):
    fallback_names = fallback_names or {}
    return ", ".join(
        names_by_code.get(code) or fallback_names.get(code) or code
        for code in sorted(set(codes), key=lambda value: (len(value), value))
    )


def code_name_fallbacks(codes_value, names_value):
    codes = sorted(split_codes(codes_value), key=lambda value: (len(value), value))
    names = [part.strip() for part in re.split(r"\s*[,|]\s*", names_value or "") if part.strip()]
    return {code: name for code, name in zip(codes, names)}


def read_csv(path):
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def configure_csv_limit():
    limit = sys.maxsize
    while True:
        try:
            csv.field_size_limit(limit)
            return
        except OverflowError:
            limit //= 10


def load_active_snomed_names(mrconso_path, target_codes):
    configure_csv_limit()
    target_codes = set(target_codes)
    ranked = {}
    with Path(mrconso_path).open("r", encoding="latin-1", errors="replace", newline="") as handle:
        reader = csv.reader(handle, delimiter="|")
        for row in reader:
            if (
                len(row) < 17
                or row[1] != "ENG"
                or row[11] != "SNOMEDCT_US"
                or row[16] != "N"
                or row[13] not in target_codes
            ):
                continue
            code, name = row[13].strip(), row[14].strip()
            rank = (
                0 if row[6] == "Y" else 1,
                {"PT": 0, "FN": 1, "SY": 2, "SYGB": 3}.get(row[12], 4),
                len(name),
                name,
            )
            if name and (code not in ranked or rank < ranked[code][0]):
                ranked[code] = (rank, name)
    return {code: value[1] for code, value in ranked.items()}


def mapping_template_by_concept(existing_rows, base_columns, output_columns):
    mapping_columns = [column for column in output_columns if column not in base_columns]
    signatures = defaultdict(Counter)
    for row in existing_rows:
        key = (
            (row.get("effect_meddra_id") or "").strip(),
            normalize_term(row.get("effect_name")),
        )
        signature = tuple((row.get(column) or "") for column in mapping_columns)
        signatures[key][signature] += 1

    templates = {}
    for key, counts in signatures.items():
        signature = sorted(counts, key=lambda value: (-counts[value], value))[0]
        templates[key] = dict(zip(mapping_columns, signature))
    return templates, mapping_columns


def clear_mapping(row, reason):
    row["preferred_mapping_codes"] = ""
    row["preferred_mapping_strings"] = ""
    row["meddra_snomed_mapping_confidence"] = "none"
    row["meddra_snomed_mapping_confidence_score"] = "0.00"
    row["meddra_snomed_mapping_quality_rating"] = "0"
    row["meddra_snomed_mapping_confidence_basis"] = reason
    row["mapping_decision"] = "no_retained_snomed_map"
    row["mapping_target_vocab"] = ""


def sanitize_mapping(row, active_names):
    active_codes = set(active_names)
    decision = (row.get("mapping_decision") or "").strip()
    manual_disposition = decision == "accepted_manual_review" or decision.startswith("manual_review_")

    # OHDSI may remain an implementation cache, but it is not terminology
    # authority for this report and must not drive report mappings or counts.
    row["ohdsi_codes"] = ""
    row["ohdsi_strings"] = ""

    for code_column, name_column in SNOMED_CODE_NAME_COLUMNS:
        codes = split_codes(row.get(code_column)) & active_codes
        row[code_column] = format_codes(codes)
        row[name_column] = format_names(codes, active_names)

    preferred = split_codes(row.get("preferred_mapping_codes"))
    preferred_fallbacks = code_name_fallbacks(
        row.get("preferred_mapping_codes"),
        row.get("preferred_mapping_strings"),
    )
    if decision == "accepted_manual_review":
        # A reviewer-entered post-release SNOMED code is allowed to remain.
        row["preferred_mapping_codes"] = format_codes(preferred)
        row["preferred_mapping_strings"] = format_names(
            preferred,
            active_names,
            fallback_names=preferred_fallbacks,
        )
    elif manual_disposition:
        row["preferred_mapping_codes"] = ""
        row["preferred_mapping_strings"] = ""
    else:
        supported = set()
        support_labels = []
        for column, label in AUTOMATIC_SUPPORT_COLUMNS:
            source_codes = split_codes(row.get(column))
            overlap = preferred & source_codes & active_codes
            if overlap:
                supported.update(overlap)
                support_labels.append(label)
        preferred &= supported
        if not preferred:
            clear_mapping(
                row,
                "No active UMLS 2026AA SNOMED mapping remained after excluding OHDSI-only evidence",
            )
        else:
            row["preferred_mapping_codes"] = format_codes(preferred)
            row["preferred_mapping_strings"] = format_names(preferred, active_names)
            row["meddra_snomed_mapping_confidence_basis"] = (
                f"UMLS 2026AA active-code validation; {len(set(support_labels))} non-OHDSI supporting source signals"
            )

    any_codes = set()
    for column, _name_column in SNOMED_CODE_NAME_COLUMNS:
        any_codes.update(split_codes(row.get(column)))
    any_codes.update(split_codes(row.get("preferred_mapping_codes")))
    row["any_codes"] = format_codes(any_codes)
    row["any_strings"] = format_names(
        any_codes,
        active_names,
        fallback_names=preferred_fallbacks,
    )


def reconcile_rows(base_rows, existing_rows, base_columns, output_columns, active_names):
    templates, mapping_columns = mapping_template_by_concept(
        existing_rows,
        set(base_columns),
        output_columns,
    )
    reconciled = []
    copied = 0
    reset = 0
    for base in base_rows:
        row = {column: "" for column in output_columns}
        row.update({column: base.get(column, "") for column in base_columns})
        key = (
            (base.get("effect_meddra_id") or "").strip(),
            normalize_term(base.get("effect_name")),
        )
        template = templates.get(key)
        if template is None:
            for column in mapping_columns:
                row[column] = ""
            clear_mapping(row, "MedDRA code/name corrected; pending focused UMLS mapping repair")
            reset += 1
        else:
            row.update(template)
            copied += 1
        sanitize_mapping(row, active_names)
        reconciled.append(row)
    return reconciled, copied, reset


def candidate_snomed_codes(rows):
    columns = [column for pair in SNOMED_CODE_NAME_COLUMNS for column in pair[:1]]
    columns.extend(("preferred_mapping_codes", "ohdsi_codes", "any_codes"))
    codes = set()
    for row in rows:
        for column in columns:
            codes.update(split_codes(row.get(column)))
    return codes


def main():
    parser = argparse.ArgumentParser(
        description="Reattach unchanged mappings after a corrected FAERS MedDRA/count rebuild."
    )
    parser.add_argument("--base-input", required=True)
    parser.add_argument("--existing-mapped", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--mrconso", default=str(default_mrconso_path()))
    args = parser.parse_args()

    base_columns, base_rows = read_csv(args.base_input)
    output_columns, existing_rows = read_csv(args.existing_mapped)
    missing = [column for column in base_columns if column not in output_columns]
    if missing:
        raise SystemExit(f"Mapped output schema is missing base columns: {', '.join(missing)}")

    active_names = load_active_snomed_names(
        args.mrconso,
        candidate_snomed_codes(existing_rows),
    )
    rows, copied, reset = reconcile_rows(
        base_rows,
        existing_rows,
        base_columns,
        output_columns,
        active_names,
    )

    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=output_columns)
        writer.writeheader()
        writer.writerows(rows)
    print(
        f"Reconciled {len(rows)} rows: exact MedDRA code/name templates={copied}, "
        f"reset for focused UMLS repair={reset}; wrote {output}."
    )


if __name__ == "__main__":
    main()
