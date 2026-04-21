#!/usr/bin/env python3
import argparse
import csv
import gzip
import hashlib
import html
import json
import math
import pickle
import re
import subprocess
from collections import defaultdict
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from _paths import (
    default_mrconso_path,
    default_mrrel_path,
    default_snomed_snapshot_root,
    repo_path,
)
from _local_umls_search import (
    DEFAULT_LOCAL_UMLS_SEARCH_URL,
    local_umls_top_snomed_candidates,
)
from suggest_unmapped_snomed import (
    build_concepts_by_code,
    candidate_cache_dependencies,
    collect_term_candidates,
    load_meddra_parent_index_cached,
    load_snomed_candidates_cached,
    suggest_from_meddra_parents,
    tokenize,
)


REPORT_TITLE = "MedDRA-SNOMED Mapping Summary - Drug Labels and Offsides"
UNMATCHED_EXAMPLE_COUNT = 20
MANUAL_UNMATCHED_SECTION_PATH = repo_path(
    "nSIDES for REAL-KG",
    "drug_effect_pairs_unmatched_examples_section.html",
)
DIRECT_SOURCE_COLUMNS = [
    "text_match_codes",
    "umls_api_codes",
    "meddra_map_codes",
    "snomed_map_codes",
    "snomed_broader_codes",
    "ohdsi_codes",
    "pubmedbert_codes",
]
SOURCE_SPECIFIC_EXAMPLE_KEYS = [
    *DIRECT_SOURCE_COLUMNS,
    "mdr_parent_fallback",
]
MDR_PARENT_CONFIDENCE_BUCKETS = ["low", "medium", "high"]
MAPPING_SOURCE_COLUMNS = [
    ("text_match_codes", "UMLS/String text match"),
    ("umls_api_codes", "Local UMLS search"),
    ("meddra_map_codes", "MedDRA->SNOMED map"),
    ("snomed_map_codes", "SNOMED->MedDRA map"),
    ("snomed_broader_codes", "SNOMED broader concept fallback"),
    ("ohdsi_codes", "OHDSI"),
    ("pubmedbert_codes", "PubMedBERT disambiguation"),
]
SUMMARY_MAPPING_SOURCE_COLUMNS = [
    *MAPPING_SOURCE_COLUMNS,
    ("mdr_parent_fallback", "MedDRA parent fallback suggestions"),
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
    "meddra_map_codes": "Aggregated drug-effect pairs covered by the MedDRA-to-SNOMED mapping source.",
    "snomed_map_codes": "Aggregated drug-effect pairs covered by the reverse SNOMED-to-MedDRA mapping source.",
    "ohdsi_codes": "Aggregated drug-effect pairs covered by the OHDSI vocabulary mapping source.",
    "umls_api_codes": (
        "Aggregated drug-effect pairs where the local UMLS search service at localhost:3000 contributed up to the "
        "top 3 fuzzy SNOMED candidates returned for the effect term with definitions excluded."
    ),
    "snomed_broader_codes": (
        "Aggregated drug-effect pairs that stayed unmatched after the direct mapping sources and were then retained "
        "as the immediate broader SNOMED parent of the best lexical candidate from the official SNOMED RF2 release."
    ),
    "pubmedbert_codes": (
        "Aggregated drug-effect pairs where the PubMedBERT-family semantic reranker narrowed an ambiguous direct-source "
        "preferred mapping set to a single retained code. It is not used here as a standalone identifier."
    ),
    "text_match_codes": (
        "Aggregated drug-effect pairs with a text-derived mapping signal from the effect name. In this report, "
        "UMLS CUI synonymy and normalized string matching are combined because they currently "
        "cover the same pairs in the generated mapped output."
    ),
    "mdr_parent_fallback": (
        "Aggregated drug-effect pairs where no preferred mapping was retained and the pipeline emitted a fallback "
        "suggestion from a broader MedDRA parent term."
    ),
    "preferred_mapping_single": "Aggregated drug-effect pairs with exactly one preferred mapping code identified.",
    "preferred_mapping_multiple": "Aggregated drug-effect pairs with more than one preferred mapping code identified.",
}
PREFERRED_MAPPING_ALGORITHM_HTML = "\n".join(
    [
        "<section id=\"preferred-mapping-algorithm\">",
        "<h2>Preferred Mapping Algorithm</h2>",
        (
            "<p>The pipeline computes <code>preferred_mapping_codes</code> by applying the direct mapping "
            "sources in a fixed priority order: <code>UMLS CUI synonymy</code>, "
            "<code>String match</code>, <code>MedDRA-&gt;SNOMED map</code>, "
            "<code>SNOMED-&gt;MedDRA map</code>, <code>Local UMLS search</code>, then "
            "<code>OHDSI</code>.</p>"
        ),
        (
            "<p>For this report, <code>UMLS CUI synonymy</code> and <code>String match</code> are still "
            "displayed as one combined text-derived source in the coverage tables because both resolve "
            "through the same normalized MRCONSO term expansion, even though the resolver now prefers "
            "<code>UMLS CUI synonymy</code> ahead of <code>String match</code>.</p>"
        ),
        (
            "<p>If the highest-priority source returns a single SNOMED code, that code becomes the preferred "
            "mapping. If it returns multiple codes, the resolver first narrows to any overlap with "
            "<code>String match</code> codes, then keeps only the codes with the strongest cross-source support "
            "across all direct mapping signals.</p>"
        ),
        (
            "<p><code>Local UMLS search</code> uses the workspace service at <code>http://localhost:3000/api/search</code> "
            "with <code>fuzzy=true</code> and <code>include_definitions=false</code>, and can currently contribute "
            "up to the top 3 SNOMED candidates returned for the effect term.</p>"
        ),
        (
            "<p>If no direct mapping source retains a code, the pipeline can still resolve the term to the next broader "
            "SNOMED concept. It does this by taking the strongest lexical SNOMED candidate from the official RF2 release, "
            "walking one <code>is-a</code> step upward, and retaining the best-scoring immediate parent when that broader "
            "concept still preserves enough of the original term.</p>"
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
            "<p>MedDRA parent fallback suggestions are calculated separately for unmapped drug-effect pairs and are shown in "
            "their own section. They do not overwrite <code>preferred_mapping_codes</code>.</p>"
        ),
        (
            "<p>After the direct map and text-derived signals are assembled, the pipeline can optionally apply "
            "<code>PubMedBERT semantic similarity</code> to rerank shortlisted SNOMED candidates. This is used "
            "not only for otherwise unmatched terms, but also for ambiguous text-derived candidate sets. When the "
            "semantic winner agrees with a retained preferred code, it is recorded as supporting evidence and can "
            "collapse a multi-code preferred set to one code.</p>"
        ),
        "</section>",
    ]
)
CONFIDENCE_LEVELS = ["high", "medium", "low", "none"]
CONFIDENCE_DEFINITIONS = {
    "high": "Direct code-map support, or a single preferred mapping backed by UMLS CUI synonymy or similarly strong corroboration.",
    "medium": "Usable mapping signal is present, but it relies more on lexical string evidence, OHDSI-only support, or a medium-confidence fallback.",
    "low": "Weak retained mapping evidence, usually text-derived only or a low-confidence MedDRA parent fallback.",
    "none": "No retained MedDRA-SNOMED mapping is present for the drug-effect pair.",
}
LABEL_SECTION_DISPLAY_ORDER = [
    "Indications",
    "Adverse reactions",
    "Contraindications",
    "Drug interactions",
]
REACTION_KIND_DISPLAY_ORDER = [
    "Common clinical-trial reactions",
    "Other clinical-trial reactions",
    "Special safety findings",
    "Postmarketing reactions",
]
REACTION_KIND_LABELS = {
    "common_clinical": "Common clinical-trial reactions",
    "other_clinical": "Other clinical-trial reactions",
    "special_safety": "Special safety findings",
    "postmarketing": "Postmarketing reactions",
}
TOP_FAERS_REACTIONS_PER_INGREDIENT = 10
WORST_MAPPING_EXAMPLE_COUNT = 20
UNMATCHED_RECOVERY_EXAMPLE_COUNT = 15
UNMATCHED_RECOVERY_BLOCKED_PHRASES = (
    "education",
    "assessment",
    "management",
    "screen",
    "test",
    "measurement",
    "analysis",
    "procedure",
    "observation",
    "history",
    "diet",
    "at risk",
    "people with",
)
UNMATCHED_RECOVERY_BLOCKED_EXTRA_TOKENS = {
    "congenital",
    "occupational",
    "perinatal",
    "newborn",
    "neonatal",
}
REACTION_KIND_TOOLTIPS = {
    "Common clinical-trial reactions": "Reactions explicitly presented in the label as common adverse reactions or in main adverse-reaction tables.",
    "Other clinical-trial reactions": "Other clinically relevant reactions described in section 6 trial text, but not clearly framed as the main common-adverse-reaction list.",
    "Special safety findings": "Notable safety findings surfaced in the label that are better interpreted separately from routine adverse reactions.",
    "Postmarketing reactions": "Reactions listed in the label's postmarketing experience section.",
}
ADVERSE_REACTIONS_TOOLTIP = (
    "Percentages show the share of current DailyMed labels where the adverse reaction appears."
)
SPECIAL_SAFETY_FINDING_TERMS = {
    "Breast cancer",
    "Cardiac conduction disorders",
    "Colorectal neoplasms",
    "Immunogenicity",
    "Increased blood creatine kinase",
    "Medullary thyroid carcinoma",
    "Papillary thyroid cancer",
    "Papillary thyroid carcinoma",
}
HIDDEN_REPORT_SECTIONS = {"Warnings"}
EXCLUDED_DAILYMED_SET_IDS = {
    "7b11f6ac-4c27-4748-9e65-22d4cf3adfb4",  # WEIGHT MANAGEMENT SAXENDA
}
HIDDEN_PRODUCT_CONTEXT_TERMS = ("insulin", "metformin")
DEFAULT_RXNORM_PRODUCT_CACHE_PATH = repo_path("outputs", "cache", "rxnorm_product_details.csv")
RXNORM_API_BASE = "https://rxnav.nlm.nih.gov/REST"
UNMATCHED_LOCAL_UMLS_TOP_N = 10
DEFAULT_LOCAL_UMLS_REPORT_SEARCH_LIMIT = 25
DEFAULT_LOCAL_UMLS_REPORT_TIMEOUT = 2.0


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
    parser.add_argument(
        "--drug-summary-mode",
        choices=("matched", "reactions"),
        default="matched",
        help="How to render the top drug summary section.",
    )
    parser.add_argument(
        "--reference-counts",
        default="",
        help="Optional current reference CSV used to override displayed product/label counts per ingredient.",
    )
    parser.add_argument(
        "--reference-rxcui-column",
        default="RxCUI",
        help="Ingredient RxCUI column in --reference-counts.",
    )
    parser.add_argument(
        "--reference-setid-column",
        default="SetID",
        help="Label SetID column in --reference-counts.",
    )
    parser.add_argument(
        "--reference-title-column",
        default="Title",
        help="Product/title column in --reference-counts.",
    )
    parser.add_argument(
        "--dailymed-indications",
        default=repo_path("outputs", "cache", "dailymed_indications.csv"),
        help="Optional CSV with indication terms mined from current DailyMed labels.",
    )
    parser.add_argument(
        "--dailymed-reaction-support",
        default=repo_path("outputs", "cache", "dailymed_adverse_reaction_support.csv"),
        help="Optional CSV with DailyMed label-level adverse-reaction support counts.",
    )
    parser.add_argument(
        "--dailymed-adverse-reactions",
        default=repo_path("outputs", "cache", "dailymed_adverse_reactions.csv"),
        help="Optional CSV with adverse reactions extracted directly from current DailyMed labels.",
    )
    parser.add_argument(
        "--rxnorm-product-cache",
        default=DEFAULT_RXNORM_PRODUCT_CACHE_PATH,
        help="CSV cache for Product RXCUI names fetched from the RxNorm API.",
    )
    parser.add_argument(
        "--local-umls-search-url",
        default=DEFAULT_LOCAL_UMLS_SEARCH_URL,
        help="Local UMLS search endpoint used to render unmatched-pair candidate tables.",
    )
    parser.add_argument(
        "--local-umls-search-limit",
        type=int,
        default=DEFAULT_LOCAL_UMLS_REPORT_SEARCH_LIMIT,
        help="Maximum number of raw local UMLS search results to inspect per unmatched term.",
    )
    parser.add_argument(
        "--local-umls-search-timeout",
        type=float,
        default=DEFAULT_LOCAL_UMLS_REPORT_TIMEOUT,
        help="Timeout in seconds for local UMLS search requests used in the report.",
    )
    parser.add_argument(
        "--snapshot-root",
        default=default_snomed_snapshot_root(),
        help="SNOMED CT RF2 Snapshot root directory for MedDRA parent fallback analysis.",
    )
    parser.add_argument(
        "--mrconso",
        default=str(default_mrconso_path()),
        help="MRCONSO.RRF path used for MedDRA parent fallback analysis.",
    )
    parser.add_argument(
        "--mrrel",
        default=str(default_mrrel_path()),
        help="MRREL.RRF path used for MedDRA parent fallback analysis.",
    )
    parser.add_argument(
        "--candidate-cache",
        default=repo_path("outputs", "cache", "snomed_suggestion_candidates.pkl.gz"),
        help="Cache path for the SNOMED suggestion candidate index.",
    )
    parser.add_argument(
        "--mdr-parent-cache-dir",
        default=repo_path("outputs", "cache"),
        help="Directory for cached MedDRA parent indexes.",
    )
    parser.add_argument(
        "--mdr-parent-min-score",
        type=float,
        default=0.75,
        help="Minimum MedDRA parent fallback score required for retention.",
    )
    return parser.parse_args()


def matched_report_intro_html(args):
    title = (args.title or "").lower()
    if "faers" not in title:
        return []

    return [
        "<h2>Pipeline Summary</h2>",
        (
            "<p>This FAERS report starts from the coded FAERS DRUG, REAC, and INDI tables, resolves reported products "
            "to ingredient RxCUIs, and keeps rows that match the target ingredient subset. Reported reactions that "
            "duplicate the recorded indication are removed, and the remaining ingredient-MedDRA pairs are aggregated "
            "across the FAERS subset.</p>"
        ),
        (
            "<p><strong>Scope note:</strong> this report keeps only <code>role_cod = PS</code> primary-suspect rows. "
            "Secondary-suspect, concomitant, and interacting rows are excluded to keep a tighter drug-event attribution "
            "signal. Preferred SNOMED mappings are then assigned from the direct mapping sources shown below, with "
            "MedDRA parent fallback retained separately only when no direct mapping is kept.</p>"
        ),
    ]


def should_exclude_dailymed_row(row):
    set_id = (row.get("SetID") or row.get("set_id") or "").strip()
    if set_id and set_id in EXCLUDED_DAILYMED_SET_IDS:
        return True
    drug = (row.get("Drug") or row.get("drugs") or "").strip().upper()
    if drug == "WEIGHT MANAGEMENT SAXENDA":
        return True
    return False


def escape(value):
    return html.escape(str(value), quote=True)


def format_value(value, fallback="(blank)"):
    value = (value or "").strip()
    return value if value else fallback


def has_value(row, column_name):
    return bool((row.get(column_name) or "").strip())


def resolve_ingredient_column(fieldnames, requested_column):
    if requested_column in fieldnames:
        return requested_column
    for candidate in (
        "ingredient_name",
        "ingredient_names",
        "drug_labels",
        "input_drug_names",
        "rxcui",
    ):
        if candidate in fieldnames:
            return candidate
    return ""


def ingredient_column_header(column_name):
    if not column_name:
        return ""
    if column_name in {"ingredient_name", "ingredient_names", "drug_labels", "input_drug_names"}:
        return "Drug"
    if column_name == "rxcui":
        return "RxCUI"
    return column_name


def parse_code_list(value):
    return [part.strip() for part in (value or "").replace("|", ",").split(",") if part.strip()]


def mapping_quality_rating_value(row):
    explicit = (row.get("meddra_snomed_mapping_quality_rating") or "").strip()
    if explicit:
        return explicit
    score_text = (row.get("meddra_snomed_mapping_confidence_score") or "").strip()
    if not score_text:
        return ""
    try:
        score = float(score_text)
    except ValueError:
        return ""
    score = max(0.0, min(score, 1.0))
    return str(max(1, min(10, int(math.ceil(score * 10)))))


def preferred_mapping_count(row):
    return len(parse_code_list(row.get("preferred_mapping_codes")))


def row_has_any_mapping_signal(row):
    return any(row_matches_mapping_source(row, source_key) for source_key, _label in REPORT_SECTION_COLUMNS)


def source_supports_retained_mapping(row, source_columns):
    preferred_codes = set(parse_code_list(row.get("preferred_mapping_codes")))
    if not preferred_codes:
        return False
    if isinstance(source_columns, str):
        source_columns = [source_columns]
    source_codes = set()
    for column_name in source_columns:
        source_codes.update(parse_code_list(row.get(column_name)))
    return bool(preferred_codes & source_codes)


def row_uses_manual_parent_fallback_retained_mapping(row):
    basis = (row.get("meddra_snomed_mapping_confidence_basis") or "").strip()
    return (
        has_value(row, "preferred_mapping_codes")
        and has_value(row, "mdr_parent_snomed_code")
        and basis.startswith("Manual broader MedDRA parent fallback")
    )


def row_matches_mapping_source(row, source_key):
    if source_key == "text_match_codes":
        if row_uses_manual_parent_fallback_retained_mapping(row):
            return False
        return source_supports_retained_mapping(row, ["cui_codes", "string_codes"])
    if source_key == "pubmedbert_codes":
        basis = (row.get("meddra_snomed_mapping_confidence_basis") or "").strip()
        return (
            has_value(row, "pubmedbert_codes")
            and "PubMedBERT semantic similarity" in basis
            and (row.get("pubmedbert_codes") or "").strip()
            == (row.get("preferred_mapping_codes") or "").strip()
        )
    if source_key in DIRECT_SOURCE_COLUMNS:
        if row_uses_manual_parent_fallback_retained_mapping(row):
            return False
        return source_supports_retained_mapping(row, source_key)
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
            str(scope or ""),
            str(row.get(ingredient_column, "") or ""),
            str(row.get("effect_meddra_id", "") or ""),
            str(row.get("effect_name", "") or ""),
            str(row.get("preferred_mapping_codes", "") or ""),
            str(row.get("mdr_parent_snomed_code", "") or ""),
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


def mapping_source_rank_key(row, source_key, ingredient_column):
    if source_key in SOURCE_SPECIFIC_EXAMPLE_KEYS:
        matched_keys = source_specific_match_keys(row)
        return (
            0 if matched_keys == [source_key] else 1,
            len(matched_keys),
            row_sample_key(row, f"mapping_source:{source_key}", ingredient_column),
        )
    return (row_sample_key(row, f"mapping_source:{source_key}", ingredient_column),)


def empty_example_collector(example_count):
    return {
        "limit": example_count,
        "rows": [],
        "best_both": None,
    }


def collect_ranked_example_row(collector, row, source_key, ingredient_column, evidence_column):
    rank_key = mapping_source_rank_key(row, source_key, ingredient_column)
    collector["rows"].append((rank_key, row))
    collector["rows"].sort(key=lambda item: item[0])
    if len(collector["rows"]) > collector["limit"]:
        collector["rows"].pop()
    if evidence_column and (row.get(evidence_column) or "").strip() == "both":
        current = collector["best_both"]
        if current is None or rank_key < current[0]:
            collector["best_both"] = (rank_key, row)


def collected_example_rows(collector, evidence_column):
    rows = [row for _rank_key, row in collector["rows"]]
    best_both = collector.get("best_both")
    if (
        evidence_column
        and best_both
        and not any((row.get(evidence_column) or "").strip() == "both" for row in rows)
    ):
        both_row = best_both[1]
        rows = [both_row, *[row for row in rows if row != both_row]]
        rows = rows[: collector["limit"]]
    return rows


def source_support_summary(row):
    if row_uses_manual_parent_fallback_retained_mapping(row):
        return "MedDRA parent fallback suggestion"
    labels = []
    for source_key, label in MAPPING_SOURCE_COLUMNS:
        if source_key not in DIRECT_SOURCE_COLUMNS:
            continue
        if row_matches_mapping_source(row, source_key):
            labels.append(label)
    return ", ".join(labels)


def matching_source_lines(row):
    if row_uses_manual_parent_fallback_retained_mapping(row):
        return ["MedDRA parent fallback suggestion only"]
    labels = [
        label
        for source_key, label in MAPPING_SOURCE_COLUMNS
        if source_key in DIRECT_SOURCE_COLUMNS and row_matches_mapping_source(row, source_key)
    ]
    if len(labels) == 1:
        return [f"{labels[0]} only"]
    return labels


def matching_source_value(row):
    return "|".join(matching_source_lines(row))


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
        "<thead><tr><th>Confidence</th><th>Total pairs</th><th>Share of total</th><th>Definition</th></tr></thead>",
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


def worst_mapping_rank(row):
    return (
        parse_float(row.get("meddra_snomed_mapping_confidence_score")) or 0.0,
        preferred_mapping_count(row),
        -(parse_int(row.get("supporting_drug_rows")) or 0),
        row.get("effect_name") or "",
        row.get("preferred_mapping_codes") or "",
        row.get("rxcui") or row.get("ingredient_name") or row.get("ingredient_names") or row.get("drug_labels") or "",
    )


def render_worst_mappings_section(rows, ingredient_column, limit):
    retained_rows = [row for row in rows if (row.get("preferred_mapping_codes") or "").strip()]
    if not retained_rows:
        return ""

    ranked_rows = sorted(retained_rows, key=worst_mapping_rank)[:limit]
    headers = [
        *( [ingredient_column_header(ingredient_column)] if ingredient_column else [] ),
        "effect_meddra_id",
        "effect_name",
        "preferred_mapping_codes",
        "preferred_mapping_strings",
        "mapping_confidence",
        "mapping_confidence_score",
        "mapping_quality_rating",
        "supporting_drug_rows",
        "supporting_sources",
        "mapping_basis",
    ]
    table_rows = []
    for row in ranked_rows:
        cells = []
        if ingredient_column:
            cells.append(format_value(row.get(ingredient_column)))
        cells.extend(
            [
                format_value(row.get("effect_meddra_id")),
                format_value(row.get("effect_name")),
                format_value(row.get("preferred_mapping_codes")),
                format_value(row.get("preferred_mapping_strings")),
                format_value(row.get("meddra_snomed_mapping_confidence")),
                format_value(row.get("meddra_snomed_mapping_confidence_score")),
                format_value(mapping_quality_rating_value(row)),
                format_value(row.get("supporting_drug_rows")),
                format_value(source_support_summary(row)),
                format_value(row.get("meddra_snomed_mapping_confidence_basis")),
            ]
        )
        table_rows.append(cells)

    return "\n".join(
        [
            "<section id=\"worst-mappings\">",
            "<h2>Weakest Retained Mappings</h2>",
            (
                "<p>Retained mappings ordered from weakest to strongest by mapping confidence score. "
                "This is intended as a review queue for mappings that were kept, but have the weakest evidence "
                "or rely on broader fallback logic.</p>"
            ),
            render_examples_html(headers, table_rows),
            "</section>",
        ]
    )


def split_pipe_values(value):
    text = (value or "").strip()
    if not text:
        return []
    return [part.strip() for part in text.split("|") if part.strip()]


def split_pipe_values_keep_empty(value):
    text = (value or "").strip()
    if not text:
        return []
    return [part.strip() for part in text.split("|")]


def parse_int(value):
    text = (value or "").strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def parse_float(value):
    text = (value or "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def load_reference_counts(path, rxcui_column, setid_column, title_column):
    if not path:
        return {}
    counts = {}
    with open(Path(path), "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if should_exclude_dailymed_row(row):
                continue
            ingredient_id = (row.get(rxcui_column) or "").strip()
            if not ingredient_id:
                continue
            summary = counts.setdefault(
                ingredient_id,
                {
                    "set_ids": set(),
                    "titles": set(),
                },
            )
            set_id = (row.get(setid_column) or "").strip()
            title = (row.get(title_column) or "").strip()
            if set_id:
                summary["set_ids"].add(set_id)
            if title:
                summary["titles"].add(title)
    return {
        ingredient_id: {
            "current_label_count": len(summary["set_ids"]),
            "current_product_count": len(summary["titles"]) or len(summary["set_ids"]),
        }
        for ingredient_id, summary in counts.items()
    }


def reference_alias_rank(alias_types):
    alias_set = set(alias_types)
    if "brand" in alias_set:
        return 0
    if "generic_title" in alias_set:
        return 1
    if "combo_brand" in alias_set:
        return 2
    if "dailymed_title" in alias_set:
        return 3
    if "manual_ingredient" in alias_set:
        return 4
    return 5


def reference_date_rank(value):
    text = (value or "").strip()
    if not text:
        return 0
    return int(text.replace("-", ""))


def dailymed_label_url(set_id):
    normalized = (set_id or "").strip()
    if not normalized:
        return ""
    return f"https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid={escape(normalized)}"


def is_multi_ingredient_product(alias_types, title):
    alias_set = set(alias_types or [])
    if "combo_brand" in alias_set:
        return True
    title_text = (title or "").upper()
    core_title = title_text.split("[", 1)[0]
    if "(" not in core_title or ")" not in core_title:
        return False
    first_paren = core_title.split("(", 1)[1].split(")", 1)[0]
    return " AND " in first_paren


def extract_coingredient_note(title, ingredient_name):
    title_text = (title or "").strip()
    if not title_text:
        return ""
    core_title = title_text.split("[", 1)[0]
    if "(" not in core_title or ")" not in core_title:
        return ""
    first_paren = core_title.split("(", 1)[1].split(")", 1)[0].strip()
    if " AND " not in first_paren:
        return ""
    current = (ingredient_name or "").strip().upper()
    parts = [part.strip() for part in first_paren.split(" AND ") if part.strip()]
    others = [part.lower() for part in parts if part.upper() != current]
    if not others:
        return ""
    return f"with {' and '.join(others)}"


def rxnav_rxcui_url(rxcui):
    normalized = (rxcui or "").strip()
    if not normalized:
        return ""
    return (
        "https://mor.nlm.nih.gov/RxNav/search"
        f"?searchBy=RXCUI&searchTerm={escape(normalized)}"
    )


def umls_snomed_url(code):
    normalized = (code or "").strip()
    if not normalized:
        return ""
    if not normalized.isdigit():
        return ""
    return f"https://uts.nlm.nih.gov/uts/umls/vocabulary/SNOMEDCT_US/{escape(normalized)}"


def hide_product_context_text(value):
    text = (value or "").strip()
    lower_text = text.lower()
    if any(term in lower_text for term in HIDDEN_PRODUCT_CONTEXT_TERMS):
        return ""
    return text


def render_code_cell(header, value):
    text = str(value or "")
    if header == "Matching sources":
        lines = [part.strip() for part in text.split("|") if part.strip()]
        if not lines:
            return f"<code>{escape(text)}</code>"
        return "".join(
            f"<div class=\"matching-source-line\"><code>{escape(line)}</code></div>"
            for line in lines
        )
    if header not in {"source_codes", "preferred_mapping_codes", "mdr_parent_snomed_code"}:
        return f"<code>{escape(text)}</code>"
    codes = parse_code_list(text)
    if not codes:
        return f"<code>{escape(text)}</code>"
    rendered = []
    for code in codes:
        url = umls_snomed_url(code)
        if url:
            rendered.append(f"<a href=\"{url}\"><code>{escape(code)}</code></a>")
        else:
            rendered.append(f"<code>{escape(code)}</code>")
    return "<br>".join(rendered)


def render_term_link(term, snomed_code):
    text = (term or "").strip()
    if not text:
        return ""
    url = umls_snomed_url(snomed_code)
    if not url:
        return escape(text)
    return f"<a href=\"{url}\">{escape(text)}</a>"


def load_rxnorm_product_detail_cache(path):
    if not path:
        return {}
    cache_path = Path(path)
    if not cache_path.exists():
        return {}
    lookup = {}
    with cache_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            rxcui = (row.get("rxcui") or "").strip()
            if not rxcui:
                continue
            lookup[rxcui] = {
                "name": (row.get("rxnorm_name") or "").strip(),
                "status": (row.get("status") or "").strip() or "cached",
            }
    return lookup


def save_rxnorm_product_detail_cache(path, lookup):
    if not path:
        return
    cache_path = Path(path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with cache_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["rxcui", "rxnorm_name", "status"])
        writer.writeheader()
        for rxcui in sorted(lookup):
            entry = lookup[rxcui] or {}
            writer.writerow(
                {
                    "rxcui": rxcui,
                    "rxnorm_name": (entry.get("name") or "").strip(),
                    "status": (entry.get("status") or "").strip() or "cached",
                }
            )


def fetch_rxnorm_product_name(rxcui):
    properties_url = f"{RXNORM_API_BASE}/rxcui/{rxcui}/properties.json"
    with urlopen(properties_url, timeout=20) as response:
        payload = json.load(response)
    properties = payload.get("properties") or {}
    name = (properties.get("name") or "").strip()
    if name:
        return name
    all_properties_url = f"{RXNORM_API_BASE}/rxcui/{rxcui}/allProperties.json?prop=all"
    with urlopen(all_properties_url, timeout=20) as response:
        payload = json.load(response)
    for prop in ((payload.get("propConceptGroup") or {}).get("propConcept") or []):
        if (prop.get("propName") or "").strip().lower() == "rxnorm name":
            name = (prop.get("propValue") or "").strip()
            if name:
                return name
    return ""


def collect_reference_product_rxcuis(reference_label_products):
    rxcuis = set()
    for products in reference_label_products.values():
        for product in products:
            for rxcui in product.get("product_rxcuis") or []:
                if rxcui:
                    rxcuis.add(rxcui)
    return rxcuis


def resolve_rxnorm_product_names(product_rxcuis, cache_path):
    lookup = load_rxnorm_product_detail_cache(cache_path)
    changed = False
    for rxcui in sorted({value for value in product_rxcuis if value}):
        if rxcui in lookup and (lookup[rxcui].get("status") or "") in {"ok", "missing", "cached"}:
            continue
        try:
            name = fetch_rxnorm_product_name(rxcui)
            lookup[rxcui] = {
                "name": name,
                "status": "ok" if name else "missing",
            }
        except (OSError, URLError, ValueError):
            lookup[rxcui] = {
                "name": "",
                "status": "error",
            }
        changed = True
    if changed:
        save_rxnorm_product_detail_cache(cache_path, lookup)
    return {rxcui: (entry.get("name") or "").strip() for rxcui, entry in lookup.items()}


def load_reference_label_products(path, rxcui_column, setid_column):
    if not path:
        return {}
    grouped = {}
    with open(Path(path), "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if should_exclude_dailymed_row(row):
                continue
            ingredient_id = (row.get(rxcui_column) or "").strip()
            if not ingredient_id:
                continue
            set_id = (row.get(setid_column) or "").strip()
            if not set_id:
                continue
            title = (row.get("Title") or "").strip()
            drug = (row.get("Drug") or "").strip()
            alias_type = (row.get("AliasType") or "").strip()
            published = (row.get("PublishedDate") or "").strip()
            product_rxcui = (row.get("ProductRxCUI") or "").strip()
            key = (ingredient_id, set_id or title or drug or "title-only")
            summary = grouped.setdefault(
                key,
                {
                    "ingredient_id": ingredient_id,
                    "ingredient_name": (row.get("Ingredient") or "").strip(),
                    "set_id": set_id,
                    "titles": set(),
                    "brand_drugs": set(),
                    "generic_drugs": set(),
                    "combo_drugs": set(),
                    "other_drugs": set(),
                    "alias_types": set(),
                    "latest_date": "",
                    "product_rxcuis": set(),
                },
            )
            if title:
                summary["titles"].add(title)
            if drug:
                if alias_type == "brand":
                    summary["brand_drugs"].add(drug)
                elif alias_type == "generic_title":
                    summary["generic_drugs"].add(drug)
                elif alias_type == "combo_brand":
                    summary["combo_drugs"].add(drug)
                elif alias_type != "dailymed_title":
                    summary["other_drugs"].add(drug)
            if alias_type:
                summary["alias_types"].add(alias_type)
            if published and published > summary["latest_date"]:
                summary["latest_date"] = published
            if product_rxcui:
                for value in split_pipe_values(product_rxcui):
                    if value:
                        summary["product_rxcuis"].add(value)

    by_ingredient = defaultdict(list)
    for summary in grouped.values():
        if summary["brand_drugs"]:
            display_drugs = sorted(summary["brand_drugs"])
        elif summary["generic_drugs"]:
            display_drugs = sorted(summary["generic_drugs"])
        elif summary["combo_drugs"]:
            display_drugs = sorted(summary["combo_drugs"])
        elif summary["other_drugs"]:
            display_drugs = sorted(summary["other_drugs"])
        else:
            display_drugs = []
        authoritative_drug = " / ".join(display_drugs) if display_drugs else ""
        authoritative_title = (
            sorted(summary["titles"])[0]
            if summary["titles"]
            else ""
        )
        candidate_key = (
            reference_alias_rank(summary["alias_types"]),
            -reference_date_rank(summary["latest_date"]),
            authoritative_drug or authoritative_title,
        )
        by_ingredient[summary["ingredient_id"]].append(
            {
                "sort_key": candidate_key,
                "ingredient_name": summary["ingredient_name"],
                "authoritative_title": authoritative_title,
                "authoritative_drug": authoritative_drug or authoritative_title,
                "authoritative_date": summary["latest_date"],
                "authoritative_set_id": summary["set_id"],
                "product_rxcuis": sorted(summary["product_rxcuis"]),
                "is_multi_ingredient": is_multi_ingredient_product(
                    summary["alias_types"], authoritative_title
                ),
                "co_ingredient_note": extract_coingredient_note(
                    authoritative_title, summary["ingredient_name"]
                ),
                "product_row_mode": True,
            }
        )
    for ingredient_id, products in by_ingredient.items():
        by_ingredient[ingredient_id] = sorted(products, key=lambda item: item["sort_key"])
    return by_ingredient


def load_dailymed_indications(path):
    cache_path = Path(path)
    if not cache_path.exists():
        return {}
    by_ingredient = defaultdict(dict)
    with cache_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if should_exclude_dailymed_row(row):
                continue
            ingredient_id = (row.get("ingredient_id") or "").strip()
            if not ingredient_id:
                continue
            terms = split_pipe_values(row.get("indication_terms"))
            codes = split_pipe_values_keep_empty(row.get("indication_snomed_codes"))
            if len(codes) < len(terms):
                codes.extend([""] * (len(terms) - len(codes)))
            for term, code in zip(terms, codes):
                entry = {"term": term, "snomed_code": code}
                current = by_ingredient[ingredient_id].get(term)
                if current is None or (not current.get("snomed_code") and code):
                    by_ingredient[ingredient_id][term] = entry
    return {
        ingredient_id: list(term_map.values())
        for ingredient_id, term_map in by_ingredient.items()
    }


def load_dailymed_reaction_support(path):
    cache_path = Path(path)
    if not cache_path.exists():
        return {}
    support = {}
    with cache_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            ingredient_id = (row.get("ingredient_id") or "").strip()
            effect_name = (row.get("effect_name") or "").strip()
            if not ingredient_id or not effect_name:
                continue
            support[(ingredient_id, effect_name)] = {
                "label_total": parse_int(row.get("current_label_count")),
                "label_instances": parse_int(row.get("matched_label_count")),
                "support_ratio": parse_float(row.get("matched_label_ratio")),
            }
    return support


def load_dailymed_adverse_reactions(path):
    cache_path = Path(path)
    if not cache_path.exists():
        return {}
    by_ingredient = defaultdict(
        lambda: {
            "set_ids": set(),
            "reaction_sets": defaultdict(set),
            "reaction_codes": {},
            "reaction_kinds": defaultdict(set),
        }
    )
    with cache_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if should_exclude_dailymed_row(row):
                continue
            ingredient_id = (row.get("ingredient_id") or "").strip()
            set_id = (row.get("set_id") or "").strip()
            if not ingredient_id or not set_id:
                continue
            if (row.get("fetch_status") or "").strip().lower() not in {"", "ok", "ok-html-fallback"}:
                continue
            summary = by_ingredient[ingredient_id]
            summary["set_ids"].add(set_id)
            terms = split_pipe_values(row.get("reaction_terms"))
            kinds = split_pipe_values_keep_empty(row.get("reaction_categories"))
            codes = split_pipe_values_keep_empty(row.get("reaction_snomed_codes"))
            if len(kinds) < len(terms):
                kinds.extend([""] * (len(terms) - len(kinds)))
            if len(codes) < len(terms):
                codes.extend([""] * (len(terms) - len(codes)))
            for term, kind, code in zip(terms, kinds, codes):
                summary["reaction_sets"][term].add(set_id)
                if code and term not in summary["reaction_codes"]:
                    summary["reaction_codes"][term] = code
                if kind:
                    summary["reaction_kinds"][term].add(kind)

    structured = {}
    for ingredient_id, summary in by_ingredient.items():
        label_total = len(summary["set_ids"])
        reaction_rows = {}
        for term, set_ids in summary["reaction_sets"].items():
            label_instances = len(set_ids)
            support_ratio = (label_instances / label_total) if label_total else 0.0
            kind_labels = sorted(
                (
                    REACTION_KIND_LABELS.get(kind, kind.replace("_", " ").title())
                    for kind in summary["reaction_kinds"].get(term, ())
                    if kind
                ),
                key=lambda value: (
                    REACTION_KIND_DISPLAY_ORDER.index(value)
                    if value in REACTION_KIND_DISPLAY_ORDER
                    else len(REACTION_KIND_DISPLAY_ORDER),
                    value,
                ),
            )
            reaction_kind = kind_labels[0] if kind_labels else "Other clinical-trial reactions"
            if term in SPECIAL_SAFETY_FINDING_TERMS:
                reaction_kind = "Special safety findings"
            reaction_rows[term] = {
                "sort_key": (-label_instances, -support_ratio, term.lower()),
                "label_total": label_total,
                "label_instances": label_instances,
                "support_ratio": support_ratio,
                "snomed_code": summary["reaction_codes"].get(term, ""),
                "reaction_kind": reaction_kind,
            }
        structured[ingredient_id] = {
            "Adverse reactions": {
                "source_mode": "dailymed_direct",
                "reaction_rows": reaction_rows,
                "full_support_reaction_count": sum(
                    1 for details in reaction_rows.values() if details["support_ratio"] == 1.0
                ),
                "partial_support_reaction_count": sum(
                    1 for details in reaction_rows.values() if details["support_ratio"] not in (0.0, 1.0)
                ),
            }
        }
    return structured


def load_dailymed_available_set_ids(path):
    cache_path = Path(path)
    if not cache_path.exists():
        return {}
    available = defaultdict(set)
    with cache_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if should_exclude_dailymed_row(row):
                continue
            ingredient_id = (row.get("ingredient_id") or "").strip()
            set_id = (row.get("set_id") or "").strip()
            if not ingredient_id or not set_id:
                continue
            if (row.get("fetch_status") or "").strip().lower() not in {"", "ok", "ok-html-fallback"}:
                continue
            available[ingredient_id].add(set_id)
    return dict(available)


def report_label_section(row):
    label = (row.get("label_section_label") or "").strip()
    if label:
        return label
    group = (row.get("label_section_group") or "").strip()
    if not group:
        return ""
    return group.replace("_", " ").title()


def label_section_sort_key(value):
    if value in LABEL_SECTION_DISPLAY_ORDER:
        return (LABEL_SECTION_DISPLAY_ORDER.index(value), value)
    if not value:
        return (len(LABEL_SECTION_DISPLAY_ORDER), "")
    return (len(LABEL_SECTION_DISPLAY_ORDER) + 1, value)


def render_summary_value_list(values):
    if not values:
        return "<em>(blank)</em>"
    return "<br>".join(f"<code>{escape(value)}</code>" for value in values)


def render_label_coverage_summary(summary):
    details = []
    if summary["max_product_count"] not in (None, 0):
        details.append(f"products: {summary['max_product_count']}")
    if summary["max_label_count"] not in (None, 0):
        details.append(f"labels: {summary['max_label_count']}")
    if summary["max_labels_with_effect_count"] not in (None, 0):
        details.append(f"labels with effect: {summary['max_labels_with_effect_count']}")
    if summary["max_label_support_ratio"] not in (None, 0.0):
        details.append(f"support ratio: {summary['max_label_support_ratio']:.3f}")
    if not details:
        return "<em>(blank)</em>"
    return "<br>".join(f"<code>{escape(value)}</code>" for value in details)


def reaction_priority_tuple(row):
    return (
        -(parse_int(row.get("labels_with_effect_count")) or 0),
        -(parse_float(row.get("label_support_ratio")) or 0.0),
        -(parse_int(row.get("offsides_supporting_rows")) or 0),
        format_value(row.get("effect_name")),
    )


def format_percentage(value):
    if value is None:
        return None
    rounded = round(value * 100, 1)
    if rounded.is_integer():
        return f"{int(rounded)}%"
    return f"{rounded:.1f}%"


def reaction_bucket_key(details):
    label_instances = details["label_instances"]
    label_total = details["label_total"]
    support_ratio = details["support_ratio"]
    if label_instances is not None and label_total not in (None, 0):
        return ("ratio", Fraction(label_instances, label_total))
    if support_ratio is not None:
        return ("ratio_float", round(support_ratio, 6))
    return ("missing", details["sort_key"])


def reaction_bucket_sort_value(bucket_key):
    bucket_type, bucket_value = bucket_key
    if bucket_type == "ratio":
        return float(bucket_value)
    if bucket_type == "ratio_float":
        return float(bucket_value)
    return -1.0


def section_summaries_for_render(summary):
    section_summaries = dict(summary.get("section_summaries") or {})
    supplemental_sections = summary.get("supplemental_sections") or {}
    for label, values in supplemental_sections.items():
        if label in HIDDEN_REPORT_SECTIONS:
            continue
        section_summaries.setdefault(
            label,
            {
                "reaction_rows": {},
                "custom_terms": list(values),
            },
        )
    if section_summaries:
        visible_sections = [
            item for item in section_summaries.items() if item[0] not in HIDDEN_REPORT_SECTIONS
        ]
        return sorted(visible_sections, key=lambda item: label_section_sort_key(item[0]))
    return [("", summary)]


def render_reaction_bucket_grid(section_summary):
    custom_terms = section_summary.get("custom_terms") or []
    if custom_terms:
        rendered_terms = []
        for value in custom_terms:
            if isinstance(value, dict):
                term = (value.get("term") or "").strip()
                snomed_code = (value.get("snomed_code") or "").strip()
            else:
                term = str(value).strip()
                snomed_code = ""
            if not term:
                continue
            rendered_terms.append(render_term_link(term, snomed_code))
        return "<div class=\"reaction-list\">" + ", ".join(rendered_terms) + "</div>"
    reactions = sorted(section_summary["reaction_rows"].items(), key=lambda item: item[1]["sort_key"])
    if not reactions:
        return "<em>(blank)</em>"
    grouped_reactions = defaultdict(list)
    for name, details in reactions:
        label_instances = details["label_instances"]
        label_total = details["label_total"]
        support_ratio = details["support_ratio"]
        if label_instances is not None and label_total is not None and label_total > 0:
            bucket_label = format_percentage(label_instances / label_total) or f"{label_instances}/{label_total}"
        elif label_instances is not None:
            bucket_label = format_percentage(support_ratio) or str(label_instances)
        elif support_ratio not in (None, 0.0):
            bucket_label = format_percentage(support_ratio) or f"{support_ratio:.3f}"
        else:
            bucket_label = "present"
        grouped_reactions[reaction_bucket_key(details)].append((name, bucket_label, details.get("snomed_code", "")))

    rendered = []
    for bucket_key in sorted(
        grouped_reactions,
        key=lambda key: (-reaction_bucket_sort_value(key), str(key[1])),
    ):
        members = grouped_reactions[bucket_key]
        bucket_label = members[0][1]
        reaction_names = ", ".join(render_term_link(name, code) for name, _label, code in members)
        rendered.append(
            "<div class=\"reaction-bucket\">"
            f"<div class=\"reaction-bucket__coverage\">{escape(bucket_label)}</div>"
            f"<div class=\"reaction-bucket__examples\">{reaction_names}</div>"
            "</div>"
        )
    return f"<div class=\"reaction-buckets\">{''.join(rendered)}</div>"


def render_reaction_kind_groups(section_summary):
    reaction_rows = section_summary.get("reaction_rows") or {}
    grouped = defaultdict(dict)
    for term, details in reaction_rows.items():
        grouped[details.get("reaction_kind") or "Other clinical-trial reactions"][term] = details
    rendered_groups = []
    for kind_label in sorted(
        grouped,
        key=lambda value: (
            REACTION_KIND_DISPLAY_ORDER.index(value)
            if value in REACTION_KIND_DISPLAY_ORDER
            else len(REACTION_KIND_DISPLAY_ORDER),
            value,
        ),
    ):
        rendered_groups.append(
            "<div class=\"reaction-kind-group\">"
            "<div class=\"reaction-kind-group__label\">"
            f"{escape(kind_label)}{render_tooltip_icon(REACTION_KIND_TOOLTIPS.get(kind_label, ''))}"
            "</div>"
            f"{render_reaction_bucket_grid({'reaction_rows': grouped[kind_label]})}"
            "</div>"
        )
    return "".join(rendered_groups) if rendered_groups else "<em>(blank)</em>"


def render_tooltip_icon(text):
    tooltip_text = (text or "").strip()
    if not tooltip_text:
        return ""
    escaped = escape(tooltip_text)
    return (
        f"<span class=\"help-tooltip\" data-tooltip=\"{escaped}\" aria-label=\"{escaped}\" tabindex=\"0\">?</span>"
    )


def render_reaction_name_list(section_summary):
    reactions = sorted(section_summary["reaction_rows"].items(), key=lambda item: item[1]["sort_key"])
    if not reactions:
        return "<em>(blank)</em>"
    return (
        "<div class=\"reaction-list\">"
        + ", ".join(render_term_link(name, details.get("snomed_code", "")) for name, details in reactions)
        + "</div>"
    )


def section_uses_support_buckets(section_summary):
    if section_summary.get("custom_terms"):
        return True
    return any(
        details.get("label_total") not in (None, 0) and details.get("label_instances") is not None
        for details in (section_summary.get("reaction_rows") or {}).values()
    )


def render_reaction_summary(summary):
    sections = []
    for section_label, section_summary in section_summaries_for_render(summary):
        rendered_label = section_label
        rendered_label_html = escape(rendered_label)
        label_note_html = ""
        if section_label == "Adverse reactions":
            reaction_count = len(section_summary.get("reaction_rows", {}))
            rendered_label = (
                f"{section_label} ({reaction_count})"
                f"{render_tooltip_icon(ADVERSE_REACTIONS_TOOLTIP)}"
            )
            rendered_label_html = rendered_label
        if section_label == "Adverse reactions" and section_summary.get("source_mode") == "dailymed_direct":
            bucket_html = render_reaction_kind_groups(section_summary)
        else:
            bucket_html = (
                render_reaction_bucket_grid(section_summary)
                if section_uses_support_buckets(section_summary)
                else render_reaction_name_list(section_summary)
            )
        if section_label:
            sections.append(
                "<div class=\"reaction-section\">"
                f"<div class=\"reaction-section__label\">{rendered_label_html}</div>"
                f"{label_note_html}"
                f"{bucket_html}"
                "</div>"
            )
        else:
            sections.append(bucket_html)
    return "".join(sections) if sections else "<em>(blank)</em>"


def sorted_reference_products(summary):
    reference_products = summary.get("reference_products") or []
    if reference_products:
        return sorted(
            reference_products,
            key=lambda item: (
                (item.get("authoritative_drug") or item.get("authoritative_title") or "").strip().lower(),
                (item.get("authoritative_set_id") or "").strip(),
            ),
        )
    authoritative_drug = (summary.get("authoritative_drug") or "").strip()
    authoritative_set_id = (summary.get("authoritative_set_id") or "").strip()
    if authoritative_drug or authoritative_set_id:
        return [
            {
                "authoritative_drug": authoritative_drug,
                "authoritative_set_id": authoritative_set_id,
                "product_rxcuis": [],
                "co_ingredient_note": "",
                "is_multi_ingredient": False,
            }
        ]
    return []


def render_reference_product_label(product):
    authoritative_drug = (product.get("authoritative_drug") or "").strip()
    authoritative_set_id = (product.get("authoritative_set_id") or "").strip()
    if not authoritative_drug:
        return "<em>(blank)</em>"
    display_html = escape(authoritative_drug)
    if authoritative_set_id:
        display_html = (
            f"<a href=\"{dailymed_label_url(authoritative_set_id)}\">"
            f"{display_html}</a>"
        )
    co_ingredient_note = hide_product_context_text(product.get("co_ingredient_note"))
    if co_ingredient_note:
        display_html += f" <span class=\"product-note\">({escape(co_ingredient_note)})</span>"
    return display_html


def render_reference_product_rxcuis(product, rxnorm_product_names):
    product_rxcuis = product.get("product_rxcuis") or []
    if not product_rxcuis:
        return "<em>(blank)</em>"
    entries = []
    for rxcui in product_rxcuis:
        detail = hide_product_context_text(rxnorm_product_names.get(rxcui))
        detail_html = (
            f"<div class=\"product-rxcui-detail\">{escape(detail)}</div>"
            if detail
            else ""
        )
        entries.append(
            "<div class=\"product-rxcui-entry\">"
            f"<a href=\"{rxnav_rxcui_url(rxcui)}\"><code>{escape(rxcui)}</code></a>"
            f"{detail_html}"
            "</div>"
        )
    return "".join(entries)


def render_matched_drug_summary_table(drug_summaries, total_rows, ingredient_column):
    items = [
        "<section id=\"drug-summary\">",
        "<h2>Matched Drugs</h2>",
        f"<p><strong>Total distinct drug ingredients:</strong> {len(drug_summaries)}</p>",
        f"<p><strong>Matched drug-effect pairs:</strong> {total_rows}</p>",
        (
            "<p>Each drug-effect pair represents one ingredient RxCUI combined with one MedDRA effect term "
            "in the FAERS subset. It is not a single FAERS report or case.</p>"
        ),
    ]
    if not ingredient_column:
        items.append("<p><em>No drug column was available for this report.</em></p>")
        items.append("</section>")
        return "\n".join(items)

    items.extend(
        [
            "<table>",
            "<thead><tr><th>Drug</th><th>Matched drug-effect pairs</th><th>Share of total pairs</th></tr></thead>",
            "<tbody>",
        ]
    )
    for drug_name, summary in sorted(
        drug_summaries.items(),
        key=lambda item: (-item[1]["row_count"], item[0]),
    ):
        count = summary["row_count"]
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


def faers_reaction_rank_key(row):
    return (
        -(parse_float(row.get("max_multiple_of_avg")) or 0.0),
        -(parse_float(row.get("max_incidence_per_1000")) or 0.0),
        -(parse_int(row.get("faers_case_count")) or 0),
        -(parse_float(row.get("meddra_snomed_mapping_confidence_score")) or 0.0),
        format_value(row.get("effect_name")),
    )


def build_top_faers_reactions_by_ingredient(rows, ingredient_column):
    grouped = defaultdict(list)
    for row in rows:
        ingredient_name = (row.get(ingredient_column) or "").strip()
        effect_name = (row.get("effect_name") or "").strip()
        if not ingredient_name or not effect_name:
            continue
        grouped[ingredient_name].append(row)
    ranked = {}
    for ingredient_name, ingredient_rows in grouped.items():
        ranked[ingredient_name] = sorted(ingredient_rows, key=faers_reaction_rank_key)[
            :TOP_FAERS_REACTIONS_PER_INGREDIENT
        ]
    return ranked


def render_top_faers_reactions_table(rows, ingredient_column):
    items = [
        "<section id=\"top-faers-reactions\">",
        "<h2>Most Relevant Reactions By Ingredient</h2>",
        (
            "<p>For each ingredient, reactions are ranked by <code>Relative to avg</code> descending, then by maximum "
            "incidence per 1,000 exposed cases, then by FAERS case count. <code>Relative to avg</code> can be unstable "
            "for rare reactions because the denominator is the reaction's overall average incidence across the GLP-1 "
            "FAERS subset.</p>"
        ),
    ]
    if not ingredient_column:
        items.append("<p><em>No drug column was available for this report.</em></p>")
        items.append("</section>")
        return "\n".join(items)

    ranked = build_top_faers_reactions_by_ingredient(rows, ingredient_column)
    if not ranked:
        items.append("<p><em>No reactions available.</em></p>")
        items.append("</section>")
        return "\n".join(items)

    items.extend(
        [
            "<table>",
            (
                "<thead><tr><th>Ingredient</th><th>Reaction</th><th>FAERS cases</th>"
                "<th>Max incidence / 1,000</th><th>Relative to avg</th><th>Preferred mapping</th></tr></thead>"
            ),
            "<tbody>",
        ]
    )
    for ingredient_name, ingredient_rows in sorted(ranked.items(), key=lambda item: item[0].lower()):
        rowspan_attr = f" rowspan=\"{len(ingredient_rows)}\"" if len(ingredient_rows) > 1 else ""
        for index, row in enumerate(ingredient_rows):
            row_class = " class=\"top-reaction-subrow\"" if index > 0 else ""
            first_cell = (
                f"<td{rowspan_attr}><code>{escape(ingredient_name)}</code></td>" if index == 0 else ""
            )
            preferred_mapping = (
                render_code_cell("preferred_mapping_codes", row.get("preferred_mapping_codes"))
                if has_value(row, "preferred_mapping_codes")
                else "<em>Unmapped</em>"
            )
            max_incidence = (row.get("max_incidence_per_1000") or "").strip()
            relative_to_avg = (row.get("max_multiple_of_avg") or "").strip()
            items.append(
                f"<tr{row_class}>"
                f"{first_cell}"
                f"<td><code>{escape(row.get('effect_name') or '')}</code></td>"
                f"<td>{escape((row.get('faers_case_count') or '').strip() or '0')}</td>"
                f"<td>{escape(max_incidence or '(blank)')}</td>"
                f"<td>{escape(relative_to_avg or '(blank)')}</td>"
                f"<td>{preferred_mapping}</td>"
                "</tr>"
            )
    items.extend(["</tbody>", "</table>", "</section>"])
    return "\n".join(items)


def render_reaction_drug_summary_table(drug_summaries, total_rows, ingredient_column, rxnorm_product_names):
    reaction_header = "Label Summary"
    label_header = "DailyMed Label"
    product_header = "Product RXCUIs"
    visible_drug_items = [
        (drug_name, summary)
        for drug_name, summary in sorted(
            drug_summaries.items(),
            key=lambda item: (-item[1]["row_count"], item[0]),
        )
        if summary.get("reference_products") or (summary.get("authoritative_set_id") or "").strip()
    ]
    items = [
        "<section id=\"drug-summary\">",
        "<h2>Indications and Adverse Reactions</h2>",
    ]
    if not ingredient_column:
        items.append("<p><em>No drug column was available for this report.</em></p>")
        items.append("</section>")
        return "\n".join(items)

    items.extend(
        [
            "<table>",
            (
                "<thead><tr><th>Ingredient</th>"
                f"<th class=\"reaction-summary-column\">{escape(reaction_header)}</th>"
                f"<th class=\"label-coverage-column\">{escape(label_header)}</th>"
                f"<th class=\"product-rxcui-column\">{escape(product_header)}</th></tr></thead>"
            ),
            "<tbody>",
        ]
    )
    for drug_name, summary in visible_drug_items:
        products = sorted_reference_products(summary) or [{}]
        rowspan_attr = f" rowspan=\"{len(products)}\"" if len(products) > 1 else ""
        first_product, remaining_products = products[0], products[1:]
        items.append(
            "<tr class=\"drug-group-start\">"
            f"<td{rowspan_attr}><code>{escape(drug_name)}</code></td>"
            f"<td class=\"reaction-summary-cell\"{rowspan_attr}>{render_reaction_summary(summary)}</td>"
            f"<td class=\"label-coverage-cell\">{render_reference_product_label(first_product)}</td>"
            f"<td class=\"product-rxcui-cell\">{render_reference_product_rxcuis(first_product, rxnorm_product_names)}</td>"
            "</tr>"
        )
        for product in remaining_products:
            items.append(
                "<tr class=\"drug-product-row\">"
                f"<td class=\"label-coverage-cell\">{render_reference_product_label(product)}</td>"
                f"<td class=\"product-rxcui-cell\">{render_reference_product_rxcuis(product, rxnorm_product_names)}</td>"
                "</tr>"
            )
    items.extend(["</tbody>", "</table>", "</section>"])
    return "\n".join(items)


def build_adverse_reaction_index(drug_summaries):
    reaction_index = {}
    for drug_name, summary in drug_summaries.items():
        if not (summary.get("reference_products") or (summary.get("authoritative_set_id") or "").strip()):
            continue
        adverse_summary = summary.get("section_summaries", {}).get("Adverse reactions")
        if not adverse_summary:
            continue
        for term, details in adverse_summary.get("reaction_rows", {}).items():
            entry = reaction_index.setdefault(
                term,
                {
                    "ingredients": set(),
                    "snomed_code": "",
                },
            )
            entry["ingredients"].add(drug_name)
            if not entry["snomed_code"] and details.get("snomed_code"):
                entry["snomed_code"] = details["snomed_code"]
    return reaction_index


def render_adverse_reaction_index_table(drug_summaries):
    reaction_index = build_adverse_reaction_index(drug_summaries)
    items = [
        "<section id=\"adverse-reaction-index\">",
        "<h2>Adverse Reactions and Ingredients</h2>",
    ]
    if not reaction_index:
        items.append("<p><em>No adverse reactions available.</em></p>")
        items.append("</section>")
        return "\n".join(items)

    items.extend(
        [
            "<table>",
            "<thead><tr><th>Adverse reaction</th><th>Ingredients</th></tr></thead>",
            "<tbody>",
        ]
    )
    for term, details in sorted(reaction_index.items(), key=lambda item: item[0].lower()):
        items.append(
            "<tr>"
            f"<td>{render_term_link(term, details.get('snomed_code', ''))}</td>"
            f"<td>{escape(', '.join(sorted(details['ingredients'])))}</td>"
            "</tr>"
        )
    items.extend(["</tbody>", "</table>", "</section>"])
    return "\n".join(items)


def build_dailymed_drug_summaries(
    reference_counts,
    reference_label_products,
    dailymed_indications,
    dailymed_adverse_reactions,
    dailymed_available_set_ids,
):
    all_ids = set(reference_label_products) | set(dailymed_indications) | set(dailymed_adverse_reactions)
    summaries = {}
    for ingredient_id in all_ids:
        available_set_ids = dailymed_available_set_ids.get(ingredient_id) or set()
        products = reference_label_products.get(ingredient_id, [])
        if available_set_ids:
            products = [
                product
                for product in products
                if (product.get("authoritative_set_id") or "").strip() in available_set_ids
            ]
        ingredient_name = ingredient_id
        for product in products:
            ingredient_name = (product.get("ingredient_name") or "").strip() or ingredient_name
        current_product_count = reference_counts.get(ingredient_id, {}).get("current_product_count")
        current_label_count = reference_counts.get(ingredient_id, {}).get("current_label_count")
        if available_set_ids:
            current_product_count = len(products) or len(available_set_ids)
            current_label_count = len(available_set_ids)
        summary = summaries.setdefault(
            ingredient_name,
            {
                "ingredient_id": ingredient_id,
                "row_count": 0,
                "section_summaries": {},
                "supplemental_sections": {},
                "reference_products": products,
                "current_product_count": current_product_count,
                "current_label_count": current_label_count,
                "authoritative_set_id": "",
            },
        )
        if ingredient_id in dailymed_indications:
            summary["supplemental_sections"]["Indications"] = dailymed_indications[ingredient_id]
        if ingredient_id in dailymed_adverse_reactions:
            summary["section_summaries"].update(dailymed_adverse_reactions[ingredient_id])
            summary["row_count"] = sum(
                len(section.get("reaction_rows", {}))
                for section in dailymed_adverse_reactions[ingredient_id].values()
            )
    return summaries


def mdr_parent_example_cells(row, ingredient_column, evidence_column):
    cells = []
    if ingredient_column:
        cells.append(format_value(row.get(ingredient_column)))
    cells.extend(
        [
            format_value(row.get("effect_meddra_id")),
            format_value(row.get("effect_name")),
            format_value(row.get("mdr_parent_snomed_code")),
            format_value(row.get("mdr_parent_snomed_string")),
            format_value(row.get("mdr_parent_snomed_confidence")),
            format_value(row.get("mdr_parent_snomed_reason")),
            format_value(row.get("mdr_parent_meddra_term")),
            format_value(row.get("mdr_parent_meddra_tty")),
        ]
    )
    if evidence_column:
        cells.append(format_value(row.get(evidence_column)))
    return cells


def mapping_source_example_headers(source_key, ingredient_column, evidence_column):
    section_headers = []
    if source_key == "text_match_codes":
        headers = [
            *( [ingredient_column_header(ingredient_column)] if ingredient_column else [] ),
            *section_headers,
            "effect_meddra_id",
            "effect_name",
            "text_match_codes",
            "text_match_strings",
            "preferred_mapping_codes",
            "preferred_mapping_strings",
            "mapping_quality_rating",
        ]
        if evidence_column:
            headers.append(evidence_column)
        return headers
    if source_key in {
        "umls_api_codes",
        "meddra_map_codes",
        "snomed_map_codes",
        "snomed_broader_codes",
        "ohdsi_codes",
        "pubmedbert_codes",
    }:
        headers = [
            *( [ingredient_column_header(ingredient_column)] if ingredient_column else [] ),
            *section_headers,
            "effect_meddra_id",
            "effect_name",
            "source_codes",
            "source_strings",
            "preferred_mapping_codes",
            "preferred_mapping_strings",
            "mapping_quality_rating",
        ]
        if evidence_column:
            headers.append(evidence_column)
        return headers
    if source_key == "mdr_parent_fallback":
        headers = [
            *( [ingredient_column_header(ingredient_column)] if ingredient_column else [] ),
            *section_headers,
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
            *( [ingredient_column_header(ingredient_column)] if ingredient_column else [] ),
            *section_headers,
            "effect_meddra_id",
            "effect_name",
            "preferred_mapping_codes",
            "preferred_mapping_strings",
            "mapping_confidence",
            "mapping_confidence_score",
            "mapping_quality_rating",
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
        cells = []
        if ingredient_column:
            cells.append(format_value(row.get(ingredient_column)))
        cells.extend(
            [
                format_value(row.get("effect_meddra_id")),
                format_value(row.get("effect_name")),
                format_value(row.get("cui_codes")),
                format_value(row.get("cui_strings")),
                format_value(row.get("preferred_mapping_codes")),
                format_value(row.get("preferred_mapping_strings")),
                format_value(mapping_quality_rating_value(row)),
            ]
        )
        if evidence_column:
            cells.append(format_value(row.get(evidence_column)))
        return cells
    if source_key in {
        "umls_api_codes",
        "meddra_map_codes",
        "snomed_map_codes",
        "snomed_broader_codes",
        "ohdsi_codes",
        "pubmedbert_codes",
    }:
        cells = []
        if ingredient_column:
            cells.append(format_value(row.get(ingredient_column)))
        cells.extend(
            [
                format_value(row.get("effect_meddra_id")),
                format_value(row.get("effect_name")),
                format_value(row.get(source_key)),
                format_value(row.get(source_key.replace("_codes", "_strings"))),
                format_value(row.get("preferred_mapping_codes")),
                format_value(row.get("preferred_mapping_strings")),
                format_value(mapping_quality_rating_value(row)),
            ]
        )
        if evidence_column:
            cells.append(format_value(row.get(evidence_column)))
        return cells
    if source_key in {"preferred_mapping_single", "preferred_mapping_multiple"}:
        cells = []
        if ingredient_column:
            cells.append(format_value(row.get(ingredient_column)))
        cells.extend(
            [
                format_value(row.get("effect_meddra_id")),
                format_value(row.get("effect_name")),
                format_value(row.get("preferred_mapping_codes")),
                format_value(row.get("preferred_mapping_strings")),
                format_value(row.get("meddra_snomed_mapping_confidence")),
                format_value(row.get("meddra_snomed_mapping_confidence_score")),
                format_value(mapping_quality_rating_value(row)),
                format_value(source_support_summary(row)),
            ]
        )
        if evidence_column:
            cells.append(format_value(row.get(evidence_column)))
        return cells
    raise ValueError(f"Unhandled mapping source key: {source_key}")


def render_examples_html(headers, rows):
    items = [
        "<table>",
        "<thead><tr>"
        + "".join(
            (
                f"<th class=\"matching-sources-column\">{escape(header)}</th>"
                if header == "Matching sources"
                else f"<th>{escape(header)}</th>"
            )
            for header in headers
        )
        + "</tr></thead>",
        "<tbody>",
    ]
    for row in rows:
        items.append(
            "<tr>"
            + "".join(
                (
                    f"<td class=\"matching-sources-cell\">{render_code_cell(header, value)}</td>"
                    if header == "Matching sources"
                    else f"<td>{render_code_cell(header, value)}</td>"
                )
                for header, value in zip(headers, row)
            )
            + "</tr>"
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
            "<thead><tr><th>Mapping source</th><th>Total pairs</th><th>Share of total</th>"
            "<th>Only-source contribution</th></tr></thead>"
        ),
        "<tbody>",
    ]
    for source_key, label in SUMMARY_MAPPING_SOURCE_COLUMNS:
        count = mapping_source_counts[source_key]
        if count == 0:
            continue
        share = f"{(count / total_rows * 100):.1f}%" if total_rows else "0.0%"
        if source_key == "mdr_parent_fallback":
            unique_html = "<em>n/a</em>"
        else:
            unique_count = mapping_source_unique_counts[source_key]
            unique_share = f"{(unique_count / total_rows * 100):.1f}%" if total_rows else "0.0%"
            unique_html = f"{unique_count} ({escape(unique_share)})"
        rows.append(
            "<tr>"
            f"<td>{escape(label)}</td>"
            f"<td>{count}</td>"
            f"<td>{escape(share)}</td>"
            f"<td>{unique_html}</td>"
            "</tr>"
        )
    rows.extend(["</tbody>", "</table>"])
    return "\n".join(rows)


def render_combined_mapping_examples_table(
    mapping_source_candidates,
    all_rows,
    example_count,
    ingredient_column,
    evidence_column,
):
    headers = [
        "Matching sources",
        *( [ingredient_column_header(ingredient_column)] if ingredient_column else [] ),
        "effect_meddra_id",
        "effect_name",
        "preferred_mapping_codes",
        "preferred_mapping_strings",
        "mapping_quality_rating",
    ]
    if evidence_column:
        headers.append(evidence_column)

    rows = []
    seen = set()
    multi_source_example_count = max(example_count * 3, example_count + 8)

    def add_row(row):
        key = row_sample_key(row, "combined_mapping_examples", ingredient_column)
        if key in seen:
            return
        seen.add(key)
        cells = [
            matching_source_value(row),
            *( [format_value(row.get(ingredient_column))] if ingredient_column else [] ),
            format_value(row.get("effect_meddra_id")),
            format_value(row.get("effect_name")),
            format_value(row.get("preferred_mapping_codes")),
            format_value(row.get("preferred_mapping_strings")),
            format_value(mapping_quality_rating_value(row)),
        ]
        if evidence_column:
            cells.append(format_value(row.get(evidence_column)))
        rows.append(cells)

    multi_source_rows = [
        row
        for row in all_rows
        if len(direct_mapping_source_keys(row)) > 1
    ]
    for row in pick_rows(
        multi_source_rows,
        multi_source_example_count,
        "multiple_direct_sources",
        ingredient_column,
        evidence_column,
    ):
        add_row(row)

    for source_key, _label in MAPPING_SOURCE_COLUMNS:
        sampled_rows = pick_rows(
            mapping_source_candidates[source_key],
            example_count,
            source_key,
            ingredient_column,
            evidence_column,
        )
        for row in sampled_rows:
            add_row(row)

    if not rows:
        return "<p><em>No mapping examples available.</em></p>"
    return render_examples_html(headers, rows)


def render_mdr_parent_fallback_examples_table(rows, example_count, ingredient_column, evidence_column):
    if not rows:
        return ""
    headers = mapping_source_example_headers("mdr_parent_fallback", ingredient_column, evidence_column)
    sampled_rows = []
    for confidence in MDR_PARENT_CONFIDENCE_BUCKETS:
        bucket_rows = [
            row
            for row in rows
            if (row.get("mdr_parent_snomed_confidence") or "").strip() == confidence
        ]
        sampled_rows.extend(
            pick_rows(
                bucket_rows,
                example_count,
                f"mdr_parent_fallback:{confidence}",
                ingredient_column,
                evidence_column,
            )
        )
    if not sampled_rows:
        sampled_rows = pick_rows(
            rows,
            example_count,
            "mdr_parent_fallback",
            ingredient_column,
            evidence_column,
        )
    return render_examples_html(
        headers,
        [
            mapping_source_example_cells(
                row,
                "mdr_parent_fallback",
                ingredient_column,
                evidence_column,
            )
            for row in sampled_rows
        ],
    )


def analyze_mdr_parent_thresholds(rows, args):
    unmatched_rows = [row for row in rows if not has_value(row, "preferred_mapping_codes")]
    analysis = {
        "available": False,
        "threshold": args.mdr_parent_min_score,
        "unmatched_count": len(unmatched_rows),
        "suggestion_count": 0,
        "retained_count": 0,
        "below_threshold_count": 0,
        "no_suggestion_count": 0,
        "missing_meddra_code_count": 0,
        "below_threshold_examples": [],
    }
    if not unmatched_rows:
        analysis["available"] = True
        return analysis

    snapshot_root = Path(args.snapshot_root).expanduser() if args.snapshot_root else None
    mrconso = Path(args.mrconso).expanduser() if args.mrconso else None
    mrrel = Path(args.mrrel).expanduser() if args.mrrel else None
    if (
        snapshot_root is None
        or mrconso is None
        or mrrel is None
        or not snapshot_root.exists()
        or not mrconso.exists()
        or not mrrel.exists()
    ):
        return analysis

    try:
        dependency_paths = candidate_cache_dependencies(
            str(snapshot_root),
            "",
            "",
            str(mrconso),
        )
    except (FileNotFoundError, SystemExit):
        return analysis

    concepts, idf, _by_token = load_snomed_candidates_cached(
        str(snapshot_root),
        "",
        "",
        str(mrconso),
        args.candidate_cache,
    )
    concepts_by_code = build_concepts_by_code(concepts)
    target_codes = {
        (row.get("effect_meddra_id") or "").strip()
        for row in unmatched_rows
        if (row.get("effect_meddra_id") or "").strip()
    }
    parent_index = load_meddra_parent_index_cached(
        str(mrconso),
        str(mrrel),
        target_codes,
        concepts_by_code,
        args.mdr_parent_cache_dir,
        dependency_paths,
    )

    below_threshold_examples = []
    for row in unmatched_rows:
        effect_meddra_id = (row.get("effect_meddra_id") or "").strip()
        if not effect_meddra_id:
            analysis["missing_meddra_code_count"] += 1
            analysis["no_suggestion_count"] += 1
            continue
        suggestion = suggest_from_meddra_parents(
            row.get("effect_name", ""),
            [effect_meddra_id],
            parent_index,
            concepts_by_code,
            idf,
            row_cui_codes=parse_code_list(row.get("cui_codes", "")),
            row_string_codes=parse_code_list(row.get("string_codes", "")),
        )
        if not suggestion:
            analysis["no_suggestion_count"] += 1
            continue
        analysis["suggestion_count"] += 1
        score = float(suggestion.get("score") or 0.0)
        if score >= args.mdr_parent_min_score:
            analysis["retained_count"] += 1
            continue
        analysis["below_threshold_count"] += 1
        below_threshold_examples.append(
            {
                "ingredient": (row.get("ingredient_names") or row.get("ingredient_name") or "").strip(),
                "effect_meddra_id": effect_meddra_id,
                "effect_name": (row.get("effect_name") or "").strip(),
                "candidate_code": (suggestion.get("code") or "").strip(),
                "candidate_name": (suggestion.get("name") or "").strip(),
                "score": score,
                "reason": (suggestion.get("reason") or "").strip(),
                "parent_term": (suggestion.get("parent_term") or "").strip(),
                "parent_tty": (suggestion.get("parent_tty") or "").strip(),
            }
        )

    below_threshold_examples.sort(
        key=lambda item: (-item["score"], item["effect_name"], item["candidate_code"])
    )
    analysis["below_threshold_examples"] = below_threshold_examples[: min(args.examples, 10)]
    analysis["available"] = True
    return analysis


def render_mdr_parent_threshold_examples(examples):
    if not examples:
        return ""
    headers = [
        "Drug",
        "effect_meddra_id",
        "effect_name",
        "candidate_code",
        "candidate_name",
        "score",
        "reason",
        "meddra_parent_term",
        "meddra_parent_tty",
    ]
    rows = [
        [
            format_value(example.get("ingredient")),
            format_value(example.get("effect_meddra_id")),
            format_value(example.get("effect_name")),
            format_value(example.get("candidate_code")),
            format_value(example.get("candidate_name")),
            f"{float(example.get('score') or 0.0):.3f}",
            format_value(example.get("reason")),
            format_value(example.get("parent_term")),
            format_value(example.get("parent_tty")),
        ]
        for example in examples
    ]
    return render_examples_html(headers, rows)


def render_mdr_parent_report_section(
    rows,
    total_rows,
    unmatched_count,
    example_count,
    ingredient_column,
    evidence_column,
    threshold_analysis,
):
    mdr_parent_rows = [row for row in rows if has_value(row, "mdr_parent_snomed_code")]
    retained_count = len(mdr_parent_rows)
    threshold = threshold_analysis["threshold"] if threshold_analysis else 0.75
    threshold_text = f"{threshold:.2f}"
    unique_effect_count = len(
        {
            (
                (row.get("effect_meddra_id") or "").strip(),
                (row.get("effect_name") or "").strip(),
            )
            for row in mdr_parent_rows
        }
    )
    confidence_counts = {
        confidence: sum(
            1
            for row in mdr_parent_rows
            if (row.get("mdr_parent_snomed_confidence") or "").strip() == confidence
        )
        for confidence in MDR_PARENT_CONFIDENCE_BUCKETS
    }
    reason_counts = defaultdict(int)
    for row in mdr_parent_rows:
        reason = (row.get("mdr_parent_snomed_reason") or "").strip()
        if reason:
            reason_counts[reason] += 1
    retained_share = f"{(retained_count / total_rows * 100):.1f}%" if total_rows else "0.0%"
    unmatched_share = f"{(retained_count / unmatched_count * 100):.1f}%" if unmatched_count else "0.0%"

    section = [
        "<section id=\"mdr-parent-report\">",
        "<h2>MedDRA Parent Mapping Report</h2>",
        (
            "<p>These are fallback SNOMED suggestions derived from broader MedDRA parent terms. "
            "They remain separate from <code>preferred_mapping_codes</code> and are only retained for pairs "
            "that stayed unmatched after the direct mapping sources.</p>"
        ),
        (
            "<p>The fallback scorer first rejects candidates that lose required qualifiers or retain too little of the "
            "original MedDRA term. Surviving candidates are scored from strong-token retention, anchor-token hits, "
            "sequence similarity to the MedDRA parent term and the SNOMED candidate label, minus penalties for extra "
            "context and broader parent levels. A suggestion is only retained when its score is at least "
            f"<code>{escape(threshold_text)}</code>.</p>"
        ),
        "<table>",
        "<thead><tr><th>Metric</th><th>Value</th></tr></thead>",
        "<tbody>",
        f"<tr><td>Retained fallback rows</td><td>{retained_count}</td></tr>",
        f"<tr><td>Unique MedDRA effect terms with retained fallback</td><td>{unique_effect_count}</td></tr>",
        f"<tr><td>Share of total drug-effect pairs</td><td>{escape(retained_share)}</td></tr>",
        f"<tr><td>Share of currently unmatched pairs</td><td>{escape(unmatched_share)}</td></tr>",
        "</tbody>",
        "</table>",
    ]

    if threshold_analysis and threshold_analysis.get("available"):
        suggestion_count = threshold_analysis["suggestion_count"]
        recomputed_retained_count = threshold_analysis["retained_count"]
        below_threshold_count = threshold_analysis["below_threshold_count"]
        no_suggestion_count = threshold_analysis["no_suggestion_count"]
        retained_unmatched_share = f"{(recomputed_retained_count / unmatched_count * 100):.1f}%" if unmatched_count else "0.0%"
        below_unmatched_share = f"{(below_threshold_count / unmatched_count * 100):.1f}%" if unmatched_count else "0.0%"
        no_suggestion_share = f"{(no_suggestion_count / unmatched_count * 100):.1f}%" if unmatched_count else "0.0%"
        section.extend(
            [
                "<h3>Threshold Outcomes</h3>",
                "<table>",
                "<thead><tr><th>Outcome</th><th>Rows</th><th>Share of unmatched</th></tr></thead>",
                "<tbody>",
                (
                    "<tr>"
                    f"<td>Fallback suggestion retained at or above {escape(threshold_text)}</td>"
                    f"<td>{recomputed_retained_count}</td>"
                    f"<td>{escape(retained_unmatched_share)}</td>"
                    "</tr>"
                ),
                (
                    "<tr>"
                    f"<td>Fallback suggestion found but below {escape(threshold_text)}</td>"
                    f"<td>{below_threshold_count}</td>"
                    f"<td>{escape(below_unmatched_share)}</td>"
                    "</tr>"
                ),
                (
                    "<tr>"
                    "<td>No fallback suggestion produced</td>"
                    f"<td>{no_suggestion_count}</td>"
                    f"<td>{escape(no_suggestion_share)}</td>"
                    "</tr>"
                ),
                "</tbody>",
                "</table>",
                (
                    "<p>"
                    f"Across the current unmatched set, the parent-fallback scorer produced {suggestion_count} raw "
                    f"suggestions. Of those, {below_threshold_count} did not meet the retention threshold of "
                    f"<code>{escape(threshold_text)}</code>.</p>"
                ),
            ]
        )
        if recomputed_retained_count != retained_count:
            section.append(
                (
                    "<p><em>Note:</em> the current mapped CSV retains "
                    f"{retained_count} MedDRA parent fallback rows, but recomputing the threshold analysis from the "
                    f"available SNOMED/UMLS resources yields {recomputed_retained_count} rows at or above "
                    f"<code>{escape(threshold_text)}</code>. That indicates the artifact is stale relative to the current scorer.</p>"
                )
            )
        if threshold_analysis["below_threshold_examples"]:
            section.extend(
                [
                    "<h3>Highest Scoring Below-Threshold Suggestions</h3>",
                    render_mdr_parent_threshold_examples(threshold_analysis["below_threshold_examples"]),
                ]
            )
    else:
        section.append(
            "<p><em>Threshold analysis was not available because the report generator could not load the required SNOMED/UMLS resources.</em></p>"
        )

    if retained_count:
        section.extend(
            [
                "<h3>Confidence Breakdown</h3>",
                "<table>",
                "<thead><tr><th>Confidence</th><th>Rows</th></tr></thead>",
                "<tbody>",
                *[
                    f"<tr><td>{escape(confidence.title())}</td><td>{confidence_counts[confidence]}</td></tr>"
                    for confidence in MDR_PARENT_CONFIDENCE_BUCKETS
                    if confidence_counts[confidence]
                ],
                "</tbody>",
                "</table>",
            ]
        )
        if reason_counts:
            section.extend(
                [
                    "<h3>Top Retention Reasons</h3>",
                    "<table>",
                    "<thead><tr><th>Reason</th><th>Rows</th></tr></thead>",
                    "<tbody>",
                    *[
                        f"<tr><td>{escape(reason)}</td><td>{count}</td></tr>"
                        for reason, count in sorted(
                            reason_counts.items(),
                            key=lambda item: (-item[1], item[0]),
                        )[:5]
                    ],
                    "</tbody>",
                    "</table>",
                    "<h3>Retained Examples</h3>",
                    render_mdr_parent_fallback_examples_table(
                        mdr_parent_rows,
                        example_count,
                        ingredient_column,
                        evidence_column,
                    ),
                ]
            )
    else:
        section.append(
            "<p><em>No retained MedDRA parent fallback suggestions are present in the current mapped CSV.</em></p>"
        )

    section.append("</section>")
    return "\n".join(section)


def html_document_prefix(title):
    return [
        "<!DOCTYPE html>",
        "<html lang=\"en\">",
        "<head>",
        "<meta charset=\"utf-8\">",
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
        f"<title>{escape(title)}</title>",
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
        "th + th, td + td { border-left: 1px solid rgba(221, 212, 192, 0.7); }",
        "#top-faers-reactions tbody tr.top-reaction-subrow td:first-child { border-left: 1px solid rgba(221, 212, 192, 0.7); }",
        "#drug-summary tbody tr.drug-product-row td.label-coverage-cell { border-left: 1px solid rgba(221, 212, 192, 0.7); }",
        "#drug-summary tbody tr.drug-group-start:not(:first-child) td { border-top: 2px solid #b9aa89; }",
        "table code { background: transparent; padding: 0; border-radius: 0; }",
        ".reaction-summary-column, .reaction-summary-cell { width: 39%; }",
        ".label-coverage-column, .label-coverage-cell { width: 8rem; max-width: 8rem; white-space: normal; overflow-wrap: anywhere; word-break: break-word; }",
        ".product-rxcui-column, .product-rxcui-cell { width: 18rem; min-width: 18rem; white-space: normal; }",
        ".reaction-buckets { display: grid; gap: 0.45rem; margin-left: 0.9rem; }",
        ".reaction-list { min-width: 0; margin-left: 0.9rem; }",
        ".reaction-section + .reaction-section { margin-top: 0.75rem; padding-top: 0.75rem; border-top: 1px solid #d8cdb7; }",
        ".reaction-section__label { font-weight: 700; margin-bottom: 0.5rem; white-space: nowrap; }",
        ".reaction-kind-group + .reaction-kind-group { margin-top: 0.7rem; padding-top: 0.55rem; border-top: 1px solid #e3dac8; }",
        ".reaction-kind-group__label { font-weight: 600; margin: 0 0 0.55rem; color: #3c382f; line-height: 1.25; font-size: 0.9em; }",
        ".help-tooltip { position: relative; display: inline-flex; align-items: center; justify-content: center; width: 1rem; height: 1rem; margin-left: 0.28rem; border: 1px solid #b9aa89; border-radius: 999px; color: #6b665d; font-size: 0.72rem; line-height: 1; cursor: help; vertical-align: text-top; }",
        ".help-tooltip::after { content: attr(data-tooltip); position: absolute; left: 50%; bottom: calc(100% + 0.45rem); transform: translateX(-50%); min-width: 18rem; max-width: 24rem; padding: 0.5rem 0.65rem; border-radius: 6px; background: #2f2a23; color: #fffdf7; font-weight: 400; font-size: 0.8rem; line-height: 1.3; white-space: normal; opacity: 0; pointer-events: none; box-shadow: 0 6px 18px rgba(0,0,0,0.18); z-index: 20; }",
        ".help-tooltip::before { content: ''; position: absolute; left: 50%; bottom: calc(100% + 0.1rem); transform: translateX(-50%); border: 0.35rem solid transparent; border-top-color: #2f2a23; opacity: 0; pointer-events: none; z-index: 20; }",
        ".help-tooltip:hover::after, .help-tooltip:hover::before, .help-tooltip:focus::after, .help-tooltip:focus::before { opacity: 1; }",
        ".reaction-bucket { display: grid; grid-template-columns: 4.5rem minmax(0, 1fr); column-gap: 0.9rem; align-items: start; }",
        ".reaction-bucket + .reaction-bucket { border-top: 1px solid #ddd4c0; padding-top: 0.45rem; }",
        ".reaction-bucket__coverage { font-weight: 600; white-space: nowrap; }",
        ".reaction-bucket__examples { min-width: 0; }",
        ".matching-sources-column, .matching-sources-cell { width: 18rem; min-width: 18rem; white-space: normal; }",
        ".matching-source-line + .matching-source-line { margin-top: 0.2rem; }",
        "a, a:visited, a:hover, a:active { color: #1f5e3b; text-decoration: none; }",
        ".product-note { color: #6b665d; font-size: 0.92em; white-space: nowrap; }",
        ".product-rxcui-cell { font-size: 0.88rem; line-height: 1.2; }",
        ".product-rxcui-cell code { font-size: 0.95em; }",
        ".product-rxcui-entry + .product-rxcui-entry { margin-top: 0.38rem; padding-top: 0.38rem; border-top: 1px solid #e7decb; }",
        ".product-rxcui-detail { margin-top: 0.08rem; color: #5d574d; font-size: 0.78em; line-height: 1.15; white-space: normal; }",
        ".reference-product + .reference-product { margin-top: 0.75rem; padding-top: 0.75rem; border-top: 1px solid #ddd4c0; }",
        "</style>",
        "</head>",
        "<body>",
        f"<h1>{escape(title)}</h1>",
    ]


def current_git_revision():
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return ""
    return completed.stdout.strip()


def render_html_provenance_comment(metadata):
    payload = json.dumps(metadata, sort_keys=True)
    return f"<!-- provenance: {payload.replace('--', '- -')} -->"


def write_html_document(out_path, title, body_lines, provenance_metadata=None):
    html_output = html_document_prefix(title)
    if provenance_metadata:
        html_output.append(render_html_provenance_comment(provenance_metadata))
    html_output.extend(body_lines)
    html_output.extend(["</body>", "</html>"])
    with open(out_path, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(html_output))


def mdr_parent_report_output_path(out_path):
    out_path = Path(out_path)
    suffix = out_path.suffix or ".html"
    return out_path.with_name(f"{out_path.stem}_mdr_parent{suffix}")


def render_breakdown_summary_table(mapping_source_counts, total_rows, unmatched_count):
    rows = [
        "<table>",
        "<thead><tr><th>Breakdown</th><th>Total pairs</th><th>Share of total</th></tr></thead>",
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
                    f"<h2>{escape(label)} ({count} pairs)</h2>",
                    f"<p>{escape(MAPPING_SOURCE_DEFINITIONS[source_key])}</p>",
                    f"<p><strong>Share of total pairs:</strong> {escape(share)}</p>",
                    "<h3>Examples</h3>",
                    examples_html,
                    "</section>",
                ]
            )
        )
    return "\n".join(sections)


def render_mapping_source_section_html(source_key, mapping_source_counts, mapping_source_examples, total_rows):
    count = mapping_source_counts[source_key]
    if count == 0:
        return ""
    label = dict(REPORT_SECTION_COLUMNS)[source_key]
    share = f"{(count / total_rows * 100):.1f}%" if total_rows else "0.0%"
    headers, rows = mapping_source_examples[source_key]
    examples_html = (
        render_mdr_parent_examples_html(headers, rows)
        if source_key == "mdr_parent_fallback"
        else render_examples_html(headers, rows)
    )
    return "\n".join(
        [
            f"<section id=\"source-{escape(source_key.replace('_', '-'))}\">",
            f"<h2>{escape(label)} ({count} pairs)</h2>",
            f"<p>{escape(MAPPING_SOURCE_DEFINITIONS[source_key])}</p>",
            f"<p><strong>Share of total pairs:</strong> {escape(share)}</p>",
            "<h3>Examples</h3>",
            examples_html,
            "</section>",
        ]
    )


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
    _category, reason = classify_no_match_reason(row)
    return reason


UNMATCHED_REASON_RULES = [
    {
        "category": "Product / medication-use event",
        "threshold": 2,
        "reason": (
            "Medication-use or product-quality event wording. SNOMED often represents these as workflow, "
            "administration, prescribing, dispensing, device, exposure, or product-issue events under different "
            "phrases rather than one retained clinical finding mapped from the exact MedDRA term."
        ),
        "patterns": [
            (r"\boff label\b", 3),
            (r"\b(extra dose|wrong dose|incorrect dose|prescribed overdose|underdose|overdose|dose omission)\b", 3),
            (r"\b(inappropriate schedule|wrong patient|wrong technique|incorrect route|medication error)\b", 3),
            (r"\b(titration not performed|therapy interrupted|inability to afford medication)\b", 3),
            (r"\b(?:device|needle|delivery system)\b", 2),
            (r"\b(use issue|use error|usage process|mechanical issue|physical property issue|breakage|defective|difficult to use)\b", 2),
            (r"\b(product use|product administered|product dispensing|product storage|product label|product complaint|product communication)\b", 3),
            (r"\b(product discontinuation|product contamination|product substitution|product residue|product odou?r|product taste|product solubility)\b", 3),
            (r"\b(counterfeit product|suspected counterfeit product|intercepted product)\b", 3),
            (r"\b(accidental exposure|maternal exposure|foetal exposure|fetal exposure|exposure during pregnancy|exposure via breast milk)\b", 3),
            (r"\bprescription drug used without a prescription\b", 3),
            (r"\bmultiple use of single-use product\b", 3),
        ],
    },
    {
        "category": "Laboratory / result expression",
        "threshold": 2,
        "reason": (
            "Laboratory or assay-result wording. SNOMED usually models these as an observable or measurement "
            "with a high, low, abnormal, or present result, so the compact MedDRA phrase may not line up with "
            "one retained precoordinated concept."
        ),
        "patterns": [
            (r"\b(blood|serum|plasma|urine)\b", 2),
            (
                r"\b(glycosylated haemoglobin|hemoglobin|haemoglobin|glucose|cortisol|folate|arsenic|ketone|creatinine|ferritin|"
                r"hormone|hormones|antibody|titre|level|lipase|amylase|transaminases?|bilirubin|aminotransferase|albumin|"
                r"globulin|microglobulin|antigen|calprotectin|enzyme|enzymes|marker|pregnancy test|drug screen|viral test|"
                r"stool analysis|stool dna test|human chorionic gonadotropin|glomerular filtration rate|neutrophil percentage|"
                r"pancreastatin|pco2|prealbumin|low density lipoprotein|sperm concentration|urinary nitrogen)\b",
                2,
            ),
            (r"\b(increased|decreased|abnormal|positive|negative|present|fluctuation|elevated|reduced)\b", 1),
        ],
    },
    {
        "category": "Functional-status wording",
        "threshold": 2,
        "reason": (
            "Functional-status wording rather than a standard disorder label. SNOMED coverage is more likely "
            "to use dependence, impaired activities of daily living, or disability formulations under different wording."
        ),
        "patterns": [
            (r"\b(daily activities|activities of daily living|personal independence)\b", 2),
        ],
    },
    {
        "category": "Broad umbrella diagnosis",
        "threshold": 2,
        "reason": (
            "Broad umbrella diagnosis. SNOMED more often represents specific allergy disorders or hypersensitivity "
            "states, so the generic MedDRA label does not collapse cleanly to one retained concept."
        ),
        "patterns": [
            (r"\bmultiple allergies\b", 2),
        ],
    },
    {
        "category": "Phrasing / spelling variant mismatch",
        "threshold": 2,
        "reason": (
            "Specialty phrasing or spelling-variant mismatch. The closest SNOMED concept may use a different preferred "
            "term such as a disease-specific edema formulation, so the exact MedDRA wording was not retained."
        ),
        "patterns": [
            (r"\b(oedema|edema)\b", 2),
        ],
    },
    {
        "category": "Infection specificity gap",
        "threshold": 2,
        "reason": (
            "Infection wording likely needs a more specific organism or site formulation. SNOMED often prefers "
            "phrases like infection due to organism X or a site-qualified infection, which may not match this exact label."
        ),
        "patterns": [
            (r"\b(infection|infected|mycotic|bacterial|viral)\b", 2),
        ],
    },
    {
        "category": "Compound site / lesion wording",
        "threshold": 2,
        "reason": (
            "Compound site-and-lesion wording. SNOMED often uses a different preferred ordering or a more specific "
            "anatomic/site formulation, so the direct lexical mapping signal is weak for this exact MedDRA phrase."
        ),
        "patterns": [
            (r"\b(injection site|puncture site|application site)\b", 2),
            (r"\b(genital|mucocutaneous|oropharyngeal|perineal|perinephric|oral)\b", 1),
            (r"\b(discharge|injury|coldness|warmth|pustule|scab|hypoaesthesia|rash|blister|blistering|cyst|lesion|ulcer)\b", 2),
        ],
    },
]


def classify_no_match_reason(row):
    effect_name = (row.get("effect_name") or "").strip()
    lower = " ".join(effect_name.lower().split())
    best_rule = None
    best_score = 0
    best_match_count = 0
    for rule in UNMATCHED_REASON_RULES:
        score = 0
        match_count = 0
        for pattern, weight in rule["patterns"]:
            if re.search(pattern, lower):
                score += weight
                match_count += 1
        if score < rule["threshold"]:
            continue
        if (
            score > best_score
            or (score == best_score and match_count > best_match_count)
        ):
            best_rule = rule
            best_score = score
            best_match_count = match_count
    if best_rule:
        return best_rule["category"], best_rule["reason"]

    return (
        "Lexical / representation gap",
        "No direct retained MedDRA-to-SNOMED signal was found. The term likely needs a stronger lexical rewrite, "
        "a different preferred synonym, or a more explicit post-coordinated/result-style SNOMED representation."
    )


UNMATCHED_REASON_EXPLANATIONS = {
    "Lexical / representation gap": (
        "The term looks clinically plausible, but the retained pipeline did not find a strong direct synonym or "
        "preferred-label match. These are often wording gaps, synonym gaps, or concepts that would need a more "
        "explicit SNOMED phrasing than the MedDRA label provides."
    ),
    "Product / medication-use event": (
        "The term describes how a product was used, administered, prescribed, dispensed, or mishandled rather than "
        "a patient condition. SNOMED can represent some of these events, but often under workflow or error-event "
        "language that does not collapse cleanly from the MedDRA term."
    ),
    "Laboratory / result expression": (
        "The term is a test-result or assay-result phrase such as increased, decreased, abnormal, positive, or "
        "negative. SNOMED often models these as an observable plus an interpreted result, so a single retained "
        "precoordinated concept may not be available."
    ),
    "Infection specificity gap": (
        "The term names an infection too broadly or with incomplete organism/site detail. SNOMED often prefers a "
        "more specific organism-qualified or site-qualified infection concept than the MedDRA wording provides."
    ),
    "Compound site / lesion wording": (
        "The term combines a lesion or manifestation with an anatomic site in wording that does not line up well with "
        "SNOMED preferred names. A nearby concept may exist, but under different site ordering or more specific anatomy."
    ),
    "Phrasing / spelling variant mismatch": (
        "The term is close to a likely SNOMED concept, but the wording variant or spelling variant is weak enough that "
        "the direct retained mapping was not kept."
    ),
    "Functional-status wording": (
        "The term describes loss of function or independence rather than a standard disorder label. SNOMED may cover "
        "it under disability, dependence, or activities-of-daily-living concepts with different wording."
    ),
    "Broad umbrella diagnosis": (
        "The term is very broad and could map to multiple more specific disorders. The pipeline does not retain one "
        "generic SNOMED concept when the MedDRA label is too nonspecific."
    ),
}


def render_unmatched_reason_glossary_html(categories):
    if not categories:
        return ""

    items = []
    for category in categories:
        explanation = UNMATCHED_REASON_EXPLANATIONS.get(category)
        if not explanation:
            continue
        items.append(f"<li><strong>{html.escape(category)}</strong>: {html.escape(explanation)}</li>")
    if not items:
        return ""
    return "\n".join(
        [
            "<p>How to interpret these buckets:</p>",
            "<ul>",
            *items,
            "</ul>",
        ]
    )


def render_unmatched_reason_summary_html(total_unmatched_rows, unmatched_rows):
    if not unmatched_rows:
        return ""

    grouped_rows = defaultdict(list)
    for row in unmatched_rows:
        category, _reason = classify_no_match_reason(row)
        grouped_rows[category].append(row)

    summary_rows = []
    for category, rows in sorted(grouped_rows.items(), key=lambda item: (-len(item[1]), item[0])):
        unique_terms = []
        seen_terms = set()
        for row in rows:
            term = (row.get("effect_name") or "").strip()
            if not term or term in seen_terms:
                continue
            seen_terms.add(term)
            unique_terms.append(term)
            if len(unique_terms) >= 3:
                break
        share = f"{(len(rows) / total_unmatched_rows * 100):.1f}%" if total_unmatched_rows else "0.0%"
        summary_rows.append(
            [
                category,
                str(len(rows)),
                share,
                ", ".join(unique_terms) if unique_terms else "(blank)",
            ]
        )
    displayed_categories = [row[0] for row in summary_rows]

    return "\n".join(
        [
            "<section id=\"unmatched-reason-summary\">",
            "<h2>Unmatched Reason Classification</h2>",
            (
                "<p>Heuristic classification of unmatched pairs by the most likely reason the current mapping "
                "pipeline did not retain a SNOMED concept. These are review-oriented buckets inferred from the "
                "unmatched MedDRA wording, not source-provided labels.</p>"
            ),
            render_examples_html(
                ["Reason class", "Rows", "Share of unmatched", "Example terms"],
                summary_rows,
            ),
            render_unmatched_reason_glossary_html(displayed_categories),
            "</section>",
        ]
    )


def load_cached_snomed_candidate_index(cache_path):
    path = Path(cache_path).expanduser() if cache_path else None
    if path is None or not path.exists():
        return None
    try:
        with gzip.open(path, "rb") as f:
            payload = pickle.load(f)
    except (OSError, pickle.PickleError, EOFError):
        return None
    candidates = payload.get("candidates") if isinstance(payload, dict) else None
    if not isinstance(candidates, tuple) or len(candidates) != 3:
        return None
    return candidates


def unmatched_recovery_has_blocked_context(term, candidate_name):
    candidate_lower = " ".join((candidate_name or "").lower().split())
    if any(phrase in candidate_lower for phrase in UNMATCHED_RECOVERY_BLOCKED_PHRASES):
        return True
    term_tokens = set(tokenize(term))
    candidate_tokens = set(tokenize(candidate_name))
    extra_tokens = candidate_tokens - term_tokens
    if extra_tokens & UNMATCHED_RECOVERY_BLOCKED_EXTRA_TOKENS:
        return True
    return False


def unmatched_recovery_recommendation(term, candidate):
    empty = {
        "status": "none",
        "status_label": "No recommendation",
        "basis": "",
        "candidate_code": "",
        "candidate_name": "",
        "score": 0.0,
        "lexical_reason": "",
    }
    if not candidate:
        return dict(empty)

    candidate_name = (candidate.get("name") or "").strip()
    candidate_code = (candidate.get("code") or "").strip()
    score = float(candidate.get("score") or candidate.get("lexical_score") or 0.0)
    lexical_reason = (candidate.get("reason") or "").strip()
    if not candidate_name or not candidate_code or score <= 0:
        return dict(empty)
    if unmatched_recovery_has_blocked_context(term, candidate_name):
        return dict(empty)

    if not lexical_reason and score >= 0.90:
        return {
            "status": "auto_accept",
            "status_label": "Auto-accept",
            "basis": "Near-exact lexical SNOMED match",
            "candidate_code": candidate_code,
            "candidate_name": candidate_name,
            "score": score,
            "lexical_reason": lexical_reason or "EXACT_OR_NEAR_EXACT",
        }
    if not lexical_reason and score >= 0.84:
        return {
            "status": "review",
            "status_label": "Review",
            "basis": "High-scoring near-exact lexical match",
            "candidate_code": candidate_code,
            "candidate_name": candidate_name,
            "score": score,
            "lexical_reason": lexical_reason or "EXACT_OR_NEAR_EXACT",
        }
    if lexical_reason == "MATCH_ADDS_EXTRA_CONTEXT" and score >= 0.82:
        return {
            "status": "review",
            "status_label": "Review",
            "basis": "Candidate adds mild specificity to the MedDRA term",
            "candidate_code": candidate_code,
            "candidate_name": candidate_name,
            "score": score,
            "lexical_reason": lexical_reason,
        }
    if lexical_reason == "KEY_TERM_MISSING_IN_MATCH" and score >= 0.80:
        return {
            "status": "review",
            "status_label": "Review",
            "basis": "Candidate is slightly broader than the MedDRA term",
            "candidate_code": candidate_code,
            "candidate_name": candidate_name,
            "score": score,
            "lexical_reason": lexical_reason,
        }
    return dict(empty)


def analyze_unmatched_recovery_candidates(unmatched_rows, ingredient_column, args):
    analysis = {
        "available": False,
        "pair_counts": {"auto_accept": 0, "review": 0, "none": len(unmatched_rows)},
        "unique_counts": {"auto_accept": 0, "review": 0, "none": 0},
        "examples": [],
    }
    if not unmatched_rows:
        analysis["available"] = True
        return analysis

    candidate_index = load_cached_snomed_candidate_index(args.candidate_cache)
    if not candidate_index:
        return analysis
    concepts, idf, by_token = candidate_index

    unique_rows = {}
    for row in unmatched_rows:
        key = (
            (row.get("effect_meddra_id") or "").strip(),
            (row.get("effect_name") or "").strip(),
        )
        if key not in unique_rows:
            unique_rows[key] = row

    recommendations = {}
    examples = []
    for key, row in unique_rows.items():
        term = key[1]
        candidates = collect_term_candidates(term, concepts, idf, by_token, mode="best_effort", limit=300)
        recommendation = unmatched_recovery_recommendation(term, candidates[0] if candidates else None)
        recommendations[key] = recommendation
        analysis["unique_counts"][recommendation["status"]] += 1
        if recommendation["status"] != "none":
            examples.append(
                {
                    "recommendation_rank": 0 if recommendation["status"] == "auto_accept" else 1,
                    "score": recommendation["score"],
                    "ingredient": (row.get(ingredient_column) or "").strip() if ingredient_column else "",
                    "effect_meddra_id": key[0],
                    "effect_name": term,
                    "candidate_code": recommendation["candidate_code"],
                    "candidate_name": recommendation["candidate_name"],
                    "status_label": recommendation["status_label"],
                    "basis": recommendation["basis"],
                    "lexical_reason": recommendation["lexical_reason"],
                }
            )

    pair_counts = defaultdict(int)
    for row in unmatched_rows:
        key = (
            (row.get("effect_meddra_id") or "").strip(),
            (row.get("effect_name") or "").strip(),
        )
        pair_counts[recommendations[key]["status"]] += 1
    analysis["pair_counts"] = {
        "auto_accept": pair_counts["auto_accept"],
        "review": pair_counts["review"],
        "none": pair_counts["none"],
    }
    examples.sort(key=lambda item: (item["recommendation_rank"], -item["score"], item["effect_name"]))
    analysis["examples"] = examples[:UNMATCHED_RECOVERY_EXAMPLE_COUNT]
    analysis["available"] = True
    return analysis


def render_unmatched_recovery_section_html(
    total_unmatched_rows,
    unique_unmatched_rows,
    unmatched_rows,
    ingredient_column,
    args,
):
    analysis = analyze_unmatched_recovery_candidates(unmatched_rows, ingredient_column, args)
    if not analysis.get("available"):
        return ""

    pair_counts = analysis["pair_counts"]
    unique_counts = analysis["unique_counts"]
    examples = analysis["examples"]

    def pair_share(count):
        return f"{(count / total_unmatched_rows * 100):.1f}%" if total_unmatched_rows else "0.0%"

    def unique_share(count):
        return f"{(count / unique_unmatched_rows * 100):.1f}%" if unique_unmatched_rows else "0.0%"

    section = [
        "<section id=\"unmatched-recovery-suggestions\">",
        "<h2>Recoverable Unmatched Suggestions</h2>",
        (
            "<p>These are SNOMED candidates generated from the cached lexical suggester for currently unmatched terms. "
            "<code>Auto-accept</code> is reserved for near-exact matches; <code>Review</code> allows mild extra specificity "
            "or a slightly broader concept when the candidate still looks clinically compatible. Procedure, education, "
            "assessment, and other obvious non-condition drift is filtered out.</p>"
        ),
        "<table>",
        "<thead><tr><th>Outcome</th><th>Unmatched pairs</th><th>Share of unmatched pairs</th><th>Unique unmatched effect codes</th><th>Share of unique unmatched effects</th></tr></thead>",
        "<tbody>",
        (
            f"<tr><td>Auto-accept candidate</td><td>{pair_counts['auto_accept']}</td><td>{pair_share(pair_counts['auto_accept'])}</td>"
            f"<td>{unique_counts['auto_accept']}</td><td>{unique_share(unique_counts['auto_accept'])}</td></tr>"
        ),
        (
            f"<tr><td>Review candidate</td><td>{pair_counts['review']}</td><td>{pair_share(pair_counts['review'])}</td>"
            f"<td>{unique_counts['review']}</td><td>{unique_share(unique_counts['review'])}</td></tr>"
        ),
        (
            f"<tr><td>No candidate passing recovery policy</td><td>{pair_counts['none']}</td><td>{pair_share(pair_counts['none'])}</td>"
            f"<td>{unique_counts['none']}</td><td>{unique_share(unique_counts['none'])}</td></tr>"
        ),
        "</tbody>",
        "</table>",
    ]

    if examples:
        headers = []
        if ingredient_column:
            headers.append(ingredient_column_header(ingredient_column))
        headers.extend(
            [
                "effect_meddra_id",
                "effect_name",
                "Recommendation",
                "candidate_code",
                "candidate_name",
                "score",
                "lexical_reason",
                "recommendation_basis",
            ]
        )
        rows = []
        for example in examples:
            cells = []
            if ingredient_column:
                cells.append(format_value(example.get("ingredient")))
            cells.extend(
                [
                    format_value(example.get("effect_meddra_id")),
                    format_value(example.get("effect_name")),
                    format_value(example.get("status_label")),
                    format_value(example.get("candidate_code")),
                    format_value(example.get("candidate_name")),
                    f"{float(example.get('score') or 0.0):.3f}",
                    format_value(example.get("lexical_reason")),
                    format_value(example.get("basis")),
                ]
            )
            rows.append(cells)
        section.extend(
            [
                f"<h3>Examples ({min(len(examples), UNMATCHED_RECOVERY_EXAMPLE_COUNT)})</h3>",
                render_examples_html(headers, rows),
            ]
        )
    else:
        section.append("<p><em>No unmatched terms produced a candidate that passed the recovery policy.</em></p>")
    section.append("</section>")
    return "\n".join(section)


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
                f"<p><strong>Total unmatched pairs:</strong> {total_unmatched_rows} "
                f"<strong>Unique unmatched effect codes:</strong> {unique_unmatched_rows}</p>"
            ),
            render_examples_html(headers, example_rows) if example_rows else "<p><em>No unmatched pairs.</em></p>",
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
    args,
):
    sections = [render_unmatched_reason_summary_html(total_unmatched_rows, unmatched_rows)]
    recovery_html = render_unmatched_recovery_section_html(
        total_unmatched_rows=total_unmatched_rows,
        unique_unmatched_rows=unique_unmatched_rows,
        unmatched_rows=unmatched_rows,
        ingredient_column=ingredient_column,
        args=args,
    )
    if recovery_html:
        sections.append(recovery_html)
    return "\n".join(section for section in sections if section)


def unmatched_rows_display_key(row, ingredient_column):
    return (
        format_value(row.get(ingredient_column)).lower() if ingredient_column else "",
        format_value(row.get("effect_name")).lower(),
        format_value(row.get("effect_meddra_id")),
        -(parse_int(row.get("faers_case_count")) or 0),
        row_sample_key(row, "all_unmatched", ingredient_column),
    )


def render_all_unmatched_pairs_section_html(unmatched_rows, ingredient_column, evidence_column):
    headers = []
    if ingredient_column:
        headers.append(ingredient_column_header(ingredient_column))
    headers.extend(
        [
            "effect_meddra_id",
            "effect_name",
            "FAERS cases",
            "Max incidence / 1,000",
            "Relative to avg",
        ]
    )
    if evidence_column:
        headers.append(evidence_column)
    headers.extend(
        [
            "likely_reason_no_match",
            "mapping_basis",
        ]
    )

    rows = []
    for row in sorted(unmatched_rows, key=lambda item: unmatched_rows_display_key(item, ingredient_column)):
        cells = []
        if ingredient_column:
            cells.append(format_value(row.get(ingredient_column)))
        cells.extend(
            [
                format_value(row.get("effect_meddra_id")),
                format_value(row.get("effect_name")),
                format_value(row.get("faers_case_count"), "0"),
                format_value(row.get("max_incidence_per_1000")),
                format_value(row.get("max_multiple_of_avg")),
            ]
        )
        if evidence_column:
            cells.append(format_value(row.get(evidence_column)))
        cells.extend(
            [
                infer_likely_reason_no_match(row),
                format_value(row.get("meddra_snomed_mapping_confidence_basis"), "No retained MedDRA-SNOMED mapping"),
            ]
        )
        rows.append(cells)

    return "\n".join(
        [
            "<section id=\"all-unmatched-pairs\">",
            f"<h2>All Unmatched Pairs ({len(rows)})</h2>",
            (
                "<p>Complete list of unmatched drug-effect pairs after direct-source mapping and retained "
                "MedDRA-parent fallback. This is the full unmatched set, not a sampled subset.</p>"
            ),
            render_examples_html(headers, rows) if rows else "<p><em>No unmatched pairs.</em></p>",
            "</section>",
        ]
    )


def collect_unmatched_local_umls_rows(unmatched_rows, ingredient_column, args):
    results_by_term = {}
    for effect_name in sorted({(row.get("effect_name") or "").strip() for row in unmatched_rows if (row.get("effect_name") or "").strip()}):
        try:
            candidates = local_umls_top_snomed_candidates(
                effect_name,
                search_url=args.local_umls_search_url,
                limit=max(args.local_umls_search_limit, UNMATCHED_LOCAL_UMLS_TOP_N),
                timeout_seconds=args.local_umls_search_timeout,
                max_candidates=UNMATCHED_LOCAL_UMLS_TOP_N,
                require_name_match=False,
            )
            if candidates:
                results_by_term[effect_name] = {
                    "status": "ok",
                    "candidates": candidates[:UNMATCHED_LOCAL_UMLS_TOP_N],
                }
            else:
                results_by_term[effect_name] = {
                    "status": "no_snomed_results",
                    "candidates": [],
                }
        except RuntimeError as exc:
            results_by_term[effect_name] = {
                "status": f"search_failed: {exc}",
                "candidates": [],
            }

    rendered_rows = []
    for row in sorted(unmatched_rows, key=lambda item: unmatched_rows_display_key(item, ingredient_column)):
        effect_name = (row.get("effect_name") or "").strip()
        result = results_by_term.get(effect_name, {"status": "no_snomed_results", "candidates": []})
        if result["candidates"]:
            for rank, candidate in enumerate(result["candidates"], start=1):
                rendered_rows.append(
                    {
                        "ingredient": format_value(row.get(ingredient_column)) if ingredient_column else "",
                        "effect_meddra_id": format_value(row.get("effect_meddra_id")),
                        "effect_name": format_value(effect_name),
                        "rank": str(rank),
                        "candidate_code": format_value(candidate.get("code")),
                        "candidate_name": format_value(candidate.get("name")),
                        "status": "ok",
                    }
                )
        else:
            rendered_rows.append(
                {
                    "ingredient": format_value(row.get(ingredient_column)) if ingredient_column else "",
                    "effect_meddra_id": format_value(row.get("effect_meddra_id")),
                    "effect_name": format_value(effect_name),
                    "rank": "",
                    "candidate_code": "",
                    "candidate_name": "",
                    "status": result["status"],
                }
            )
    return rendered_rows


def render_unmatched_local_umls_section_html(unmatched_rows, ingredient_column, args):
    headers = []
    if ingredient_column:
        headers.append(ingredient_column_header(ingredient_column))
    headers.extend(
        [
            "effect_meddra_id",
            "effect_name",
            "candidate_rank",
            "candidate_code",
            "candidate_name",
            "local_umls_status",
        ]
    )
    rows = collect_unmatched_local_umls_rows(unmatched_rows, ingredient_column, args)
    data_rows = []
    for row in rows:
        cells = []
        if ingredient_column:
            cells.append(row["ingredient"])
        cells.extend(
            [
                row["effect_meddra_id"],
                row["effect_name"],
                row["rank"] or "(blank)",
                row["candidate_code"] or "(blank)",
                row["candidate_name"] or "(blank)",
                row["status"],
            ]
        )
        data_rows.append(cells)

    return "\n".join(
        [
            "<section id=\"unmatched-local-umls-results\">",
            (
                f"<h2>Local UMLS SNOMED Results For Unmatched Pairs (top {UNMATCHED_LOCAL_UMLS_TOP_N} per pair)</h2>"
            ),
            (
                "<p>For every unmatched pair, this table shows the top local UMLS API search results filtered to "
                "SNOMED candidates only. Results are shown exactly as returned by the local search helper; they are "
                "not auto-accepted by the mapping pipeline.</p>"
            ),
            render_examples_html(headers, data_rows) if data_rows else "<p><em>No unmatched pairs.</em></p>",
            "</section>",
        ]
    )


def render_summary_metrics_table(total_rows, preferred_rows, multiple_preferred_rows, unmatched_rows):
    def pct(count):
        return f"{(count / total_rows * 100):.1f}%" if total_rows else "0.0%"

    return "\n".join(
        [
            "<table>",
            "<thead><tr><th>Summary metric</th><th>Count</th><th>Share of total</th></tr></thead>",
            "<tbody>",
            f"<tr><td>Preferred mappings present</td><td>{preferred_rows}</td><td>{pct(preferred_rows)}</td></tr>",
            (
                f"<tr><td>Pairs with multiple preferred mappings</td><td>{multiple_preferred_rows}</td>"
                f"<td>{pct(multiple_preferred_rows)}</td></tr>"
            ),
            f"<tr><td>Unmatched</td><td>{unmatched_rows}</td><td>{pct(unmatched_rows)}</td></tr>",
            "</tbody>",
            "</table>",
        ]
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

    ingredient_column = resolve_ingredient_column(fieldnames, args.ingredient_column)
    ingredient_id_column = "ingredient_id" if "ingredient_id" in fieldnames else ""
    evidence_column = args.evidence_column if args.evidence_column in fieldnames else ""
    display_evidence_column = ""
    reference_counts = load_reference_counts(
        args.reference_counts,
        args.reference_rxcui_column,
        args.reference_setid_column,
        args.reference_title_column,
    )
    reference_label_products = load_reference_label_products(
        args.reference_counts,
        args.reference_rxcui_column,
        args.reference_setid_column,
    )
    dailymed_indications = load_dailymed_indications(args.dailymed_indications)
    dailymed_reaction_support = load_dailymed_reaction_support(args.dailymed_reaction_support)
    dailymed_adverse_reactions = load_dailymed_adverse_reactions(args.dailymed_adverse_reactions)
    dailymed_available_set_ids = load_dailymed_available_set_ids(args.dailymed_adverse_reactions)
    rxnorm_product_names = resolve_rxnorm_product_names(
        collect_reference_product_rxcuis(reference_label_products),
        args.rxnorm_product_cache,
    )

    total_rows = len(rows)
    preferred_rows = sum(1 for row in rows if has_value(row, "preferred_mapping_codes"))
    multiple_preferred_rows = sum(1 for row in rows if preferred_mapping_count(row) > 1)
    mdr_parent_rows = sum(1 for row in rows if has_value(row, "mdr_parent_snomed_code"))
    final_unmatched_rows = sum(
        1
        for row in rows
        if not has_value(row, "preferred_mapping_codes") and not has_value(row, "mdr_parent_snomed_code")
    )
    drug_summaries = {}
    mapping_source_counts = defaultdict(int)
    mapping_source_unique_counts = defaultdict(int)
    mapping_source_candidates = {
        source_key: empty_example_collector(args.examples)
        for source_key, _label in REPORT_SECTION_COLUMNS
    }
    mdr_parent_confidence_candidates = {
        confidence: empty_example_collector(args.examples)
        for confidence in MDR_PARENT_CONFIDENCE_BUCKETS
    }
    unmatched_best_rows = {}
    unmatched_all_rows = []
    total_unmatched_rows = 0

    for row in rows:
        if ingredient_column:
            ingredient_name = (row.get(ingredient_column) or "").strip()
            if ingredient_name:
                ingredient_id = (row.get(ingredient_id_column) or "").strip() if ingredient_id_column else ""
                summary = drug_summaries.setdefault(
                    ingredient_name,
                    {
                        "row_count": 0,
                        "reaction_rows": {},
                        "section_summaries": {},
                        "input_drug_names": set(),
                        "source_input_rxcuis": set(),
                        "source_match_methods": set(),
                        "source_combo_input_drug_names": set(),
                        "source_co_ingredient_names": set(),
                        "reference_products": [],
                        "max_product_count": None,
                        "max_label_count": None,
                        "current_product_count": None,
                        "current_label_count": None,
                        "authoritative_title": "",
                        "authoritative_drug": "",
                        "authoritative_date": "",
                        "authoritative_set_id": "",
                        "supplemental_sections": {},
                        "max_labels_with_effect_count": None,
                        "max_label_support_ratio": None,
                        "full_support_reaction_count": 0,
                        "partial_support_reaction_count": 0,
                    },
                )
                if ingredient_id and ingredient_id in reference_counts:
                    summary["current_product_count"] = reference_counts[ingredient_id]["current_product_count"]
                    summary["current_label_count"] = reference_counts[ingredient_id]["current_label_count"]
                if ingredient_id and ingredient_id in reference_label_products:
                    summary["reference_products"] = reference_label_products[ingredient_id]
                if ingredient_id and ingredient_id in dailymed_indications:
                    summary["supplemental_sections"]["Indications"] = dailymed_indications[ingredient_id]

                summary["row_count"] += 1
                effect_name = (row.get("effect_name") or "").strip()
                section_label = report_label_section(row)
                label_count = parse_int(row.get("label_count"))
                labels_with_effect_count = parse_int(row.get("labels_with_effect_count"))
                label_support_ratio = parse_float(row.get("label_support_ratio"))
                section_summary = summary["section_summaries"].setdefault(
                    section_label,
                    {
                        "reaction_rows": {},
                        "full_support_reaction_count": 0,
                        "partial_support_reaction_count": 0,
                    },
                )
                if effect_name:
                    priority = reaction_priority_tuple(row)
                    reaction_support = dailymed_reaction_support.get((ingredient_id, effect_name), {})
                    reaction_details = {
                        "sort_key": priority,
                        "label_total": reaction_support.get("label_total", label_count),
                        "label_instances": reaction_support.get("label_instances", labels_with_effect_count),
                        "support_ratio": reaction_support.get("support_ratio", label_support_ratio),
                    }
                    current = section_summary["reaction_rows"].get(effect_name)
                    if current is None or priority < current["sort_key"]:
                        section_summary["reaction_rows"][effect_name] = reaction_details
                for value in split_pipe_values(row.get("input_drug_names")):
                    summary["input_drug_names"].add(value)
                for value in split_pipe_values(row.get("source_input_rxcuis")):
                    summary["source_input_rxcuis"].add(value)
                for value in split_pipe_values(row.get("source_match_methods")):
                    summary["source_match_methods"].add(value)
                for value in split_pipe_values(row.get("source_combo_input_drug_names")):
                    summary["source_combo_input_drug_names"].add(value)
                for value in split_pipe_values(row.get("source_co_ingredient_names")):
                    summary["source_co_ingredient_names"].add(value)

                product_count = parse_int(row.get("product_count"))
                if product_count is not None:
                    summary["max_product_count"] = max(
                        product_count,
                        summary["max_product_count"] or product_count,
                    )
                if label_count is not None:
                    summary["max_label_count"] = max(
                        label_count,
                        summary["max_label_count"] or label_count,
                    )
                if labels_with_effect_count is not None:
                    summary["max_labels_with_effect_count"] = max(
                        labels_with_effect_count,
                        summary["max_labels_with_effect_count"] or labels_with_effect_count,
                    )
                if label_support_ratio is not None:
                    summary["max_label_support_ratio"] = max(
                        label_support_ratio,
                        summary["max_label_support_ratio"] or label_support_ratio,
                    )
                if label_support_ratio == 1.0:
                    section_summary["full_support_reaction_count"] += 1
                elif label_support_ratio not in (None, 0.0):
                    section_summary["partial_support_reaction_count"] += 1
        if not row_has_any_mapping_signal(row):
            total_unmatched_rows += 1
            unmatched_all_rows.append(row)
            unmatched_key = (
                (row.get("effect_meddra_id") or "").strip(),
                (row.get("effect_name") or "").strip(),
            )
            unmatched_rank_key = row_sample_key(row, "unmatched", ingredient_column)
            current_unmatched = unmatched_best_rows.get(unmatched_key)
            if current_unmatched is None or unmatched_rank_key < current_unmatched[0]:
                unmatched_best_rows[unmatched_key] = (unmatched_rank_key, row)
        direct_keys = direct_mapping_source_keys(row)
        if len(direct_keys) == 1:
            mapping_source_unique_counts[direct_keys[0]] += 1
        for source_key, _label in REPORT_SECTION_COLUMNS:
            if not row_matches_mapping_source(row, source_key):
                continue
            mapping_source_counts[source_key] += 1
            collect_ranked_example_row(
                mapping_source_candidates[source_key],
                row,
                source_key,
                ingredient_column,
                evidence_column,
            )
            if source_key == "mdr_parent_fallback":
                confidence = (row.get("mdr_parent_snomed_confidence") or "").strip()
                if confidence in mdr_parent_confidence_candidates:
                    collect_ranked_example_row(
                        mdr_parent_confidence_candidates[confidence],
                        row,
                        source_key,
                        ingredient_column,
                        evidence_column,
                    )

    if args.drug_summary_mode == "reactions":
        drug_summaries = build_dailymed_drug_summaries(
            reference_counts=reference_counts,
            reference_label_products=reference_label_products,
            dailymed_indications=dailymed_indications,
            dailymed_adverse_reactions=dailymed_adverse_reactions,
            dailymed_available_set_ids=dailymed_available_set_ids,
        )

    mapping_source_examples = {}
    sampled_mapping_source_rows = {}
    for source_key, _label in REPORT_SECTION_COLUMNS:
        headers = mapping_source_example_headers(
            source_key,
            ingredient_column,
            display_evidence_column,
        )
        if source_key == "mdr_parent_fallback":
            rows_for_render = {
                confidence: collected_example_rows(
                    mdr_parent_confidence_candidates[confidence],
                    evidence_column,
                )
                for confidence in MDR_PARENT_CONFIDENCE_BUCKETS
            }
            sampled_rows = [
                row
                for confidence in MDR_PARENT_CONFIDENCE_BUCKETS
                for row in rows_for_render.get(confidence, [])
            ]
            if not sampled_rows:
                sampled_rows = collected_example_rows(
                    mapping_source_candidates[source_key],
                    evidence_column,
                )
            sampled_mapping_source_rows[source_key] = sampled_rows
        else:
            sampled_rows = collected_example_rows(
                mapping_source_candidates[source_key],
                evidence_column,
            )
            sampled_mapping_source_rows[source_key] = sampled_rows
            rows_for_render = [
                mapping_source_example_cells(
                    row,
                    source_key,
                    ingredient_column,
                    display_evidence_column,
                )
                for row in sampled_rows
            ]
        mapping_source_examples[source_key] = (headers, rows_for_render)

    deduped_unmatched_rows = [
        row
        for _rank_key, row in sorted(unmatched_best_rows.values(), key=lambda item: item[0])
    ]
    unmatched_section_html = render_unmatched_section_html(
        total_unmatched_rows=total_unmatched_rows,
        unique_unmatched_rows=len(deduped_unmatched_rows),
        unmatched_rows=unmatched_all_rows,
        ingredient_column=ingredient_column,
        evidence_column=display_evidence_column,
        manual_section_path=args.manual_unmatched_section,
        args=args,
    )
    mdr_parent_threshold_analysis = analyze_mdr_parent_thresholds(rows, args)
    out_path = Path(args.out_path).expanduser()
    parent_report_path = mdr_parent_report_output_path(out_path)
    html_output = html_document_prefix(args.title)
    generated_at = datetime.now(timezone.utc).isoformat()
    git_revision = current_git_revision()
    main_provenance_metadata = {
        "generated_at": generated_at,
        "git_revision": git_revision,
        "input_path": str(in_path),
        "output_path": str(out_path),
        "title": args.title,
        "total_rows": total_rows,
        "preferred_rows": preferred_rows,
        "multiple_preferred_rows": multiple_preferred_rows,
        "unmatched_rows": final_unmatched_rows,
    }
    html_output.append(render_html_provenance_comment(main_provenance_metadata))

    mapping_body_sections = [
        render_top_faers_reactions_table(rows, ingredient_column),
        "<h2>Mapping Source Coverage</h2>",
        (
            "<p><strong>Only-source contribution</strong> counts drug-effect pairs where that source was the only "
            "direct mapping source present among UMLS/String text match, MedDRA-&gt;SNOMED, "
            "SNOMED-&gt;MedDRA, OHDSI, and PubMedBERT semantic similarity.</p>"
        ),
        render_mapping_source_summary_table(
            mapping_source_counts,
            total_rows,
            mapping_source_unique_counts,
        ),
        render_summary_metrics_table(
            total_rows,
            preferred_rows,
            multiple_preferred_rows,
            final_unmatched_rows,
        ),
        render_mapping_source_section_html(
            "umls_api_codes",
            mapping_source_counts,
            mapping_source_examples,
            total_rows,
        ),
        render_mapping_source_section_html(
            "snomed_broader_codes",
            mapping_source_counts,
            mapping_source_examples,
            total_rows,
        ),
        "<h2>Representative Mapping Examples</h2>",
        (
            "<p>Representative mapped drug-effect pairs across the direct mapping sources, including pairs supported "
            "by multiple sources.</p>"
        ),
        render_combined_mapping_examples_table(
            sampled_mapping_source_rows,
            rows,
            args.examples,
            ingredient_column,
            display_evidence_column,
        ),
        unmatched_section_html,
        (
            "<p>Retained MedDRA parent fallback suggestions are not counted as direct-source coverage. "
            f"They are summarized in a separate report: <a href=\"{escape(parent_report_path.name)}\">"
            "MedDRA parent mapping report</a>.</p>"
        ),
        render_worst_mappings_section(
            rows,
            ingredient_column,
            max(args.examples, WORST_MAPPING_EXAMPLE_COUNT),
        ),
        render_all_unmatched_pairs_section_html(
            unmatched_all_rows,
            ingredient_column,
            display_evidence_column,
        ),
        render_unmatched_local_umls_section_html(
            unmatched_all_rows,
            ingredient_column,
            args,
        ),
    ]

    if args.drug_summary_mode == "reactions":
        html_output.extend(
            [
                (
                    "<p>This report is built from current DailyMed labels for GLP-1 drug products. "
                    "Indications and adverse reactions are mined directly from the label text, then "
                    "aggregated to the ingredient level. All indication and adverse reaction terms are "
                    "mapped to SNOMED.</p>"
                ),
                render_reaction_drug_summary_table(
                    drug_summaries,
                    total_rows,
                    ingredient_column,
                    rxnorm_product_names,
                ),
                render_adverse_reaction_index_table(drug_summaries),
                *mapping_body_sections,
            ]
        )
    else:
        html_output.extend(
            [
                *matched_report_intro_html(args),
                f"<p><strong>Total drug-effect pairs:</strong> {total_rows}</p>",
                render_matched_drug_summary_table(drug_summaries, total_rows, ingredient_column),
                *mapping_body_sections,
            ]
        )

    html_output.extend(["</body>", "</html>"])
    with open(out_path, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(html_output))

    parent_report_title = f"{args.title} - MedDRA Parent Mapping"
    parent_body = [
        f"<p><a href=\"{escape(out_path.name)}\">Back to main report</a></p>",
        render_mdr_parent_report_section(
            rows,
            total_rows,
            total_unmatched_rows,
            args.examples,
            ingredient_column,
            display_evidence_column,
            mdr_parent_threshold_analysis,
        ),
    ]
    write_html_document(
        parent_report_path,
        parent_report_title,
        parent_body,
        provenance_metadata={
            **main_provenance_metadata,
            "output_path": str(parent_report_path),
            "title": parent_report_title,
            "report_kind": "mdr_parent",
        },
    )
    print(f"Wrote {out_path}.")
    print(f"Wrote {parent_report_path}.")


if __name__ == "__main__":
    main()
