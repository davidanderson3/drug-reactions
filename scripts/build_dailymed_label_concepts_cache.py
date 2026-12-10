#!/usr/bin/env python3

import atexit
import argparse
import csv
import gzip
import json
import os
import pickle
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from _local_umls_search import (
    candidate_name_matches_term,
    fetch_local_umls_snomed_candidates as query_local_umls_snomed_candidates,
    select_unique_matching_snomed_candidate,
)
from _pubmedbert_semantic import (
    default_pubmedbert_model_path,
    default_pubmedbert_python_path,
    pubmedbert_available,
    rerank_candidate_specs_with_pubmedbert,
)
from _paths import default_mrconso_path, repo_path
from map_drug_effect_pairs_snomed import (
    build_lexical_lookup,
    build_token_set_lookup,
    collect_codes_for_term,
    format_code_names,
    load_snomed_metadata,
    mapping_confidence,
    preferred_source_name,
)
from snomed_combined_coverage import (
    build_snomed_string_codes,
    format_codes,
    is_condition_like_concept,
    is_non_clinical_artifact_concept,
    lexical_lookup_key,
    lexical_token_set_key,
    load_active_snomedct_us_codes_cached,
    load_cache,
    load_ohdsi_snomed_metadata_cached,
    preferred_mapping_codes,
    norm_text,
    normalize_lexical_text,
)
from suggest_unmapped_snomed import collect_term_candidates, load_snomed_candidates_cached


EXCLUDED_DAILYMED_SET_IDS = {
    "7b11f6ac-4c27-4748-9e65-22d4cf3adfb4",  # WEIGHT MANAGEMENT SAXENDA
}

REACTION_BUCKET_LABELS = {
    "common_clinical": "Common clinical-trial reactions",
    "other_clinical": "Other clinical-trial reactions",
    "special_safety": "Special safety findings",
    "postmarketing": "Postmarketing reactions",
}
STANDARD_SECTION_TITLES = {
    "1": "Indications and Usage",
    "2": "Dosage and Administration",
    "3": "Dosage Forms and Strengths",
    "4": "Contraindications",
    "5": "Warnings and Precautions",
    "6": "Adverse Reactions",
    "7": "Drug Interactions",
    "8": "Use in Specific Populations",
    "10": "Overdosage",
    "12": "Clinical Pharmacology",
    "17": "Patient Counseling Information",
}
BEST_MATCH_LABEL_CONCEPT_CODES = {
    "personal or family history of medullary thyroid carcinoma": "807154201000119101",
    "multiple endocrine neoplasia syndrome type 2": "61808009",
    "serious hypersensitivity reaction to product components": "419511003",
    "history of drug-induced immune-mediated thrombocytopenia": "302215000",
    "pregnancy": "77386006",
    "lactation": "413712001",
    "pediatric use": "410601007",
    "renal impairment": "236423003",
    "hepatic impairment": "75183008",
    "females and males of reproductive potential": "248985009",
    "suppressed glucagon secretion": "61998001",
}
INTERACTION_SUBSECTION_PATTERNS = [
    (
        re.compile(
            r"Concomitant Use with an Insulin Secretagogue \(e\.g\., Sulfonylurea\) or with Insulin",
            flags=re.IGNORECASE,
        ),
        "Concomitant Use with an Insulin Secretagogue (e.g., Sulfonylurea) or with Insulin",
    ),
    (
        re.compile(
            r"Concomitant Use with Insulin or an Insulin Secretagogue \(e\.g\., Sulfonylurea\)",
            flags=re.IGNORECASE,
        ),
        "Concomitant Use with Insulin or an Insulin Secretagogue (e.g., Sulfonylurea)",
    ),
    (
        re.compile(
            r"Concomitant Use of Insulin Secretagogues? or Insulin",
            flags=re.IGNORECASE,
        ),
        "Concomitant Use of Insulin Secretagogues or Insulin",
    ),
    (
        re.compile(
            r"Orally Administered Drugs(?:\s*\([^)]+\))?",
            flags=re.IGNORECASE,
        ),
        "Oral Medications",
    ),
    (
        re.compile(
            r"Oral Medications(?:\s*\([^)]+\))?",
            flags=re.IGNORECASE,
        ),
        "Oral Medications",
    ),
    (
        re.compile(
            r"Oral hormonal contraceptives?",
            flags=re.IGNORECASE,
        ),
        "Oral hormonal contraceptives",
    ),
    (
        re.compile(
            r"\bWarfarin\b",
            flags=re.IGNORECASE,
        ),
        "Warfarin",
    ),
    (
        re.compile(
            r"\bLevothyroxine\b",
            flags=re.IGNORECASE,
        ),
        "Levothyroxine",
    ),
]
PREFERRED_ACTIVE_SNOMED_CODES = {
    "diarrhea": "267060006",
}
DRUG_INTERACTION_RXNORM_CODES = {
    "warfarin": "11289",
}
DRUG_INTERACTION_RXCLASS_CODES = {
    "insulin": "N0000175944",
    "sulfonylurea": "N0000175608",
}
LABEL_CONCEPT_CANONICAL_TERMS = {
    "acute gallbladder disease": "Gallbladder disease",
    "acute kidney injury due to volume depletion": "Acute kidney injury",
    "altered absorption of oral medications": "Drug absorption altered",
    "anaphylaxis and serious hypersensitivity reactions": "Hypersensitivity reaction",
    "diabetic retinopathy complications": "Diabetic retinopathy",
    "diabetic retinopathy complications in patients with a history of diabetic retinopathy": "Diabetic retinopathy",
    "diabetic retinopathy complications in patients with type 2 diabetes": "Diabetic retinopathy",
    "diabetic retinopathy complications in patients with type 2 diabetes mellitus": "Diabetic retinopathy",
    "drug induced thrombocytopenia": "Thrombocytopenia",
    "drug-induced thrombocytopenia": "Thrombocytopenia",
    "females and males of reproductive potential": "Finding of fertility",
    "increased inr": "International normalized ratio above reference range",
    "geriatric use": "Old age",
    "heart rate increase": "Increased heart rate",
    "hepatic impairment": "Abnormal liver function",
    "hypoglycemia with concomitant use of insulin secretagogues or insulin": "Hypoglycemia",
    "increased risk of hypoglycemia with concomitant insulin or insulin secretagogues": "Hypoglycemia",
    "immunogenicity-associated decreased glycemic control": "Immunogenicity",
    "overdose due to medication errors": "Medication error",
    "overdose due to medication errors ": "Medication error",
    "pulmonary aspiration during general anesthesia or deep sedation": "Pulmonary aspiration",
    "risk of thyroid c-cell tumors": "Medullary thyroid carcinoma",
    "risk of thyroid c cell tumors": "Medullary thyroid carcinoma",
    "serious injection-site reactions": "Injection site reaction",
    "severe gastrointestinal adverse reactions": "Gastrointestinal disorder",
    "suicidal behavior and ideation": "Suicidal behavior",
}
EMPTY_CONTEXT_FIELDS = {
    "concept_relation": "",
    "context_clinical_impact": "",
    "context_intervention": "",
    "context_monitoring": "",
    "context_evidence": "",
}
EMPTY_RESOLVER_FIELDS = {
    "resolver_string_codes": "",
    "resolver_string_strings": "",
    "resolver_cui_codes": "",
    "resolver_cui_strings": "",
    "resolver_pubmedbert_codes": "",
    "resolver_pubmedbert_strings": "",
    "resolver_preferred_codes": "",
    "resolver_preferred_strings": "",
    "resolver_mapping_confidence": "",
    "resolver_mapping_confidence_score": "",
    "resolver_mapping_confidence_basis": "",
}
EXPLICIT_SECTION_SNOMED_CODES = set(BEST_MATCH_LABEL_CONCEPT_CODES.values())
RXNORM_TTY_PRIORITY = {
    "IN": 0,
    "PIN": 1,
    "MIN": 2,
    "BN": 3,
}
LOCAL_UMLS_SEARCH_URL = os.environ.get("DAILYMED_UMLS_SEARCH_URL", "http://localhost:3000/api/search")
LOCAL_UMLS_SEARCH_LIMIT = int(os.environ.get("DAILYMED_UMLS_SEARCH_LIMIT", "3"))
LOCAL_UMLS_SEARCH_TIMEOUT_SECONDS = float(os.environ.get("DAILYMED_UMLS_SEARCH_TIMEOUT_SECONDS", "2.0"))
LOCAL_UMLS_SEARCH_CACHE = {}
LOCAL_UMLS_SEARCH_DISABLED = False
DEFAULT_CONCEPTS_PATH = Path(repo_path("outputs", "cache", "dailymed_label_concepts.csv"))
DEFAULT_SUMMARY_PATH = Path(repo_path("outputs", "cache", "dailymed_label_concept_summary.csv"))
DEFAULT_REVIEW_DECISIONS_PATH = Path(
    repo_path("outputs", "reviews", "dailymed_glp1_canonical_concept_decisions.csv")
)
DEFAULT_REVIEWED_BY_LABEL_PATH = Path(
    repo_path("outputs", "reviews", "drug_label_glp-1_reactions_indications.csv")
)
DEFAULT_REVIEWED_BY_LABEL_CORE_PATH = Path(
    repo_path("outputs", "reviews", "drug_label_glp-1_reactions_indications_core.csv")
)
DEFAULT_CANONICAL_REFERENCE_PATH = Path(
    repo_path("data", "reference", "dailymed_glp1_canonical_concepts.csv")
)
DEFAULT_FILTERED_REPORT_PATH = Path(repo_path("outputs", "reports", "drug_label_glp-1_reactions_indications.html"))
DEFAULT_FULL_REPORT_PATH = Path(repo_path("outputs", "reports", "dailymed_GLP-1_label_concepts.html"))
DEFAULT_OHDSI_SNOMED_CACHE_PATH = Path(repo_path("outputs", "cache", "ohdsi_snomed_metadata.pkl.gz"))
REPO_ROOT = Path(__file__).resolve().parent.parent


def parse_args():
    parser = argparse.ArgumentParser(
        description="Build a unified DailyMed label-concepts CSV from the current indication and reaction caches."
    )
    parser.add_argument(
        "--reference",
        type=Path,
        default=repo_path("data", "reference", "glp1_target_drugs.csv"),
        help="Reference CSV with DailyMed labels and Product RXCUIs.",
    )
    parser.add_argument(
        "--indications",
        type=Path,
        default=repo_path("outputs", "cache", "dailymed_indications.csv"),
        help="DailyMed indication cache CSV.",
    )
    parser.add_argument(
        "--reactions",
        type=Path,
        default=repo_path("outputs", "cache", "dailymed_adverse_reactions.csv"),
        help="DailyMed adverse-reaction cache CSV.",
    )
    parser.add_argument(
        "--full-labels",
        type=Path,
        default=repo_path("outputs", "cache", "dailymed_full_label_sections.csv"),
        help="DailyMed full-label section extraction CSV.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_CONCEPTS_PATH,
        help="Output unified concept CSV.",
    )
    parser.add_argument(
        "--summary-out",
        type=Path,
        default=DEFAULT_SUMMARY_PATH,
        help="Output summary CSV.",
    )
    parser.add_argument(
        "--mrconso-cache",
        type=Path,
        default=repo_path("outputs", "cache", "mrconso_cache.pkl.gz"),
        help="Cached MRCONSO synonym index used for local SNOMED/UMLS matching.",
    )
    parser.add_argument(
        "--mrconso",
        type=Path,
        default=Path(default_mrconso_path()),
        help="UMLS MRCONSO.RRF path used to exclude obsolete SNOMEDCT_US codes.",
    )
    parser.add_argument(
        "--active-snomed-cache",
        type=Path,
        default=repo_path("outputs", "cache", "active_snomedct_us_codes.pkl.gz"),
        help="Cache of active SNOMEDCT_US codes derived from UMLS MRCONSO.",
    )
    parser.add_argument(
        "--pubmedbert-network",
        type=Path,
        default=repo_path("onsides", "models", "microsoft", "BiomedNLP-PubMedBERT-base-uncased-abstract"),
        help="Optional local PubMedBERT model directory used for ambiguous section 5/6 fallback scoring.",
    )
    parser.add_argument(
        "--pubmedbert-weights",
        type=Path,
        default=repo_path("onsides", "models", "bestepoch-bydrug-PMB_14-ALL-125-all_222_24_25_1e-06_256_32.pth"),
        help="Optional local combined OnSIDES PubMedBERT weights used for ambiguous section 1/5/6 fallback scoring when available.",
    )
    parser.add_argument(
        "--pubmedbert-weights-ar",
        type=Path,
        default=repo_path("onsides", "models", "bestepoch-bydrug-PMB_14-AR-125-all_222_24_25_2.5e-05_256_32.pth"),
        help="Local OnSIDES Adverse Reactions PubMedBERT weights used for section 6 fallback scoring.",
    )
    parser.add_argument(
        "--pubmedbert-weights-bw",
        type=Path,
        default=repo_path("onsides", "models", "bestepoch-bydrug-PMB2_14-BW-125-all_222_24_25_2.5e-05_256_32.pth"),
        help="Local OnSIDES Boxed Warnings PubMedBERT weights used for section 1/5 fallback scoring.",
    )
    parser.add_argument(
        "--pubmedbert-threshold",
        type=float,
        default=3.258,
        help="Score threshold used when the PubMedBERT fallback is enabled.",
    )
    parser.add_argument(
        "--pubmedbert-python",
        type=Path,
        default=default_onsides_python_path(),
        help="Python executable used for the section 5/6 PubMedBERT fallback scorer.",
    )
    parser.add_argument(
        "--allow-heuristic-pubmedbert-fallback",
        action="store_true",
        help="Allow the section 5/6 scorer to fall back to the local heuristic path when the real PubMedBERT model files are unavailable.",
    )
    parser.add_argument(
        "--ohdsi-concept",
        type=Path,
        default=repo_path("data", "reference", "ohdsi", "CONCEPT.csv"),
        help="OHDSI CONCEPT.csv used to filter active standard SNOMED concepts.",
    )
    parser.add_argument(
        "--ohdsi-snomed-cache",
        type=Path,
        default=DEFAULT_OHDSI_SNOMED_CACHE_PATH,
        help="Cache path for allowed SNOMED concept codes and metadata derived from OHDSI CONCEPT.csv.",
    )
    parser.add_argument(
        "--candidate-max-ngram",
        type=int,
        default=10,
        help="Maximum normalized token length to consider for exact vocabulary matching.",
    )
    parser.set_defaults(include_legacy_cache_concepts=True)
    parser.add_argument(
        "--include-legacy-cache-concepts",
        action="store_true",
        dest="include_legacy_cache_concepts",
        help="Include the legacy indication/reaction cache-derived concept rows in addition to vocabulary-matched full-label rows (default).",
    )
    parser.add_argument(
        "--no-legacy-cache-concepts",
        action="store_false",
        dest="include_legacy_cache_concepts",
        help="Skip the legacy indication/reaction cache-derived concept rows and keep only vocabulary-matched full-label rows.",
    )
    parser.add_argument(
        "--concept-synonym",
        type=Path,
        default=repo_path("data", "reference", "ohdsi", "CONCEPT_SYNONYM.csv"),
        help="OHDSI CONCEPT_SYNONYM.csv used to build semantic SNOMED candidate indexes.",
    )
    parser.add_argument(
        "--semantic-candidate-cache",
        type=Path,
        default=repo_path("outputs", "cache", "snomed_suggestion_candidates.pkl.gz"),
        help="Cache path for semantic SNOMED candidate generation.",
    )
    parser.add_argument(
        "--resolver-cache",
        type=Path,
        default=repo_path("outputs", "cache", "dailymed_snomed_resolver.pkl.gz"),
        help="Cache path for derived SNOMED/UMLS resolver lookup structures.",
    )
    parser.add_argument(
        "--resolver-pubmedbert-python",
        type=Path,
        default=default_pubmedbert_python_path(),
        help="Python executable used for semantic PubMedBERT reranking during SNOMED resolution.",
    )
    parser.add_argument(
        "--resolver-pubmedbert-model",
        type=Path,
        default=default_pubmedbert_model_path(),
        help="Local PubMedBERT-family encoder directory used for semantic SNOMED reranking.",
    )
    parser.add_argument(
        "--resolver-pubmedbert-threshold",
        type=float,
        default=0.70,
        help="Minimum combined semantic+lexical score required to accept a semantic SNOMED rerank result.",
    )
    parser.add_argument(
        "--resolver-pubmedbert-candidate-limit",
        type=int,
        default=64,
        help="Maximum lexical candidate shortlist size for semantic SNOMED reranking.",
    )
    parser.add_argument(
        "--allow-missing-resolver-pubmedbert",
        action="store_true",
        help="Allow semantic SNOMED reranking to be disabled when its PubMedBERT assets are unavailable.",
    )
    parser.set_defaults(refresh_downstream=True)
    parser.add_argument(
        "--refresh-downstream",
        action="store_true",
        dest="refresh_downstream",
        help="After writing the raw concept tables, rebuild the reviewed concept outputs and report HTML files (default).",
    )
    parser.add_argument(
        "--no-refresh-downstream",
        action="store_false",
        dest="refresh_downstream",
        help="Only write the raw concept tables and skip rebuilding downstream reviewed outputs and reports.",
    )
    return parser.parse_args()


def split_pipe_values(value):
    return [part.strip() for part in (value or "").split("|") if part.strip()]


def split_pipe_values_keep_empty(value):
    return [part.strip() for part in (value or "").split("|")]


def dailymed_label_url(set_id):
    return f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={set_id}"


def should_exclude_set_id(set_id):
    return (set_id or "").strip() in EXCLUDED_DAILYMED_SET_IDS


def load_reference_products(path):
    by_key = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            ingredient_id = (row.get("RxCUI") or "").strip()
            ingredient_name = (row.get("Ingredient") or "").strip()
            set_id = (row.get("SetID") or "").strip()
            if not ingredient_id or not set_id or should_exclude_set_id(set_id):
                continue
            key = (ingredient_id, set_id)
            entry = by_key.setdefault(
                key,
                {
                    "ingredient_id": ingredient_id,
                    "ingredient_name": ingredient_name,
                    "set_id": set_id,
                    "drugs": set(),
                    "product_rxcuis": set(),
                    "title": (row.get("Title") or "").strip(),
                    "alias_types": set(),
                },
            )
            drug = (row.get("Drug") or "").strip()
            if drug:
                entry["drugs"].add(drug)
            for product_rxcui in split_pipe_values(row.get("ProductRxCUI")):
                entry["product_rxcuis"].add(product_rxcui)
            alias_type = (row.get("AliasType") or "").strip()
            if alias_type:
                entry["alias_types"].add(alias_type)
            if not entry["title"]:
                entry["title"] = (row.get("Title") or "").strip()
    return by_key


def build_label_display_name(reference_entry, fallback_drugs):
    reference_drugs = sorted(reference_entry.get("drugs") or ())
    if reference_drugs:
        return " / ".join(reference_drugs)
    drugs = sorted(split_pipe_values(fallback_drugs))
    return " / ".join(drugs)


def normalize_space(value):
    return re.sub(r"\s+", " ", (value or "").strip())
def fetch_local_umls_snomed_candidates(term):
    global LOCAL_UMLS_SEARCH_DISABLED
    if LOCAL_UMLS_SEARCH_DISABLED or not LOCAL_UMLS_SEARCH_URL:
        return []
    cache_key = (term, LOCAL_UMLS_SEARCH_URL, LOCAL_UMLS_SEARCH_LIMIT)
    cached = LOCAL_UMLS_SEARCH_CACHE.get(cache_key)
    if cached is not None:
        return cached
    try:
        candidates = query_local_umls_snomed_candidates(
            term,
            search_url=LOCAL_UMLS_SEARCH_URL,
            limit=LOCAL_UMLS_SEARCH_LIMIT,
            timeout_seconds=LOCAL_UMLS_SEARCH_TIMEOUT_SECONDS,
        )
    except RuntimeError:
        LOCAL_UMLS_SEARCH_DISABLED = True
        candidates = []
    LOCAL_UMLS_SEARCH_CACHE[cache_key] = candidates
    return candidates


def local_umls_single_snomed_candidate(term):
    return select_unique_matching_snomed_candidate(
        term,
        fetch_local_umls_snomed_candidates(term),
    )


def strip_label_artifacts(value):
    text = value or ""
    text = re.sub(
        r"\bDOCVARIABLE\b.*?(?:\\\*\s*MERGEFORMAT\b|MERGEFORMAT\b)",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\bvault_nd_[A-Za-z0-9-]+(?:\s*\\\*\s*MERGEFORMAT)?\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\\\*\s*MERGEFORMAT\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\[\s*see[^\]]+\]", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\[\s*see.*$", "", text, flags=re.IGNORECASE)
    return normalize_space(text)


def split_sentences(value):
    text = normalize_space(value)
    if not text:
        return []
    return [part.strip(" .;:") for part in re.split(r"(?<=[.;])\s+", text) if part.strip(" .;:")]


def clean_context_sentence(value):
    text = strip_label_artifacts(value)
    text = re.sub(r"^\(?see[^)]*\)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^(?:postmarketing|post-marketing|clinical trials?|clinical trial)\b[: ]*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^[0-9]+(?:\.[0-9]+)*\s+[A-Z][A-Za-z0-9(),/\- ]+\s+", "", text)
    text = re.sub(r"^[a-z ]+(?=(?:There have been|Available data|Patients|In patients|Monitor|Use caution)\b)", "", text)
    if re.match(r"^\d+\.\d+\s+years\b", text, flags=re.IGNORECASE):
        return ""
    if lower_no_punct(text) in {"severe", "emptying"}:
        return ""
    if lower_no_punct(text) in {"postmarketing", "post marketing", "clinical trial", "clinical trials"}:
        return ""
    return normalize_space(text)


def join_unique_text(parts):
    seen = set()
    ordered = []
    for part in parts:
        value = clean_context_sentence(part)
        if not value:
            continue
        key = lower_no_punct(value)
        if key in seen:
            continue
        seen.add(key)
        ordered.append(value)
    return " ".join(ordered)


def lower_no_punct(value):
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def normalize_snomed_atom_text(value):
    text = normalize_space(value).lower()
    text = re.sub(r"\s*\([^)]*\)\s*$", "", text)
    return normalize_space(text)


def normalized_tokens(value):
    normalized = normalize_lexical_text(value)
    if not normalized:
        return ()
    return tuple(part for part in normalized.split() if part)


def snomed_tty_priority(tty):
    order = {
        "PT": 0,
        "FN": 1,
        "SY": 2,
        "ET": 3,
        "IS": 4,
    }
    return order.get((tty or "").strip(), 9)


def choose_best_snomed_code(term, term_to_cuis, snomed_by_cui, active_snomed_codes, best_match_codes=None):
    normalized_term = norm_text(term)
    preferred_code = PREFERRED_ACTIVE_SNOMED_CODES.get(normalized_term)
    if preferred_code and preferred_code in active_snomed_codes:
        return preferred_code
    best_exact = None
    best_fallback = None

    for cui in term_to_cuis.get(normalized_term, ()):
        for entry in snomed_by_cui.get(cui, ()):
            code = (entry.get("code") or "").strip()
            if not code or code not in active_snomed_codes:
                continue
            atom = normalize_snomed_atom_text(entry.get("str") or "")
            tty = (entry.get("tty") or "").strip()
            exact_key = (
                atom == normalized_term,
                snomed_tty_priority(tty),
                len(atom),
                code,
            )
            fallback_key = (
                snomed_tty_priority(tty),
                len(atom),
                code,
            )
            if atom == normalized_term and (best_exact is None or exact_key < best_exact[0]):
                best_exact = (exact_key, code)
            if best_fallback is None or fallback_key < best_fallback[0]:
                best_fallback = (fallback_key, code)

    if best_exact is not None:
        return best_exact[1]
    if best_fallback is not None:
        return best_fallback[1]
    manual_code = (best_match_codes or {}).get(normalized_term)
    if manual_code and manual_code in active_snomed_codes:
        return manual_code
    return ""


def choose_best_snomed_exact_code(term, term_to_cuis, snomed_by_cui, active_snomed_codes, best_match_codes=None):
    normalized_term = norm_text(term)
    preferred_code = PREFERRED_ACTIVE_SNOMED_CODES.get(normalized_term)
    if preferred_code and preferred_code in active_snomed_codes:
        return preferred_code

    best_exact = None
    for cui in term_to_cuis.get(normalized_term, ()):
        for entry in snomed_by_cui.get(cui, ()):
            code = (entry.get("code") or "").strip()
            if not code or code not in active_snomed_codes:
                continue
            atom = normalize_snomed_atom_text(entry.get("str") or "")
            if atom != normalized_term:
                continue
            tty = (entry.get("tty") or "").strip()
            exact_key = (
                snomed_tty_priority(tty),
                len(atom),
                code,
            )
            if best_exact is None or exact_key < best_exact[0]:
                best_exact = (exact_key, code)

    if best_exact is not None:
        return best_exact[1]
    manual_code = (best_match_codes or {}).get(normalized_term)
    if manual_code and manual_code in active_snomed_codes:
        return manual_code
    return ""


def load_full_label_rows(path):
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def extract_boxed_warning_terms(row):
    title = normalize_space(row.get("subsection_title") or row.get("section_title"))
    text = normalize_space(row.get("section_text"))
    if "warning" not in title.lower() and "warning:" not in text.lower():
        return []
    terms = []
    if re.search(r"thyroid c[- ]cell tumors?", f"{title} {text}", flags=re.IGNORECASE):
        terms.append("Risk of thyroid C-cell tumors")
    return terms


def normalized_full_label_section_number(row):
    section_number = ((row.get("section_number") or "").strip().split(".", 1)[0])
    if section_number:
        return section_number
    title = normalize_space(row.get("subsection_title") or row.get("section_title"))
    text = normalize_space(row.get("section_text"))
    if re.search(r"boxed warning|warning:", f"{title} {text}", flags=re.IGNORECASE):
        return "1"
    return ""


def extract_contraindication_terms(row):
    text = normalize_space(row.get("section_text"))
    if not text:
        return []
    terms = []
    if re.search(r"medullary thyroid carcinoma", text, flags=re.IGNORECASE):
        terms.append("Personal or family history of medullary thyroid carcinoma")
    if re.search(r"multiple endocrine neoplasia syndrome type 2|MEN 2", text, flags=re.IGNORECASE):
        terms.append("Multiple Endocrine Neoplasia syndrome type 2")
    if re.search(r"serious hypersensitivity reaction|severe hypersensitivity reaction", text, flags=re.IGNORECASE):
        terms.append("Serious hypersensitivity reaction to product components")
    elif re.search(r"hypersensitivity reactions? including anaphylactic? reactions?|anaphylaxis", text, flags=re.IGNORECASE):
        terms.append("Serious hypersensitivity reaction to product components")
    if re.search(r"drug-induced immune-mediated thrombocytopenia", text, flags=re.IGNORECASE):
        terms.append("History of drug-induced immune-mediated thrombocytopenia")
    if not terms:
        for sentence in split_sentences(text):
            lowered = sentence.lower()
            if "contraindicated" in lowered:
                continue
            if "history of" in lowered or "reaction" in lowered:
                terms.append(sentence)
    return terms


def is_generic_subsection_title(title):
    lowered = lower_no_punct(title)
    return lowered in {
        "",
        "warnings and precautions",
        "adverse reactions",
        "clinical trials experience",
        "clinical trial experience",
        "postmarketing experience",
        "post marketing experience",
        "drug interactions",
        "generic section",
        "use in specific populations",
        "description",
    }


def normalize_heading_term(title):
    title = strip_label_artifacts(title)
    title = re.sub(r"^[0-9]+(?:\.[0-9]+)*\s+", "", title)
    return normalize_space(title)


def canonical_label_concept_for_mapping(term):
    canonical = LABEL_CONCEPT_CANONICAL_TERMS.get(norm_text(term), "")
    return canonical or term


def first_matching_sentences(text, patterns):
    matches = []
    for sentence in split_sentences(text):
        lowered = sentence.lower()
        if any(re.search(pattern, lowered, flags=re.IGNORECASE) for pattern in patterns):
            matches.append(sentence)
    return matches


def extract_heading_terms(row, top_section_number):
    title = normalize_heading_term(row.get("subsection_title") or row.get("section_title"))
    if is_generic_subsection_title(title):
        return []
    if top_section_number == "6" and title.lower() in {"laboratory abnormalities", "other adverse reactions"}:
        return []
    return [title] if title else []


def extract_interaction_terms(row):
    text = normalize_space(row.get("section_text"))
    extra_terms = []
    patterns = [
        (r"\bwarfarin\b", "Warfarin"),
        (r"oral hormonal contraceptives?", "Oral hormonal contraceptives"),
        (r"\boral medications?\b", "Oral medications"),
        (r"insulin secretagogues?", "Insulin secretagogues"),
        (r"\binsulin\b", "Insulin"),
        (r"sulfonylureas?", "Sulfonylurea"),
    ]
    for pattern, label in patterns:
        if re.search(pattern, text, flags=re.IGNORECASE):
            extra_terms.append(label)
    combined = []
    seen = set()
    for term in extra_terms:
        key = lower_no_punct(term)
        if not key or key in seen:
            continue
        seen.add(key)
        combined.append(term)
    return combined


def extract_interaction_heading(row):
    title = normalize_heading_term(row.get("subsection_title") or row.get("section_title"))
    if is_generic_subsection_title(title):
        text = normalize_space(row.get("section_text"))
        if re.search(r"warfarin", text, flags=re.IGNORECASE) and re.search(r"oral medications?", text, flags=re.IGNORECASE):
            return "Oral Medications"
        if re.search(r"insulin secretagogues?|sulfonylurea|insulin", text, flags=re.IGNORECASE):
            return "Concomitant use with insulin or insulin secretagogues"
        return ""
    return title


def trim_interaction_section_tail(text):
    return re.sub(
        r"\b(?:8\s+USE IN SPECIFIC POPULATIONS|10\s+OVERDOSAGE|12\s+CLINICAL PHARMACOLOGY|17\s+PATIENT COUNSELING INFORMATION)\b.*$",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip()


def split_interaction_section_rows(row):
    title = normalize_heading_term(row.get("subsection_title") or row.get("section_title"))
    if not is_generic_subsection_title(title):
        return [row]

    text = trim_interaction_section_tail(strip_label_artifacts(row.get("section_text") or ""))
    if not text:
        return [row]

    matches = []
    for pattern, normalized_title in INTERACTION_SUBSECTION_PATTERNS:
        for match in pattern.finditer(text):
            matches.append((match.start(), match.end(), normalized_title))

    if not matches:
        return [row]

    by_start = {}
    for start, end, normalized_title in matches:
        current = by_start.get(start)
        if current is None or end > current[1]:
            by_start[start] = (start, end, normalized_title)
    ordered = sorted(by_start.values(), key=lambda item: item[0])

    split_rows = []
    for index, (start, _end, normalized_title) in enumerate(ordered):
        next_start = ordered[index + 1][0] if index + 1 < len(ordered) else len(text)
        chunk = normalize_space(text[start:next_start])
        if not chunk:
            continue
        split_rows.append(
            {
                **row,
                "subsection_title": normalized_title,
                "section_text": chunk,
            }
        )
    return split_rows or [row]


def extract_interaction_effect_terms(row):
    text = normalize_space(row.get("section_text"))
    if not text:
        return []
    terms = []
    if re.search(r"risk of hypoglycemia|can cause hypoglycemia|increased risk of hypoglycemia", text, flags=re.IGNORECASE):
        terms.append("Hypoglycemia")
    if re.search(
        r"delays? gastric emptying|reduce the rate of absorption|impact the absorption|potential to impact the absorption|affect the absorption|delay in effect is undesirable",
        text,
        flags=re.IGNORECASE,
    ):
        terms.append("Altered absorption of oral medications")
    if re.search(r"increased INR|international normalized ratio", text, flags=re.IGNORECASE):
        terms.append("Increased INR")
    if re.search(r"\bbleeding\b", text, flags=re.IGNORECASE):
        terms.append("Bleeding")
    if re.search(
        r"oral hormonal contraceptives.*(?:switch to a non-oral contraceptive|add a barrier method)",
        text,
        flags=re.IGNORECASE,
    ):
        terms.append("Reduced effectiveness of oral hormonal contraceptives")
    if re.search(r"levothyroxine exposure was increased", text, flags=re.IGNORECASE):
        terms.append("Increased levothyroxine exposure")
    if re.search(r"decrease the blood glucose lowering effect", text, flags=re.IGNORECASE):
        terms.append("Hyperglycemia")
    combined = []
    seen = set()
    for term in terms:
        key = lower_no_punct(term)
        if not key or key in seen:
            continue
        seen.add(key)
        combined.append(term)
    return combined


def extract_interaction_context(row):
    text = normalize_space(row.get("section_text"))
    if not text:
        return dict(EMPTY_CONTEXT_FIELDS)
    subsection_title = normalize_space(row.get("subsection_title") or row.get("section_title"))
    if subsection_title:
        text = re.sub(
            rf"^[0-9]+(?:\.[0-9]+)*\s+{re.escape(subsection_title)}\s+",
            "",
            text,
            flags=re.IGNORECASE,
        )

    impact_parts = []
    intervention_parts = []
    monitoring_parts = []
    evidence_parts = []

    clinical_impact_match = re.search(
        r"Clinical Impact\s+(.*?)(?=\s+Intervention\b|\s+Monitor\b|$)",
        text,
        flags=re.IGNORECASE,
    )
    if clinical_impact_match:
        impact_parts.append(clinical_impact_match.group(1))

    intervention_match = re.search(
        r"Intervention\s+(.*?)(?=\s+Monitor\b|$)",
        text,
        flags=re.IGNORECASE,
    )
    if intervention_match:
        intervention_parts.append(intervention_match.group(1))

    initiating_match = re.search(
        r"(When initiating .*?reduce the risk of hypoglycemia[^.]*\]?)",
        text,
        flags=re.IGNORECASE,
    )
    if initiating_match:
        intervention_parts = [initiating_match.group(1)]
        if re.search(r"risk of hypoglycemia", text, flags=re.IGNORECASE):
            impact_parts = ["Concomitant use may increase the risk of hypoglycemia."]
    elif not impact_parts and re.search(r"reduce the risk of hypoglycemia", text, flags=re.IGNORECASE):
        impact_parts.append("Concomitant use may increase the risk of hypoglycemia.")
    if not impact_parts:
        oral_impact_match = re.search(
            r"((?:[A-Za-z0-9 /-]+ )?(?:delays?|causes?) gastric emptying.*?(?:reduce the rate of absorption|impact the absorption|potential to impact the absorption|potential to reduce the rate of absorption)[^.]*\.)",
            text,
            flags=re.IGNORECASE,
        )
        if oral_impact_match:
            impact_parts.append(oral_impact_match.group(1))
    if not impact_parts:
        levothyroxine_match = re.search(r"(Levothyroxine exposure was increased [^.]*\.)", text, flags=re.IGNORECASE)
        if levothyroxine_match:
            impact_parts.append(levothyroxine_match.group(1))
    if not impact_parts:
        warfarin_match = re.search(r"(There have been post[- ]marketing reports[^.]*warfarin[^.]*bleeding[^.]*\.)", text, flags=re.IGNORECASE)
        if warfarin_match:
            impact_parts.append(warfarin_match.group(1))

    for sentence in split_sentences(text):
        lowered = sentence.lower()
        if any(
            phrase in lowered
            for phrase in (
                "risk of hypoglycemia",
                "can cause hypoglycemia",
                "increased risk of hypoglycemia",
                "delays gastric emptying",
                "delay of gastric emptying",
                "impact the absorption",
                "reduce the rate of absorption",
                "levothyroxine exposure was increased",
                "increased inr",
                "international normalized ratio",
                "associated with bleeding",
                "decrease the blood glucose lowering effect",
                "increase the risk of hypoglycemia",
            )
        ):
            impact_parts.append(sentence)
        if any(
            phrase in lowered
            for phrase in (
                "consider reducing the dose",
                "dose reductions",
                "consider reducing",
                "advise patients",
                "switch to a non-oral contraceptive",
                "add a barrier method",
                "should be administered at least",
                "take them with a meal or snack",
                "use caution",
                "caution should be exercised",
            )
        ):
            if initiating_match and lowered.startswith("when initiating"):
                continue
            intervention_parts.append(sentence)
        if "monitor" in lowered:
            monitoring_parts.append(sentence)
        if any(
            phrase in lowered
            for phrase in (
                "postmarketing reports",
                "did not affect",
                "has not been studied",
                "drug interaction study",
                "clinical pharmacology trials",
            )
        ):
            evidence_parts.append(sentence)

    return {
        "concept_relation": "interaction_effect_or_management",
        "context_clinical_impact": join_unique_text(impact_parts),
        "context_intervention": join_unique_text(intervention_parts),
        "context_monitoring": join_unique_text(monitoring_parts),
        "context_evidence": join_unique_text(evidence_parts),
    }


def extract_warning_context(row):
    text = normalize_space(row.get("section_text"))
    if not text:
        return dict(EMPTY_CONTEXT_FIELDS)
    impact_parts = []
    intervention_parts = []
    monitoring_parts = []
    evidence_parts = []

    impact_parts.extend(
        first_matching_sentences(
            text,
            [
                r"increased risk",
                r"have been reported",
                r"has been associated with",
                r"may have an increased risk",
                r"may worsen",
                r"may induce",
                r"occurred in",
                r"causes?",
                r"delays? gastric emptying",
                r"fatal and non-fatal",
                r"serious events?",
                r"residual gastric contents",
            ],
        )
    )
    intervention_parts.extend(
        first_matching_sentences(
            text,
            [
                r"\bdiscontinue\b",
                r"\bdo not\b",
                r"\bnot recommended\b",
                r"\bconsider\b",
                r"\bpromptly\b",
                r"\bevaluate\b",
                r"\bseek medical advice\b",
                r"\buse .* caution\b",
                r"\bif .* suspected\b",
            ],
        )
    )
    monitoring_parts.extend(
        first_matching_sentences(
            text,
            [
                r"\bmonitor\b",
                r"\bobserve\b",
                r"\bwatch\b",
                r"\bclosely follow",
            ],
        )
    )
    evidence_parts.extend(
        first_matching_sentences(
            text,
            [
                r"postmarketing reports?",
                r"clinical trial",
                r"placebo-controlled",
                r"in rats",
                r"in mice",
                r"cardiovascular outcomes trial",
                r"nonclinical toxicology",
            ],
        )
    )
    return {
        "concept_relation": "warning_precaution",
        "context_clinical_impact": join_unique_text(impact_parts),
        "context_intervention": join_unique_text(intervention_parts),
        "context_monitoring": join_unique_text(monitoring_parts),
        "context_evidence": join_unique_text(evidence_parts),
    }


def extract_use_in_specific_populations_terms(row):
    title = normalize_heading_term(row.get("subsection_title") or row.get("section_title"))
    if is_generic_subsection_title(title):
        return []
    allowed = {
        "Pregnancy",
        "Lactation",
        "Females and Males of Reproductive Potential",
        "Pediatric Use",
        "Geriatric Use",
        "Renal Impairment",
        "Hepatic Impairment",
    }
    return [title] if title in allowed else []


def extract_population_context(row):
    text = normalize_space(row.get("section_text"))
    if not text:
        return dict(EMPTY_CONTEXT_FIELDS)
    impact_parts = first_matching_sentences(
        text,
        [
            r"no overall differences",
            r"limited clinical experience",
            r"not sufficient",
            r"risk",
            r"no clinically relevant change",
            r"increase in .* exposure",
        ],
    )
    intervention_parts = first_matching_sentences(
        text,
        [
            r"use .* caution",
            r"should be used",
            r"consider",
        ],
    )
    monitoring_parts = first_matching_sentences(
        text,
        [
            r"\bmonitor\b",
            r"observe",
        ],
    )
    evidence_parts = first_matching_sentences(
        text,
        [
            r"clinical pharmacology study",
            r"animal",
            r"pregnant",
            r"lactating",
            r"trial",
        ],
    )
    return {
        "concept_relation": "population_specific_use",
        "context_clinical_impact": join_unique_text(impact_parts),
        "context_intervention": join_unique_text(intervention_parts),
        "context_monitoring": join_unique_text(monitoring_parts),
        "context_evidence": join_unique_text(evidence_parts),
    }


def extract_overdosage_terms(row):
    text = normalize_space(row.get("section_text"))
    if not text:
        return []
    patterns = [
        (r"hypoglyc", "Hypoglycemia"),
        (r"\bnausea\b", "Nausea"),
        (r"\bvomiting\b", "Vomiting"),
        (r"\bdiarrh", "Diarrhea"),
        (r"gastrointestinal adverse reactions", "Severe Gastrointestinal Adverse Reactions"),
    ]
    terms = []
    for pattern, label in patterns:
        if re.search(pattern, text, flags=re.IGNORECASE):
            terms.append(label)
    return terms


def extract_clinical_pharmacology_terms(row):
    text = normalize_space(row.get("section_text"))
    title = normalize_heading_term(row.get("subsection_title") or row.get("section_title"))
    terms = []
    if "immunogenicity" in title.lower() or re.search(r"\bimmunogenicity\b", text, flags=re.IGNORECASE):
        terms.append("Immunogenicity")
    if re.search(r"delays? gastric emptying", text, flags=re.IGNORECASE):
        terms.append("Delayed gastric emptying")
    if re.search(r"glucose-dependent", text, flags=re.IGNORECASE) and re.search(r"insulin", text, flags=re.IGNORECASE):
        terms.append("Glucose-dependent insulin secretion")
    if re.search(r"glucagon", text, flags=re.IGNORECASE) and re.search(r"suppress|lower", text, flags=re.IGNORECASE):
        terms.append("Suppressed glucagon secretion")
    seen = set()
    ordered = []
    for term in terms:
        key = lower_no_punct(term)
        if key in seen:
            continue
        seen.add(key)
        ordered.append(term)
    return ordered


def extract_patient_counseling_terms(row):
    text = normalize_space(row.get("section_text"))
    if not text:
        return []
    terms = []
    patterns = [
        (r"never share .* pen between patients", "Never Share a Pen Between Patients"),
        (r"thyroid c[- ]cell tumors?", "Risk of thyroid C-cell tumors"),
        (r"acute pancreatitis|pancreatitis", "Acute Pancreatitis"),
        (r"hypoglyc", "Hypoglycemia"),
        (r"hypersensitivity", "Hypersensitivity Reactions"),
        (r"acute kidney injury|renal impairment|dehydration", "Renal impairment"),
        (r"pulmonary aspiration", "Pulmonary Aspiration During General Anesthesia or Deep Sedation"),
        (r"severe gastrointestinal adverse reactions|severe gastroparesis", "Severe Gastrointestinal Adverse Reactions"),
    ]
    for pattern, label in patterns:
        if re.search(pattern, text, flags=re.IGNORECASE):
            terms.append(label)
    seen = set()
    ordered = []
    for term in terms:
        key = lower_no_punct(term)
        if key in seen:
            continue
        seen.add(key)
        ordered.append(term)
    return ordered


def split_warning_terms(row):
    heading_terms = extract_heading_terms(row, "5")
    safety_instruction_terms = []
    warning_terms = []
    for term in heading_terms:
        if lower_no_punct(term).startswith("never share "):
            safety_instruction_terms.append(term)
        else:
            warning_terms.append(term)
    return warning_terms, safety_instruction_terms


def append_section_specific_extracted_rows(
    rows,
    reference_entry,
    source_row,
    snomed_resolver,
):
    section_number = normalized_full_label_section_number(source_row)
    if section_number != "5":
        return

    warning_terms, safety_instruction_terms = split_warning_terms(source_row)
    extracted_terms = warning_terms + safety_instruction_terms
    if not extracted_terms:
        return

    append_extracted_rows(
        rows,
        reference_entry,
        source_row,
        "5",
        "Warnings and Precautions",
        "warning_precaution",
        "Warnings and precautions",
        extracted_terms,
        snomed_resolver=snomed_resolver,
        context_fields=extract_warning_context(source_row),
    )


def append_extracted_rows(
    rows,
    reference_entry,
    source_row,
    section_number,
    section_title,
    concept_type,
    concept_bucket,
    terms,
    mapped_term_codes=None,
    snomed_resolver=None,
    context_fields=None,
):
    ingredient_id = (source_row.get("ingredient_id") or "").strip()
    ingredient_name = (source_row.get("ingredient_name") or "").strip()
    set_id = (source_row.get("set_id") or "").strip()
    pending_specs = []
    pending_indexes = []
    direct_results = {}

    for term_index, term in enumerate(terms):
        normalized_term = norm_text(term)
        canonical_term = canonical_label_concept_for_mapping(term)
        normalized_canonical_term = norm_text(canonical_term)
        if concept_type == "drug_interaction":
            code = DRUG_INTERACTION_RXCLASS_CODES.get(normalized_term, "")
            if code:
                direct_results[term_index] = {
                    "target_code": code,
                    "target_vocab": "RXCLASS",
                    "resolver_fields": dict(EMPTY_RESOLVER_FIELDS),
                }
                continue
            code = DRUG_INTERACTION_RXNORM_CODES.get(normalized_term, "")
            if code:
                direct_results[term_index] = {
                    "target_code": code,
                    "target_vocab": "RXNORM",
                    "resolver_fields": dict(EMPTY_RESOLVER_FIELDS),
                }
                continue
            if snomed_resolver is not None:
                pending_indexes.append(term_index)
                pending_specs.append({"term": canonical_term, "existing_code": ""})
            else:
                direct_results[term_index] = {
                    "target_code": "",
                    "target_vocab": "",
                    "resolver_fields": dict(EMPTY_RESOLVER_FIELDS),
                }
            continue

        existing_code = ""
        if mapped_term_codes is not None:
            existing_code = mapped_term_codes.get(normalized_term, "") or mapped_term_codes.get(normalized_canonical_term, "")
        if snomed_resolver is not None:
            pending_indexes.append(term_index)
            pending_specs.append({"term": canonical_term, "existing_code": existing_code})
        else:
            direct_results[term_index] = {
                "target_code": existing_code,
                "target_vocab": "SNOMEDCT_US" if existing_code else "",
                "resolver_fields": dict(EMPTY_RESOLVER_FIELDS),
            }

    pending_results = (
        resolve_standalone_snomed_terms(pending_specs, snomed_resolver)
        if pending_specs and snomed_resolver is not None
        else []
    )
    pending_by_index = {
        term_index: result for term_index, result in zip(pending_indexes, pending_results)
    }

    for term_index, term in enumerate(terms):
        direct = direct_results.get(term_index)
        resolved = pending_by_index.get(term_index)
        code = ""
        target_vocab = ""
        resolver_fields = dict(EMPTY_RESOLVER_FIELDS)
        if direct is not None:
            code = direct["target_code"]
            target_vocab = direct["target_vocab"]
            resolver_fields = direct["resolver_fields"]
        elif resolved is not None:
            code = resolved["target_code"]
            resolver_fields = resolved["resolver_fields"]
            if code:
                target_vocab = "SNOMEDCT_US"
        rows.append(
            {
                "ingredient_id": ingredient_id,
                "ingredient_name": ingredient_name,
                "set_id": set_id,
                "label_drugs": source_row.get("label_display_name") or "",
                "label_display_name": build_label_display_name(reference_entry, source_row.get("label_display_name")),
                "product_rxcuis": "|".join(sorted(reference_entry.get("product_rxcuis") or ())),
                "label_title": reference_entry.get("title") or "",
                "label_url": dailymed_label_url(set_id),
                "section_number": section_number,
                "section_title": section_title,
                "concept_type": concept_type,
                "concept_bucket": concept_bucket,
                "concept_term": term,
                "target_vocab": target_vocab,
                "target_code": code,
                "mapping_status": "mapped" if code else "unmapped",
                "label_fetch_status": source_row.get("fetch_status") or "",
                "source_cache": "dailymed_full_label_sections",
                "source_category": concept_type,
                "source_subsection_title": normalize_heading_term(source_row.get("subsection_title") or ""),
                "source_text": strip_label_artifacts(source_row.get("section_text") or ""),
                **dict(EMPTY_CONTEXT_FIELDS),
                **resolver_fields,
                **(context_fields or {}),
            }
        )


def resolve_existing_or_best_snomed_code(
    term,
    existing_code,
    term_to_cuis,
    snomed_by_cui,
    active_snomed_codes,
):
    preferred_code = PREFERRED_ACTIVE_SNOMED_CODES.get(norm_text(term))
    if preferred_code and preferred_code in active_snomed_codes:
        return preferred_code
    code = (existing_code or "").strip()
    if code and code in active_snomed_codes:
        return code
    code = choose_best_snomed_code(
        canonical_label_concept_for_mapping(term),
        term_to_cuis=term_to_cuis,
        snomed_by_cui=snomed_by_cui,
        active_snomed_codes=active_snomed_codes,
        best_match_codes=BEST_MATCH_LABEL_CONCEPT_CODES,
    )
    if code:
        return code
    local_candidate = local_umls_single_snomed_candidate(canonical_label_concept_for_mapping(term))
    if local_candidate and local_candidate["code"] in active_snomed_codes:
        return local_candidate["code"]
    return ""


def load_match_indexes(cache_path):
    with gzip.open(cache_path, "rb") as handle:
        payload = pickle.load(handle)
    term_to_cuis = payload.get("term_to_cuis", {})
    snomed_by_cui = payload.get("snomed_by_cui", {})
    rxnorm_by_term = payload.get("rxnorm_by_term", {})
    if not term_to_cuis or not snomed_by_cui:
        term_to_cuis, snomed_by_cui = load_cache(cache_path)
    return term_to_cuis, snomed_by_cui, rxnorm_by_term


def load_resolver_lookup_cache(cache_path):
    if not cache_path or not Path(cache_path).exists():
        return {}
    try:
        with gzip.open(cache_path, "rb") as handle:
            payload = pickle.load(handle)
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def write_resolver_lookup_cache(cache_path, payload):
    if not cache_path:
        return
    cache_path = Path(cache_path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cache_path.with_name(f".{cache_path.name}.tmp")
    with gzip.open(tmp_path, "wb") as handle:
        pickle.dump(payload, handle, protocol=pickle.HIGHEST_PROTOCOL)
    tmp_path.replace(cache_path)


def build_snomed_term_resolver(
    term_to_cuis,
    snomed_by_cui,
    allowed_snomed_codes,
    concept_metadata_by_code,
    ohdsi_concept_path,
    concept_synonym_path,
    semantic_candidate_cache,
    mrconso_path,
    semantic_python_path,
    semantic_model_path,
    semantic_threshold,
    semantic_candidate_limit,
    resolver_cache_path,
    allow_missing_semantic_pubmedbert=False,
):
    concept_metadata_signature = (
        len(concept_metadata_by_code),
        max(concept_metadata_by_code.keys(), default=""),
    )
    cache_key = {
        "allowed_codes": tuple(sorted(allowed_snomed_codes)),
        "concept_metadata_signature": concept_metadata_signature,
        "best_match_codes": tuple(sorted(BEST_MATCH_LABEL_CONCEPT_CODES.items())),
    }
    lookup_cache = load_resolver_lookup_cache(resolver_cache_path)
    cache_payload = lookup_cache.get("payload") if lookup_cache.get("key") == cache_key else None

    if cache_payload:
        name_by_code = cache_payload["name_by_code"]
        lexical_forms_by_code = cache_payload["lexical_forms_by_code"]
        known_snomed_codes = set(cache_payload["known_snomed_codes"])
        allowed_codes = set(cache_payload["allowed_codes"])
        snomed_string_codes = cache_payload["snomed_string_codes"]
        lexical_term_to_cuis = cache_payload["lexical_term_to_cuis"]
        lexical_snomed_string_codes = cache_payload["lexical_snomed_string_codes"]
        token_set_term_to_cuis = cache_payload["token_set_term_to_cuis"]
        token_set_snomed_string_codes = cache_payload["token_set_snomed_string_codes"]
    else:
        name_by_code, lexical_forms_by_code, known_snomed_codes = load_snomed_metadata(
            snomed_by_cui,
            concept_metadata_by_code,
        )
        allowed_codes = set(allowed_snomed_codes) & set(known_snomed_codes)
        snomed_string_codes = build_snomed_string_codes(term_to_cuis, snomed_by_cui, allowed_codes)
        lexical_term_to_cuis = build_lexical_lookup(term_to_cuis)
        lexical_snomed_string_codes = build_lexical_lookup(snomed_string_codes)
        token_set_term_to_cuis = build_token_set_lookup(term_to_cuis)
        token_set_snomed_string_codes = build_token_set_lookup(snomed_string_codes)
        write_resolver_lookup_cache(
            resolver_cache_path,
            {
                "key": cache_key,
                "payload": {
                    "name_by_code": name_by_code,
                    "lexical_forms_by_code": lexical_forms_by_code,
                    "known_snomed_codes": sorted(known_snomed_codes),
                    "allowed_codes": sorted(allowed_codes),
                    "snomed_string_codes": snomed_string_codes,
                    "lexical_term_to_cuis": lexical_term_to_cuis,
                    "lexical_snomed_string_codes": lexical_snomed_string_codes,
                    "token_set_term_to_cuis": token_set_term_to_cuis,
                    "token_set_snomed_string_codes": token_set_snomed_string_codes,
                },
            },
        )
    resolver = {
        "term_to_cuis": term_to_cuis,
        "snomed_by_cui": snomed_by_cui,
        "allowed_snomed_codes": allowed_codes,
        "concept_metadata_by_code": concept_metadata_by_code,
        "name_by_code": name_by_code,
        "lexical_forms_by_code": lexical_forms_by_code,
        "snomed_string_codes": snomed_string_codes,
        "lexical_term_to_cuis": lexical_term_to_cuis,
        "lexical_snomed_string_codes": lexical_snomed_string_codes,
        "token_set_term_to_cuis": token_set_term_to_cuis,
        "token_set_snomed_string_codes": token_set_snomed_string_codes,
        "semantic_enabled": False,
        "semantic_concepts": {},
        "semantic_idf": {},
        "semantic_by_token": {},
        "semantic_python_path": semantic_python_path,
        "semantic_model_path": semantic_model_path,
        "semantic_threshold": semantic_threshold,
        "semantic_candidate_limit": semantic_candidate_limit,
        "resolution_cache": {},
        "standalone_resolution_cache": {},
    }
    if pubmedbert_available(semantic_python_path, semantic_model_path):
        # The label cache pipeline has no RF2 snapshot input. Without that
        # snapshot, semantic SNOMED candidate generation cannot run, so keep
        # the resolver on its lexical/UMLS paths instead of crashing.
        print(
            "Semantic SNOMED reranking disabled for label cache build; "
            "no RF2 snapshot root is configured, so the resolver will use "
            "UMLS/string matching only.",
            file=sys.stderr,
        )
    elif not allow_missing_semantic_pubmedbert:
        raise RuntimeError(
            "Semantic SNOMED PubMedBERT reranking is unavailable; "
            f"python path missing or invalid: {semantic_python_path}; "
            f"model path missing or invalid: {semantic_model_path}. "
            "Pass --allow-missing-resolver-pubmedbert to disable semantic reranking explicitly."
        )
    return resolver


def allowed_snomed_codes_for_term(codes, resolver):
    allowed_codes = resolver["allowed_snomed_codes"]
    concept_metadata_by_code = resolver["concept_metadata_by_code"]
    filtered = set()
    for code in codes:
        if code not in allowed_codes:
            continue
        if not is_allowed_snomed_code_for_section(code, concept_metadata_by_code):
            continue
        filtered.add(code)
    return filtered


def build_resolver_fields(preferred_codes, method_codes, name_by_code):
    confidence_label, confidence_score, confidence_basis = mapping_confidence(
        preferred_codes,
        method_codes,
        False,
        None,
    )
    return {
        "resolver_string_codes": format_codes(method_codes.get("string")),
        "resolver_string_strings": format_code_names(method_codes.get("string"), name_by_code),
        "resolver_cui_codes": format_codes(method_codes.get("cui")),
        "resolver_cui_strings": format_code_names(method_codes.get("cui"), name_by_code),
        "resolver_pubmedbert_codes": format_codes(method_codes.get("pubmedbert")),
        "resolver_pubmedbert_strings": format_code_names(method_codes.get("pubmedbert"), name_by_code),
        "resolver_preferred_codes": format_codes(preferred_codes),
        "resolver_preferred_strings": format_code_names(preferred_codes, name_by_code),
        "resolver_mapping_confidence": confidence_label,
        "resolver_mapping_confidence_score": confidence_score,
        "resolver_mapping_confidence_basis": confidence_basis,
    }


def semantic_candidate_specs(term, direct_codes, resolver):
    if not resolver["semantic_enabled"] or not term:
        return []
    candidates = collect_term_candidates(
        term,
        resolver["semantic_concepts"],
        resolver["semantic_idf"],
        resolver["semantic_by_token"],
        mode="best_effort",
        limit=resolver["semantic_candidate_limit"],
    )
    filtered = []
    seen_codes = set()
    for candidate in candidates:
        code = (candidate.get("code") or "").strip()
        if not code or code in seen_codes:
            continue
        if code not in allowed_snomed_codes_for_term({code}, resolver):
            continue
        seen_codes.add(code)
        filtered.append(
            {
                "code": code,
                "name": candidate.get("name") or resolver["name_by_code"].get(code, ""),
                "lexical_score": float(candidate.get("lexical_score") or 0.0),
            }
        )
    for code in sorted(direct_codes, key=lambda value: (len(value), value)):
        if code in seen_codes:
            continue
        name = resolver["name_by_code"].get(code, "")
        if not name:
            continue
        filtered.append({"code": code, "name": name, "lexical_score": 0.5})
    return filtered[: resolver["semantic_candidate_limit"]]


def resolve_term_with_snomed_resolver(term, resolver):
    cache_key = norm_text(term)
    cached = resolver["resolution_cache"].get(cache_key)
    if cached is not None:
        return {
            "term": cached["term"],
            "canonical_term": cached["canonical_term"],
            "method_codes": {key: set(value) for key, value in cached["method_codes"].items()},
            "preferred_codes": set(cached["preferred_codes"]),
            "semantic_candidates": [dict(candidate) for candidate in cached["semantic_candidates"]],
        }

    canonical_term = canonical_label_concept_for_mapping(term)
    norm_canonical_term = norm_text(canonical_term)
    lexical_term = lexical_lookup_key(canonical_term)
    token_set_term = lexical_token_set_key(canonical_term)
    string_codes, cui_codes = collect_codes_for_term(
        canonical_term,
        norm_canonical_term,
        lexical_term,
        token_set_term,
        resolver["allowed_snomed_codes"],
        resolver["snomed_string_codes"],
        resolver["lexical_snomed_string_codes"],
        resolver["token_set_snomed_string_codes"],
        resolver["term_to_cuis"],
        resolver["lexical_term_to_cuis"],
        resolver["token_set_term_to_cuis"],
        resolver["snomed_by_cui"],
    )
    manual_code = BEST_MATCH_LABEL_CONCEPT_CODES.get(norm_canonical_term)
    if manual_code and manual_code in resolver["allowed_snomed_codes"]:
        string_codes.add(manual_code)
    string_codes = allowed_snomed_codes_for_term(string_codes, resolver)
    cui_codes = allowed_snomed_codes_for_term(cui_codes, resolver)
    method_codes = {
        "string": set(string_codes),
        "cui": set(cui_codes),
        "meddra_map": set(),
        "snomed_map": set(),
        "ohdsi": set(),
        "pubmedbert": set(),
    }
    preferred_codes = preferred_mapping_codes(
        canonical_term,
        method_codes,
        resolver["lexical_forms_by_code"],
        resolver["concept_metadata_by_code"],
    )
    if not preferred_codes:
        local_candidate = local_umls_single_snomed_candidate(canonical_term)
        if local_candidate:
            local_code = local_candidate["code"]
            if local_code not in allowed_snomed_codes_for_term({local_code}, resolver):
                local_candidate = None
        if local_candidate:
            local_code = local_candidate["code"]
            local_name = local_candidate.get("name") or ""
            if local_name:
                resolver["name_by_code"].setdefault(local_code, local_name)
            method_codes["string"] = {local_code}
            preferred_codes = {local_code}
    primary_method, _primary_label = preferred_source_name(method_codes)
    should_request_semantic = (
        not preferred_codes
        or len(preferred_codes) > 1
        or primary_method in {"cui", "string"}
    )
    result = {
        "term": term,
        "canonical_term": canonical_term,
        "method_codes": method_codes,
        "preferred_codes": set(preferred_codes),
        "semantic_candidates": (
            semantic_candidate_specs(
                canonical_term,
                set(preferred_codes) or set(string_codes) | set(cui_codes),
                resolver,
            )
            if should_request_semantic
            else []
        ),
    }
    resolver["resolution_cache"][cache_key] = {
        "term": result["term"],
        "canonical_term": result["canonical_term"],
        "method_codes": {key: set(value) for key, value in result["method_codes"].items()},
        "preferred_codes": set(result["preferred_codes"]),
        "semantic_candidates": [dict(candidate) for candidate in result["semantic_candidates"]],
    }
    return result


def apply_semantic_resolution(record, semantic_match, resolver):
    method_codes = {key: set(value) for key, value in record["method_codes"].items()}
    preferred_codes = set(record["preferred_codes"])
    semantic_code = (semantic_match or {}).get("code") or ""
    semantic_score = float((semantic_match or {}).get("combined_score") or 0.0)
    if semantic_code and semantic_score >= resolver["semantic_threshold"]:
        method_codes["pubmedbert"] = {semantic_code}
        if not preferred_codes:
            preferred_codes = {semantic_code}
        elif semantic_code in preferred_codes and len(preferred_codes) > 1:
            preferred_codes = {semantic_code}
    return {
        "preferred_codes": preferred_codes,
        "method_codes": method_codes,
        "resolver_fields": build_resolver_fields(
            preferred_codes,
            method_codes,
            resolver["name_by_code"],
        ),
    }


def resolve_standalone_snomed_terms(term_specs, resolver):
    results = [None] * len(term_specs)
    pending = []
    semantic_specs = []

    for result_index, spec in enumerate(term_specs):
        term = (spec.get("term") or "").strip()
        existing_code = (spec.get("existing_code") or "").strip()
        cache_key = (norm_text(canonical_label_concept_for_mapping(term)), existing_code)
        cached = resolver["standalone_resolution_cache"].get(cache_key)
        if cached is not None:
            results[result_index] = {
                "target_code": cached["target_code"],
                "resolver_fields": dict(cached["resolver_fields"]),
            }
            continue

        resolution = resolve_term_with_snomed_resolver(term, resolver)
        semantic_index = None
        candidates = resolution.get("semantic_candidates") or []
        if candidates:
            semantic_index = len(semantic_specs)
            semantic_specs.append(
                {
                    "row_index": semantic_index,
                    "term": resolution.get("canonical_term") or term,
                    "candidates": candidates,
                }
            )
        pending.append(
            {
                "result_index": result_index,
                "cache_key": cache_key,
                "existing_code": existing_code,
                "resolution": resolution,
                "semantic_index": semantic_index,
            }
        )

    semantic_matches = rerank_candidate_specs_with_pubmedbert(
        semantic_specs,
        resolver["semantic_python_path"],
        resolver["semantic_model_path"],
    )

    for item in pending:
        semantic_match = None
        if item["semantic_index"] is not None:
            semantic_match = semantic_matches.get(item["semantic_index"])
        resolved = apply_semantic_resolution(item["resolution"], semantic_match, resolver)
        preferred_codes = sorted(
            resolved["preferred_codes"],
            key=lambda value: (len(value), value),
        )
        fallback_code = item["existing_code"]
        if not preferred_codes and fallback_code and fallback_code in resolver["allowed_snomed_codes"]:
            resolved["method_codes"]["string"] = {fallback_code}
            preferred_codes = [fallback_code]
            resolved["resolver_fields"] = build_resolver_fields(
                {fallback_code},
                resolved["method_codes"],
                resolver["name_by_code"],
            )
        result = {
            "target_code": preferred_codes[0] if preferred_codes else "",
            "resolver_fields": resolved.get("resolver_fields") or dict(EMPTY_RESOLVER_FIELDS),
        }
        resolver["standalone_resolution_cache"][item["cache_key"]] = {
            "target_code": result["target_code"],
            "resolver_fields": dict(result["resolver_fields"]),
        }
        results[item["result_index"]] = result

    return [result or {"target_code": "", "resolver_fields": dict(EMPTY_RESOLVER_FIELDS)} for result in results]


def resolve_standalone_snomed_term(term, resolver, existing_code=""):
    return resolve_standalone_snomed_terms(
        [{"term": term, "existing_code": existing_code}],
        resolver,
    )[0]


def term_has_snomed_candidate(phrase, resolver):
    normalized = norm_text(phrase)
    if normalized in BEST_MATCH_LABEL_CONCEPT_CODES:
        return True
    return normalized in resolver["snomed_string_codes"]


def build_snomed_name_lookup(snomed_by_cui, concept_metadata_by_code, allowed_snomed_codes):
    tty_rank = {
        "PT": 0,
        "FN": 1,
        "SY": 2,
    }
    names = {}
    for entries in snomed_by_cui.values():
        for entry in entries:
            code = (entry.get("code") or "").strip()
            name = normalize_space(entry.get("str") or "")
            tty = (entry.get("tty") or "").strip()
            if not code or code not in allowed_snomed_codes or not name:
                continue
            rank = (tty_rank.get(tty, 9), len(name), name.lower())
            current = names.get(code)
            if current is None or rank < current[1]:
                names[code] = (name, rank)

    for code, metadata in concept_metadata_by_code.items():
        concept_name = normalize_space(metadata.get("concept_name") or "")
        if code in allowed_snomed_codes and concept_name:
            names[code] = (concept_name, (-1, len(concept_name), concept_name.lower()))

    return {code: value[0] for code, value in names.items()}


def section_match_text(row):
    section_number = normalized_full_label_section_number(row)
    title = normalize_heading_term(row.get("subsection_title") or row.get("section_title"))
    section_text = strip_label_artifacts(row.get("section_text") or "")
    if section_number in {"6", "10"}:
        return ""
    if section_number in {"8", "12", "17"}:
        return title if title and not is_generic_subsection_title(title) else ""
    if title and not is_generic_subsection_title(title):
        return f"{title}. {section_text}".strip()
    return section_text


def section_match_components(row):
    title = normalize_heading_term(row.get("subsection_title") or row.get("section_title"))
    text = section_match_text(row)
    title_token_count = 0
    if text and title and not is_generic_subsection_title(title):
        title_tokens = normalized_tokens(title)
        text_tokens = normalized_tokens(text)
        if text_tokens[: len(title_tokens)] == title_tokens:
            title_token_count = len(title_tokens)
    return text, title_token_count


def iter_text_ngrams(text, max_ngram):
    tokens = normalized_tokens(text)
    if not tokens:
        return
    limit = min(max_ngram, len(tokens))
    for size in range(limit, 0, -1):
        for start in range(0, len(tokens) - size + 1):
            end = start + size
            yield start, end, " ".join(tokens[start:end])


def rxnorm_entry_priority(entry):
    tty = (entry.get("tty") or "").strip()
    name = normalize_space(entry.get("str") or "")
    return (RXNORM_TTY_PRIORITY.get(tty, 9), len(name), name.lower())


def choose_best_rxnorm_entry(entries):
    best = None
    for entry in entries:
        code = (entry.get("code") or "").strip()
        name = normalize_space(entry.get("str") or "")
        if not code or not name:
            continue
        candidate = (rxnorm_entry_priority(entry), {"target_code": code, "concept_term": name})
        if best is None or candidate[0] < best[0]:
            best = candidate
    return best[1] if best else None


def is_allowed_snomed_code_for_section(code, concept_metadata_by_code):
    metadata = concept_metadata_by_code.get(code)
    if metadata and is_non_clinical_artifact_concept(metadata):
        return False
    if code in EXPLICIT_SECTION_SNOMED_CODES:
        return True
    return bool(metadata and is_condition_like_concept(metadata))


def prune_overlapping_matches(matches):
    selected = []
    selected_codes = set()
    occupied = []
    ordered = sorted(
        matches,
        key=lambda item: (
            -(item["end"] - item["start"]),
            item["start"],
            item["concept_term"].lower(),
        ),
    )
    for match in ordered:
        if (
            match["target_vocab"] == "SNOMEDCT_US"
            and match["target_code"]
            and match["target_code"] in selected_codes
        ):
            continue
        if any(not (match["end"] <= start or match["start"] >= end) for start, end in occupied):
            continue
        occupied.append((match["start"], match["end"]))
        if match["target_vocab"] == "SNOMEDCT_US" and match["target_code"]:
            selected_codes.add(match["target_code"])
        selected.append(match)
    return sorted(selected, key=lambda item: (item["start"], item["end"], item["concept_term"].lower()))


def extract_vocab_matched_candidates(
    row,
    rxnorm_by_term,
    snomed_resolver,
    max_ngram,
):
    text, title_token_count = section_match_components(row)
    if not text:
        return []

    matches = []
    seen = set()
    for start, end, phrase in iter_text_ngrams(text, max_ngram):
        rxnorm_entry = choose_best_rxnorm_entry(rxnorm_by_term.get(phrase, ()))
        if rxnorm_entry is not None:
            key = ("RXNORM", rxnorm_entry["target_code"], start, end)
            if key not in seen:
                seen.add(key)
                matches.append(
                    {
                        "start": start,
                        "end": end,
                        "matched_text": phrase,
                        "target_vocab": "RXNORM",
                        "target_code": rxnorm_entry["target_code"],
                        "concept_term": rxnorm_entry["concept_term"],
                    }
                )

        rxclass_code = DRUG_INTERACTION_RXCLASS_CODES.get(phrase, "")
        if rxclass_code:
            key = ("RXCLASS", rxclass_code, start, end)
            if key not in seen:
                seen.add(key)
                matches.append(
                    {
                        "start": start,
                        "end": end,
                        "matched_text": phrase,
                        "target_vocab": "RXCLASS",
                        "target_code": rxclass_code,
                        "concept_term": phrase.title() if phrase.islower() else phrase,
                    }
                )

        if not term_has_snomed_candidate(phrase, snomed_resolver):
            continue

        if len(phrase.split()) == 1 and end > title_token_count:
            continue

        resolution = resolve_term_with_snomed_resolver(phrase, snomed_resolver)
        if not resolution["preferred_codes"] and not resolution["semantic_candidates"]:
            continue
        preferred_codes = sorted(resolution["preferred_codes"], key=lambda value: (len(value), value))
        primary_code = preferred_codes[0] if preferred_codes else ""
        concept_term = normalize_space(snomed_resolver["name_by_code"].get(primary_code) or phrase)
        key = ("SNOMEDCT_US", primary_code or phrase, start, end)
        if key in seen:
            continue
        seen.add(key)
        matches.append(
            {
                "start": start,
                "end": end,
                "matched_text": phrase,
                "target_vocab": "SNOMEDCT_US",
                "target_code": primary_code,
                "concept_term": concept_term,
                "resolution": resolution,
            }
        )

    return prune_overlapping_matches(matches)


def score_contexts_with_scorer(texts, scorer):
    if not texts:
        return []
    if getattr(scorer, "_is_term_scorer", False):
        raise RuntimeError("Expected a context scorer, received a term scorer.")
    return [float(value) for value in scorer(texts)]


def filter_pubmedbert_matches(matches, row, scorer):
    if scorer is None or not matches:
        return matches
    section_text = strip_label_artifacts(row.get("section_text") or "")
    if getattr(scorer, "_is_term_scorer", False):
        score_map = scorer(section_text, [match["matched_text"] for match in matches])
        scores = [float(score_map.get(match["matched_text"], 0.0)) for match in matches]
    else:
        contexts = [build_pubmedbert_context(match["matched_text"], section_text) for match in matches]
        scores = score_contexts_with_scorer(contexts, scorer)
    threshold = getattr(scorer, "threshold", 3.258)
    return [match for match, score in zip(matches, scores) if score >= threshold]


def build_pubmedbert_context(term, text, nwords=125):
    words = normalize_space(text).split()
    if not words:
        return f"{term} EVENT"
    text_lower = text.lower()
    term_lower = term.lower()
    match = re.search(re.escape(term_lower), text_lower)
    if match:
        before = text[: match.start()].split()
        after = text[match.end() :].split()
        n_words_before = max(int(0.125 * (nwords - 2 * max(len(term.split()), 1))), 1)
        n_words_after = max(nwords - len(term.split()) - 1 - n_words_before, 1)
        return " ".join(before[-n_words_before:] + [term, "EVENT"] + after[:n_words_after])
    return " ".join([term, "EVENT"] + words[: max(nwords - len(term.split()) - 1, 1)])


def build_heuristic_ambiguous_term_scorer():
    clinical_keywords = {
        "pancreatitis",
        "hypoglycemia",
        "hyperglycemia",
        "hypersensitivity",
        "aspiration",
        "retinopathy",
        "thrombocytopenia",
        "tumor",
        "tumors",
        "carcinoma",
        "gallbladder",
        "kidney",
        "renal",
        "gastrointestinal",
        "gastroparesis",
        "obstruction",
        "reaction",
        "reactions",
        "disease",
        "injury",
        "impairment",
        "dehydration",
        "aspiration",
    }
    clinical_cues = (
        "risk of",
        "have been reported",
        "has been associated with",
        "warnings and precautions",
        "adverse reactions",
        "postmarketing",
        "clinical trial",
        "clinical trials",
        "serious",
        "acute",
    )
    rejected_heading_prefixes = (
        "concomitant use",
        "medications that can affect",
        "oral medications",
    )

    def score_terms(section_text, terms):
        scores = {}
        normalized_text = lower_no_punct(section_text)
        for term in terms:
            normalized_term = lower_no_punct(term)
            score = 0.0
            if normalized_term.startswith("never share "):
                score -= 10.0
            if any(normalized_term.startswith(prefix) for prefix in rejected_heading_prefixes):
                score -= 6.0
            if normalized_term.startswith("risk of "):
                score += 2.0
            if "with a history of" in normalized_term:
                score += 1.0
            if "during general anesthesia" in normalized_term or "deep sedation" in normalized_term:
                score += 1.5
            if any(keyword in normalized_term for keyword in clinical_keywords):
                score += 4.0
            if normalized_term and normalized_term in normalized_text:
                score += 1.5
            if any(cue in normalized_text for cue in clinical_cues):
                score += 1.0
            scores[term] = score
        return scores

    score_terms.threshold = 3.258  # type: ignore[attr-defined]
    score_terms._is_term_scorer = True  # type: ignore[attr-defined]
    print("PubMedBERT fallback approximated with local heuristic scorer.")
    return score_terms


def default_onsides_python_path():
    candidate = Path(repo_path("onsides", ".venv", "bin", "python"))
    return candidate if candidate.exists() else Path("")


def ensure_pubmedbert_predict_worker():
    worker_path = Path(repo_path("scripts", "pubmedbert_predict_worker.py"))
    if worker_path.exists():
        return worker_path
    worker_path.write_text(
        """#!/usr/bin/env python3
import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--network-path", required=True)
    parser.add_argument("--weights-path", required=True)
    parser.add_argument("--in", dest="in_path", required=True)
    parser.add_argument("--out", dest="out_path", required=True)
    parser.add_argument("--batch-size", type=int, default=64)
    return parser.parse_args()


def main():
    args = parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "onsides" / "src"))
    from onsides.predict import predict

    texts = json.loads(Path(args.in_path).read_text(encoding="utf-8"))
    predictions = predict(
        texts=texts,
        network_path=Path(args.network_path),
        weights_path=Path(args.weights_path),
        text_settings=None,
        batch_size=min(args.batch_size, max(len(texts), 1)),
    )
    scores = [float(prediction[1]) for prediction in predictions]
    Path(args.out_path).write_text(json.dumps(scores), encoding="utf-8")


if __name__ == "__main__":
    main()
""",
        encoding="utf-8",
    )
    return worker_path


class PersistentPubmedbertWorker:
    def __init__(self, python_path, worker_path, network_path, weights_path):
        self.python_path = str(python_path)
        self.worker_path = str(worker_path)
        self.network_path = str(network_path)
        self.weights_path = str(weights_path)
        self.process = None
        atexit.register(self.close)

    def _start(self):
        if self.process is not None and self.process.poll() is None:
            return
        self.process = subprocess.Popen(
            [
                self.python_path,
                self.worker_path,
                "--network-path",
                self.network_path,
                "--weights-path",
                self.weights_path,
                "--server",
                "--in",
                "-",
                "--out",
                "-",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

    def score(self, texts):
        if not texts:
            return []
        self._start()
        request = {
            "texts": texts,
            "batch_size": min(64, max(len(texts), 1)),
        }
        assert self.process is not None
        assert self.process.stdin is not None
        assert self.process.stdout is not None
        self.process.stdin.write(json.dumps(request) + "\n")
        self.process.stdin.flush()
        response_line = self.process.stdout.readline()
        if not response_line:
            returncode = self.process.poll()
            raise RuntimeError(
                "Persistent PubMedBERT worker exited before returning scores"
                + (f" (code {returncode})" if returncode is not None else "")
            )
        response = json.loads(response_line)
        if response.get("error"):
            raise RuntimeError(f"Persistent PubMedBERT worker failed: {response['error']}")
        return response.get("scores") or []

    def close(self):
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        self.process = None


def build_pubmedbert_scorer(
    network_path,
    weights_path,
    threshold,
    python_path=None,
    allow_heuristic_fallback=False,
):
    network_path = Path(network_path) if network_path else Path("")
    weights_path = Path(weights_path) if weights_path else Path("")
    python_path = Path(python_path) if python_path else default_onsides_python_path()
    if not network_path.exists() or not weights_path.exists() or not python_path.exists():
        if not allow_heuristic_fallback:
            missing = []
            if not network_path.exists():
                missing.append(f"network path missing: {network_path}")
            if not weights_path.exists():
                missing.append(f"weights path missing: {weights_path}")
            if not python_path.exists():
                missing.append(f"python path missing: {python_path}")
            raise RuntimeError(
                "Real PubMedBERT section fallback is unavailable; "
                + "; ".join(missing)
                + ". Pass --allow-heuristic-pubmedbert-fallback to allow the heuristic scorer instead."
            )
        return build_heuristic_ambiguous_term_scorer()

    worker_path = ensure_pubmedbert_predict_worker()
    persistent_worker = PersistentPubmedbertWorker(
        python_path,
        worker_path,
        network_path,
        weights_path,
    )
    text_score_cache = {}

    def score_contexts(texts):
        if not texts:
            return []
        uncached = []
        for text in texts:
            if text not in text_score_cache:
                uncached.append(text)
        if uncached:
            scores = persistent_worker.score(uncached)
            for text, score in zip(uncached, scores):
                text_score_cache[text] = float(score)
        return [text_score_cache[text] for text in texts]

    score_contexts.threshold = threshold  # type: ignore[attr-defined]
    score_contexts._is_term_scorer = False  # type: ignore[attr-defined]
    score_contexts.close = persistent_worker.close  # type: ignore[attr-defined]
    print(f"PubMedBERT fallback enabled from: {weights_path}")
    return score_contexts


def build_pubmedbert_scorers(args):
    network_path = Path(args.pubmedbert_network) if args.pubmedbert_network else Path("")
    python_path = Path(args.pubmedbert_python) if args.pubmedbert_python else default_onsides_python_path()
    combined_weights = Path(args.pubmedbert_weights) if args.pubmedbert_weights else Path("")
    ar_weights = Path(args.pubmedbert_weights_ar) if args.pubmedbert_weights_ar else Path("")
    bw_weights = Path(args.pubmedbert_weights_bw) if args.pubmedbert_weights_bw else Path("")

    scorers = {}
    if combined_weights.exists():
        scorer = build_pubmedbert_scorer(
            network_path,
            combined_weights,
            args.pubmedbert_threshold,
            python_path,
            args.allow_heuristic_pubmedbert_fallback,
        )
        scorers["default"] = scorer
        scorers["warning"] = scorer
        scorers["adverse"] = scorer
        return scorers

    available_public = []
    if bw_weights.exists():
        available_public.append("BW")
        scorers["warning"] = build_pubmedbert_scorer(
            network_path,
            bw_weights,
            args.pubmedbert_threshold,
            python_path,
            args.allow_heuristic_pubmedbert_fallback,
        )
    if ar_weights.exists():
        available_public.append("AR")
        scorers["adverse"] = build_pubmedbert_scorer(
            network_path,
            ar_weights,
            args.pubmedbert_threshold,
            python_path,
            args.allow_heuristic_pubmedbert_fallback,
        )
    if scorers:
        print(f"PubMedBERT fallback enabled from public OnSIDES checkpoints: {', '.join(available_public)}")
        return scorers

    scorer = build_pubmedbert_scorer(
        network_path,
        combined_weights,
        args.pubmedbert_threshold,
        python_path,
        args.allow_heuristic_pubmedbert_fallback,
    )
    scorers["default"] = scorer
    scorers["warning"] = scorer
    scorers["adverse"] = scorer
    return scorers


def pubmedbert_filter_terms(terms, row, scorer):
    if scorer is None or not terms:
        return terms
    if not getattr(scorer, "_is_term_scorer", False):
        contexts = [build_pubmedbert_context(term, strip_label_artifacts(row.get("section_text") or "")) for term in terms]
        scores = score_contexts_with_scorer(contexts, scorer)
        threshold = getattr(scorer, "threshold", 3.258)
        return [term for term, score in zip(terms, scores) if score >= threshold]
    section_text = strip_label_artifacts(row.get("section_text") or "")
    ambiguous_terms = []
    passthrough = []
    for term in terms:
        lowered = lower_no_punct(term)
        if any(
            phrase in lowered
            for phrase in (
                "never share",
                "medications that can affect",
                "concomitant use",
                "during general anesthesia",
                "with a history of",
            )
        ):
            ambiguous_terms.append(term)
        else:
            passthrough.append(term)
    scores = scorer(section_text, ambiguous_terms) if ambiguous_terms else {}
    kept = list(passthrough)
    threshold = getattr(scorer, "threshold", 3.258)
    for term in ambiguous_terms:
        if scores.get(term, 0.0) >= threshold:
            kept.append(term)
    return kept


def dedupe_concept_rows(rows):
    deduped = []
    seen = set()
    for row in rows:
        subsection_key = normalize_heading_term(row.get("source_subsection_title") or "") if row["section_number"] == "7" else ""
        key = (
            row["ingredient_id"],
            row["set_id"],
            row["section_number"],
            row["concept_type"],
            subsection_key,
            lower_no_punct(row["concept_term"]),
            row.get("target_code") or "",
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    return deduped


def build_mapped_term_code_index(rows):
    mapped = {}
    for row in rows:
        code = (row.get("target_code") or "").strip()
        term = (row.get("concept_term") or "").strip()
        if not code or not term:
            continue
        normalized_term = norm_text(term)
        mapped.setdefault(normalized_term, code)
    return mapped


def build_snomed_code_atom_index(snomed_by_cui):
    code_to_atoms = defaultdict(set)
    for entries in snomed_by_cui.values():
        for entry in entries:
            code = (entry.get("code") or "").strip()
            atom = normalize_snomed_atom_text(entry.get("str") or "")
            if code and atom:
                code_to_atoms[code].add(atom)
    return code_to_atoms


def annotate_mapping_match_type(rows, code_to_atoms):
    for row in rows:
        code = (row.get("target_code") or "").strip()
        if not code:
            row["mapping_match_type"] = ""
            continue
        normalized_term = normalize_snomed_atom_text(row.get("concept_term") or "")
        row["mapping_match_type"] = "exact" if normalized_term in code_to_atoms.get(code, set()) else "approximate"
    return rows


def append_concept_row(rows, row):
    rows.append({**dict(EMPTY_CONTEXT_FIELDS), **dict(EMPTY_RESOLVER_FIELDS), **row})


def finalize_snomed_match_resolutions(matches, snomed_resolver):
    semantic_specs = []
    semantic_match_key_by_index = {}
    for match in matches:
        if match.get("target_vocab") != "SNOMEDCT_US":
            continue
        resolution = match.get("resolution") or {}
        candidates = resolution.get("semantic_candidates") or []
        if not candidates:
            continue
        match_index = len(semantic_specs)
        semantic_match_key_by_index[id(match)] = match_index
        semantic_specs.append(
            {
                "row_index": match_index,
                "term": resolution.get("canonical_term") or match.get("matched_text") or "",
                "candidates": candidates,
            }
        )
    semantic_matches = rerank_candidate_specs_with_pubmedbert(
        semantic_specs,
        snomed_resolver["semantic_python_path"],
        snomed_resolver["semantic_model_path"],
    )
    finalized = []
    for match in matches:
        if match.get("target_vocab") != "SNOMEDCT_US":
            finalized.append(match)
            continue
        semantic_match = None
        if id(match) in semantic_match_key_by_index:
            semantic_match = semantic_matches.get(semantic_match_key_by_index[id(match)])
        resolved = apply_semantic_resolution(
            match.get("resolution") or {},
            semantic_match,
            snomed_resolver,
        )
        preferred_codes = sorted(
            resolved["preferred_codes"],
            key=lambda value: (len(value), value),
        )
        if not preferred_codes:
            continue
        for code in preferred_codes:
            finalized.append(
                {
                    **match,
                    "target_code": code,
                    "concept_term": normalize_space(snomed_resolver["name_by_code"].get(code) or match["matched_text"]),
                    "resolution": resolved,
                }
            )
    return finalized


def finalize_grouped_snomed_match_resolutions(match_groups, snomed_resolver):
    semantic_specs = []
    semantic_match_key_by_index = {}
    for group_index, matches in enumerate(match_groups):
        for match in matches:
            if match.get("target_vocab") != "SNOMEDCT_US":
                continue
            resolution = match.get("resolution") or {}
            candidates = resolution.get("semantic_candidates") or []
            if not candidates:
                continue
            match_index = len(semantic_specs)
            semantic_match_key_by_index[(group_index, id(match))] = match_index
            semantic_specs.append(
                {
                    "row_index": match_index,
                    "term": resolution.get("canonical_term") or match.get("matched_text") or "",
                    "candidates": candidates,
                }
            )

    semantic_matches = rerank_candidate_specs_with_pubmedbert(
        semantic_specs,
        snomed_resolver["semantic_python_path"],
        snomed_resolver["semantic_model_path"],
    )

    finalized_groups = []
    for group_index, matches in enumerate(match_groups):
        finalized = []
        for match in matches:
            if match.get("target_vocab") != "SNOMEDCT_US":
                finalized.append(match)
                continue
            semantic_match = None
            match_key = (group_index, id(match))
            if match_key in semantic_match_key_by_index:
                semantic_match = semantic_matches.get(semantic_match_key_by_index[match_key])
            resolved = apply_semantic_resolution(
                match.get("resolution") or {},
                semantic_match,
                snomed_resolver,
            )
            preferred_codes = sorted(
                resolved["preferred_codes"],
                key=lambda value: (len(value), value),
            )
            if not preferred_codes:
                continue
            for code in preferred_codes:
                finalized.append(
                    {
                        **match,
                        "target_code": code,
                        "concept_term": normalize_space(
                            snomed_resolver["name_by_code"].get(code) or match["matched_text"]
                        ),
                        "resolution": resolved,
                    }
                )
        finalized_groups.append(finalized)
    return finalized_groups


def append_resolved_match_rows(
    rows,
    reference_entry,
    source_row,
    section_number,
    section_title,
    concept_type,
    concept_bucket,
    matches,
    context_fields=None,
):
    ingredient_id = (source_row.get("ingredient_id") or "").strip()
    ingredient_name = (source_row.get("ingredient_name") or "").strip()
    set_id = (source_row.get("set_id") or "").strip()
    for match in matches:
        resolution = match.get("resolution") or {}
        resolver_fields = resolution.get("resolver_fields") or {}
        append_concept_row(
            rows,
            {
                "ingredient_id": ingredient_id,
                "ingredient_name": ingredient_name,
                "set_id": set_id,
                "label_drugs": source_row.get("label_display_name") or "",
                "label_display_name": build_label_display_name(reference_entry, source_row.get("label_display_name")),
                "product_rxcuis": "|".join(sorted(reference_entry.get("product_rxcuis") or ())),
                "label_title": reference_entry.get("title") or "",
                "label_url": dailymed_label_url(set_id),
                "section_number": section_number,
                "section_title": section_title,
                "concept_type": concept_type,
                "concept_bucket": concept_bucket,
                "concept_term": match["concept_term"],
                "target_vocab": match["target_vocab"],
                "target_code": match["target_code"],
                "mapping_status": "mapped" if match.get("target_code") else "unmapped",
                "label_fetch_status": source_row.get("fetch_status") or "",
                "source_cache": "dailymed_full_label_sections",
                "source_category": concept_type,
                "source_subsection_title": normalize_heading_term(source_row.get("subsection_title") or ""),
                "source_text": strip_label_artifacts(source_row.get("section_text") or ""),
                **resolver_fields,
                **(context_fields or {}),
            },
        )


def build_indication_rows(
    indications_path,
    reference_products,
    snomed_resolver,
):
    rows = []
    with indications_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            ingredient_id = (row.get("ingredient_id") or "").strip()
            ingredient_name = (row.get("ingredient_name") or "").strip()
            set_id = (row.get("set_id") or "").strip()
            if not ingredient_id or not set_id or should_exclude_set_id(set_id):
                continue
            reference_entry = reference_products.get((ingredient_id, set_id), {})
            terms = split_pipe_values(row.get("indication_terms"))
            codes = split_pipe_values_keep_empty(row.get("indication_snomed_codes"))
            if len(codes) < len(terms):
                codes.extend([""] * (len(terms) - len(codes)))
            resolved_terms = resolve_standalone_snomed_terms(
                [{"term": term, "existing_code": code} for term, code in zip(terms, codes)],
                snomed_resolver,
            )
            for term, code, resolved in zip(terms, codes, resolved_terms):
                code = resolved["target_code"]
                resolver_fields = resolved["resolver_fields"]
                append_concept_row(
                    rows,
                    {
                        "ingredient_id": ingredient_id,
                        "ingredient_name": ingredient_name,
                        "set_id": set_id,
                        "label_drugs": row.get("drugs") or "",
                        "label_display_name": build_label_display_name(reference_entry, row.get("drugs")),
                        "product_rxcuis": "|".join(sorted(reference_entry.get("product_rxcuis") or ())),
                        "label_title": reference_entry.get("title") or "",
                        "label_url": dailymed_label_url(set_id),
                        "section_number": "1",
                        "section_title": "Indications and Usage",
                        "concept_type": "indication",
                        "concept_bucket": "Indication conditions",
                        "concept_term": term,
                        "target_vocab": "SNOMEDCT_US" if code else "",
                        "target_code": code,
                        "mapping_status": "mapped" if code else "unmapped",
                        "label_fetch_status": "",
                        "source_cache": "dailymed_indications",
                        "source_category": "",
                        "source_subsection_title": "",
                        "source_text": strip_label_artifacts(row.get("indication_source_text") or ""),
                        **resolver_fields,
                    },
                )
    return rows


def build_reaction_rows(
    reactions_path,
    reference_products,
    snomed_resolver,
):
    rows = []
    with reactions_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            ingredient_id = (row.get("ingredient_id") or "").strip()
            ingredient_name = (row.get("ingredient_name") or "").strip()
            set_id = (row.get("set_id") or "").strip()
            if not ingredient_id or not set_id or should_exclude_set_id(set_id):
                continue
            reference_entry = reference_products.get((ingredient_id, set_id), {})
            terms = split_pipe_values(row.get("reaction_terms"))
            categories = split_pipe_values_keep_empty(row.get("reaction_categories"))
            codes = split_pipe_values_keep_empty(row.get("reaction_snomed_codes"))
            if len(categories) < len(terms):
                categories.extend([""] * (len(terms) - len(categories)))
            if len(codes) < len(terms):
                codes.extend([""] * (len(terms) - len(codes)))
            resolved_terms = resolve_standalone_snomed_terms(
                [{"term": term, "existing_code": code} for term, code in zip(terms, codes)],
                snomed_resolver,
            )
            for term, category, code, resolved in zip(terms, categories, codes, resolved_terms):
                code = resolved["target_code"]
                resolver_fields = resolved["resolver_fields"]
                append_concept_row(
                    rows,
                    {
                        "ingredient_id": ingredient_id,
                        "ingredient_name": ingredient_name,
                        "set_id": set_id,
                        "label_drugs": row.get("drugs") or "",
                        "label_display_name": build_label_display_name(reference_entry, row.get("drugs")),
                        "product_rxcuis": "|".join(sorted(reference_entry.get("product_rxcuis") or ())),
                        "label_title": reference_entry.get("title") or "",
                        "label_url": dailymed_label_url(set_id),
                        "section_number": "6",
                        "section_title": "Adverse Reactions",
                        "concept_type": "adverse_reaction",
                        "concept_bucket": REACTION_BUCKET_LABELS.get(category, "Adverse reactions"),
                        "concept_term": term,
                        "target_vocab": "SNOMEDCT_US" if code else "",
                        "target_code": code,
                        "mapping_status": "mapped" if code else "unmapped",
                        "label_fetch_status": row.get("fetch_status") or "",
                        "source_cache": "dailymed_adverse_reactions",
                        "source_category": category,
                        "source_subsection_title": "",
                        "source_text": strip_label_artifacts(row.get("reaction_source_text") or ""),
                        **resolver_fields,
                    },
                )
    return rows


def build_full_label_concept_rows(
    full_labels_path,
    reference_products,
    mapped_term_codes,
    rxnorm_by_term,
    snomed_resolver,
    max_ngram,
    pubmedbert_scorers=None,
):
    rows = []
    prepared_rows = []
    for row in load_full_label_rows(full_labels_path):
        ingredient_id = (row.get("ingredient_id") or "").strip()
        set_id = (row.get("set_id") or "").strip()
        if not ingredient_id or not set_id or should_exclude_set_id(set_id):
            continue
        reference_entry = reference_products.get((ingredient_id, set_id), {})
        section_number = normalized_full_label_section_number(row)
        if not section_number:
            continue
        if section_number == "1" and not re.search(
            r"boxed warning|warning:",
            section_match_text(row),
            flags=re.IGNORECASE,
        ):
            continue
        vocab_matches = extract_vocab_matched_candidates(
            row,
            rxnorm_by_term,
            snomed_resolver,
            max_ngram,
        )
        prepared_rows.append(
            {
                "row": row,
                "reference_entry": reference_entry,
                "section_number": section_number,
                "vocab_matches": vocab_matches,
            }
        )

    finalized_match_groups = finalize_grouped_snomed_match_resolutions(
        [prepared["vocab_matches"] for prepared in prepared_rows],
        snomed_resolver,
    )

    for prepared, finalized_matches in zip(prepared_rows, finalized_match_groups):
        row = prepared["row"]
        reference_entry = prepared["reference_entry"]
        section_number = prepared["section_number"]
        ingredient_id = (row.get("ingredient_id") or "").strip()
        set_id = (row.get("set_id") or "").strip()
        append_section_specific_extracted_rows(
            rows,
            reference_entry,
            row,
            snomed_resolver,
        )
        warning_scorer = None
        adverse_scorer = None
        if pubmedbert_scorers:
            warning_scorer = pubmedbert_scorers.get("warning") or pubmedbert_scorers.get("default")
            adverse_scorer = pubmedbert_scorers.get("adverse") or pubmedbert_scorers.get("default")
        snomed_matches = [match for match in finalized_matches if match["target_vocab"] == "SNOMEDCT_US"]
        if section_number == "1":
            title = normalize_space(row.get("subsection_title") or row.get("section_title"))
            if re.search(r"boxed warning|warning:", section_match_text(row), flags=re.IGNORECASE):
                warning_matches = filter_pubmedbert_matches(snomed_matches, row, warning_scorer)
                append_resolved_match_rows(
                    rows,
                    reference_entry,
                    row,
                    "1",
                    "Boxed Warning",
                    "boxed_warning",
                    "Boxed warnings",
                    warning_matches,
                    extract_warning_context(row),
                )
            elif title:
                append_resolved_match_rows(
                    rows,
                    reference_entry,
                    row,
                    "1",
                    "Indications and Usage",
                    "indication",
                    "Indication conditions",
                    snomed_matches,
                )
        elif section_number == "4":
            append_resolved_match_rows(
                rows,
                reference_entry,
                row,
                "4",
                "Contraindications",
                "contraindication",
                "Contraindications",
                snomed_matches,
                {
                    "concept_relation": "contraindicated_in",
                },
            )
        elif section_number == "5":
            warning_matches = filter_pubmedbert_matches(snomed_matches, row, warning_scorer)
            append_resolved_match_rows(
                rows,
                reference_entry,
                row,
                "5",
                "Warnings and Precautions",
                "warning_precaution",
                "Warnings and precautions",
                warning_matches,
                extract_warning_context(row),
            )
        elif section_number == "6":
            adverse_matches = filter_pubmedbert_matches(snomed_matches, row, adverse_scorer)
            append_resolved_match_rows(
                rows,
                reference_entry,
                row,
                "6",
                "Adverse Reactions",
                "adverse_reaction",
                "Adverse reactions",
                adverse_matches,
                {
                    "concept_relation": "adverse_reaction",
                    "context_evidence": join_unique_text(
                        first_matching_sentences(
                            normalize_space(row.get("section_text")),
                            [r"warnings and precautions", r"postmarketing", r"clinical trials"],
                        )
                    ),
                },
            )
        elif section_number == "7":
            interaction_context = extract_interaction_context(row)
            interaction_object_matches = [
                match for match in finalized_matches if match["target_vocab"] in {"RXNORM", "RXCLASS"}
            ]
            for match in interaction_object_matches:
                append_concept_row(
                    rows,
                    {
                        "ingredient_id": ingredient_id,
                        "ingredient_name": row.get("ingredient_name") or "",
                        "set_id": set_id,
                        "label_drugs": row.get("label_display_name") or "",
                        "label_display_name": build_label_display_name(reference_entry, row.get("label_display_name")),
                        "product_rxcuis": "|".join(sorted(reference_entry.get("product_rxcuis") or ())),
                        "label_title": reference_entry.get("title") or "",
                        "label_url": dailymed_label_url(set_id),
                        "section_number": "7",
                        "section_title": "Drug Interactions",
                        "concept_type": "drug_interaction",
                        "concept_bucket": "Drug interactions",
                        "concept_term": match["concept_term"],
                        "target_vocab": match["target_vocab"],
                        "target_code": match["target_code"],
                        "mapping_status": "mapped",
                        "label_fetch_status": row.get("fetch_status") or "",
                        "source_cache": "dailymed_full_label_sections",
                        "source_category": "drug_interaction",
                        "source_subsection_title": normalize_heading_term(row.get("subsection_title") or ""),
                        "source_text": strip_label_artifacts(row.get("section_text") or ""),
                        **interaction_context,
                    }
                )
            append_resolved_match_rows(
                rows,
                reference_entry,
                row,
                "7",
                "Drug Interactions",
                "drug_interaction_effect",
                "Drug interaction effects",
                snomed_matches,
                interaction_context,
            )
        elif section_number == "8":
            append_resolved_match_rows(
                rows,
                reference_entry,
                row,
                "8",
                "Use in Specific Populations",
                "use_in_specific_populations",
                "Use in specific populations",
                snomed_matches,
                extract_population_context(row),
            )
        elif section_number == "10":
            append_resolved_match_rows(
                rows,
                reference_entry,
                row,
                "10",
                "Overdosage",
                "overdosage_effect",
                "Overdosage effects",
                snomed_matches,
                {
                    "concept_relation": "overdosage_effect",
                },
            )
        elif section_number == "12":
            append_resolved_match_rows(
                rows,
                reference_entry,
                row,
                "12",
                "Clinical Pharmacology",
                "clinical_pharmacology",
                "Clinical pharmacology",
                snomed_matches,
                {
                    "concept_relation": "pharmacology_finding",
                },
            )
        elif section_number == "17":
            append_resolved_match_rows(
                rows,
                reference_entry,
                row,
                "17",
                "Patient Counseling Information",
                "patient_counseling",
                "Patient counseling",
                snomed_matches,
                {
                    "concept_relation": "patient_counseling",
                },
            )
    return dedupe_concept_rows(rows)


def build_summary_rows(concept_rows):
    by_key = defaultdict(
        lambda: {
            "set_ids": set(),
            "distinct_terms": set(),
            "mapped_terms": set(),
            "row_count": 0,
        }
    )
    for row in concept_rows:
        key = (
            row["ingredient_id"],
            row["ingredient_name"],
            row["section_number"],
            row["section_title"],
            row["concept_type"],
            row["concept_bucket"],
        )
        entry = by_key[key]
        entry["row_count"] += 1
        entry["set_ids"].add(row["set_id"])
        entry["distinct_terms"].add(row["concept_term"])
        if row["mapping_status"] == "mapped":
            entry["mapped_terms"].add(row["concept_term"])

    summary_rows = []
    for key, entry in sorted(by_key.items(), key=lambda item: item[0]):
        ingredient_id, ingredient_name, section_number, section_title, concept_type, concept_bucket = key
        distinct_count = len(entry["distinct_terms"])
        mapped_count = len(entry["mapped_terms"])
        summary_rows.append(
            {
                "ingredient_id": ingredient_id,
                "ingredient_name": ingredient_name,
                "section_number": section_number,
                "section_title": section_title,
                "concept_type": concept_type,
                "concept_bucket": concept_bucket,
                "label_count": len(entry["set_ids"]),
                "concept_row_count": entry["row_count"],
                "distinct_concept_count": distinct_count,
                "mapped_distinct_concept_count": mapped_count,
                "mapped_distinct_concept_share": f"{(mapped_count / distinct_count):.3f}" if distinct_count else "",
            }
        )
    return summary_rows


def write_csv(path, fieldnames, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp")
    with tmp_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    tmp_path.replace(path)


def existing_paths(paths):
    output = []
    for path in paths:
        if not path:
            continue
        candidate = Path(path)
        if candidate.exists():
            output.append(candidate)
    return output


def outputs_are_current(output_paths, input_paths):
    outputs = [Path(path) for path in output_paths]
    if not outputs or any(not path.exists() for path in outputs):
        return False
    newest_input_mtime = max(
        (path.stat().st_mtime for path in existing_paths(input_paths)),
        default=0.0,
    )
    oldest_output_mtime = min(path.stat().st_mtime for path in outputs)
    return oldest_output_mtime >= newest_input_mtime


def run_pipeline_step(label, command, output_paths, input_paths):
    if outputs_are_current(output_paths, input_paths):
        joined_outputs = ", ".join(str(Path(path)) for path in output_paths)
        print(f"Skipped {label}; outputs are up to date: {joined_outputs}")
        return
    subprocess.run(command, check=True, cwd=REPO_ROOT)


def run_downstream_refresh(args):
    if Path(args.out) != DEFAULT_CONCEPTS_PATH or Path(args.summary_out) != DEFAULT_SUMMARY_PATH:
        print(
            "Skipped downstream refresh because the raw concept or summary output path differs from the "
            "standard pipeline locations."
        )
        return

    canonical_script = Path(repo_path("scripts", "build_dailymed_glp1_canonical_concepts.py"))
    report_script = Path(repo_path("scripts", "build_dailymed_label_concepts_report.py"))
    run_pipeline_step(
        "reviewed canonical concepts",
        [sys.executable, str(canonical_script)],
        [
            DEFAULT_REVIEW_DECISIONS_PATH,
            DEFAULT_REVIEWED_BY_LABEL_PATH,
            DEFAULT_REVIEWED_BY_LABEL_CORE_PATH,
            DEFAULT_CANONICAL_REFERENCE_PATH,
        ],
        [
            DEFAULT_CONCEPTS_PATH,
            args.full_labels,
            args.reference,
            canonical_script,
        ],
    )
    run_pipeline_step(
        "filtered label concepts report",
        [
            sys.executable,
            str(report_script),
            "--out",
            str(DEFAULT_FILTERED_REPORT_PATH),
            "--title",
            "GLP-1 DailyMed Indications, Reactions, and Boxed Warnings",
            "--include-concept-types",
            "indication,adverse_reaction,boxed_warning",
        ],
        [DEFAULT_FILTERED_REPORT_PATH],
        [
            DEFAULT_CONCEPTS_PATH,
            DEFAULT_SUMMARY_PATH,
            DEFAULT_REVIEWED_BY_LABEL_PATH,
            report_script,
        ],
    )
    run_pipeline_step(
        "full label concepts report",
        [sys.executable, str(report_script)],
        [DEFAULT_FULL_REPORT_PATH],
        [
            DEFAULT_CONCEPTS_PATH,
            DEFAULT_SUMMARY_PATH,
            DEFAULT_REVIEWED_BY_LABEL_PATH,
            report_script,
        ],
    )


def main():
    args = parse_args()
    if outputs_are_current(
        [args.out, args.summary_out],
        [
            args.reference,
            args.indications,
            args.reactions,
            args.full_labels,
            args.mrconso_cache,
            args.mrconso,
            args.ohdsi_concept,
            args.concept_synonym,
            args.active_snomed_cache,
            args.ohdsi_snomed_cache,
            args.resolver_cache,
            Path(__file__),
        ],
    ):
        print(
            f"Skipped raw label concept rebuild; outputs are up to date: {args.out}, {args.summary_out}"
        )
        if args.refresh_downstream:
            run_downstream_refresh(args)
        return
    reference_products = load_reference_products(args.reference)
    term_to_cuis, snomed_by_cui, rxnorm_by_term = load_match_indexes(args.mrconso_cache)
    active_snomed_codes = load_active_snomedct_us_codes_cached(
        args.mrconso,
        args.active_snomed_cache,
    )
    allowed_snomed_codes, concept_metadata_by_code = load_ohdsi_snomed_metadata_cached(
        args.ohdsi_concept,
        args.ohdsi_snomed_cache,
    )
    allowed_snomed_codes &= set(active_snomed_codes)
    snomed_resolver = build_snomed_term_resolver(
        term_to_cuis,
        snomed_by_cui,
        allowed_snomed_codes,
        concept_metadata_by_code,
        args.ohdsi_concept,
        args.concept_synonym,
        args.semantic_candidate_cache,
        args.mrconso,
        args.resolver_pubmedbert_python,
        args.resolver_pubmedbert_model,
        args.resolver_pubmedbert_threshold,
        args.resolver_pubmedbert_candidate_limit,
        args.resolver_cache,
        args.allow_missing_resolver_pubmedbert,
    )
    pubmedbert_scorers = build_pubmedbert_scorers(args)
    concept_rows = []
    if args.include_legacy_cache_concepts:
        concept_rows.extend(
            build_indication_rows(
                args.indications,
                reference_products,
                snomed_resolver,
            )
        )
        concept_rows.extend(
            build_reaction_rows(
                args.reactions,
                reference_products,
                snomed_resolver,
            )
        )
    mapped_term_codes = build_mapped_term_code_index(concept_rows)
    concept_rows.extend(
        build_full_label_concept_rows(
            args.full_labels,
            reference_products,
            mapped_term_codes,
            rxnorm_by_term,
            snomed_resolver,
            args.candidate_max_ngram,
            pubmedbert_scorers,
        )
    )
    concept_rows = dedupe_concept_rows(concept_rows)
    concept_rows = annotate_mapping_match_type(concept_rows, build_snomed_code_atom_index(snomed_by_cui))
    concept_rows.sort(
        key=lambda row: (
            row["ingredient_name"].lower(),
            row["label_display_name"].lower(),
            row["section_number"],
            row["concept_bucket"],
            row["concept_term"].lower(),
        )
    )
    summary_rows = build_summary_rows(concept_rows)

    concept_fieldnames = [
        "ingredient_id",
        "ingredient_name",
        "set_id",
        "label_drugs",
        "label_display_name",
        "product_rxcuis",
        "label_title",
        "label_url",
        "section_number",
        "section_title",
        "concept_type",
        "concept_bucket",
        "concept_term",
        "target_vocab",
        "target_code",
        "mapping_status",
        "mapping_match_type",
        "resolver_string_codes",
        "resolver_string_strings",
        "resolver_cui_codes",
        "resolver_cui_strings",
        "resolver_pubmedbert_codes",
        "resolver_pubmedbert_strings",
        "resolver_preferred_codes",
        "resolver_preferred_strings",
        "resolver_mapping_confidence",
        "resolver_mapping_confidence_score",
        "resolver_mapping_confidence_basis",
        "label_fetch_status",
        "source_cache",
        "source_category",
        "source_subsection_title",
        "concept_relation",
        "context_clinical_impact",
        "context_intervention",
        "context_monitoring",
        "context_evidence",
        "source_text",
    ]
    summary_fieldnames = [
        "ingredient_id",
        "ingredient_name",
        "section_number",
        "section_title",
        "concept_type",
        "concept_bucket",
        "label_count",
        "concept_row_count",
        "distinct_concept_count",
        "mapped_distinct_concept_count",
        "mapped_distinct_concept_share",
    ]
    write_csv(args.out, concept_fieldnames, concept_rows)
    write_csv(args.summary_out, summary_fieldnames, summary_rows)
    print(f"Wrote {len(concept_rows)} concept rows to: {args.out}")
    print(f"Wrote {len(summary_rows)} summary rows to: {args.summary_out}")
    if args.refresh_downstream:
        run_downstream_refresh(args)


if __name__ == "__main__":
    main()
