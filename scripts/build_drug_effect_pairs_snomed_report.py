#!/usr/bin/env python3
import argparse
import csv
import hashlib
import html
from collections import defaultdict
from pathlib import Path

from _paths import repo_path


REPORT_TITLE = "MedDRA-SNOMED Mapping Summary - Drug Labels and Offsides"
UNMATCHED_EXAMPLE_COUNT = 20
MANUAL_UNMATCHED_SECTION_PATH = repo_path(
    "nSIDES for REAL-KG",
    "drug_effect_pairs_unmatched_examples_section.html",
)
DIRECT_SOURCE_COLUMNS = [
    "text_match_codes",
    "meddra_map_codes",
    "snomed_map_codes",
    "ohdsi_codes",
]
SOURCE_SPECIFIC_EXAMPLE_KEYS = [
    *DIRECT_SOURCE_COLUMNS,
    "mdr_parent_fallback",
]
MDR_PARENT_CONFIDENCE_BUCKETS = ["low", "medium", "high"]
MAPPING_SOURCE_COLUMNS = [
    ("meddra_map_codes", "MedDRA->SNOMED map"),
    ("snomed_map_codes", "SNOMED->MedDRA map"),
    ("ohdsi_codes", "OHDSI"),
    ("text_match_codes", "UMLS/String text match"),
]
REPORT_SECTION_COLUMNS = [
    *MAPPING_SOURCE_COLUMNS,
    ("mdr_parent_fallback", "MedDRA parent fallback suggestions"),
    ("preferred_mapping_single", "Single preferred mapping identified"),
    ("preferred_mapping_multiple", "Multiple preferred mappings identified"),
]
BREAKDOWN_COLUMNS = [
    ("preferred_mapping_single", "Single preferred mapping identified"),
    ("preferred_mapping_multiple", "Multiple preferred mappings identified"),
    ("mdr_parent_fallback", "MedDRA parent fallback suggestions"),
    ("unmatched", "Unmatched"),
]
MAPPING_SOURCE_DEFINITIONS = {
    "meddra_map_codes": "Rows covered by the MedDRA-to-SNOMED mapping source.",
    "snomed_map_codes": "Rows covered by the reverse SNOMED-to-MedDRA mapping source.",
    "ohdsi_codes": "Rows covered by the OHDSI vocabulary mapping source.",
    "text_match_codes": (
        "Rows with a text-derived mapping signal from the effect name. In this report, "
        "UMLS CUI synonymy and normalized string matching are combined because they currently "
        "cover the same rows in the generated mapped output."
    ),
    "mdr_parent_fallback": (
        "Rows where no preferred mapping was retained and the pipeline emitted a fallback "
        "suggestion from a broader MedDRA parent term."
    ),
    "preferred_mapping_single": "Rows with exactly one preferred mapping code identified.",
    "preferred_mapping_multiple": "Rows with more than one preferred mapping code identified.",
}
PREFERRED_MAPPING_ALGORITHM_HTML = "\n".join(
    [
        "<section id=\"preferred-mapping-algorithm\">",
        "<h2>Preferred Mapping Algorithm</h2>",
        (
            "<p>The pipeline computes <code>preferred_mapping_codes</code> by applying the direct mapping "
            "sources in a fixed priority order: <code>MedDRA-&gt;SNOMED map</code>, "
            "<code>SNOMED-&gt;MedDRA map</code>, <code>OHDSI</code>, <code>UMLS CUI synonymy</code>, "
            "then <code>String match</code>.</p>"
        ),
        (
            "<p>For this report, <code>UMLS CUI synonymy</code> and <code>String match</code> are "
            "displayed as one combined text-derived source because both currently resolve through the same "
            "normalized MRCONSO term expansion and cover the same rows.</p>"
        ),
        (
            "<p>If the highest-priority source returns a single SNOMED code, that code becomes the preferred "
            "mapping. If it returns multiple codes, the resolver first narrows to any overlap with "
            "<code>String match</code> codes, then keeps only the codes with the strongest cross-source support "
            "across all direct mapping signals.</p>"
        ),
        (
            "<p>If more than one code still remains, a lexical tie-break compares the MedDRA term against the "
            "candidate SNOMED preferred labels and synonyms. Exact text matches, exact token matches, token "
            "overlap, missing or extra tokens, sequence similarity, and whether the match is the preferred "
            "SNOMED label rather than only a synonym are all used to decide whether one code clearly wins. "
            "If the lexical evidence still ties, the resolver can drop clearly non-clinical artifact concepts "
            "such as morphology or observable-only concepts when one or more condition-like SNOMED concepts "
            "remain. If no clear winner exists after that, multiple preferred codes are retained.</p>"
        ),
        (
            "<p>MedDRA parent fallback suggestions are calculated separately for unmapped rows and are shown in "
            "their own section. They do not overwrite <code>preferred_mapping_codes</code>.</p>"
        ),
        "</section>",
    ]
)
CONFIDENCE_LEVELS = ["high", "medium", "low", "none"]
CONFIDENCE_DEFINITIONS = {
    "high": "Direct code-map support or a strongly corroborated single preferred mapping.",
    "medium": "Usable mapping signal is present, but it relies more on lexical/UMLS evidence or a medium-confidence fallback.",
    "low": "Weak retained mapping evidence, usually text-derived only or a low-confidence MedDRA parent fallback.",
    "none": "No retained MedDRA-SNOMED mapping is present for the row.",
}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Build an HTML summary report for drug_effect_pairs_snomed.csv."
    )
    parser.add_argument(
        "--in",
        dest="in_path",
        default=repo_path("nSIDES for REAL-KG", "drug_effect_pairs_snomed.csv"),
        help="Input CSV path",
    )
    parser.add_argument(
        "--out",
        dest="out_path",
        default=repo_path("nSIDES for REAL-KG", "drug_effect_pairs_snomed_report.html"),
        help="Output HTML path",
    )
    parser.add_argument(
        "--examples",
        type=int,
        default=5,
        help="Number of examples per section",
    )
    parser.add_argument(
        "--delimiter",
        default=",",
        help="Input delimiter. Use '\\t' for TSV input.",
    )
    parser.add_argument(
        "--title",
        default=REPORT_TITLE,
        help="Report title.",
    )
    parser.add_argument(
        "--ingredient-column",
        default="ingredient_name",
        help="Column to display as the ingredient/drug field in examples.",
    )
    parser.add_argument(
        "--evidence-column",
        default="evidence_tier",
        help="Optional evidence/source-tier column to display in examples.",
    )
    parser.add_argument(
        "--manual-unmatched-section",
        default=MANUAL_UNMATCHED_SECTION_PATH,
        help="HTML snippet for the unmatched section. Use 'none' to render a generic section instead.",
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
    return len(parse_code_list(row.get("preferred_mapping_codes")))


def row_has_any_mapping_signal(row):
    return any(row_matches_mapping_source(row, source_key) for source_key, _label in REPORT_SECTION_COLUMNS)


def row_matches_mapping_source(row, source_key):
    if source_key == "text_match_codes":
        return has_value(row, "cui_codes") or has_value(row, "string_codes")
    if source_key in DIRECT_SOURCE_COLUMNS:
        return has_value(row, source_key)
    if source_key == "mdr_parent_fallback":
        return has_value(row, "mdr_parent_snomed_code")
    if source_key == "preferred_mapping_single":
        return preferred_mapping_count(row) == 1
    if source_key == "preferred_mapping_multiple":
        return preferred_mapping_count(row) > 1
    return False


def row_sample_key(row, scope, ingredient_column):
    payload = "\t".join(
        [
            scope,
            row.get(ingredient_column, ""),
            row.get("effect_meddra_id", ""),
            row.get("effect_name", ""),
            row.get("preferred_mapping_codes", ""),
            row.get("mdr_parent_snomed_code", ""),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def source_specific_match_keys(row):
    matched = []
    for source_key in SOURCE_SPECIFIC_EXAMPLE_KEYS:
        if row_matches_mapping_source(row, source_key):
            matched.append(source_key)
    return matched


def pick_rows(rows, example_count, source_key, ingredient_column, evidence_column):
    if len(rows) <= example_count:
        return rows
    if source_key in SOURCE_SPECIFIC_EXAMPLE_KEYS:
        ranked_rows = sorted(
            rows,
            key=lambda row: (
                0 if source_specific_match_keys(row) == [source_key] else 1,
                len(source_specific_match_keys(row)),
                row_sample_key(row, f"mapping_source:{source_key}", ingredient_column),
            ),
        )
    else:
        ranked_rows = sorted(
            rows,
            key=lambda row: row_sample_key(row, f"mapping_source:{source_key}", ingredient_column),
        )

    selected = ranked_rows[:example_count]
    if evidence_column and any((row.get(evidence_column) or "").strip() == "both" for row in ranked_rows) and not any(
        (row.get(evidence_column) or "").strip() == "both" for row in selected
    ):
        both_row = next(
            row for row in ranked_rows if (row.get(evidence_column) or "").strip() == "both"
        )
        selected = [both_row, *[row for row in selected if row != both_row]]
        selected = selected[:example_count]
    return selected


def source_support_summary(row):
    labels = []
    for source_key, label in MAPPING_SOURCE_COLUMNS:
        if source_key not in DIRECT_SOURCE_COLUMNS:
            continue
        if row_matches_mapping_source(row, source_key):
            labels.append(label)
    return ", ".join(labels)


def direct_mapping_source_keys(row):
    return [
        source_key
        for source_key, _label in MAPPING_SOURCE_COLUMNS
        if row_matches_mapping_source(row, source_key)
    ]


def render_confidence_summary_table(rows):
    counts = defaultdict(int)
    for row in rows:
        counts[(row.get("meddra_snomed_mapping_confidence") or "none").strip() or "none"] += 1
    items = [
        "<section id=\"mapping-confidence\">",
        "<h2>Mapping Confidence</h2>",
        "<table>",
        "<thead><tr><th>Confidence</th><th>Total rows</th><th>Share of total</th><th>Definition</th></tr></thead>",
        "<tbody>",
    ]
    total_rows = len(rows)
    for level in CONFIDENCE_LEVELS:
        count = counts.get(level, 0)
        share = f"{(count / total_rows * 100):.1f}%" if total_rows else "0.0%"
        items.append(
            "<tr>"
            f"<td>{escape(level)}</td>"
            f"<td>{count}</td>"
            f"<td>{escape(share)}</td>"
            f"<td>{escape(CONFIDENCE_DEFINITIONS[level])}</td>"
            "</tr>"
        )
    items.extend(["</tbody>", "</table>", "</section>"])
    return "\n".join(items)


def render_drug_match_summary_table(drug_counts, total_rows, ingredient_column):
    items = [
        "<section id=\"drug-match-summary\">",
        "<h2>Matched Drugs</h2>",
        (
            f"<p><strong>Total distinct drugs:</strong> {len(drug_counts)} "
            f"<strong>Matched row instances:</strong> {total_rows}</p>"
        ),
    ]
    if not ingredient_column:
        items.append("<p><em>No drug column was available for this report.</em></p>")
        items.append("</section>")
        return "\n".join(items)

    items.extend(
        [
            "<table>",
            (
                "<thead><tr><th>Drug</th><th>Matched row instances</th>"
                "<th>Share of total rows</th></tr></thead>"
            ),
            "<tbody>",
        ]
    )
    for drug_name, count in sorted(drug_counts.items(), key=lambda item: (-item[1], item[0])):
        share = f"{(count / total_rows * 100):.1f}%" if total_rows else "0.0%"
        items.append(
            "<tr>"
            f"<td><code>{escape(drug_name)}</code></td>"
            f"<td>{count}</td>"
            f"<td>{escape(share)}</td>"
            "</tr>"
        )
    items.extend(["</tbody>", "</table>", "</section>"])
    return "\n".join(items)


def mdr_parent_example_cells(row, ingredient_column, evidence_column):
    cells = [
        format_value(row.get(ingredient_column)),
        format_value(row.get("effect_meddra_id")),
        format_value(row.get("effect_name")),
        format_value(row.get("mdr_parent_snomed_code")),
        format_value(row.get("mdr_parent_snomed_string")),
        format_value(row.get("mdr_parent_snomed_confidence")),
        format_value(row.get("mdr_parent_snomed_reason")),
        format_value(row.get("mdr_parent_meddra_term")),
        format_value(row.get("mdr_parent_meddra_tty")),
    ]
    if evidence_column:
        cells.append(format_value(row.get(evidence_column)))
    return cells


def mapping_source_example_headers(source_key, ingredient_column, evidence_column):
    if source_key == "text_match_codes":
        headers = [
            ingredient_column,
            "effect_meddra_id",
            "effect_name",
            "text_match_codes",
            "text_match_strings",
            "preferred_mapping_codes",
            "preferred_mapping_strings",
        ]
        if evidence_column:
            headers.append(evidence_column)
        return headers
    if source_key in {"meddra_map_codes", "snomed_map_codes", "ohdsi_codes"}:
        headers = [
            ingredient_column,
            "effect_meddra_id",
            "effect_name",
            "source_codes",
            "source_strings",
            "preferred_mapping_codes",
            "preferred_mapping_strings",
        ]
        if evidence_column:
            headers.append(evidence_column)
        return headers
    if source_key == "mdr_parent_fallback":
        headers = [
            ingredient_column,
            "effect_meddra_id",
            "effect_name",
            "mdr_parent_snomed_code",
            "mdr_parent_snomed_string",
            "confidence",
            "reason",
            "meddra_parent_term",
            "meddra_parent_tty",
        ]
        if evidence_column:
            headers.append(evidence_column)
        return headers
    if source_key in {"preferred_mapping_single", "preferred_mapping_multiple"}:
        headers = [
            ingredient_column,
            "effect_meddra_id",
            "effect_name",
            "preferred_mapping_codes",
            "preferred_mapping_strings",
            "mapping_confidence",
            "mapping_confidence_score",
            "supporting_sources",
        ]
        if evidence_column:
            headers.append(evidence_column)
        return headers
    raise ValueError(f"Unhandled mapping source key: {source_key}")


def mapping_source_example_cells(row, source_key, ingredient_column, evidence_column):
    if source_key == "mdr_parent_fallback":
        return mdr_parent_example_cells(row, ingredient_column, evidence_column)
    if source_key == "text_match_codes":
        cells = [
            format_value(row.get(ingredient_column)),
            format_value(row.get("effect_meddra_id")),
            format_value(row.get("effect_name")),
            format_value(row.get("cui_codes")),
            format_value(row.get("cui_strings")),
            format_value(row.get("preferred_mapping_codes")),
            format_value(row.get("preferred_mapping_strings")),
        ]
        if evidence_column:
            cells.append(format_value(row.get(evidence_column)))
        return cells
    if source_key in {"meddra_map_codes", "snomed_map_codes", "ohdsi_codes"}:
        cells = [
            format_value(row.get(ingredient_column)),
            format_value(row.get("effect_meddra_id")),
            format_value(row.get("effect_name")),
            format_value(row.get(source_key)),
            format_value(row.get(source_key.replace("_codes", "_strings"))),
            format_value(row.get("preferred_mapping_codes")),
            format_value(row.get("preferred_mapping_strings")),
        ]
        if evidence_column:
            cells.append(format_value(row.get(evidence_column)))
        return cells
    if source_key in {"preferred_mapping_single", "preferred_mapping_multiple"}:
        cells = [
            format_value(row.get(ingredient_column)),
            format_value(row.get("effect_meddra_id")),
            format_value(row.get("effect_name")),
            format_value(row.get("preferred_mapping_codes")),
            format_value(row.get("preferred_mapping_strings")),
            format_value(row.get("meddra_snomed_mapping_confidence")),
            format_value(row.get("meddra_snomed_mapping_confidence_score")),
            format_value(source_support_summary(row)),
        ]
        if evidence_column:
            cells.append(format_value(row.get(evidence_column)))
        return cells
    raise ValueError(f"Unhandled mapping source key: {source_key}")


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


def render_mapping_source_summary_table(mapping_source_counts, total_rows, mapping_source_unique_counts):
    rows = [
        "<table>",
        (
            "<thead><tr><th>Mapping source</th><th>Total rows</th><th>Share of total</th>"
            "<th>Only-source contribution</th></tr></thead>"
        ),
        "<tbody>",
    ]
    for source_key, label in MAPPING_SOURCE_COLUMNS:
        count = mapping_source_counts[source_key]
        if count == 0:
            continue
        share = f"{(count / total_rows * 100):.1f}%" if total_rows else "0.0%"
        unique_count = mapping_source_unique_counts[source_key]
        unique_share = f"{(unique_count / total_rows * 100):.1f}%" if total_rows else "0.0%"
        rows.append(
            "<tr>"
            f"<td><a href=\"#source-{escape(source_key.replace('_', '-'))}\">{escape(label)}</a></td>"
            f"<td>{count}</td>"
            f"<td>{escape(share)}</td>"
            f"<td>{unique_count} ({escape(unique_share)})</td>"
            "</tr>"
        )
    rows.extend(["</tbody>", "</table>"])
    return "\n".join(rows)


def render_breakdown_summary_table(mapping_source_counts, total_rows, unmatched_count):
    rows = [
        "<table>",
        "<thead><tr><th>Breakdown</th><th>Total rows</th><th>Share of total</th></tr></thead>",
        "<tbody>",
    ]
    for source_key, label in BREAKDOWN_COLUMNS:
        count = unmatched_count if source_key == "unmatched" else mapping_source_counts[source_key]
        if count == 0:
            continue
        share = f"{(count / total_rows * 100):.1f}%" if total_rows else "0.0%"
        anchor = "unmatched-examples" if source_key == "unmatched" else f"source-{source_key.replace('_', '-')}"
        rows.append(
            "<tr>"
            f"<td><a href=\"#{escape(anchor)}\">{escape(label)}</a></td>"
            f"<td>{count}</td>"
            f"<td>{escape(share)}</td>"
            "</tr>"
        )
    rows.extend(["</tbody>", "</table>"])
    return "\n".join(rows)


def render_mapping_source_sections_html(mapping_source_counts, mapping_source_examples, total_rows):
    sections = []
    for source_key, label in REPORT_SECTION_COLUMNS:
        count = mapping_source_counts[source_key]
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


def pick_mdr_parent_rows_by_confidence(rows, example_count, ingredient_column, evidence_column):
    grouped_rows = {}
    for confidence in MDR_PARENT_CONFIDENCE_BUCKETS:
        bucket_rows = [
            row
            for row in rows
            if (row.get("mdr_parent_snomed_confidence") or "").strip() == confidence
        ]
        grouped_rows[confidence] = pick_rows(
            bucket_rows,
            example_count,
            "mdr_parent_fallback",
            ingredient_column,
            evidence_column,
        )
    return grouped_rows


def dedupe_unmatched_rows(rows, ingredient_column):
    seen = set()
    deduped = []
    for row in sorted(rows, key=lambda item: row_sample_key(item, "unmatched", ingredient_column)):
        key = (
            (row.get("effect_meddra_id") or "").strip(),
            (row.get("effect_name") or "").strip(),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    return deduped


def infer_likely_reason_no_match(row):
    effect_name = (row.get("effect_name") or "").strip()
    lower = effect_name.lower()

    product_issue_tokens = [
        "product ",
        "prescribing",
        "dispensing",
        "communication",
        "contamination",
        "discontinuation",
        "dose omission",
        "wrong patient",
        "incorrect route",
        "inappropriate schedule",
        "administration",
        "medication error",
    ]
    if any(token in lower for token in product_issue_tokens):
        return (
            "Medication-use or product-quality event wording. SNOMED often represents these as workflow, "
            "administration, prescribing, dispensing, or product-issue events under different phrases rather "
            "than one retained clinical finding mapped from the exact MedDRA term."
        )

    lab_tokens = [
        "blood ",
        "serum ",
        "plasma ",
        "urine ",
        "ketone",
        "creatinine",
        "ferritin",
        "hormone",
        "antibody",
        "titre",
        "level",
    ]
    result_tokens = [" increased", " decreased", " abnormal", " positive", " negative", " present"]
    if any(token in lower for token in lab_tokens) or any(token in lower for token in result_tokens):
        return (
            "Laboratory or assay-result wording. SNOMED usually models these as an observable or measurement "
            "with a high, low, abnormal, or present result, so the compact MedDRA phrase may not line up with "
            "one retained precoordinated concept."
        )

    if "daily activities" in lower or "personal independence" in lower:
        return (
            "Functional-status wording rather than a standard disorder label. SNOMED coverage is more likely "
            "to use dependence, impaired activities of daily living, or disability formulations under different wording."
        )

    if "multiple allergies" in lower:
        return (
            "Broad umbrella diagnosis. SNOMED more often represents specific allergy disorders or hypersensitivity "
            "states, so the generic MedDRA label does not collapse cleanly to one retained concept."
        )

    if "oedema" in lower or "edema" in lower:
        return (
            "Specialty phrasing or spelling-variant mismatch. The closest SNOMED concept may use a different preferred "
            "term such as a disease-specific edema formulation, so the exact MedDRA wording was not retained."
        )

    if "infection" in lower or "infected" in lower:
        return (
            "Infection wording likely needs a more specific organism or site formulation. SNOMED often prefers "
            "phrases like infection due to organism X or a site-qualified infection, which may not match this exact label."
        )

    lesion_tokens = ["rash", "blister", "blistering", "cyst", "lesion", "ulcer", "mucosal", "perineal", "oral "]
    if any(token in lower for token in lesion_tokens):
        return (
            "Compound site-and-lesion wording. SNOMED often uses a different preferred ordering or a more specific "
            "anatomic/site formulation, so the direct lexical mapping signal is weak for this exact MedDRA phrase."
        )

    return (
        "No direct retained MedDRA-to-SNOMED signal was found. The term likely needs a stronger lexical rewrite, "
        "a different preferred synonym, or a more explicit post-coordinated/result-style SNOMED representation."
    )


def render_generic_unmatched_section_html(
    total_unmatched_rows,
    unique_unmatched_rows,
    unmatched_rows,
    ingredient_column,
    evidence_column,
):
    headers = ["effect_meddra_id", "effect_name"]
    if ingredient_column:
        headers.append(ingredient_column)
    if evidence_column:
        headers.append(evidence_column)
    headers.append("likely_reason_no_match")
    example_rows = []
    for row in unmatched_rows[:UNMATCHED_EXAMPLE_COUNT]:
        cells = [
            format_value(row.get("effect_meddra_id")),
            format_value(row.get("effect_name")),
        ]
        if ingredient_column:
            cells.append(format_value(row.get(ingredient_column)))
        if evidence_column:
            cells.append(format_value(row.get(evidence_column)))
        cells.append(infer_likely_reason_no_match(row))
        example_rows.append(cells)
    return "\n".join(
        [
            "<section id=\"unmatched-examples\">",
            f"<h2>Unmatched Code Examples ({min(UNMATCHED_EXAMPLE_COUNT, len(example_rows))} examples)</h2>",
            (
                "<p>Representative MedDRA effect codes with no direct source hit, no preferred "
                "SNOMED mapping, and no retained MedDRA-parent fallback suggestion.</p>"
            ),
            (
                "<p><em>Likely reason</em> is a heuristic explanation inferred from the MedDRA wording, not a "
                "stored source field.</p>"
            ),
            (
                f"<p><strong>Total unmatched rows:</strong> {total_unmatched_rows} "
                f"<strong>Unique unmatched effect codes:</strong> {unique_unmatched_rows}</p>"
            ),
            render_examples_html(headers, example_rows) if example_rows else "<p><em>No unmatched rows.</em></p>",
            "</section>",
        ]
    )


def render_unmatched_section_html(
    total_unmatched_rows,
    unique_unmatched_rows,
    unmatched_rows,
    ingredient_column,
    evidence_column,
    manual_section_path,
):
    if manual_section_path and manual_section_path.lower() != "none":
        path = Path(manual_section_path).resolve(strict=False)
        if path.exists():
            with open(path, "r", encoding="utf-8") as f:
                section_html = f.read()
            return (
                section_html.replace("__TOTAL_UNMATCHED_ROWS__", str(total_unmatched_rows))
                .replace("__UNIQUE_UNMATCHED_EFFECT_CODES__", str(unique_unmatched_rows))
            )
    return render_generic_unmatched_section_html(
        total_unmatched_rows,
        unique_unmatched_rows,
        unmatched_rows,
        ingredient_column,
        evidence_column,
    )


def main():
    args = parse_args()
    in_path = Path(args.in_path).resolve(strict=False)
    out_path = Path(args.out_path).resolve(strict=False)
    delimiter = args.delimiter.encode("utf-8").decode("unicode_escape")

    with open(in_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter=delimiter)
        rows = list(reader)
        fieldnames = reader.fieldnames or []

    ingredient_column = args.ingredient_column if args.ingredient_column in fieldnames else ""
    evidence_column = args.evidence_column if args.evidence_column in fieldnames else ""

    total_rows = len(rows)
    preferred_rows = sum(1 for row in rows if has_value(row, "preferred_mapping_codes"))
    drug_counts = defaultdict(int)
    mapping_source_counts = defaultdict(int)
    mapping_source_unique_counts = defaultdict(int)
    mapping_source_candidates = defaultdict(list)
    unmatched_rows = []

    for row in rows:
        if ingredient_column:
            drug_name = (row.get(ingredient_column) or "").strip()
            if drug_name:
                drug_counts[drug_name] += 1
        if not row_has_any_mapping_signal(row):
            unmatched_rows.append(row)
        direct_keys = direct_mapping_source_keys(row)
        if len(direct_keys) == 1:
            mapping_source_unique_counts[direct_keys[0]] += 1
        for source_key, _label in REPORT_SECTION_COLUMNS:
            if not row_matches_mapping_source(row, source_key):
                continue
            mapping_source_counts[source_key] += 1
            mapping_source_candidates[source_key].append(row)

    mapping_source_examples = {}
    for source_key, _label in REPORT_SECTION_COLUMNS:
        headers = mapping_source_example_headers(source_key, ingredient_column, evidence_column)
        if source_key == "mdr_parent_fallback":
            sampled_groups = pick_mdr_parent_rows_by_confidence(
                mapping_source_candidates[source_key],
                args.examples,
                ingredient_column,
                evidence_column,
            )
            example_rows = {
                confidence: [
                    mapping_source_example_cells(row, source_key, ingredient_column, evidence_column)
                    for row in sampled_groups[confidence]
                ]
                for confidence in MDR_PARENT_CONFIDENCE_BUCKETS
            }
        else:
            sampled_rows = pick_rows(
                mapping_source_candidates[source_key],
                args.examples,
                source_key,
                ingredient_column,
                evidence_column,
            )
            example_rows = [
                mapping_source_example_cells(row, source_key, ingredient_column, evidence_column)
                for row in sampled_rows
            ]
        mapping_source_examples[source_key] = (headers, example_rows)

    unmatched_examples = dedupe_unmatched_rows(unmatched_rows, ingredient_column)

    html_output = [
        "<!DOCTYPE html>",
        "<html lang=\"en\">",
        "<head>",
        "<meta charset=\"utf-8\">",
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
        f"<title>{escape(args.title)}</title>",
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
        f"<h1>{escape(args.title)}</h1>",
        f"<p><strong>Total rows:</strong> {total_rows} <strong>Preferred mappings present:</strong> {preferred_rows}</p>",
        render_drug_match_summary_table(drug_counts, total_rows, ingredient_column),
        "<h2>Mapping Source Coverage</h2>",
        (
            "<p><strong>Only-source contribution</strong> counts rows where that source was the only direct "
            "mapping source present among MedDRA-&gt;SNOMED, SNOMED-&gt;MedDRA, OHDSI, and UMLS/String text match.</p>"
        ),
        render_mapping_source_summary_table(mapping_source_counts, total_rows, mapping_source_unique_counts),
        "<h2>Breakdown</h2>",
        render_breakdown_summary_table(mapping_source_counts, total_rows, len(unmatched_rows)),
        PREFERRED_MAPPING_ALGORITHM_HTML,
        render_confidence_summary_table(rows),
        render_mapping_source_sections_html(mapping_source_counts, mapping_source_examples, total_rows),
        render_unmatched_section_html(
            len(unmatched_rows),
            len(unmatched_examples),
            unmatched_examples,
            ingredient_column,
            evidence_column,
            args.manual_unmatched_section,
        ),
        "</body>",
        "</html>",
    ]

    with open(out_path, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(html_output))

    print(f"Wrote {out_path}.")


if __name__ == "__main__":
    main()
