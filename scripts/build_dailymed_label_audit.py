#!/usr/bin/env python3

import argparse
import csv
import re
from collections import defaultdict
from pathlib import Path

from _paths import repo_path
from build_dailymed_label_concepts_cache import (
    build_label_display_name,
    extract_clinical_pharmacology_terms,
    extract_overdosage_terms,
    extract_patient_counseling_terms,
    extract_use_in_specific_populations_terms,
    load_reference_products,
    normalize_heading_term,
    split_warning_terms,
)


SECTION_SCOPE = {"1", "4", "5", "6", "7", "8", "10", "12", "17"}
PASS1_CURRENT_SECTIONS = {"1", "4", "6", "7", "8", "10", "12", "17"}
PASS2_CURRENT_SECTIONS = {"1", "4", "6", "7"}
GENERIC_SECTION7_TITLES = {
    "drug interactions",
    "generic section",
}
PASS_BUCKET_BY_SECTION = {
    "5": "Warnings and precautions",
    "8": "Use in specific populations",
    "10": "Overdosage effects",
    "12": "Clinical pharmacology",
    "17": "Patient counseling",
}
PASS_TYPE_BY_SECTION = {
    "5": "warning_precaution",
    "8": "use_in_specific_populations",
    "10": "overdosage",
    "12": "clinical_pharmacology",
    "17": "patient_counseling",
}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Build multi-pass audit artifacts for clinically relevant DailyMed label concepts."
    )
    parser.add_argument(
        "--reference",
        type=Path,
        default=repo_path("data", "reference", "glp1_target_drugs.csv"),
        help="Reference CSV with label metadata.",
    )
    parser.add_argument(
        "--full-labels",
        type=Path,
        default=repo_path("outputs", "cache", "dailymed_full_label_sections.csv"),
        help="Full-label section cache CSV.",
    )
    parser.add_argument(
        "--concepts",
        type=Path,
        default=repo_path("outputs", "cache", "dailymed_label_concepts.csv"),
        help="Unified concept CSV.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=repo_path("outputs", "reviews"),
        help="Output directory for audit artifacts.",
    )
    return parser.parse_args()


def normalize_text(value):
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def load_csv(path):
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def section_rows_by_label(full_label_rows):
    grouped = defaultdict(list)
    for row in full_label_rows:
        if row.get("section_number") not in SECTION_SCOPE:
            continue
        grouped[(row.get("ingredient_id") or "", row.get("set_id") or "")].append(row)
    return grouped


def current_rows_by_label(concept_rows):
    grouped = defaultdict(list)
    for row in concept_rows:
        if row.get("section_number") not in SECTION_SCOPE:
            continue
        grouped[(row.get("ingredient_id") or "", row.get("set_id") or "")].append(row)
    return grouped


def audit_row(
    reference_entry,
    ingredient_id,
    ingredient_name,
    set_id,
    section_number,
    section_title,
    concept_type,
    concept_bucket,
    concept_term,
    source,
    source_subsection_title="",
    note="",
):
    return {
        "ingredient_id": ingredient_id,
        "ingredient_name": ingredient_name,
        "set_id": set_id,
        "label_display_name": build_label_display_name(reference_entry, reference_entry.get("title") or ""),
        "label_title": reference_entry.get("title") or "",
        "section_number": section_number,
        "section_title": section_title,
        "concept_type": concept_type,
        "concept_bucket": concept_bucket,
        "concept_term": concept_term,
        "source": source,
        "source_subsection_title": source_subsection_title,
        "note": note,
    }


def current_audit_rows(reference_products, concept_rows, allowed_sections):
    rows = []
    for row in concept_rows:
        if row.get("section_number") not in allowed_sections:
            continue
        key = ((row.get("ingredient_id") or "").strip(), (row.get("set_id") or "").strip())
        reference_entry = reference_products.get(key, {})
        rows.append(
            audit_row(
                reference_entry,
                row.get("ingredient_id") or "",
                row.get("ingredient_name") or "",
                row.get("set_id") or "",
                row.get("section_number") or "",
                row.get("section_title") or "",
                row.get("concept_type") or "",
                row.get("concept_bucket") or "",
                row.get("concept_term") or "",
                "current_output",
                row.get("source_subsection_title") or "",
                row.get("source_cache") or "",
            )
        )
    return rows


def section7_title_terms(section_row):
    title = normalize_heading_term(section_row.get("subsection_title") or section_row.get("section_title") or "")
    if not title:
        return []
    if normalize_text(title) in GENERIC_SECTION7_TITLES:
        return []
    return [title]


def derived_section_rows(reference_products, full_label_rows, mode):
    rows = []
    seen = set()
    for section_row in full_label_rows:
        ingredient_id = (section_row.get("ingredient_id") or "").strip()
        ingredient_name = (section_row.get("ingredient_name") or "").strip()
        set_id = (section_row.get("set_id") or "").strip()
        section_number = (section_row.get("section_number") or "").strip()
        if section_number not in SECTION_SCOPE:
            continue
        reference_entry = reference_products.get((ingredient_id, set_id), {})

        derived_terms = []
        if section_number == "5":
            warning_terms, safety_instruction_terms = split_warning_terms(section_row)
            derived_terms = [(term, "warning_precaution", "Warnings and precautions") for term in warning_terms]
            derived_terms.extend(
                (term, "warning_precaution", "Warnings and precautions") for term in safety_instruction_terms
            )
        elif section_number == "8":
            derived_terms = [
                (term, PASS_TYPE_BY_SECTION["8"], PASS_BUCKET_BY_SECTION["8"])
                for term in extract_use_in_specific_populations_terms(section_row)
            ]
        elif section_number == "10":
            derived_terms = [
                (term, PASS_TYPE_BY_SECTION["10"], PASS_BUCKET_BY_SECTION["10"])
                for term in extract_overdosage_terms(section_row)
            ]
        elif section_number == "12":
            derived_terms = [
                (term, PASS_TYPE_BY_SECTION["12"], PASS_BUCKET_BY_SECTION["12"])
                for term in extract_clinical_pharmacology_terms(section_row)
            ]
        elif section_number == "17":
            derived_terms = [
                (term, PASS_TYPE_BY_SECTION["17"], PASS_BUCKET_BY_SECTION["17"])
                for term in extract_patient_counseling_terms(section_row)
            ]
        elif section_number == "7" and mode == "pass2":
            derived_terms = [
                (term, "drug_interaction", "Drug interactions")
                for term in section7_title_terms(section_row)
            ]

        for concept_term, concept_type, concept_bucket in derived_terms:
            key = (
                ingredient_id,
                set_id,
                section_number,
                concept_type,
                concept_bucket,
                normalize_text(concept_term),
            )
            if key in seen:
                continue
            seen.add(key)
            rows.append(
                audit_row(
                    reference_entry,
                    ingredient_id,
                    ingredient_name,
                    set_id,
                    section_number,
                    section_row.get("section_title") or "",
                    concept_type,
                    concept_bucket,
                    concept_term,
                    f"{mode}_section_derivation",
                    normalize_heading_term(section_row.get("subsection_title") or ""),
                    "derived from full-label section title/text",
                )
            )
    return rows


def dedupe_rows(rows):
    deduped = []
    seen = set()
    for row in rows:
        key = (
            row["ingredient_id"],
            row["set_id"],
            row["section_number"],
            row["concept_type"],
            row["concept_bucket"],
            normalize_text(row["concept_term"]),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    return deduped


def pass1_rows(reference_products, full_label_rows, concept_rows):
    rows = []
    rows.extend(current_audit_rows(reference_products, concept_rows, PASS1_CURRENT_SECTIONS))
    rows.extend(derived_section_rows(reference_products, full_label_rows, "pass1"))
    return sort_rows(dedupe_rows(rows))


def pass2_rows(reference_products, full_label_rows, concept_rows):
    rows = []
    rows.extend(current_audit_rows(reference_products, concept_rows, PASS2_CURRENT_SECTIONS))
    rows.extend(derived_section_rows(reference_products, full_label_rows, "pass2"))
    return sort_rows(dedupe_rows(rows))


def sort_rows(rows):
    return sorted(
        rows,
        key=lambda row: (
            row["ingredient_name"].lower(),
            row["label_display_name"].lower(),
            row["section_number"],
            row["concept_bucket"],
            row["concept_term"].lower(),
        ),
    )


def index_rows(rows):
    indexed = {}
    for row in rows:
        key = (
            row["ingredient_id"],
            row["set_id"],
            row["section_number"],
            row["concept_type"],
            row["concept_bucket"],
            normalize_text(row["concept_term"]),
        )
        indexed[key] = row
    return indexed


def qa_rows(pass_rows, current_concept_rows, full_label_rows):
    current_index = index_rows(
        current_audit_rows({}, current_concept_rows, SECTION_SCOPE)
    )
    title_expectations = index_rows(
        derived_section_rows({}, full_label_rows, "pass2")
    )
    qa = []
    for row in pass_rows:
        key = (
            row["ingredient_id"],
            row["set_id"],
            row["section_number"],
            row["concept_type"],
            row["concept_bucket"],
            normalize_text(row["concept_term"]),
        )
        qa_row = dict(row)
        qa_row["present_in_current_output"] = "yes" if key in current_index else "no"
        qa_row["present_in_section_derivation"] = "yes" if key in title_expectations else "no"
        if qa_row["present_in_current_output"] == "yes" and qa_row["present_in_section_derivation"] == "yes":
            qa_row["qa_status"] = "confirmed_by_both"
        elif qa_row["present_in_current_output"] == "yes":
            qa_row["qa_status"] = "current_only"
        elif qa_row["present_in_section_derivation"] == "yes":
            qa_row["qa_status"] = "derived_only"
        else:
            qa_row["qa_status"] = "pass_only"
        qa.append(qa_row)
    return sort_rows(qa)


def compare_rows(pass1, pass2):
    index1 = index_rows(pass1)
    index2 = index_rows(pass2)
    comparison = []
    for key in sorted(set(index1) | set(index2)):
        row = index1.get(key) or index2.get(key)
        comparison.append(
            {
                "ingredient_id": row["ingredient_id"],
                "ingredient_name": row["ingredient_name"],
                "set_id": row["set_id"],
                "label_display_name": row["label_display_name"],
                "section_number": row["section_number"],
                "section_title": row["section_title"],
                "concept_type": row["concept_type"],
                "concept_bucket": row["concept_bucket"],
                "concept_term": row["concept_term"],
                "in_pass1": "yes" if key in index1 else "no",
                "in_pass2": "yes" if key in index2 else "no",
                "comparison_status": (
                    "match"
                    if key in index1 and key in index2
                    else "pass1_only"
                    if key in index1
                    else "pass2_only"
                ),
                "pass1_source": (index1.get(key) or {}).get("source", ""),
                "pass2_source": (index2.get(key) or {}).get("source", ""),
            }
        )
    return sort_rows(comparison)


def write_csv(path, fieldnames, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main():
    args = parse_args()
    reference_products = load_reference_products(args.reference)
    full_label_rows = load_csv(args.full_labels)
    concept_rows = load_csv(args.concepts)

    pass1 = pass1_rows(reference_products, full_label_rows, concept_rows)
    pass1_qa = qa_rows(pass1, concept_rows, full_label_rows)
    pass2 = pass2_rows(reference_products, full_label_rows, concept_rows)
    pass2_qa = qa_rows(pass2, concept_rows, full_label_rows)
    comparison = compare_rows(pass1, pass2)

    base_fields = [
        "ingredient_id",
        "ingredient_name",
        "set_id",
        "label_display_name",
        "label_title",
        "section_number",
        "section_title",
        "concept_type",
        "concept_bucket",
        "concept_term",
        "source",
        "source_subsection_title",
        "note",
    ]
    qa_fields = base_fields + [
        "present_in_current_output",
        "present_in_section_derivation",
        "qa_status",
    ]
    comparison_fields = [
        "ingredient_id",
        "ingredient_name",
        "set_id",
        "label_display_name",
        "section_number",
        "section_title",
        "concept_type",
        "concept_bucket",
        "concept_term",
        "in_pass1",
        "in_pass2",
        "comparison_status",
        "pass1_source",
        "pass2_source",
    ]

    write_csv(args.out_dir / "dailymed_label_audit_pass1.csv", base_fields, pass1)
    write_csv(args.out_dir / "dailymed_label_audit_pass1_qa.csv", qa_fields, pass1_qa)
    write_csv(args.out_dir / "dailymed_label_audit_pass2.csv", base_fields, pass2)
    write_csv(args.out_dir / "dailymed_label_audit_pass2_qa.csv", qa_fields, pass2_qa)
    write_csv(args.out_dir / "dailymed_label_audit_pass_compare.csv", comparison_fields, comparison)

    print(f"Wrote pass1 rows: {len(pass1)}")
    print(f"Wrote pass1 QA rows: {len(pass1_qa)}")
    print(f"Wrote pass2 rows: {len(pass2)}")
    print(f"Wrote pass2 QA rows: {len(pass2_qa)}")
    print(f"Wrote comparison rows: {len(comparison)}")


if __name__ == "__main__":
    main()
