#!/usr/bin/env python3
import argparse
import csv
import re
from collections import defaultdict
from pathlib import Path

from _paths import repo_path
from _simple_xlsx import write_xlsx


DEFAULT_MAPPED_CSV = repo_path(
    "outputs", "tables", "faers_glp1_2018q1_2026q1_report_min5_mapped.csv"
)
DEFAULT_PATH_SUMMARY_CSV = repo_path(
    "outputs", "reports", "faers_glp1_2018q1_2026q1_report_min5_path_provenance_summary.csv"
)
DEFAULT_OUTPUT_XLSX = repo_path(
    "outputs", "reports", "faers_glp1_2018q1_2026q1_report_min5_meddra_code_summary.xlsx"
)


DETAIL_HEADERS = [
    "effect_meddra_id",
    "effect_name",
    "effect_name_variants",
    "row_count",
    "ingredient_count",
    "ingredient_names",
    "faers_case_count_max",
    "faers_exposed_case_count_max",
    "preferred_mapping_codes",
    "preferred_mapping_strings",
    "medgen_codes",
    "medgen_strings",
    "medgen_additional_snomed_codes",
    "medgen_additional_snomed_strings",
    "medgen_mondo_additional_snomed_codes",
    "medgen_mondo_additional_snomed_strings",
    "medgen_cuis",
    "medgen_uids",
    "medgen_mondo_ids",
    "medgen_hpo_ids",
    "medgen_external_ids",
    "mapping_decision",
    "mapping_target_vocab",
    "meddra_snomed_mapping_confidence",
    "meddra_snomed_mapping_confidence_score",
    "meddra_snomed_mapping_quality_rating",
    "mapping_guardrail_flags",
    "mapping_review_equivalency",
    "mapping_review_comment",
    "mapping_review_automap_issue",
    "source_summary",
    "maps_to_mondo",
    "mondo_path_count",
    "maps_to_hpo",
    "hpo_path_count",
    "maps_to_both",
    "mondo_target_count",
    "hpo_target_count",
    "maps_to_mondo_exact",
    "maps_to_hpo_exact",
    "maps_to_mondo_broader_only",
    "maps_to_hpo_broader_only",
    "exact_mondo_target_count",
    "exact_hpo_target_count",
    "broader_or_related_mondo_target_count",
    "broader_or_related_mondo_targets",
    "broader_or_related_hpo_target_count",
    "broader_or_related_hpo_targets",
    "medgen_adds_mondo",
    "medgen_novel_mondo_target_count",
    "medgen_novel_mondo_targets",
    "medgen_adds_hpo",
    "medgen_novel_hpo_target_count",
    "medgen_novel_hpo_targets",
    "medgen_adds_snomed",
    "medgen_direct_snomed_target_count",
    "medgen_direct_snomed_targets",
    "medgen_additional_direct_snomed_target_count",
    "medgen_additional_direct_snomed_targets",
    "medgen_novel_snomed_target_count",
    "medgen_novel_snomed_targets",
    "medgen_novel_exact_mondo_target_count",
    "medgen_novel_exact_mondo_targets",
    "medgen_novel_exact_hpo_target_count",
    "medgen_novel_exact_hpo_targets",
    "medgen_novel_exact_snomed_target_count",
    "medgen_novel_exact_snomed_targets",
    "mondo_min_hops",
    "hpo_min_hops",
]

SOURCE_METRICS = [
    ("manual_review", None),
    ("string_codes", "string_codes"),
    ("umls_api_codes", "umls_api_codes"),
    ("meddra_map_codes", "meddra_map_codes"),
    ("snomed_map_codes", "snomed_map_codes"),
    ("medgen_codes", "medgen_codes"),
    ("mondo_codes", "mondo_codes"),
    ("ohdsi_codes", "ohdsi_codes"),
    ("snomed_broader_codes", "snomed_broader_codes"),
]


def parse_args():
    parser = argparse.ArgumentParser(
        description="Build a one-row-per-MedDRA-code summary workbook for the min-5 FAERS report."
    )
    parser.add_argument("--mapped-csv", default=DEFAULT_MAPPED_CSV)
    parser.add_argument("--path-summary", default=DEFAULT_PATH_SUMMARY_CSV)
    parser.add_argument("--out", default=DEFAULT_OUTPUT_XLSX)
    return parser.parse_args()


def parse_number(value):
    try:
        return float((value or "").strip() or 0)
    except ValueError:
        return 0.0


def format_number(value):
    return str(int(value)) if float(value).is_integer() else str(value)


def ordered_unique(values):
    result = []
    seen = set()
    for value in values:
        value = (value or "").strip()
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def split_codes(value):
    return {
        part.strip()
        for part in re.split(r"\s*\|\s*|\s*,\s*", (value or "").strip())
        if part.strip()
    }


def first_value(rows, field):
    return next(((row.get(field) or "").strip() for row in rows if (row.get(field) or "").strip()), "")


def has_manual_review_disposition(row):
    decision = (row.get("mapping_decision") or "").strip()
    return decision == "accepted_manual_review" or decision.startswith("manual_review_")


def source_supports_preferred(rows, fields):
    for row in rows:
        preferred = split_codes(row.get("preferred_mapping_codes"))
        if not preferred:
            continue
        source_codes = set()
        for field in fields:
            source_codes.update(split_codes(row.get(field)))
        if preferred & source_codes:
            return True
    return False


def source_summary(rows):
    sources = []
    if any((row.get("mapping_decision") or "").strip() == "accepted_manual_review" for row in rows):
        sources.append("Manual review")
    if source_supports_preferred(rows, ["cui_codes", "string_codes"]):
        sources.append("UMLS/String text match")
    if source_supports_preferred(rows, ["umls_api_codes"]):
        sources.append("Local UMLS search")
    if source_supports_preferred(rows, ["meddra_map_codes"]):
        sources.append("MedDRA->SNOMED map")
    if source_supports_preferred(rows, ["snomed_map_codes"]):
        sources.append("SNOMED->MedDRA map")
    if source_supports_preferred(rows, ["medgen_codes"]):
        sources.append("NCBI MedGen exact CUI mapping")
    if any((row.get("mondo_codes") or "").strip() for row in rows):
        sources.append("MONDO exact xref")
    if source_supports_preferred(rows, ["snomed_broader_codes"]):
        sources.append("SNOMED broader concept fallback")
    if source_supports_preferred(rows, ["ohdsi_codes"]):
        sources.append("OHDSI")
    if source_supports_preferred(rows, ["pubmedbert_codes"]):
        sources.append("PubMedBERT disambiguation")
    return " | ".join(sources)


def load_path_summary(path):
    result = {}
    with Path(path).open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if (row.get("source_vocab") or "").strip().lower() != "meddra":
                continue
            code = (row.get("source_code") or "").strip()
            if code:
                result[code] = row
    return result


def load_grouped_rows(path):
    with Path(path).open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    grouped = defaultdict(list)
    for row in rows:
        code = (row.get("effect_meddra_id") or "").strip()
        if code:
            grouped[code].append(row)
    return rows, grouped


def summarize_code(code, rows, path_row):
    effect_names = ordered_unique(row.get("effect_name") for row in rows)
    ingredients = ordered_unique(row.get("ingredient_names") for row in rows)
    max_cases = max((parse_number(row.get("faers_case_count")) for row in rows), default=0)
    max_exposed = max((parse_number(row.get("faers_exposed_case_count")) for row in rows), default=0)
    path_row = path_row or {}
    maps_to_mondo = (path_row.get("maps_to_mondo") or "no").strip() or "no"
    maps_to_hpo = (path_row.get("maps_to_hpo") or "no").strip() or "no"
    detail = {
        "effect_meddra_id": code,
        "effect_name": effect_names[0] if effect_names else "",
        "effect_name_variants": " | ".join(effect_names) if len(effect_names) > 1 else "",
        "row_count": str(len(rows)),
        "ingredient_count": str(len(ingredients)),
        "ingredient_names": " | ".join(ingredients),
        "faers_case_count_max": format_number(max_cases),
        "faers_exposed_case_count_max": format_number(max_exposed),
        "source_summary": source_summary(rows),
        "maps_to_mondo": maps_to_mondo,
        "mondo_path_count": (path_row.get("mondo_path_count") or "0").strip() or "0",
        "maps_to_hpo": maps_to_hpo,
        "hpo_path_count": (path_row.get("hpo_path_count") or "0").strip() or "0",
        "maps_to_both": "yes" if maps_to_mondo == "yes" and maps_to_hpo == "yes" else "no",
        "mondo_target_count": (path_row.get("mondo_target_count") or "0").strip() or "0",
        "hpo_target_count": (path_row.get("hpo_target_count") or "0").strip() or "0",
        "maps_to_mondo_exact": (path_row.get("maps_to_mondo_exact") or "no").strip() or "no",
        "maps_to_hpo_exact": (path_row.get("maps_to_hpo_exact") or "no").strip() or "no",
        "maps_to_mondo_broader_only": (path_row.get("maps_to_mondo_broader_only") or "no").strip() or "no",
        "maps_to_hpo_broader_only": (path_row.get("maps_to_hpo_broader_only") or "no").strip() or "no",
        "exact_mondo_target_count": (path_row.get("exact_mondo_target_count") or "0").strip() or "0",
        "exact_hpo_target_count": (path_row.get("exact_hpo_target_count") or "0").strip() or "0",
        "broader_or_related_mondo_target_count": (path_row.get("broader_or_related_mondo_target_count") or "0").strip() or "0",
        "broader_or_related_mondo_targets": (path_row.get("broader_or_related_mondo_targets") or "").strip(),
        "broader_or_related_hpo_target_count": (path_row.get("broader_or_related_hpo_target_count") or "0").strip() or "0",
        "broader_or_related_hpo_targets": (path_row.get("broader_or_related_hpo_targets") or "").strip(),
        "medgen_adds_mondo": (path_row.get("medgen_adds_mondo") or "no").strip() or "no",
        "medgen_novel_mondo_target_count": (path_row.get("medgen_novel_mondo_target_count") or "0").strip() or "0",
        "medgen_novel_mondo_targets": (path_row.get("medgen_novel_mondo_targets") or "").strip(),
        "medgen_adds_hpo": (path_row.get("medgen_adds_hpo") or "no").strip() or "no",
        "medgen_novel_hpo_target_count": (path_row.get("medgen_novel_hpo_target_count") or "0").strip() or "0",
        "medgen_novel_hpo_targets": (path_row.get("medgen_novel_hpo_targets") or "").strip(),
        "medgen_adds_snomed": (path_row.get("medgen_adds_snomed") or "no").strip() or "no",
        "medgen_direct_snomed_target_count": (path_row.get("medgen_direct_snomed_target_count") or "0").strip() or "0",
        "medgen_direct_snomed_targets": (path_row.get("medgen_direct_snomed_targets") or "").strip(),
        "medgen_additional_direct_snomed_target_count": (path_row.get("medgen_additional_direct_snomed_target_count") or "0").strip() or "0",
        "medgen_additional_direct_snomed_targets": (path_row.get("medgen_additional_direct_snomed_targets") or "").strip(),
        "medgen_novel_snomed_target_count": (path_row.get("medgen_novel_snomed_target_count") or "0").strip() or "0",
        "medgen_novel_snomed_targets": (path_row.get("medgen_novel_snomed_targets") or "").strip(),
        "medgen_novel_exact_mondo_target_count": (path_row.get("medgen_novel_exact_mondo_target_count") or "0").strip() or "0",
        "medgen_novel_exact_mondo_targets": (path_row.get("medgen_novel_exact_mondo_targets") or "").strip(),
        "medgen_novel_exact_hpo_target_count": (path_row.get("medgen_novel_exact_hpo_target_count") or "0").strip() or "0",
        "medgen_novel_exact_hpo_targets": (path_row.get("medgen_novel_exact_hpo_targets") or "").strip(),
        "medgen_novel_exact_snomed_target_count": (path_row.get("medgen_novel_exact_snomed_target_count") or "0").strip() or "0",
        "medgen_novel_exact_snomed_targets": (path_row.get("medgen_novel_exact_snomed_targets") or "").strip(),
        "mondo_min_hops": (path_row.get("mondo_min_hops") or "").strip(),
        "hpo_min_hops": (path_row.get("hpo_min_hops") or "").strip(),
    }
    for field in DETAIL_HEADERS[8:30]:
        detail[field] = first_value(rows, field)
    return detail


def build_workbook_rows(mapped_rows, grouped, path_summary):
    details = [summarize_code(code, rows, path_summary.get(code)) for code, rows in grouped.items()]
    details.sort(key=lambda row: (-parse_number(row["faers_case_count_max"]), row["effect_meddra_id"]))

    def count_details(predicate):
        return sum(1 for detail in details if predicate(detail))

    summary = [
        ["Metric", "Value"],
        ["Total pair rows", str(len(mapped_rows))],
        ["Unique MedDRA codes", str(len(details))],
        ["Unique MedDRA effect names", str(len({(row.get("effect_name") or "").strip() for row in mapped_rows if (row.get("effect_name") or "").strip()}))],
        ["Codes with preferred mapping", str(count_details(lambda row: bool(row["preferred_mapping_codes"])))],
        ["Unmatched codes", str(count_details(lambda row: not row["preferred_mapping_codes"] and not any(has_manual_review_disposition(item) for item in grouped[row["effect_meddra_id"]])))],
        ["Codes with manual review accepted", str(count_details(lambda row: row["mapping_decision"] == "accepted_manual_review"))],
        ["Codes with manual review no map", str(count_details(lambda row: not row["preferred_mapping_codes"] and any(has_manual_review_disposition(item) for item in grouped[row["effect_meddra_id"]])))],
        ["Codes flagged wrong vocabulary", str(count_details(lambda row: row["mapping_decision"] == "wrong_vocabulary_for_snomed"))],
        ["Codes needing review", str(count_details(lambda row: row["mapping_decision"] == "review_needed"))],
        ["Codes with multiple effect names", str(count_details(lambda row: bool(row["effect_name_variants"])))],
        ["Codes with multiple ingredients", str(count_details(lambda row: int(row["ingredient_count"]) > 1))],
        ["Codes mapping to MONDO", str(count_details(lambda row: row["maps_to_mondo"] == "yes"))],
        ["Codes mapping to MONDO by an exact-only route", str(count_details(lambda row: row["maps_to_mondo_exact"] == "yes"))],
        ["Codes mapping to MONDO only through broader/related mappings", str(count_details(lambda row: row["maps_to_mondo_broader_only"] == "yes"))],
        ["Codes mapping to HPO", str(count_details(lambda row: row["maps_to_hpo"] == "yes"))],
        ["Codes mapping to HPO by an exact-only route", str(count_details(lambda row: row["maps_to_hpo_exact"] == "yes"))],
        ["Codes mapping to HPO only through broader/related mappings", str(count_details(lambda row: row["maps_to_hpo_broader_only"] == "yes"))],
        ["Codes mapping to both MONDO and HPO", str(count_details(lambda row: row["maps_to_both"] == "yes"))],
        ["Codes mapping to neither MONDO nor HPO", str(count_details(lambda row: row["maps_to_mondo"] != "yes" and row["maps_to_hpo"] != "yes"))],
        ["Codes with direct active SNOMED evidence in MedGen", str(count_details(lambda row: int(row["medgen_direct_snomed_target_count"]) > 0))],
        ["Direct MedDRA-SNOMED evidence pairs in MedGen", str(sum(int(row["medgen_direct_snomed_target_count"]) for row in details))],
        ["Codes with additional direct SNOMED evidence via MedGen", str(count_details(lambda row: int(row["medgen_additional_direct_snomed_target_count"]) > 0))],
        ["Additional direct MedDRA-SNOMED evidence pairs via MedGen", str(sum(int(row["medgen_additional_direct_snomed_target_count"]) for row in details))],
        ["Codes with additional active SNOMED path candidates via MedGen", str(count_details(lambda row: row["medgen_adds_snomed"] == "yes"))],
        ["Novel MedDRA-SNOMED active target pairs via MedGen", str(sum(int(row["medgen_novel_snomed_target_count"]) for row in details))],
        ["Codes newly mapping to MONDO via MedGen", str(count_details(lambda row: row["medgen_adds_mondo"] == "yes"))],
        ["Novel MedDRA-MONDO target pairs via MedGen", str(sum(int(row["medgen_novel_mondo_target_count"]) for row in details))],
        ["Codes newly mapping to HPO via MedGen", str(count_details(lambda row: row["medgen_adds_hpo"] == "yes"))],
        ["Novel MedDRA-HPO target pairs via MedGen", str(sum(int(row["medgen_novel_hpo_target_count"]) for row in details))],
        ["New exact MedDRA-SNOMED target pairs via MedGen", str(sum(int(row["medgen_novel_exact_snomed_target_count"]) for row in details))],
        ["New exact MedDRA-MONDO target pairs via MedGen", str(sum(int(row["medgen_novel_exact_mondo_target_count"]) for row in details))],
        ["New exact MedDRA-HPO target pairs via MedGen", str(sum(int(row["medgen_novel_exact_hpo_target_count"]) for row in details))],
    ]
    for label, field in SOURCE_METRICS:
        if field is None:
            count = sum(any((row.get("mapping_decision") or "").strip() == "accepted_manual_review" for row in rows) for rows in grouped.values())
        else:
            count = sum(any((row.get(field) or "").strip() for row in rows) for rows in grouped.values())
        summary.append([f"Codes with {label}", str(count)])

    detail_rows = [DETAIL_HEADERS] + [[detail.get(field, "") for field in DETAIL_HEADERS] for detail in details]
    return summary, detail_rows


def main():
    args = parse_args()
    mapped_rows, grouped = load_grouped_rows(args.mapped_csv)
    path_summary = load_path_summary(args.path_summary)
    summary_rows, detail_rows = build_workbook_rows(mapped_rows, grouped, path_summary)
    write_xlsx(args.out, [("summary", summary_rows), ("meddra_codes", detail_rows)])
    summary_values = dict(summary_rows[1:])
    print(
        f"Wrote {args.out}: {summary_values['Unique MedDRA codes']} MedDRA codes, "
        f"{summary_values['Unmatched codes']} unmatched"
    )


if __name__ == "__main__":
    main()
