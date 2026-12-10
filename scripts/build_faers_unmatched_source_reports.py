#!/usr/bin/env python3
import argparse
import csv
from collections import defaultdict
from pathlib import Path

from _paths import repo_path


DEFAULT_SUGGESTIONS = repo_path("outputs", "reports", "faers_glp1_meddra_unmatched_with_suggestions.csv")
DEFAULT_SOURCE = repo_path("outputs", "tables", "faers_glp1_source_all_pairs.csv")
DEFAULT_CONCEPT_OUTPUT = repo_path("outputs", "reports", "faers_glp1_meddra_unmatched_with_all_sources.csv")
DEFAULT_PAIR_OUTPUT = repo_path("outputs", "reports", "faers_glp1_meddra_unmatched_source_pairs.csv")
DEFAULT_ALL_CONCEPT_OUTPUT = repo_path("outputs", "reports", "faers_glp1_meddra_all_with_all_sources.csv")
DEFAULT_ALL_PAIR_OUTPUT = repo_path("outputs", "reports", "faers_glp1_meddra_all_source_pairs.csv")


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Build CSV companions for the FAERS GLP-1 unmatched HTML report, preserving the HTML "
            "MedDRA-code scope while joining current all-source pair evidence."
        )
    )
    parser.add_argument("--suggestions", default=DEFAULT_SUGGESTIONS, help="750-row unmatched suggestions CSV.")
    parser.add_argument("--source", default=DEFAULT_SOURCE, help="All-source FAERS pair CSV.")
    parser.add_argument("--concept-output", default=DEFAULT_CONCEPT_OUTPUT, help="750-row enriched concept CSV.")
    parser.add_argument("--pair-output", default=DEFAULT_PAIR_OUTPUT, help="Pair-level source-row CSV for HTML terms.")
    parser.add_argument(
        "--all-concept-output",
        default=DEFAULT_ALL_CONCEPT_OUTPUT,
        help="Full concept-level CSV for every MedDRA concept in the source table.",
    )
    parser.add_argument(
        "--all-pair-output",
        default=DEFAULT_ALL_PAIR_OUTPUT,
        help="Full pair-level CSV for every source row, annotated with unmatched HTML fields when available.",
    )
    return parser.parse_args()


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        return list(reader), list(reader.fieldnames or [])


def clean(value):
    return (value or "").strip()


def unique_join(values):
    seen = set()
    result = []
    for value in values:
        value = clean(value)
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return " | ".join(result)


def current_mapping_status(source_rows):
    if not source_rows:
        return "missing_from_current_source"
    if any(clean(row.get("preferred_mapping_codes")) for row in source_rows):
        return "mapped_in_current_source"
    return "still_unmapped_in_current_source"


def aggregate_source_rows(source_rows, source_fieldnames):
    aggregate = {}
    for fieldname in source_fieldnames:
        aggregate[f"source_{fieldname}"] = unique_join(row.get(fieldname) for row in source_rows)
    aggregate["source_pair_row_count"] = str(len(source_rows))
    aggregate["source_unmapped_pair_row_count"] = str(
        sum(1 for row in source_rows if not clean(row.get("preferred_mapping_codes")))
    )
    aggregate["source_preferred_mapping_pair_row_count"] = str(
        sum(1 for row in source_rows if clean(row.get("preferred_mapping_codes")))
    )
    return aggregate


def suggestion_lookup(suggestions):
    by_code = {}
    for index, row in enumerate(suggestions, start=1):
        code = clean(row.get("effect_meddra_id"))
        if not code:
            continue
        by_code[code] = (index, row)
    return by_code


def prefixed_suggestion_fields(suggestion_fieldnames):
    return [f"html_unmatched_{fieldname}" for fieldname in suggestion_fieldnames]


def prefixed_suggestion_values(suggestion_entry, suggestion_fieldnames):
    if not suggestion_entry:
        return {
            "html_unmatched_report_row_number": "",
            "html_unmatched_report_status": "",
            **{f"html_unmatched_{fieldname}": "" for fieldname in suggestion_fieldnames},
        }
    row_number, suggestion = suggestion_entry
    return {
        "html_unmatched_report_row_number": str(row_number),
        "html_unmatched_report_status": "in_unmatched_html_report",
        **{f"html_unmatched_{fieldname}": suggestion.get(fieldname, "") for fieldname in suggestion_fieldnames},
    }


def row_mapping_status(source_row):
    return "mapped_in_current_source" if clean(source_row.get("preferred_mapping_codes")) else "unmapped_in_current_source"


def sort_source_concept_key(item):
    _, rows = item
    max_case_count = 0
    first_name = ""
    for row in rows:
        if not first_name:
            first_name = clean(row.get("effect_name"))
        try:
            max_case_count = max(max_case_count, int(float(clean(row.get("faers_case_count")) or "0")))
        except ValueError:
            pass
    return (-max_case_count, first_name.lower())


def build_reports(suggestions_path, source_path, concept_output_path, pair_output_path):
    suggestions, suggestion_fieldnames = read_csv(suggestions_path)
    source_rows, source_fieldnames = read_csv(source_path)

    source_by_meddra_code = defaultdict(list)
    for row in source_rows:
        code = clean(row.get("effect_meddra_id"))
        if code:
            source_by_meddra_code[code].append(row)

    concept_fieldnames = (
        ["html_row_number"]
        + suggestion_fieldnames
        + [
            "current_source_mapping_status",
            "source_pair_row_count",
            "source_unmapped_pair_row_count",
            "source_preferred_mapping_pair_row_count",
        ]
        + [f"source_{fieldname}" for fieldname in source_fieldnames]
    )
    pair_fieldnames = (
        ["html_row_number", "current_source_mapping_status"]
        + suggestion_fieldnames
        + [f"source_{fieldname}" for fieldname in source_fieldnames]
    )

    concept_rows = []
    pair_rows = []
    for index, suggestion in enumerate(suggestions, start=1):
        code = clean(suggestion.get("effect_meddra_id"))
        matching_source_rows = source_by_meddra_code.get(code, [])
        status = current_mapping_status(matching_source_rows)
        concept_rows.append(
            {
                "html_row_number": index,
                **suggestion,
                "current_source_mapping_status": status,
                **aggregate_source_rows(matching_source_rows, source_fieldnames),
            }
        )

        if matching_source_rows:
            for source_row in matching_source_rows:
                pair_rows.append(
                    {
                        "html_row_number": index,
                        "current_source_mapping_status": status,
                        **suggestion,
                        **{f"source_{fieldname}": source_row.get(fieldname, "") for fieldname in source_fieldnames},
                    }
                )
        else:
            pair_rows.append(
                {
                    "html_row_number": index,
                    "current_source_mapping_status": status,
                    **suggestion,
                    **{f"source_{fieldname}": "" for fieldname in source_fieldnames},
                }
            )

    for output_path, fieldnames, rows in [
        (concept_output_path, concept_fieldnames, concept_rows),
        (pair_output_path, pair_fieldnames, pair_rows),
    ]:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    mapped_now = sum(1 for row in concept_rows if row["current_source_mapping_status"] == "mapped_in_current_source")
    still_unmapped = sum(
        1 for row in concept_rows if row["current_source_mapping_status"] == "still_unmapped_in_current_source"
    )
    missing = sum(1 for row in concept_rows if row["current_source_mapping_status"] == "missing_from_current_source")
    return {
        "concept_rows": len(concept_rows),
        "pair_rows": len(pair_rows),
        "mapped_now": mapped_now,
        "still_unmapped": still_unmapped,
        "missing": missing,
    }


def build_all_reports(suggestions_path, source_path, concept_output_path, pair_output_path):
    suggestions, suggestion_fieldnames = read_csv(suggestions_path)
    source_rows, source_fieldnames = read_csv(source_path)
    suggestions_by_code = suggestion_lookup(suggestions)

    source_by_meddra_code = defaultdict(list)
    for row in source_rows:
        code = clean(row.get("effect_meddra_id"))
        if code:
            source_by_meddra_code[code].append(row)

    suggestion_prefix_fields = [
        "html_unmatched_report_row_number",
        "html_unmatched_report_status",
        *prefixed_suggestion_fields(suggestion_fieldnames),
    ]
    concept_fieldnames = (
        [
            "source_concept_row_number",
            "effect_meddra_id",
            "effect_name",
            "current_source_mapping_status",
        ]
        + suggestion_prefix_fields
        + [
            "source_pair_row_count",
            "source_unmapped_pair_row_count",
            "source_preferred_mapping_pair_row_count",
        ]
        + [f"source_{fieldname}" for fieldname in source_fieldnames]
    )
    pair_fieldnames = (
        [
            "source_pair_row_number",
            "current_source_pair_mapping_status",
            "current_source_concept_mapping_status",
        ]
        + suggestion_prefix_fields
        + source_fieldnames
    )

    concept_rows = []
    for index, (code, matching_source_rows) in enumerate(
        sorted(source_by_meddra_code.items(), key=sort_source_concept_key),
        start=1,
    ):
        first_row = matching_source_rows[0]
        concept_rows.append(
            {
                "source_concept_row_number": index,
                "effect_meddra_id": code,
                "effect_name": clean(first_row.get("effect_name")),
                "current_source_mapping_status": current_mapping_status(matching_source_rows),
                **prefixed_suggestion_values(suggestions_by_code.get(code), suggestion_fieldnames),
                **aggregate_source_rows(matching_source_rows, source_fieldnames),
            }
        )

    pair_rows = []
    for index, source_row in enumerate(source_rows, start=1):
        code = clean(source_row.get("effect_meddra_id"))
        matching_source_rows = source_by_meddra_code.get(code, [])
        pair_rows.append(
            {
                "source_pair_row_number": index,
                "current_source_pair_mapping_status": row_mapping_status(source_row),
                "current_source_concept_mapping_status": current_mapping_status(matching_source_rows),
                **prefixed_suggestion_values(suggestions_by_code.get(code), suggestion_fieldnames),
                **source_row,
            }
        )

    for output_path, fieldnames, rows in [
        (concept_output_path, concept_fieldnames, concept_rows),
        (pair_output_path, pair_fieldnames, pair_rows),
    ]:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    mapped = sum(1 for row in concept_rows if row["current_source_mapping_status"] == "mapped_in_current_source")
    unmapped = sum(
        1 for row in concept_rows if row["current_source_mapping_status"] == "still_unmapped_in_current_source"
    )
    in_html = sum(1 for row in concept_rows if row["html_unmatched_report_status"])
    return {
        "concept_rows": len(concept_rows),
        "pair_rows": len(pair_rows),
        "mapped": mapped,
        "unmapped": unmapped,
        "in_html": in_html,
    }


def main():
    args = parse_args()
    summary = build_reports(
        args.suggestions,
        args.source,
        args.concept_output,
        args.pair_output,
    )
    print(f"Wrote concept rows: {summary['concept_rows']} -> {args.concept_output}")
    print(f"Wrote pair rows: {summary['pair_rows']} -> {args.pair_output}")
    print(
        "Current source status: "
        f"{summary['still_unmapped']} still unmapped, "
        f"{summary['mapped_now']} now mapped, "
        f"{summary['missing']} missing from current source."
    )
    all_summary = build_all_reports(
        args.suggestions,
        args.source,
        args.all_concept_output,
        args.all_pair_output,
    )
    print(f"Wrote all concept rows: {all_summary['concept_rows']} -> {args.all_concept_output}")
    print(f"Wrote all pair rows: {all_summary['pair_rows']} -> {args.all_pair_output}")
    print(
        "All-source concept status: "
        f"{all_summary['mapped']} mapped, "
        f"{all_summary['unmapped']} unmapped, "
        f"{all_summary['in_html']} present in unmatched HTML report."
    )


if __name__ == "__main__":
    main()
