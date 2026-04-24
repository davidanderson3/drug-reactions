#!/usr/bin/env python3

import argparse
import csv
import html
import re
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote

from _paths import repo_path


SECTION_ORDER = ["1", "4", "5", "6", "7", "8", "10", "12", "17"]
BUCKET_ORDER = [
    "Boxed warnings",
    "Indication conditions",
    "Contraindications",
    "Warnings and precautions",
    "Common clinical-trial reactions",
    "Other clinical-trial reactions",
    "Highlighted section 6 safety items",
    "Special safety findings",
    "Postmarketing reactions",
    "Drug interactions",
    "Drug interaction effects",
    "Use in specific populations",
    "Overdosage effects",
    "Clinical pharmacology",
    "Patient counseling",
]
DISPLAYABLE_SECTION8_CODES = {
    "77386006",   # Pregnancy
    "413712001",  # Lactation established
    "410601007",  # Child
    "426833005",  # Old age
    "236423003",  # Renal impairment
    "75183008",   # Hepatic impairment
}
DISPLAYABLE_SECTION8_TITLES = {
    "pregnancy",
    "lactation",
    "pediatric use",
    "geriatric use",
    "renal impairment",
    "hepatic impairment",
}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Build an HTML report from the unified DailyMed label-concepts CSV."
    )
    parser.add_argument(
        "--canonical-by-label",
        type=Path,
        default=repo_path("outputs", "reviews", "drug_label_glp-1_reactions_indications.csv"),
        help="Optional reviewed per-label canonical-concepts CSV. If present, the report uses it instead of raw concept rows.",
    )
    parser.add_argument(
        "--concepts",
        type=Path,
        default=repo_path("outputs", "cache", "dailymed_label_concepts.csv"),
        help="Unified label-concepts CSV.",
    )
    parser.add_argument(
        "--summary",
        type=Path,
        default=repo_path("outputs", "cache", "dailymed_label_concept_summary.csv"),
        help="Concept summary CSV.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=repo_path("outputs", "reports", "dailymed_GLP-1_label_concepts.html"),
        help="Output HTML path.",
    )
    parser.add_argument(
        "--title",
        default="GLP-1 DailyMed Label Concepts",
        help="Report title.",
    )
    parser.add_argument(
        "--include-concept-types",
        default="",
        help="Optional comma-delimited concept_type filter, for example 'indication,adverse_reaction'.",
    )
    return parser.parse_args()


def escape(value):
    return html.escape(str(value), quote=True)


def split_pipe_values(value):
    return [part.strip() for part in (value or "").split("|") if part.strip()]


def split_csv_values(value):
    return [part.strip() for part in (value or "").split(",") if part.strip()]


def parse_concept_type_filter(value):
    return {part.strip() for part in split_csv_values(value) if part.strip()}


def concept_type_label(value):
    labels = {
        "adverse_reaction": "adverse reactions",
        "indication": "indications",
        "boxed_warning": "boxed warnings",
        "contraindication": "contraindications",
        "warning": "warnings and precautions",
        "drug_interaction": "drug interactions",
        "drug_interaction_effect": "drug interaction effects",
        "use_in_specific_populations": "use in specific populations",
        "overdosage_effect": "overdosage effects",
        "clinical_pharmacology": "clinical pharmacology",
        "patient_counseling": "patient counseling",
    }
    return labels.get(value, value.replace("_", " "))


def format_readable_list(values):
    items = [item for item in values if item]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return ", ".join(items[:-1]) + f", and {items[-1]}"


def lower_no_punct(value):
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def row_has_multiple_preferred_codes(row):
    return len(split_csv_values(row.get("resolver_preferred_codes"))) > 1


def snomed_term_explicitly_mentioned(row):
    searchable = lower_no_punct(
        " ".join(
            part for part in ((row.get("source_subsection_title") or ""), (row.get("source_text") or "")) if part
        )
    )
    concept_term = lower_no_punct(row.get("concept_term") or "")
    return bool(concept_term) and concept_term in searchable


def is_displayable_concept_row(row):
    source_cache = (row.get("source_cache") or "").strip()
    section_number = (row.get("section_number") or "").strip()
    section_title = (row.get("section_title") or "").strip()
    concept_type = (row.get("concept_type") or "").strip()
    target_vocab = (row.get("target_vocab") or "").strip().upper()
    target_code = (row.get("target_code") or "").strip()
    concept_term = (row.get("concept_term") or "").strip()
    source_subsection_title = (row.get("source_subsection_title") or "").strip()
    source_text = (row.get("source_text") or "").strip()

    if row_has_multiple_preferred_codes(row):
        return False

    # Current stale full-label outputs for these sections are known to be noisy.
    if source_cache == "dailymed_full_label_sections":
        if section_number == "1" and section_title != "Boxed Warning":
            return False
        if section_number in {"10", "12", "17"}:
            return False

    # For section 8, keep only conservative title-derived population concepts.
    if section_number == "8":
        normalized_title = lower_no_punct(source_subsection_title or section_title)
        if normalized_title not in DISPLAYABLE_SECTION8_TITLES:
            return False
        if target_code not in DISPLAYABLE_SECTION8_CODES:
            return False
        return True

    # Cache-derived indication/reaction rows are already curated extractions; the explicit
    # mention gate is mainly needed to keep noisy full-label n-gram matches out of the report.
    if (
        source_cache == "dailymed_full_label_sections"
        and target_vocab == "SNOMEDCT_US"
        and not snomed_term_explicitly_mentioned(row)
    ):
        return False

    return True


def rxnav_rxcui_url(rxcui):
    return f"https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm={escape(rxcui)}"


def rxclass_class_url(class_id):
    return f"https://mor.nlm.nih.gov/RxClass/search?query={quote(str(class_id))}&searchBy=class"


def snomed_uts_url(code):
    return f"https://uts.nlm.nih.gov/uts/umls/vocabulary/SNOMEDCT_US/{escape(code)}"


def section_sort_key(value):
    if value in SECTION_ORDER:
        return (SECTION_ORDER.index(value), value)
    return (len(SECTION_ORDER), value)


def bucket_sort_key(value):
    if value in BUCKET_ORDER:
        return (BUCKET_ORDER.index(value), value)
    return (len(BUCKET_ORDER), value)


def load_concepts(path):
    rows = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows.extend(row for row in csv.DictReader(handle) if is_displayable_concept_row(row))
    return rows


def section_title_for_bucket(bucket):
    mapping = {
        "Boxed warnings": "Boxed Warning",
        "Indication conditions": "Indications and Usage",
        "Contraindications": "Contraindications",
        "Warnings and precautions": "Warnings and Precautions",
        "Common clinical-trial reactions": "Adverse Reactions",
        "Other clinical-trial reactions": "Adverse Reactions",
        "Highlighted section 6 safety items": "Adverse Reactions",
        "Special safety findings": "Adverse Reactions",
        "Postmarketing reactions": "Adverse Reactions",
        "Drug interactions": "Drug Interactions",
        "Drug interaction effects": "Drug Interactions",
        "Use in specific populations": "Use in Specific Populations",
        "Overdosage effects": "Overdosage",
        "Clinical pharmacology": "Clinical Pharmacology",
        "Patient counseling": "Patient Counseling Information",
    }
    return mapping.get(bucket, "")


def section_number_for_bucket(bucket):
    mapping = {
        "Boxed warnings": "1",
        "Indication conditions": "1",
        "Contraindications": "4",
        "Warnings and precautions": "5",
        "Common clinical-trial reactions": "6",
        "Other clinical-trial reactions": "6",
        "Highlighted section 6 safety items": "6",
        "Special safety findings": "6",
        "Postmarketing reactions": "6",
        "Drug interactions": "7",
        "Drug interaction effects": "7",
        "Use in specific populations": "8",
        "Overdosage effects": "10",
        "Clinical pharmacology": "12",
        "Patient counseling": "17",
    }
    return mapping.get(bucket, "")


def build_label_metadata(raw_concept_rows):
    metadata = {}
    for row in raw_concept_rows:
        key = (row["ingredient_id"], row["set_id"])
        metadata.setdefault(
            key,
            {
                "ingredient_id": row["ingredient_id"],
                "ingredient_name": row["ingredient_name"],
                "set_id": row["set_id"],
                "label_display_name": row["label_display_name"],
                "label_url": row.get("label_url") or "",
                "product_rxcuis": row.get("product_rxcuis") or "",
                "label_title": row.get("label_title") or "",
            },
        )
    return metadata


def load_canonical_concepts(path, raw_concept_rows):
    label_metadata = build_label_metadata(raw_concept_rows)
    rows = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            key = (row["ingredient_id"], row["set_id"])
            metadata = label_metadata.get(
                key,
                {
                    "label_url": "",
                    "product_rxcuis": "",
                    "label_title": row.get("label_title") or "",
                    "label_display_name": row.get("label_display_name") or "",
                },
            )
            bucket = row["concept_bucket"]
            section_title = section_title_for_bucket(bucket)
            section_number = section_number_for_bucket(bucket)
            rows.append(
                {
                    "ingredient_id": row["ingredient_id"],
                    "ingredient_name": row["ingredient_name"],
                    "set_id": row["set_id"],
                    "label_display_name": row["label_display_name"],
                    "label_url": metadata.get("label_url") or "",
                    "product_rxcuis": metadata.get("product_rxcuis") or "",
                    "label_title": row.get("label_title") or metadata.get("label_title") or "",
                    "section_number": section_number,
                    "section_title": section_title,
                    "concept_bucket": bucket,
                    "concept_term": row.get("extracted_term") or row.get("canonical_term") or "",
                    "concept_type": row["concept_type"],
                    "mapping_status": row.get("mapping_status") or ("mapped" if row.get("target_code") else "unmapped"),
                    "source_cache": "reviewed_canonical_concepts",
                    "source_subsection_title": next(
                        iter(split_pipe_values(row.get("interaction_headings"))),
                        "",
                    ),
                    "source_text": row.get("source_terms") or "",
                    "target_code": row.get("target_code") or "",
                    "target_vocab": row.get("target_vocab") or "",
                    "mapping_basis": row.get("mapping_basis") or "",
                    "mapping_source_term": row.get("mapping_source_term") or "",
                    "mapping_match_type": row.get("mapping_match_type") or "",
                    "resolver_string_codes": row.get("resolver_string_codes") or "",
                    "resolver_string_strings": row.get("resolver_string_strings") or "",
                    "resolver_cui_codes": row.get("resolver_cui_codes") or "",
                    "resolver_cui_strings": row.get("resolver_cui_strings") or "",
                    "resolver_pubmedbert_codes": row.get("resolver_pubmedbert_codes") or "",
                    "resolver_pubmedbert_strings": row.get("resolver_pubmedbert_strings") or "",
                    "resolver_preferred_codes": row.get("resolver_preferred_codes") or "",
                    "resolver_preferred_strings": row.get("resolver_preferred_strings") or "",
                    "resolver_mapping_confidence": row.get("resolver_mapping_confidence") or "",
                    "resolver_mapping_confidence_score": row.get("resolver_mapping_confidence_score") or "",
                    "resolver_mapping_confidence_basis": row.get("resolver_mapping_confidence_basis") or "",
                }
            )
    return rows


def load_summary(path):
    rows = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows.extend(csv.DictReader(handle))
    return rows


def filter_concept_rows(rows, allowed_concept_types):
    if not allowed_concept_types:
        return list(rows)
    return [
        row
        for row in rows
        if (row.get("concept_type") or "").strip() in allowed_concept_types
    ]


def summarize_overview(concept_rows):
    totals = {
        "labels": set(),
        "ingredients": set(),
        "rows": 0,
        "mapped_rows": 0,
        "buckets": defaultdict(lambda: {"rows": 0, "mapped_rows": 0, "labels": set(), "terms": set()}),
    }
    for row in concept_rows:
        totals["rows"] += 1
        totals["labels"].add(row["set_id"])
        totals["ingredients"].add(row["ingredient_id"])
        if row.get("mapping_status") == "mapped":
            totals["mapped_rows"] += 1
        bucket = totals["buckets"][row["concept_bucket"]]
        bucket["rows"] += 1
        if row.get("mapping_status") == "mapped":
            bucket["mapped_rows"] += 1
        bucket["labels"].add(row["set_id"])
        bucket["terms"].add(row["concept_term"])
    return totals


def summarize_resolver(concept_rows):
    summary = {
        "available": False,
        "mapped_rows": 0,
        "exact_rows": 0,
        "approximate_rows": 0,
        "string_supported_rows": 0,
        "cui_supported_rows": 0,
        "pubmedbert_supported_rows": 0,
        "single_preferred_rows": 0,
        "multi_preferred_rows": 0,
        "confidence_counts": Counter(),
    }
    for row in concept_rows:
        if not any(
            (row.get(column) or "").strip()
            for column in (
                "resolver_string_codes",
                "resolver_cui_codes",
                "resolver_pubmedbert_codes",
                "resolver_preferred_codes",
                "resolver_mapping_confidence",
            )
        ):
            continue
        summary["available"] = True
        if (row.get("mapping_status") or "").strip() != "mapped":
            continue
        summary["mapped_rows"] += 1
        if (row.get("mapping_match_type") or "").strip() == "exact":
            summary["exact_rows"] += 1
        elif (row.get("mapping_match_type") or "").strip():
            summary["approximate_rows"] += 1
        if split_csv_values(row.get("resolver_string_codes")):
            summary["string_supported_rows"] += 1
        if split_csv_values(row.get("resolver_cui_codes")):
            summary["cui_supported_rows"] += 1
        if split_csv_values(row.get("resolver_pubmedbert_codes")):
            summary["pubmedbert_supported_rows"] += 1
        preferred_code_count = len(split_csv_values(row.get("resolver_preferred_codes")))
        if preferred_code_count == 1:
            summary["single_preferred_rows"] += 1
        elif preferred_code_count > 1:
            summary["multi_preferred_rows"] += 1
        confidence = (row.get("resolver_mapping_confidence") or "").strip().lower()
        if confidence:
            summary["confidence_counts"][confidence] += 1
    return summary


def build_label_groups(concept_rows):
    by_ingredient = defaultdict(
        lambda: {
            "ingredient_name": "",
            "labels": {},
        }
    )
    for row in concept_rows:
        ingredient_id = row["ingredient_id"]
        set_id = row["set_id"]
        ingredient = by_ingredient[ingredient_id]
        ingredient["ingredient_name"] = row["ingredient_name"]
        label = ingredient["labels"].setdefault(
            set_id,
            {
                "set_id": set_id,
                "label_display_name": row["label_display_name"],
                "label_url": row["label_url"],
                "product_rxcuis": split_pipe_values(row.get("product_rxcuis")),
                "label_title": row.get("label_title") or "",
                "sections": defaultdict(lambda: defaultdict(list)),
            },
        )
        label["sections"][row["section_title"]][row["concept_bucket"]].append(row)
    return by_ingredient


def render_term(row):
    term = row["concept_term"]
    code = (row.get("target_code") or "").strip()
    target_vocab = (row.get("target_vocab") or "").strip().upper()
    if code and target_vocab == "SNOMEDCT_US":
        return f"<a href=\"{snomed_uts_url(code)}\">{escape(term)}</a>"
    if code and target_vocab == "RXNORM":
        return f"<a href=\"{rxnav_rxcui_url(code)}\">{escape(term)}</a>"
    if code and target_vocab == "RXCLASS":
        return f"<a href=\"{rxclass_class_url(code)}\">{escape(term)}</a>"
    return escape(term)


def render_bucket_rows(rows):
    return ", ".join(render_term(row) for row in rows)


def interaction_group_sort_key(group_rows):
    heading = next((row.get("source_subsection_title") or "" for row in group_rows if row.get("source_subsection_title")), "")
    if heading:
        return heading.lower()
    agents = [row for row in group_rows if row.get("concept_type") == "drug_interaction"]
    if agents:
        return sorted((row["concept_term"] for row in agents), key=str.lower)[0].lower()
    return ""


def render_interaction_section(bucket_map):
    grouped = defaultdict(list)
    for rows in bucket_map.values():
        for row in rows:
            group_key = row.get("source_subsection_title") or row.get("source_text") or ""
            grouped[group_key].append(row)

    blocks = []
    for _, group_rows in sorted(grouped.items(), key=lambda item: interaction_group_sort_key(item[1])):
        agents = sorted(
            [row for row in group_rows if row.get("concept_type") == "drug_interaction"],
            key=lambda row: row["concept_term"].lower(),
        )
        effects = sorted(
            [row for row in group_rows if row.get("concept_type") == "drug_interaction_effect"],
            key=lambda row: row["concept_term"].lower(),
        )
        heading = next((row.get("source_subsection_title") or "" for row in group_rows if row.get("source_subsection_title")), "")
        parts = []
        if heading:
            parts.append(f"<div class=\"interaction-block__heading\">{escape(heading)}</div>")
        if agents:
            parts.append(
                "<div class=\"interaction-line\">"
                "<span class=\"interaction-key\">Agents:</span> "
                + ", ".join(render_term(row) for row in agents)
                + "</div>"
            )
        if effects:
            parts.append(
                "<div class=\"interaction-line\">"
                "<span class=\"interaction-key\">Effects:</span> "
                + ", ".join(render_term(row) for row in effects)
                + "</div>"
            )
        blocks.append("<div class=\"interaction-block\">" + "".join(parts) + "</div>")
    return "".join(blocks) if blocks else "<em>(blank)</em>"


def render_product_rxcuis(rxcuis):
    if not rxcuis:
        return "<em>(blank)</em>"
    parts = [
        f"<a href=\"{rxnav_rxcui_url(rxcui)}\"><code>{escape(rxcui)}</code></a>"
        for rxcui in rxcuis
    ]
    return "<div class=\"product-rxcuis\">" + "<br>".join(parts) + "</div>"


def render_label_concepts(label):
    section_blocks = []
    for section_title in sorted(label["sections"], key=lambda value: section_sort_key(section_number_for_title(value))):
        bucket_map = label["sections"][section_title]
        if section_title == "Drug Interactions":
            section_blocks.append(
                "<div class=\"concept-section\">"
                f"<div class=\"concept-section__label\">{escape(section_title)}</div>"
                f"{render_interaction_section(bucket_map)}"
                "</div>"
            )
            continue
        bucket_blocks = []
        for bucket in sorted(bucket_map, key=bucket_sort_key):
            rows = sorted(bucket_map[bucket], key=lambda row: row["concept_term"].lower())
            bucket_blocks.append(
                "<div class=\"concept-bucket\">"
                f"<div class=\"concept-bucket__label\">{escape(bucket)} ({len(rows)})</div>"
                f"<div class=\"concept-bucket__terms\">{render_bucket_rows(rows)}</div>"
                "</div>"
            )
        section_blocks.append(
            "<div class=\"concept-section\">"
            f"<div class=\"concept-section__label\">{escape(section_title)}</div>"
            + "".join(bucket_blocks)
            + "</div>"
        )
    return "".join(section_blocks) if section_blocks else "<em>(blank)</em>"


def section_number_for_title(title):
    mapping = {
        "Boxed Warning": "1",
        "Indications and Usage": "1",
        "Contraindications": "4",
        "Warnings and Precautions": "5",
        "Adverse Reactions": "6",
        "Drug Interactions": "7",
        "Use in Specific Populations": "8",
        "Overdosage": "10",
        "Clinical Pharmacology": "12",
        "Patient Counseling Information": "17",
    }
    return mapping.get(title, "")


def render_overview_table(totals):
    rows = []
    for bucket, details in sorted(totals["buckets"].items(), key=lambda item: bucket_sort_key(item[0])):
        mapped_share = (details["mapped_rows"] / details["rows"]) if details["rows"] else 0.0
        rows.append(
            "<tr>"
            f"<td>{escape(bucket)}</td>"
            f"<td>{details['rows']}</td>"
            f"<td>{len(details['terms'])}</td>"
            f"<td>{len(details['labels'])}</td>"
            f"<td>{details['mapped_rows']}</td>"
            f"<td>{mapped_share:.1%}</td>"
            "</tr>"
        )
    return (
        "<table>"
        "<thead><tr><th>Concept Bucket</th><th>Concept rows</th><th>Distinct terms</th><th>Labels</th><th>Mapped rows</th><th>Mapped share</th></tr></thead>"
        "<tbody>"
        + "".join(rows)
        + "</tbody></table>"
    )


def summarize_matched_drugs(by_ingredient):
    reaction_buckets = {
        "Common clinical-trial reactions",
        "Other clinical-trial reactions",
        "Special safety findings",
        "Postmarketing reactions",
    }
    rows = []
    for ingredient in by_ingredient.values():
        label_count = len(ingredient["labels"])
        reaction_terms = set()
        indication_terms = set()
        for label in ingredient["labels"].values():
            for bucket_map in label["sections"].values():
                for bucket, bucket_rows in bucket_map.items():
                    if bucket in reaction_buckets:
                        reaction_terms.update(row["concept_term"] for row in bucket_rows)
                    elif bucket == "Indication conditions":
                        indication_terms.update(row["concept_term"] for row in bucket_rows)
        rows.append(
            {
                "ingredient_name": ingredient["ingredient_name"],
                "label_count": label_count,
                "reaction_term_count": len(reaction_terms),
                "indication_term_count": len(indication_terms),
            }
        )
    return sorted(rows, key=lambda row: row["ingredient_name"].lower())


def render_matched_drugs_table(matched_drugs):
    body_rows = []
    for row in matched_drugs:
        body_rows.append(
            "<tr>"
            f"<td><code>{escape(row['ingredient_name'])}</code></td>"
            f"<td>{row['label_count']}</td>"
            f"<td>{row['indication_term_count']}</td>"
            f"<td>{row['reaction_term_count']}</td>"
            "</tr>"
        )
    return (
        "<table id=\"matched-drugs\">"
        "<thead><tr><th>Ingredient</th><th>Matched labels</th><th>Distinct indications</th><th>Distinct reactions</th></tr></thead>"
        "<tbody>"
        + "".join(body_rows)
        + "</tbody></table>"
    )


def render_method_section(use_canonical_overlay, allowed_concept_types):
    if use_canonical_overlay:
        include_indications = not allowed_concept_types or "indication" in allowed_concept_types
        include_adverse = not allowed_concept_types or "adverse_reaction" in allowed_concept_types
        include_boxed = not allowed_concept_types or "boxed_warning" in allowed_concept_types

        scope_parts = []
        if include_indications:
            scope_parts.append("indications from the Indications and Usage section")
        if include_adverse:
            scope_parts.append(
                "adverse reactions from the Adverse Reactions section using paragraph, list, and table parsing with term normalization"
            )
        if include_boxed:
            scope_parts.append("boxed warnings from explicit boxed-warning headings and warning text")

        if not scope_parts:
            scope_sentence = (
                "<p>This reviewed report is filtered to the selected concept types from the current GLP-1 DailyMed labels.</p>"
            )
        elif len(scope_parts) == 1:
            scope_sentence = f"<p>This reviewed report includes {scope_parts[0]}. The source section context is retained for each concept.</p>"
        elif len(scope_parts) == 2:
            scope_sentence = (
                f"<p>This reviewed report includes {scope_parts[0]} and {scope_parts[1]}. "
                "The source section context is retained for each concept.</p>"
            )
        else:
            scope_sentence = (
                f"<p>This reviewed report includes {scope_parts[0]}, {scope_parts[1]}, and {scope_parts[2]}. "
                "The source section context is retained for each concept.</p>"
            )

        parts = [
            "<h2>Extraction Method</h2>",
            (
                "<p>We start with the current DailyMed label for each GLP-1 product and extract concepts from that "
                "label.</p>"
            ),
            scope_sentence,
            (
                "<p>The report displays a reviewed per-label canonical concept list derived from the raw extraction "
                "output. For the filtered indication, adverse-reaction, and boxed-warning views, the displayed concept text preserves the "
                "exact extracted label wording. Other section-specific review rules may still normalize or drop "
                "concepts, selected section headings can add extra concepts, and surviving rows are deduplicated "
                "within each label by canonical term, bucket, and concept type.</p>"
            ),
            (
                "<p>Adverse-reaction buckets are defined as follows: <strong>Common clinical-trial reactions</strong> "
                "are the main trial reactions explicitly presented as common adverse reactions; "
                "<strong>Other clinical-trial reactions</strong> are additional section 6 trial reactions that appear "
                "in the label but are not framed as the main common-reaction list; "
                "<strong>Postmarketing reactions</strong> are reactions listed under postmarketing experience. "
                "<strong>Special safety findings</strong> are notable safety findings surfaced separately from the "
                "routine reaction lists.</p>"
            ),
            (
                "<p>Vocabulary mapping is applied to the raw extracted concept table "
                "(<code>dailymed_label_concepts.csv</code>) after term normalization and deduplication. "
                "SNOMED-targeted concepts are passed through a staged resolver that combines normalized string "
                "matching, UMLS CUI support, local UMLS search when needed, and PubMedBERT reranking of candidate "
                "codes. The reviewed canonical list then reuses those vocabulary-code assignments when the same "
                "term, bucket-term pair, or accepted synonym has already been linked to a standard code; concepts "
                "without a reusable mapped row remain unmapped.</p>"
            ),
        ]
        return "\n".join(parts)
    parts = [
        "<h2>Extraction Method</h2>",
        (
            "<p>This version shows the first-pass extraction from the current GLP-1 DailyMed labels before final "
            "cleanup and review.</p>"
        ),
        (
            "<p>The pipeline scans the label text, collects likely indication and adverse-reaction concepts, and "
            "retains the label section where each item was found. Some items may still be duplicates, alternate "
            "names, or false positives in this raw view.</p>"
        ),
    ]
    return "\n".join(parts)


def render_resolver_summary_table(resolver_summary, use_canonical_overlay):
    if use_canonical_overlay:
        return ""
    if not resolver_summary["available"]:
        return (
            "<h2>Resolver Summary</h2>"
            "<p><em>The current concept CSV does not include the new resolver provenance fields yet.</em></p>"
        )
    mapped_rows = resolver_summary["mapped_rows"] or 1
    rows = [
        ("Mapped rows", resolver_summary["mapped_rows"]),
        ("Exact atom matches", resolver_summary["exact_rows"]),
        ("Rows with string support", resolver_summary["string_supported_rows"]),
        ("Rows with CUI support", resolver_summary["cui_supported_rows"]),
        ("Rows with PubMedBERT support", resolver_summary["pubmedbert_supported_rows"]),
        ("Single preferred code rows", resolver_summary["single_preferred_rows"]),
        ("Multiple preferred code rows", resolver_summary["multi_preferred_rows"]),
    ]
    html_rows = []
    for label, count in rows:
        share = f"{(count / mapped_rows):.1%}" if resolver_summary["mapped_rows"] else "0.0%"
        html_rows.append(
            "<tr>"
            f"<td>{escape(label)}</td>"
            f"<td>{count}</td>"
            f"<td>{share}</td>"
            "</tr>"
        )
    confidence_rows = []
    for level in ("high", "medium", "low", "none"):
        count = resolver_summary["confidence_counts"].get(level, 0)
        share = f"{(count / mapped_rows):.1%}" if resolver_summary["mapped_rows"] else "0.0%"
        confidence_rows.append(
            "<tr>"
            f"<td>{escape(level.title())}</td>"
            f"<td>{count}</td>"
            f"<td>{share}</td>"
            "</tr>"
        )
    return "\n".join(
        [
            "<h2>Resolver Summary</h2>",
            (
                "<p>The counts below are based on the shared SNOMED resolver provenance columns written into "
                "the DailyMed concept CSV. A row can have more than one support type at once.</p>"
            ),
            "<table>",
            "<thead><tr><th>Resolver signal</th><th>Mapped rows</th><th>Share of mapped rows</th></tr></thead>",
            "<tbody>",
            *html_rows,
            "</tbody></table>",
            "<table>",
            "<thead><tr><th>Resolver confidence</th><th>Mapped rows</th><th>Share of mapped rows</th></tr></thead>",
            "<tbody>",
            *confidence_rows,
            "</tbody></table>",
        ]
    )


def render_detail_table(by_ingredient):
    body_rows = []
    for ingredient_id, ingredient in sorted(
        by_ingredient.items(),
        key=lambda item: item[1]["ingredient_name"].lower(),
    ):
        labels = sorted(
            ingredient["labels"].values(),
            key=lambda label: label["label_display_name"].lower(),
        )
        for index, label in enumerate(labels):
            first_cell = ""
            if index == 0:
                first_cell = (
                    f"<td rowspan=\"{len(labels)}\"><code>{escape(ingredient['ingredient_name'])}</code></td>"
                )
            row_class = " class=\"label-subrow\"" if index > 0 else ""
            label_name = escape(label["label_display_name"]) if label["label_display_name"] else "(blank)"
            if label["label_url"]:
                label_name = f"<a href=\"{escape(label['label_url'])}\">{label_name}</a>"
            body_rows.append(
                f"<tr{row_class}>"
                f"{first_cell}"
                f"<td>{label_name}</td>"
                f"<td>{render_product_rxcuis(label['product_rxcuis'])}</td>"
                f"<td class=\"concepts-cell\">{render_label_concepts(label)}</td>"
                "</tr>"
            )
    return (
        "<table id=\"label-concepts\">"
        "<thead><tr><th>Ingredient</th><th>DailyMed Label</th><th>Product RXCUIs</th><th>Extracted Concepts</th></tr></thead>"
        "<tbody>"
        + "".join(body_rows)
        + "</tbody></table>"
    )


def main():
    args = parse_args()
    allowed_concept_types = parse_concept_type_filter(args.include_concept_types)
    raw_concept_rows = load_concepts(args.concepts)
    use_canonical_overlay = args.canonical_by_label.exists()
    concept_rows = (
        load_canonical_concepts(args.canonical_by_label, raw_concept_rows)
        if use_canonical_overlay
        else raw_concept_rows
    )
    raw_concept_rows = filter_concept_rows(raw_concept_rows, allowed_concept_types)
    concept_rows = filter_concept_rows(concept_rows, allowed_concept_types)
    summary_rows = load_summary(args.summary)
    by_ingredient = build_label_groups(concept_rows)
    matched_drugs = summarize_matched_drugs(by_ingredient)
    totals = summarize_overview(concept_rows)
    resolver_summary = summarize_resolver(raw_concept_rows)

    html_output = [
        "<!DOCTYPE html>",
        "<html lang=\"en\">",
        "<head>",
        "<meta charset=\"utf-8\">",
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
        f"<title>{escape(args.title)}</title>",
        "<style>",
        "body { font-family: Georgia, 'Times New Roman', serif; margin: 32px auto; max-width: 1280px; padding: 0 20px 48px; color: #1d1d1d; background: linear-gradient(180deg, #fbf7ef 0%, #ffffff 220px); }",
        "h1, h2 { font-family: 'Avenir Next Condensed', 'Arial Narrow', sans-serif; letter-spacing: 0.02em; }",
        "h1 { margin-bottom: 0.3rem; }",
        "h2 { margin-top: 2rem; border-top: 2px solid #d8cdb5; padding-top: 1rem; }",
        "p { line-height: 1.45; }",
        "table { width: 100%; border-collapse: collapse; margin: 1rem 0 1.4rem; background: rgba(255, 255, 255, 0.92); }",
        "th, td { text-align: left; vertical-align: top; padding: 0.7rem 0.8rem; border-bottom: 1px solid #ddd4c0; }",
        "th { background: #efe6d3; }",
        "th + th, td + td { border-left: 1px solid rgba(221, 212, 192, 0.7); }",
        "#label-concepts tbody tr + tr td { border-top: 1px solid #e5dcc9; }",
        "#label-concepts tbody tr.label-subrow td:first-child { border-left: 1px solid rgba(221, 212, 192, 0.7); }",
        "code { background: transparent; padding: 0; }",
        "a, a:visited, a:hover, a:active { color: #1f5e3b; text-decoration: none; }",
        ".concepts-cell { width: 52%; }",
        ".concept-section + .concept-section { margin-top: 0.75rem; padding-top: 0.75rem; border-top: 1px solid #d8cdb7; }",
        ".concept-section__label { font-weight: 700; margin-bottom: 0.35rem; }",
        ".concept-bucket { margin-left: 0.85rem; }",
        ".concept-bucket + .concept-bucket { margin-top: 0.55rem; padding-top: 0.5rem; border-top: 1px solid #ddd4c0; }",
        ".concept-bucket__label { font-weight: 600; color: #3c382f; margin-bottom: 0.16rem; font-size: 0.92em; }",
        ".concept-bucket__terms { margin-left: 0.85rem; }",
        ".interaction-block { margin-left: 0.85rem; }",
        ".interaction-block + .interaction-block { margin-top: 0.7rem; padding-top: 0.6rem; border-top: 1px solid #ddd4c0; }",
        ".interaction-block__heading { font-weight: 600; color: #3c382f; margin-bottom: 0.22rem; font-size: 0.92em; }",
        ".interaction-line + .interaction-line { margin-top: 0.14rem; }",
        ".interaction-key { font-weight: 600; }",
        ".product-rxcuis { font-size: 0.9rem; line-height: 1.35; }",
        "</style>",
        "</head>",
        "<body>",
        f"<h1>{escape(args.title)}</h1>",
        (
            "<p>This report summarizes information from the current GLP-1 DailyMed labels and organizes it by "
            "ingredient and product label. "
            + (
                "It presents a reviewed and standardized inventory of the indications and adverse reactions described "
                "in each label, with links to standard medical codes when available."
                if use_canonical_overlay
                else "It presents the initial extraction output before review and standardization."
            )
            + "</p>"
        ),
        (
            f"<p><strong>Labels:</strong> {len(totals['labels'])} "
            f"<strong>Ingredients:</strong> {len(totals['ingredients'])} "
            + (
                ""
                if use_canonical_overlay
                else f"<strong>Mapped rows:</strong> {totals['mapped_rows']}"
            )
            + "</p>"
        ),
        render_method_section(use_canonical_overlay, allowed_concept_types),
        "<h2>Concept Overview</h2>",
        render_overview_table(totals),
        render_resolver_summary_table(resolver_summary, use_canonical_overlay),
        "<h2>Matched Drugs</h2>",
        f"<p><strong>Total distinct drug ingredients:</strong> {len(matched_drugs)}</p>",
        render_matched_drugs_table(matched_drugs),
        "<h2>Label Concepts</h2>",
        render_detail_table(by_ingredient),
        "</body>",
        "</html>",
    ]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(html_output), encoding="utf-8")
    print(f"Wrote {args.out}")
    source_label = "reviewed canonical" if use_canonical_overlay else "raw extracted"
    print(f"Loaded {len(concept_rows)} {source_label} concept rows and {len(summary_rows)} summary rows.")


if __name__ == "__main__":
    main()
