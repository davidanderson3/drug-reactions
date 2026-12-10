#!/usr/bin/env python3
import argparse
import csv
import hashlib
import html
from collections import defaultdict
from pathlib import Path

from _paths import repo_path


TYPE_COLUMN = "type"
TERM_COLUMN = "term"
PREFERRED_MAPPING_COLUMN = "preferred_mapping_codes"
MDR_PARENT_CODE_COLUMN = "mdr_parent_snomed_code"
MDR_PARENT_STRING_COLUMN = "mdr_parent_snomed_string"
MDR_PARENT_CONFIDENCE_COLUMN = "mdr_parent_snomed_confidence"
MDR_PARENT_REASON_COLUMN = "mdr_parent_snomed_reason"
MDR_PARENT_PARENT_TERM_COLUMN = "mdr_parent_meddra_term"
MDR_PARENT_PARENT_TTY_COLUMN = "mdr_parent_meddra_tty"
DEFAULT_CONCEPT_PATH = repo_path("data", "reference", "ohdsi", "CONCEPT.csv")
DEFAULT_MANUAL_UPDATES_PATH = repo_path("outputs", "tables", "manual_review_updates.tsv")

REPORT_TITLE = "MedDRA-SNOMED Mapping Summary"
ACCEPTED_REASONS = {
    "EXACT_MATCH",
    "SYNONYM_MATCH",
    "ACCEPTABLE_GENERALIZATION",
    "ACCEPTABLE_SITE_VARIANT",
}
DIRECT_MAPPING_SOURCE_COLUMNS = [
    "string_codes",
    "cui_codes",
    "meddra_map_codes",
    "snomed_map_codes",
    "ohdsi_codes",
]
SOURCE_SPECIFIC_EXAMPLE_KEYS = [
    *DIRECT_MAPPING_SOURCE_COLUMNS,
    "mdr_parent_fallback",
]
MDR_PARENT_CONFIDENCE_BUCKETS = ["low", "medium", "high"]
MAPPING_SOURCE_COLUMNS = [
    ("meddra_map_codes", "MedDRA->SNOMED map"),
    ("snomed_map_codes", "SNOMED->MedDRA map"),
    ("ohdsi_codes", "OHDSI"),
    ("cui_codes", "UMLS CUI synonymy"),
    ("string_codes", "String match"),
    ("mdr_parent_fallback", "MedDRA parent fallback suggestions"),
    ("preferred_mapping_single", "Single preferred mapping identified"),
    ("preferred_mapping_multiple", "Multiple preferred mappings identified"),
]
MAPPING_SOURCE_DEFINITIONS = {
    "string_codes": "Rows with a direct string-based mapping signal in the combined table.",
    "cui_codes": "Rows with a UMLS CUI synonymy-based mapping signal.",
    "meddra_map_codes": "Rows covered by the MedDRA-to-SNOMED mapping source.",
    "snomed_map_codes": "Rows covered by the reverse SNOMED-to-MedDRA mapping source.",
    "ohdsi_codes": "Rows covered by the OHDSI vocabulary mapping source.",
    "mdr_parent_fallback": (
        "Rows where no preferred mapping was retained and the pipeline emitted a fallback "
        "suggestion from a broader MedDRA parent term."
    ),
    "preferred_mapping_single": "Rows with exactly one preferred mapping code identified.",
    "preferred_mapping_multiple": "Rows with more than one preferred mapping code identified.",
}
def parse_args():
    parser = argparse.ArgumentParser(
        description="Summarize SNOMED mapping coverage and manual review results."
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
        default=repo_path("outputs", "reports", "snomed_mapping_summary.html"),
        help="Output HTML report path",
    )
    parser.add_argument(
        "--examples",
        type=int,
        default=5,
        help="Number of examples to include for each section",
    )
    parser.add_argument(
        "--concept",
        default=DEFAULT_CONCEPT_PATH,
        help="OHDSI CONCEPT.csv path for SNOMED code -> string lookup",
    )
    parser.add_argument(
        "--manual-updates",
        default=DEFAULT_MANUAL_UPDATES_PATH,
        help="Manual review update TSV used to summarize reviewed rows",
    )
    return parser.parse_args()


def escape(value):
    return html.escape(str(value), quote=True)


def format_value(value, fallback="(blank)"):
    value = (value or "").strip()
    return value if value else fallback


def has_value(row, column_name):
    return bool((row.get(column_name) or "").strip())


def parse_code_list(value):
    return [part.strip() for part in (value or "").split(",") if part.strip()]


def preferred_mapping_count(row):
    return len(parse_code_list(row.get(PREFERRED_MAPPING_COLUMN)))


def parse_concept_raw_line(line):
    line = line.rstrip("\n")
    if "\t" not in line:
        return None
    concept_id, rest = line.split("\t", 1)
    parts = rest.rsplit("\t", 8)
    if len(parts) != 9:
        return None
    return {
        "concept_name": parts[0].strip(),
        "vocabulary_id": parts[2].strip(),
        "standard_concept": parts[4].strip(),
        "concept_code": parts[5].strip(),
        "invalid_reason": parts[8].strip(),
    }


def load_snomed_name_by_code(concept_path):
    name_by_code = {}
    with open(concept_path, "r", encoding="utf-8", errors="replace", newline="") as f:
        next(f, None)
        for line in f:
            row = parse_concept_raw_line(line)
            if row is None or row["vocabulary_id"] != "SNOMED":
                continue
            code = row["concept_code"]
            name = row["concept_name"]
            if not code or not name:
                continue
            current = name_by_code.get(code)
            current_is_standard = current is not None and current[1] == "S" and not current[2]
            row_is_standard = row["standard_concept"] == "S" and not row["invalid_reason"]
            if current is None or (row_is_standard and not current_is_standard):
                name_by_code[code] = (name, row["standard_concept"], row["invalid_reason"])
    return {code: value[0] for code, value in name_by_code.items()}


def format_code_list_strings(raw_codes, name_by_code):
    codes = parse_code_list(raw_codes)
    if not codes:
        return "(blank)"
    return ", ".join(name_by_code.get(code, code) for code in codes)


def load_manual_updates(path):
    updates = {}
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            key = ((row.get(TYPE_COLUMN) or "").strip(), row.get(TERM_COLUMN) or "")
            updates[key] = {
                "code": (row.get("code") or "").strip(),
                "confidence": (row.get("confidence") or "").strip(),
                "reason": (row.get("reason") or "").strip(),
            }
    accepted_keys = {
        key for key, update in updates.items() if update["code"] and update["reason"] in ACCEPTED_REASONS
    }
    return updates, accepted_keys


def row_matches_mapping_source(row, source_key, accepted_manual_keys, manual_updates):
    key = ((row.get(TYPE_COLUMN) or "").strip(), row.get(TERM_COLUMN) or "")
    if source_key in DIRECT_MAPPING_SOURCE_COLUMNS:
        return has_value(row, source_key)
    if source_key == "mdr_parent_fallback":
        return has_value(row, MDR_PARENT_CODE_COLUMN)
    if source_key == "preferred_mapping_single":
        return preferred_mapping_count(row) == 1
    if source_key == "preferred_mapping_multiple":
        return preferred_mapping_count(row) > 1
    return False


def source_support_summary(row, accepted_manual_keys, manual_updates):
    labels = []
    for source_key, label in MAPPING_SOURCE_COLUMNS:
        if source_key in {"preferred_mapping_single", "preferred_mapping_multiple", "any_mapping"}:
            continue
        if row_matches_mapping_source(row, source_key, accepted_manual_keys, manual_updates):
            labels.append(label)
    return ", ".join(labels)


def mapping_source_example_headers(source_key):
    if source_key == "string_codes":
        return ["term", "type", "string_codes", "string_strings", "preferred_mapping_strings"]
    if source_key == "cui_codes":
        return [
            "term",
            "type",
            "meddra_codes",
            "cui_codes",
            "cui_strings",
            "preferred_mapping_codes",
            "preferred_mapping_strings",
        ]
    if source_key == "meddra_map_codes":
        return [
            "term",
            "type",
            "meddra_codes",
            "meddra_map_codes",
            "meddra_map_strings",
            "preferred_mapping_codes",
            "preferred_mapping_strings",
        ]
    if source_key == "snomed_map_codes":
        return [
            "term",
            "type",
            "snomed_map_codes",
            "snomed_map_strings",
            "preferred_mapping_codes",
            "preferred_mapping_strings",
        ]
    if source_key == "ohdsi_codes":
        return [
            "term",
            "type",
            "ohdsi_codes",
            "ohdsi_strings",
            "preferred_mapping_codes",
            "preferred_mapping_strings",
        ]
    if source_key == "mdr_parent_fallback":
        return [
            "term",
            "type",
            "mdr_parent_snomed_code",
            "mdr_parent_snomed_string",
            "confidence",
            "reason",
            "meddra_parent_term",
            "meddra_parent_tty",
        ]
    if source_key in {"preferred_mapping_single", "preferred_mapping_multiple"}:
        return [
            "term",
            "type",
            "preferred_mapping_codes",
            "preferred_mapping_strings",
            "supporting_sources",
        ]
    raise ValueError(f"Unhandled mapping source key: {source_key}")


def mdr_parent_example_cells(row):
    return [
        format_value(row.get(TERM_COLUMN)),
        format_value(row.get(TYPE_COLUMN)),
        format_value(row.get(MDR_PARENT_CODE_COLUMN)),
        format_value(row.get(MDR_PARENT_STRING_COLUMN)),
        format_value(row.get(MDR_PARENT_CONFIDENCE_COLUMN)),
        format_value(row.get(MDR_PARENT_REASON_COLUMN)),
        format_value(row.get(MDR_PARENT_PARENT_TERM_COLUMN)),
        format_value(row.get(MDR_PARENT_PARENT_TTY_COLUMN)),
    ]


def mapping_source_example_cells(row, source_key, name_by_code, manual_updates, accepted_manual_keys):
    preferred_strings = format_code_list_strings(row.get(PREFERRED_MAPPING_COLUMN), name_by_code)
    if source_key == "mdr_parent_fallback":
        return mdr_parent_example_cells(row)
    if source_key == "string_codes":
        return [
            format_value(row.get(TERM_COLUMN)),
            format_value(row.get(TYPE_COLUMN)),
            format_value(row.get(source_key)),
            format_code_list_strings(row.get(source_key), name_by_code),
            preferred_strings,
        ]
    if source_key in {"cui_codes", "meddra_map_codes"}:
        return [
            format_value(row.get(TERM_COLUMN)),
            format_value(row.get(TYPE_COLUMN)),
            format_value(row.get("meddra_codes")),
            format_value(row.get(source_key)),
            format_code_list_strings(row.get(source_key), name_by_code),
            format_value(row.get(PREFERRED_MAPPING_COLUMN)),
            preferred_strings,
        ]
    if source_key in {"snomed_map_codes", "ohdsi_codes"}:
        return [
            format_value(row.get(TERM_COLUMN)),
            format_value(row.get(TYPE_COLUMN)),
            format_value(row.get(source_key)),
            format_code_list_strings(row.get(source_key), name_by_code),
            format_value(row.get(PREFERRED_MAPPING_COLUMN)),
            preferred_strings,
        ]
    if source_key in {"preferred_mapping_single", "preferred_mapping_multiple"}:
        return [
            format_value(row.get(TERM_COLUMN)),
            format_value(row.get(TYPE_COLUMN)),
            format_value(row.get(PREFERRED_MAPPING_COLUMN)),
            preferred_strings,
            format_value(source_support_summary(row, accepted_manual_keys, manual_updates)),
        ]
    raise ValueError(f"Unhandled mapping source key: {source_key}")


def markdown_table(headers, rows):
    def format_cell(value):
        return "`" + str(value).replace("`", "\\`") + "`"

    header_line = "| " + " | ".join(headers) + " |"
    separator_line = "| " + " | ".join("---" for _ in headers) + " |"
    body = ["| " + " | ".join(format_cell(value) for value in row) + " |" for row in rows]
    return "\n".join([header_line, separator_line, *body])


def render_examples_html(headers, rows):
    items = [
        "<table>",
        "<thead><tr>" + "".join(f"<th>{escape(header)}</th>" for header in headers) + "</tr></thead>",
        "<tbody>",
    ]
    for row in rows:
        items.append(
            "<tr>" + "".join(f"<td><code>{escape(value)}</code></td>" for value in row) + "</tr>"
        )
    items.extend(["</tbody>", "</table>"])
    return "\n".join(items)


def render_mdr_parent_examples_html(headers, grouped_rows):
    sections = []
    for confidence in MDR_PARENT_CONFIDENCE_BUCKETS:
        rows = grouped_rows.get(confidence, [])
        sections.append(f"<h4>{escape(confidence.title())} confidence</h4>")
        if rows:
            sections.append(render_examples_html(headers, rows))
        else:
            sections.append("<p><em>No examples available.</em></p>")
    return "\n".join(sections)


def render_mapping_source_sections_html(mapping_source_counts, mapping_source_examples, total_rows):
    sections = []
    for source_key, label in MAPPING_SOURCE_COLUMNS:
        count = mapping_source_counts[source_key]["total"]
        if count == 0:
            continue
        share = f"{(count / total_rows * 100):.1f}%" if total_rows else "0.0%"
        headers, rows = mapping_source_examples[source_key]
        examples_html = (
            render_mdr_parent_examples_html(headers, rows)
            if source_key == "mdr_parent_fallback"
            else render_examples_html(headers, rows)
        )
        sections.append(
            "\n".join(
                [
                    f"<section id=\"source-{escape(source_key.replace('_', '-'))}\">",
                    f"<h2>{escape(label)} ({count} rows)</h2>",
                    f"<p>{escape(MAPPING_SOURCE_DEFINITIONS[source_key])}</p>",
                    f"<p><strong>Share of total rows:</strong> {escape(share)}</p>",
                    "<h3>Examples</h3>",
                    examples_html,
                    "</section>",
                ]
            )
        )
    return "\n".join(sections)


def render_mapping_source_sections_markdown(mapping_source_counts, mapping_source_examples, total_rows):
    parts = ["## Mapping Source Examples"]
    for source_key, label in MAPPING_SOURCE_COLUMNS:
        count = mapping_source_counts[source_key]["total"]
        if count == 0:
            continue
        share = f"{(count / total_rows * 100):.1f}%" if total_rows else "0.0%"
        headers, rows = mapping_source_examples[source_key]
        parts.extend(
            [
                "",
                f"## {label} ({count} rows)",
                "",
                MAPPING_SOURCE_DEFINITIONS[source_key],
                "",
                f"Share of total rows: `{share}`",
                "",
                "### Examples",
            ]
        )
        if source_key == "mdr_parent_fallback":
            for confidence in MDR_PARENT_CONFIDENCE_BUCKETS:
                bucket_rows = rows.get(confidence, [])
                parts.extend(
                    [
                        "",
                        f"#### {confidence.title()} confidence",
                        "",
                        markdown_table(headers, bucket_rows) if bucket_rows else "_No examples available._",
                    ]
                )
        else:
            parts.extend(
                [
                    "",
                    markdown_table(headers, rows),
                ]
            )
    return "\n".join(parts)


def render_mapping_source_summary_table(mapping_source_counts, total_rows):
    rows = [
        "<table>",
        "<thead><tr><th>Mapping source</th><th>Total rows</th><th>Share of total</th><th>REAC rows</th><th>INDI rows</th></tr></thead>",
        "<tbody>",
    ]
    for source_key, label in MAPPING_SOURCE_COLUMNS:
        counts = mapping_source_counts[source_key]
        if counts["total"] == 0:
            continue
        share = f"{(counts['total'] / total_rows * 100):.1f}%" if total_rows else "0.0%"
        rows.append(
            "<tr>"
            f"<td><a href=\"#source-{escape(source_key.replace('_', '-'))}\">{escape(label)}</a></td>"
            f"<td>{counts['total']}</td>"
            f"<td>{escape(share)}</td>"
            f"<td>{counts['REAC']}</td>"
            f"<td>{counts['INDI']}</td>"
            "</tr>"
        )
    rows.extend(["</tbody>", "</table>"])
    return "\n".join(rows)


def render_mapping_source_summary_table_markdown(mapping_source_counts, total_rows):
    rows = []
    for source_key, label in MAPPING_SOURCE_COLUMNS:
        counts = mapping_source_counts[source_key]
        if counts["total"] == 0:
            continue
        share = f"{(counts['total'] / total_rows * 100):.1f}%" if total_rows else "0.0%"
        rows.append(
            [
                f"[{label}](#source-{source_key.replace('_', '-')})",
                counts["total"],
                share,
                counts["REAC"],
                counts["INDI"],
            ]
        )
    return markdown_table(
        ["Mapping source", "Total rows", "Share of total", "REAC rows", "INDI rows"],
        rows,
    )


def row_sample_key(row, scope):
    payload = "\t".join(
        [
            scope,
            row.get(TYPE_COLUMN, ""),
            row.get(TERM_COLUMN, ""),
            row.get("meddra_codes", ""),
            row.get(PREFERRED_MAPPING_COLUMN, ""),
            row.get(MDR_PARENT_CODE_COLUMN, ""),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def pick_rows(rows, example_count, scope):
    if len(rows) <= example_count:
        return rows
    return sorted(rows, key=lambda row: row_sample_key(row, scope))[:example_count]


def source_specific_match_keys(row, accepted_manual_keys, manual_updates):
    matched = []
    for source_key in SOURCE_SPECIFIC_EXAMPLE_KEYS:
        if row_matches_mapping_source(row, source_key, accepted_manual_keys, manual_updates):
            matched.append(source_key)
    return matched


def pick_mapping_source_rows(rows, example_count, source_key, accepted_manual_keys, manual_updates):
    if source_key not in SOURCE_SPECIFIC_EXAMPLE_KEYS:
        return pick_rows(rows, example_count, f"mapping_source:{source_key}")

    ranked_rows = sorted(
        rows,
        key=lambda row: (
            0
            if source_specific_match_keys(row, accepted_manual_keys, manual_updates) == [source_key]
            else 1,
            len(source_specific_match_keys(row, accepted_manual_keys, manual_updates)),
            row_sample_key(row, f"mapping_source:{source_key}"),
        ),
    )
    return ranked_rows[:example_count]


def pick_mdr_parent_rows_by_confidence(rows, example_count, accepted_manual_keys, manual_updates):
    grouped_rows = {}
    for confidence in MDR_PARENT_CONFIDENCE_BUCKETS:
        bucket_rows = [
            row
            for row in rows
            if (row.get(MDR_PARENT_CONFIDENCE_COLUMN) or "").strip() == confidence
        ]
        grouped_rows[confidence] = pick_mapping_source_rows(
            bucket_rows,
            example_count,
            "mdr_parent_fallback",
            accepted_manual_keys,
            manual_updates,
        )
    return grouped_rows


def main():
    args = parse_args()
    in_path = Path(args.in_path).resolve(strict=False)
    out_path = Path(args.out_path).resolve(strict=False)
    md_out_path = out_path.with_suffix(".md")
    concept_path = Path(args.concept).resolve(strict=False)
    manual_updates_path = Path(args.manual_updates).resolve(strict=False)

    name_by_code = load_snomed_name_by_code(concept_path)
    manual_updates, accepted_manual_keys = load_manual_updates(manual_updates_path)

    total_rows = 0
    preferred_rows = 0
    mapping_source_counts = {
        source_key: {"total": 0, "REAC": 0, "INDI": 0}
        for source_key, _ in MAPPING_SOURCE_COLUMNS
    }
    mapping_source_candidates = defaultdict(list)

    with open(in_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            total_rows += 1
            row_type = (row.get(TYPE_COLUMN) or "").strip()
            if has_value(row, PREFERRED_MAPPING_COLUMN):
                preferred_rows += 1

            for source_key, _label in MAPPING_SOURCE_COLUMNS:
                if not row_matches_mapping_source(row, source_key, accepted_manual_keys, manual_updates):
                    continue
                mapping_source_counts[source_key]["total"] += 1
                if row_type in {"REAC", "INDI"}:
                    mapping_source_counts[source_key][row_type] += 1
                mapping_source_candidates[source_key].append(row)

    mapping_source_examples = {}
    for source_key, _label in MAPPING_SOURCE_COLUMNS:
        headers = mapping_source_example_headers(source_key)
        if source_key == "mdr_parent_fallback":
            sampled_groups = pick_mdr_parent_rows_by_confidence(
                mapping_source_candidates[source_key],
                args.examples,
                accepted_manual_keys,
                manual_updates,
            )
            rows = {
                confidence: [
                    mapping_source_example_cells(
                        row,
                        source_key,
                        name_by_code,
                        manual_updates,
                        accepted_manual_keys,
                    )
                    for row in sampled_groups[confidence]
                ]
                for confidence in MDR_PARENT_CONFIDENCE_BUCKETS
            }
        else:
            sampled_rows = pick_mapping_source_rows(
                mapping_source_candidates[source_key],
                args.examples,
                source_key,
                accepted_manual_keys,
                manual_updates,
            )
            rows = [
                mapping_source_example_cells(
                    row,
                    source_key,
                    name_by_code,
                    manual_updates,
                    accepted_manual_keys,
                )
                for row in sampled_rows
            ]
        mapping_source_examples[source_key] = (headers, rows)

    html_output = [
        "<!DOCTYPE html>",
        "<html lang=\"en\">",
        "<head>",
        "<meta charset=\"utf-8\">",
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
        f"<title>{escape(REPORT_TITLE)}</title>",
        "<style>",
        "body { font-family: Georgia, 'Times New Roman', serif; margin: 32px auto; max-width: 1100px; padding: 0 20px 48px; color: #1d1d1d; background: linear-gradient(180deg, #fbf7ef 0%, #ffffff 220px); }",
        "h1, h2, h3 { font-family: 'Avenir Next Condensed', 'Arial Narrow', sans-serif; letter-spacing: 0.02em; }",
        "h1 { margin-bottom: 0.3rem; }",
        "h2 { margin-top: 2.2rem; border-top: 2px solid #d8cdb5; padding-top: 1rem; }",
        "p, li { line-height: 1.45; }",
        "code { background: #f2eee5; padding: 0.1rem 0.3rem; border-radius: 4px; }",
        "table { width: 100%; border-collapse: collapse; margin: 1rem 0 1.4rem; background: rgba(255, 255, 255, 0.92); }",
        "th, td { text-align: left; vertical-align: top; padding: 0.7rem 0.8rem; border-bottom: 1px solid #ddd4c0; }",
        "th { background: #efe6d3; }",
        "</style>",
        "</head>",
        "<body>",
        f"<h1>{escape(REPORT_TITLE)}</h1>",
        f"<p><strong>Source:</strong> <code>{escape(str(in_path))}</code></p>",
        f"<p><strong>Total rows:</strong> {total_rows} <strong>Preferred mappings present:</strong> {preferred_rows}</p>",
        "<h2>Mapping Source Coverage</h2>",
        render_mapping_source_summary_table(mapping_source_counts, total_rows),
        render_mapping_source_sections_html(mapping_source_counts, mapping_source_examples, total_rows),
    ]

    html_output.extend(["</body>", "</html>"])

    with open(out_path, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(html_output))

    markdown_parts = [
        f"# {REPORT_TITLE}",
        "",
        f"- Source: `{in_path}`",
        f"- Total rows: `{total_rows}`",
        f"- Preferred mappings present: `{preferred_rows}`",
        "",
        "## Mapping Source Coverage",
        "",
        render_mapping_source_summary_table_markdown(mapping_source_counts, total_rows),
        "",
        render_mapping_source_sections_markdown(mapping_source_counts, mapping_source_examples, total_rows),
    ]

    with open(md_out_path, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(markdown_parts) + "\n")


if __name__ == "__main__":
    main()
