#!/usr/bin/env python3
"""Semantic release gate for manager-facing FAERS mapping artifacts."""

import argparse
import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from _faers_manual_review import (
    DEFAULT_MANUAL_REVIEW_OVERRIDES,
    DEFAULT_MANUAL_WORKBOOK,
    build_manual_review_map,
)
from _paths import default_mrconso_path, repo_path


DEFAULT_MAPPED = repo_path(
    "outputs", "tables", "faers_glp1_2018q1_2026q1_report_mapped.csv"
)

FORBIDDEN_MAPPINGS = {
    ("10076309", "116224001"): "Product use issue cannot map to Complication of procedure",
    ("10069327", "116224001"): "Product quality issue cannot map to Complication of procedure",
    ("10061225", "128605003"): "Limb injury cannot map to Disorder of limb",
    ("10024574", "442756004"): "Lipase increased must not use a generic measurement target",
    ("10036590", "395507008"): "Premature baby target is suppressed in UMLS 2026AA",
}


def normalize(value):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).split())


def split_codes(value):
    return {
        part.strip()
        for part in re.split(r"\s*[,|]\s*", (value or "").strip())
        if part.strip()
    }


def has_manual_disposition(row):
    decision = (row.get("mapping_decision") or "").strip()
    return decision == "accepted_manual_review" or decision.startswith("manual_review_")


def read_rows(path):
    path = Path(path)
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle, delimiter=delimiter))


def scan_umls(mrconso_path, meddra_codes, snomed_codes):
    meddra_names = defaultdict(set)
    active_snomed_names = defaultdict(set)
    with Path(mrconso_path).open("r", encoding="latin-1", errors="replace") as handle:
        for line in handle:
            fields = line.rstrip("\n").split("|")
            if len(fields) < 17 or fields[1] != "ENG" or fields[16] != "N":
                continue
            if fields[11] == "MDR" and fields[13] in meddra_codes:
                meddra_names[fields[13]].add(normalize(fields[14]))
            elif fields[11] == "SNOMEDCT_US" and fields[13] in snomed_codes:
                active_snomed_names[fields[13]].add(fields[14].strip())
    return meddra_names, active_snomed_names


def audit_manual_identity(manual_map, meddra_names):
    errors = []
    for code, review in sorted(manual_map.items()):
        review_names = {
            normalize(part)
            for part in (review.get("meddra_name") or "").split("|")
            if normalize(part)
        }
        if review_names and not (review_names & set(meddra_names.get(code, set()))):
            errors.append(
                f"manual review MedDRA code/name mismatch: {code} {review.get('meddra_name', '')}"
            )
    return errors


def audit_rows(rows, meddra_names, active_snomed_names, manual_map=None):
    manual_map = manual_map or {}
    errors = []
    warnings = []

    duplicate_keys = Counter(
        (
            (row.get("ingredient_id") or row.get("rxcui") or "").strip(),
            normalize(row.get("effect_name")),
        )
        for row in rows
    )
    duplicate_excess = sum(value - 1 for value in duplicate_keys.values() if value > 1)
    if duplicate_excess:
        errors.append(f"duplicate ingredient/reaction-label rows: {duplicate_excess}")

    names_by_meddra_code = defaultdict(set)
    for row in rows:
        meddra_code = (row.get("effect_meddra_id") or "").strip()
        effect_name = (row.get("effect_name") or "").strip()
        if meddra_code and effect_name:
            names_by_meddra_code[meddra_code].add(effect_name)
    for meddra_code, effect_names in sorted(names_by_meddra_code.items()):
        if len(effect_names) > 1:
            errors.append(
                f"multiple effect names for MedDRA code {meddra_code}: "
                + " | ".join(sorted(effect_names))
            )

    seen_concepts = set()
    manual_missing_umls = set()
    for row in rows:
        meddra_code = (row.get("effect_meddra_id") or "").strip()
        effect_name = (row.get("effect_name") or "").strip()
        concept_key = (meddra_code, normalize(effect_name))
        if concept_key not in seen_concepts:
            seen_concepts.add(concept_key)
            if normalize(effect_name) not in meddra_names.get(meddra_code, set()):
                errors.append(f"MedDRA code/name mismatch: {meddra_code} {effect_name}")

        preferred = split_codes(row.get("preferred_mapping_codes"))
        decision = (row.get("mapping_decision") or "").strip()
        if (row.get("ohdsi_codes") or "").strip():
            errors.append(f"OHDSI evidence remains in manager mapped output: {meddra_code}")
        preferred_strings = (row.get("preferred_mapping_strings") or "").strip()
        if preferred_strings and all(part.strip().isdigit() for part in preferred_strings.split(",")):
            errors.append(f"numeric-only preferred SNOMED name: {meddra_code} {preferred_strings}")

        for code in preferred:
            if code not in active_snomed_names:
                if decision == "accepted_manual_review":
                    manual_missing_umls.add(code)
                else:
                    errors.append(f"automatic target absent from active UMLS SNOMED: {meddra_code}->{code}")
            forbidden = FORBIDDEN_MAPPINGS.get((meddra_code, code))
            if forbidden:
                errors.append(forbidden)

        normalized_target = normalize(preferred_strings)
        normalized_effect = normalize(effect_name)
        if (
            preferred
            and ("metast" in normalized_effect or "stage iv" in normalized_effect)
            and "primary malignant" in normalized_target
        ):
            errors.append(
                f"qualified/metastatic malignancy mapped to primary malignancy: {meddra_code} {effect_name}"
            )

        review = manual_map.get(meddra_code)
        if review:
            target_vocab = (review.get("manual_target_vocab") or "SNOMEDCT").strip() or "SNOMEDCT"
            target_code = (review.get("manual_target_code") or "").strip()
            if target_vocab == "SNOMEDCT" and target_code:
                if decision != "accepted_manual_review" or preferred != {target_code}:
                    errors.append(f"latest manual SNOMED decision not applied: {meddra_code}->{target_code}")
            elif preferred or not decision.startswith("manual_review_"):
                errors.append(f"latest manual no-map/wrong-vocabulary decision not applied: {meddra_code}")

    if manual_missing_umls:
        warnings.append(
            "reviewed post-release SNOMED codes absent from UMLS 2026AA: "
            + ", ".join(sorted(manual_missing_umls, key=lambda value: (len(value), value)))
        )
    return errors, warnings, {
        "rows": len(rows),
        "meddra_codes": len({(row.get("effect_meddra_id") or "").strip() for row in rows}),
        "preferred_rows": sum(bool((row.get("preferred_mapping_codes") or "").strip()) for row in rows),
        "unmatched_rows": sum(
            not (row.get("preferred_mapping_codes") or "").strip() and not has_manual_disposition(row)
            for row in rows
        ),
        "manual_accepted_rows": sum(
            (row.get("mapping_decision") or "").strip() == "accepted_manual_review"
            for row in rows
        ),
        "manual_post_release_codes": len(manual_missing_umls),
    }


def main():
    parser = argparse.ArgumentParser(description="Audit a manager-facing FAERS mapped output against UMLS.")
    parser.add_argument("--mapped", default=DEFAULT_MAPPED)
    parser.add_argument("--mrconso", default=str(default_mrconso_path()))
    parser.add_argument("--manual-mapping-xlsx", default=DEFAULT_MANUAL_WORKBOOK)
    parser.add_argument("--manual-review-overrides", default=DEFAULT_MANUAL_REVIEW_OVERRIDES)
    args = parser.parse_args()

    rows = read_rows(args.mapped)
    manual_map = build_manual_review_map(
        args.manual_mapping_xlsx,
        args.manual_review_overrides,
    )
    meddra_codes = {
        (row.get("effect_meddra_id") or "").strip() for row in rows
    } | set(manual_map)
    snomed_codes = set().union(
        *(split_codes(row.get("preferred_mapping_codes")) for row in rows)
    )
    meddra_names, active_snomed_names = scan_umls(
        args.mrconso,
        meddra_codes,
        snomed_codes,
    )
    errors = audit_manual_identity(manual_map, meddra_names)
    row_errors, warnings, metrics = audit_rows(
        rows,
        meddra_names,
        active_snomed_names,
        manual_map,
    )
    errors.extend(row_errors)
    print(" ".join(f"{key}={value}" for key, value in metrics.items()))
    for warning in warnings:
        print(f"WARNING: {warning}")
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
    print("Semantic UMLS release audit passed.")


if __name__ == "__main__":
    main()
