#!/usr/bin/env python3
import argparse
import csv
import gzip
import math
import pickle
from pathlib import Path

from _cache_utils import load_or_build_gzip_pickle
from _local_umls_search import (
    DEFAULT_LOCAL_UMLS_SEARCH_LIMIT,
    DEFAULT_LOCAL_UMLS_SEARCH_URL,
    local_umls_top_snomed_candidates,
)
from _paths import default_mrconso_path, default_mrrel_path, default_snomed_snapshot_root, repo_path
from _pubmedbert_semantic import (
    default_pubmedbert_model_path,
    default_pubmedbert_python_path,
    pubmedbert_available,
    rerank_candidate_specs_with_pubmedbert,
)
from _source_requirements import require_sources
from snomed_combined_coverage import (
    build_snomed_string_codes,
    empty_ohdsi_relationship_sets,
    format_codes,
    is_non_clinical_artifact_concept,
    load_snomed_concept_metadata,
    load_mdr_to_snomed_from_meddra_map,
    load_mdr_to_snomed_from_ohdsi_cached,
    load_snomed_standard_replacement_map,
    load_mdr_to_snomed_from_snomed_map,
    lexical_lookup_key,
    lexical_token_set_key,
    normalize_snomed_by_cui_entries,
    norm_text,
    preferred_mapping_codes,
    union_ohdsi_codes,
)
from suggest_unmapped_snomed import (
    MDR_PARENT_CODE_COLUMN,
    MDR_PARENT_CONFIDENCE_COLUMN,
    MDR_PARENT_PARENT_CODE_COLUMN,
    MDR_PARENT_PARENT_TERM_COLUMN,
    MDR_PARENT_PARENT_TTY_COLUMN,
    MDR_PARENT_REASON,
    MDR_PARENT_REASON_COLUMN,
    MDR_PARENT_REASON_CUI,
    MDR_PARENT_REASON_CUI_AND_STRING,
    MDR_PARENT_REASON_STRING,
    MDR_PARENT_STRING_COLUMN,
    SNOMED_BROADER_CHILD_CODE_COLUMN,
    SNOMED_BROADER_CHILD_STRING_COLUMN,
    SNOMED_BROADER_CODE_COLUMN,
    SNOMED_BROADER_CONFIDENCE_COLUMN,
    SNOMED_BROADER_REASON_COLUMN,
    SNOMED_BROADER_STRING_COLUMN,
    build_concepts_by_code,
    candidate_cache_dependencies,
    collect_term_candidates,
    load_meddra_parent_index_cached,
    load_snomed_parent_index_cached,
    load_snomed_candidates_cached,
    suggest_from_snomed_broader,
    suggest_from_meddra_parents,
)


NEW_COLUMNS = [
    "string_codes",
    "string_strings",
    "cui_codes",
    "cui_strings",
    "meddra_map_codes",
    "meddra_map_strings",
    "snomed_map_codes",
    "snomed_map_strings",
    "ohdsi_codes",
    "ohdsi_strings",
    "umls_api_codes",
    "umls_api_strings",
    "pubmedbert_codes",
    "pubmedbert_strings",
    SNOMED_BROADER_CODE_COLUMN,
    SNOMED_BROADER_STRING_COLUMN,
    SNOMED_BROADER_CONFIDENCE_COLUMN,
    SNOMED_BROADER_REASON_COLUMN,
    SNOMED_BROADER_CHILD_CODE_COLUMN,
    SNOMED_BROADER_CHILD_STRING_COLUMN,
    "preferred_mapping_codes",
    "preferred_mapping_strings",
    "meddra_snomed_mapping_confidence",
    "meddra_snomed_mapping_confidence_score",
    "meddra_snomed_mapping_quality_rating",
    "meddra_snomed_mapping_confidence_basis",
    MDR_PARENT_CODE_COLUMN,
    MDR_PARENT_STRING_COLUMN,
    MDR_PARENT_CONFIDENCE_COLUMN,
    MDR_PARENT_REASON_COLUMN,
    MDR_PARENT_PARENT_CODE_COLUMN,
    MDR_PARENT_PARENT_TERM_COLUMN,
    MDR_PARENT_PARENT_TTY_COLUMN,
    "any_codes",
    "any_strings",
]
DEFAULT_PUBMEDBERT_THRESHOLD = 0.85
DEFAULT_SNOMED_BROADER_MIN_SCORE = 0.60
DEFAULT_SNOMED_BROADER_CANDIDATE_LIMIT = 16
TEXT_LOOKUP_CACHE_VERSION = 3
LOCAL_UMLS_ALLOWED_SNOMED_CLASSES = {
    "Clinical Finding",
    "Disorder",
    "Procedure",
}
MANUAL_MDR_PARENT_FALLBACKS = {
    "10074904": {
        "parent_code": "10057362",
        "parent_term": "Underdose",
    },
    "10073954": {
        "parent_code": "10057362",
        "parent_term": "Underdose",
    },
    "10073085": {
        "parent_code": "10057362",
        "parent_term": "Underdose",
    },
    "10084406": {
        "parent_code": "10057362",
        "parent_term": "Underdose",
    },
    "10066083": {
        "parent_code": "10022095",
        "parent_term": "Injection site reaction",
    },
}
MANUAL_MDR_PARENT_FALLBACKS_BY_TERM = {
    "accidental underdose": {
        "parent_code": "10057362",
        "parent_term": "Underdose",
    },
    "intentional underdose": {
        "parent_code": "10057362",
        "parent_term": "Underdose",
    },
    "prescribed underdose": {
        "parent_code": "10057362",
        "parent_term": "Underdose",
    },
    "product dose omission issue": {
        "parent_code": "10057362",
        "parent_term": "Underdose",
    },
    "injection site injury": {
        "parent_code": "10022095",
        "parent_term": "Injection site reaction",
    },
}
MANUAL_DIRECT_MEDDRA_MAP_ALIASES = {
    "10005186": {
        "code": "10049062",
        "term": "Blindness impairment level not further specified",
    },
    "10012587": {
        "code": "10056871",
        "term": "Device failure",
    },
    "10069803": {
        "code": "10077107",
        "term": "Complication associated with device",
    },
    "10074425": {
        "code": "10056871",
        "term": "Device failure",
    },
    "10074903": {
        "code": "10065679",
        "term": "Intentional drug misuse",
    },
    "10077040": {
        "code": "10076573",
        "term": "Wrong technique in product usage process",
    },
    "10077812": {
        "code": "10077107",
        "term": "Complication associated with device",
    },
    "10078504": {
        "code": "10074899",
        "term": "Contraindicated drug administered",
    },
    "10079221": {
        "code": "10064294",
        "term": "Drug dose omission",
    },
    "10080359": {
        "code": "10064354",
        "term": "Drug dispensing error",
    },
    "10081572": {
        "code": "10021597",
        "term": "Inappropriate schedule of drug administration",
    },
    "10081576": {
        "code": "10064295",
        "term": "Drug administration error",
    },
    "10083638": {
        "code": "10056871",
        "term": "Device failure",
    },
    "10076476": {
        "code": "10053746",
        "term": "Drug use for unapproved indication",
    },
    "10063829": {
        "code": "10056871",
        "term": "Device failure",
    },
    "10068945": {
        "code": "10056871",
        "term": "Device failure",
    },
}
MANUAL_DIRECT_MEDDRA_MAP_ALIASES_BY_TERM = {
    "blindness unilateral": {
        "code": "10049062",
        "term": "Blindness impairment level not further specified",
    },
    "device leakage": {
        "code": "10056871",
        "term": "Device failure",
    },
    "device defective": {
        "code": "10056871",
        "term": "Device failure",
    },
    "device mechanical issue": {
        "code": "10056871",
        "term": "Device failure",
    },
    "device use issue": {
        "code": "10077107",
        "term": "Complication associated with device",
    },
    "contraindicated product administered": {
        "code": "10074899",
        "term": "Contraindicated drug administered",
    },
    "injury associated with device": {
        "code": "10077107",
        "term": "Complication associated with device",
    },
    "device malfunction": {
        "code": "10056871",
        "term": "Device failure",
    },
    "inappropriate schedule of product administration": {
        "code": "10021597",
        "term": "Inappropriate schedule of drug administration",
    },
    "incorrect dose administered by device": {
        "code": "10056871",
        "term": "Device failure",
    },
    "intentional dose omission": {
        "code": "10064294",
        "term": "Drug dose omission",
    },
    "intentional product misuse": {
        "code": "10065679",
        "term": "Intentional drug misuse",
    },
    "product administration error": {
        "code": "10064295",
        "term": "Drug administration error",
    },
    "product dispensing error": {
        "code": "10064354",
        "term": "Drug dispensing error",
    },
    "product use in unapproved indication": {
        "code": "10053746",
        "term": "Drug use for unapproved indication",
    },
    "wrong technique in device usage process": {
        "code": "10076573",
        "term": "Wrong technique in product usage process",
    },
}
MANUAL_PREFERRED_SNOMED_OVERRIDES = {
    "10049238": "248135001",
    "10061225": "417163006",
    "10023644": "193982009",
    "10015535": "85949006",
    "10041101": "281255004",
    "10062062": "281254000",
    "10051301": "267044007",
}
MANUAL_PREFERRED_SNOMED_OVERRIDES_BY_TERM = {
    "food aversion": "248135001",
    "limb injury": "417163006",
    "lacrimation increased": "193982009",
    "euphoric mood": "85949006",
    "small intestinal obstruction": "281255004",
    "large intestinal obstruction": "281254000",
    "exercise tolerance decreased": "267044007",
}
def mapping_quality_rating_from_score(score_value):
    text = str(score_value or "").strip()
    if not text:
        return ""
    try:
        score = float(text)
    except ValueError:
        return ""
    score = max(0.0, min(score, 1.0))
    return str(max(1, min(10, int(math.ceil(score * 10)))))


def parse_args():
    parser = argparse.ArgumentParser(
        description="Map nSIDES drug effect MedDRA codes to SNOMED using the combined coverage logic."
    )
    parser.add_argument(
        "--in",
        dest="in_path",
        default=repo_path("nSIDES for REAL-KG", "drug_effect_pairs.csv"),
        help="Input CSV path",
    )
    parser.add_argument(
        "--out",
        dest="out_path",
        default=repo_path("nSIDES for REAL-KG", "drug_effect_pairs_snomed.csv"),
        help="Output CSV path",
    )
    parser.add_argument(
        "--meddra-code-column",
        default="effect_meddra_id",
        help="Column containing the MedDRA code",
    )
    parser.add_argument(
        "--effect-name-column",
        default="effect_name",
        help="Column containing the effect name",
    )
    parser.add_argument(
        "--mrconso-cache",
        default=repo_path("outputs", "cache", "mrconso_cache.pkl.gz"),
        help="Path to cached MRCONSO synonym index",
    )
    parser.add_argument(
        "--mrconso",
        default=default_mrconso_path(),
        help="Optional MRCONSO.RRF path for MedDRA parent fallback suggestions",
    )
    parser.add_argument(
        "--mrrel",
        default=default_mrrel_path(),
        help="Optional MRREL.RRF path for MedDRA parent fallback suggestions",
    )
    parser.add_argument(
        "--meddra-map",
        default=repo_path("data", "reference", "mappings", "MedDRA - SNOMED Map.csv"),
        help="Path to MedDRA -> SNOMED map CSV",
    )
    parser.add_argument(
        "--snomed-map",
        default=repo_path("data", "reference", "mappings", "SNOMED - MedDRA Map.csv"),
        help="Path to SNOMED -> MedDRA map CSV",
    )
    parser.add_argument(
        "--ohdsi-concept",
        default=repo_path("data", "reference", "ohdsi", "CONCEPT.csv"),
        help="Path to OHDSI CONCEPT.csv",
    )
    parser.add_argument(
        "--ohdsi-relationship",
        default=repo_path("data", "reference", "ohdsi", "CONCEPT_RELATIONSHIP.csv"),
        help="Path to OHDSI CONCEPT_RELATIONSHIP.csv",
    )
    parser.add_argument(
        "--ohdsi-map-cache",
        default=repo_path("outputs", "cache", "ohdsi_meddra_snomed_map.pkl.gz"),
        help="Cache path for OHDSI MedDRA/SNOMED relationship index",
    )
    parser.add_argument(
        "--snapshot-root",
        default=default_snomed_snapshot_root(),
        help="SNOMED CT RF2 Snapshot root directory for candidate generation",
    )
    parser.add_argument(
        "--concept-synonym",
        default=repo_path("data", "reference", "ohdsi", "CONCEPT_SYNONYM.csv"),
        help="Path to OHDSI CONCEPT_SYNONYM.csv",
    )
    parser.add_argument(
        "--candidate-cache",
        default=repo_path("outputs", "cache", "snomed_suggestion_candidates.pkl.gz"),
        help="Cache path for SNOMED suggestion candidate index",
    )
    parser.add_argument(
        "--mdr-parent-cache-dir",
        default=repo_path("outputs", "cache"),
        help="Directory for cached MedDRA parent indexes",
    )
    parser.add_argument(
        "--mdr-parent-min-score",
        type=float,
        default=0.75,
        help="Minimum score required to retain a MedDRA parent fallback suggestion",
    )
    parser.add_argument(
        "--snomed-broader-min-score",
        type=float,
        default=DEFAULT_SNOMED_BROADER_MIN_SCORE,
        help="Minimum score required to retain a broader SNOMED concept for an otherwise unmapped term.",
    )
    parser.add_argument(
        "--snomed-broader-candidate-limit",
        type=int,
        default=DEFAULT_SNOMED_BROADER_CANDIDATE_LIMIT,
        help="Number of lexical SNOMED candidates to inspect when choosing a broader concept fallback.",
    )
    parser.add_argument(
        "--local-umls-search-url",
        default=DEFAULT_LOCAL_UMLS_SEARCH_URL,
        help="Local UMLS search endpoint used as an additional direct SNOMED mapping source.",
    )
    parser.add_argument(
        "--local-umls-search-limit",
        type=int,
        default=DEFAULT_LOCAL_UMLS_SEARCH_LIMIT,
        help="Maximum number of local UMLS search results to inspect per effect term.",
    )
    parser.add_argument(
        "--local-umls-search-timeout",
        type=float,
        default=2.0,
        help="Timeout in seconds for local UMLS search requests.",
    )
    parser.add_argument(
        "--pubmedbert-python",
        default=str(default_pubmedbert_python_path()),
        help="Optional Python executable with transformers/torch available for PubMedBERT/SapBERT fallback scoring.",
    )
    parser.add_argument(
        "--pubmedbert-model",
        default=str(default_pubmedbert_model_path()),
        help="Optional local PubMedBERT-family model directory used to rerank unmatched SNOMED candidates.",
    )
    parser.add_argument(
        "--pubmedbert-threshold",
        type=float,
        default=DEFAULT_PUBMEDBERT_THRESHOLD,
        help="Minimum combined semantic+lexical score required to retain a PubMedBERT disambiguation winner.",
    )
    parser.add_argument(
        "--pubmedbert-candidate-limit",
        type=int,
        default=64,
        help="Number of lexical shortlist candidates to rerank per unmatched term with PubMedBERT.",
    )
    parser.add_argument(
        "--in-delimiter",
        default=",",
        help="Input delimiter. Use '\\t' for TSV input.",
    )
    parser.add_argument(
        "--out-delimiter",
        default=",",
        help="Output delimiter. Use '\\t' for TSV output.",
    )
    return parser.parse_args()


def load_snomed_metadata(snomed_by_cui, concept_metadata_by_code):
    tty_rank = {
        "PT": 0,
        "FN": 1,
    }
    name_by_code = {}
    lexical_forms_by_code = {}
    allowed_snomed_codes = {
        code
        for code, metadata in concept_metadata_by_code.items()
        if (metadata.get("standard_concept") or "").strip() == "S"
        and not (metadata.get("invalid_reason") or "").strip()
    }
    for entries in snomed_by_cui.values():
        for entry in entries:
            code = (entry.get("code") or "").strip()
            name = (entry.get("str") or "").strip()
            tty = (entry.get("tty") or "").strip()
            if not code or not name or code not in allowed_snomed_codes:
                continue
            lexical_forms_by_code.setdefault(code, {})[name] = "synonym"
            current = name_by_code.get(code)
            candidate_rank = (tty_rank.get(tty, 2), len(name), name)
            if current is None or candidate_rank < current[1]:
                name_by_code[code] = (name, candidate_rank)

    for code, metadata in concept_metadata_by_code.items():
        if code not in allowed_snomed_codes:
            continue
        concept_name = (metadata.get("concept_name") or "").strip()
        if concept_name:
            name_by_code[code] = (concept_name, (-1, len(concept_name), concept_name))
            lexical_forms_by_code.setdefault(code, {})[concept_name] = "preferred"
    return (
        {code: value[0] for code, value in name_by_code.items()},
        {
            code: tuple(sorted(form_map.items()))
            for code, form_map in lexical_forms_by_code.items()
        },
        allowed_snomed_codes,
    )


def canonical_standard_snomed_code(code, known_snomed_codes, standard_replacement_by_code=None):
    code = (code or "").strip()
    if not code:
        return ""
    if code in known_snomed_codes:
        return code
    replacement = (standard_replacement_by_code or {}).get(code, "").strip()
    if replacement in known_snomed_codes:
        return replacement
    return ""


def format_code_names(codes, name_by_code):
    if not codes:
        return ""
    ordered = sorted(codes, key=lambda code: (len(code), code))
    return ", ".join(name_by_code.get(code, code) for code in ordered)


def unique_codes(value):
    return {
        part.strip()
        for part in (value or "").split(",")
        if part.strip()
    }


def union_codes(*groups):
    combined = set()
    for group in groups:
        combined.update(group or ())
    return combined


def output_fieldnames(existing_fieldnames):
    fieldnames = list(existing_fieldnames or [])
    for column_name in NEW_COLUMNS:
        if column_name not in fieldnames:
            fieldnames.append(column_name)
    return fieldnames


def manual_meddra_parent_fallback(effect_code, effect_name):
    code = str(effect_code or "").strip()
    fallback = MANUAL_MDR_PARENT_FALLBACKS.get(code)
    if fallback:
        return dict(fallback)
    return dict(MANUAL_MDR_PARENT_FALLBACKS_BY_TERM.get(norm_text(effect_name), {})) or None


def manual_direct_meddra_map_alias(effect_code, effect_name):
    code = str(effect_code or "").strip()
    alias = MANUAL_DIRECT_MEDDRA_MAP_ALIASES.get(code)
    if alias:
        return dict(alias)
    return dict(MANUAL_DIRECT_MEDDRA_MAP_ALIASES_BY_TERM.get(norm_text(effect_name), {})) or None


def manual_preferred_snomed_override(effect_code, effect_name):
    code = str(effect_code or "").strip()
    if code in MANUAL_PREFERRED_SNOMED_OVERRIDES:
        return MANUAL_PREFERRED_SNOMED_OVERRIDES[code]
    return MANUAL_PREFERRED_SNOMED_OVERRIDES_BY_TERM.get(norm_text(effect_name), "")


def lookup_map_backed_codes(
    mdr_code,
    effect_name,
    mdr_to_snomed_meddra_map,
    mdr_to_snomed_snomed_map,
    mdr_to_snomed_ohdsi,
):
    meddra_map_codes = set(mdr_to_snomed_meddra_map.get(mdr_code, set()))
    snomed_map_codes = set(mdr_to_snomed_snomed_map.get(mdr_code, set()))
    ohdsi_relationship_codes = mdr_to_snomed_ohdsi.get(
        mdr_code, empty_ohdsi_relationship_sets()
    )
    if meddra_map_codes or snomed_map_codes or union_ohdsi_codes(ohdsi_relationship_codes):
        return meddra_map_codes, snomed_map_codes, ohdsi_relationship_codes, None

    alias = manual_direct_meddra_map_alias(mdr_code, effect_name)
    if alias:
        alias_code = alias["code"]
        meddra_map_codes = set(mdr_to_snomed_meddra_map.get(alias_code, set()))
        snomed_map_codes = set(mdr_to_snomed_snomed_map.get(alias_code, set()))
        ohdsi_relationship_codes = mdr_to_snomed_ohdsi.get(
            alias_code, empty_ohdsi_relationship_sets()
        )
        if meddra_map_codes or snomed_map_codes or union_ohdsi_codes(ohdsi_relationship_codes):
            return meddra_map_codes, snomed_map_codes, ohdsi_relationship_codes, None

    fallback = manual_meddra_parent_fallback(mdr_code, effect_name)
    if not fallback:
        return meddra_map_codes, snomed_map_codes, ohdsi_relationship_codes, None

    parent_code = fallback["parent_code"]
    meddra_map_codes = set(mdr_to_snomed_meddra_map.get(parent_code, set()))
    snomed_map_codes = set(mdr_to_snomed_snomed_map.get(parent_code, set()))
    ohdsi_relationship_codes = mdr_to_snomed_ohdsi.get(
        parent_code, empty_ohdsi_relationship_sets()
    )
    if not (meddra_map_codes or snomed_map_codes or union_ohdsi_codes(ohdsi_relationship_codes)):
        return set(), set(), empty_ohdsi_relationship_sets(), None
    return meddra_map_codes, snomed_map_codes, ohdsi_relationship_codes, fallback


def existing_mdr_parent_suggestion(row):
    code = (row.get(MDR_PARENT_CODE_COLUMN) or "").strip()
    if not code:
        return None
    return {
        "code": code,
        "name": (row.get(MDR_PARENT_STRING_COLUMN) or "").strip(),
        "confidence": (row.get(MDR_PARENT_CONFIDENCE_COLUMN) or "").strip(),
        "reason": (row.get(MDR_PARENT_REASON_COLUMN) or "").strip(),
        "parent_code": (row.get(MDR_PARENT_PARENT_CODE_COLUMN) or "").strip(),
        "parent_term": (row.get(MDR_PARENT_PARENT_TERM_COLUMN) or "").strip(),
        "parent_tty": (row.get(MDR_PARENT_PARENT_TTY_COLUMN) or "").strip(),
        "source": "mdr_parent",
    }


def derived_text_lookup_cache_path(mrconso_cache_path):
    cache_path = Path(mrconso_cache_path)
    cache_name = cache_path.name
    if cache_name.endswith(".pkl.gz"):
        cache_name = cache_name[: -len(".pkl.gz")]
    else:
        cache_name = cache_path.stem
    return str(cache_path.with_name(f"{cache_name}_text_lookups_v{TEXT_LOOKUP_CACHE_VERSION}.pkl.gz"))


def load_mrconso_cache_sections(cache_path):
    with gzip.open(cache_path, "rb") as f:
        index = pickle.load(f)
    term_to_cuis = index.get("term_to_cuis", {})
    snomed_by_cui = index.get("snomed_by_cui", {})
    mdr_by_cui = index.get("mdr_by_cui", {})
    if not term_to_cuis or not snomed_by_cui:
        raise SystemExit("term_to_cuis/snomed_by_cui not found in cache")
    return term_to_cuis, snomed_by_cui, mdr_by_cui


def load_mdr_sense_snomed_codes(snomed_by_cui, mdr_by_cui, known_snomed_codes):
    if not mdr_by_cui or not snomed_by_cui:
        return {}

    codes_by_mdr_code = {}
    for cui, mdr_entries in mdr_by_cui.items():
        snomed_codes = {
            entry.get("code")
            for entry in snomed_by_cui.get(cui, [])
            if entry.get("code") in known_snomed_codes
        }
        if not snomed_codes:
            continue
        for mdr_entry in mdr_entries:
            mdr_code = (mdr_entry.get("code") or "").strip()
            if not mdr_code:
                continue
            codes_by_mdr_code.setdefault(mdr_code, set()).update(snomed_codes)
    return codes_by_mdr_code


def retained_pubmedbert_codes(preferred_codes, direct_match_codes, semantic_match, threshold):
    if not semantic_match:
        return set()
    candidate_code = (semantic_match.get("code") or "").strip()
    try:
        score = float(semantic_match.get("combined_score") or 0.0)
    except (TypeError, ValueError):
        score = 0.0
    if not candidate_code or score < threshold:
        return set()
    preferred_codes = set(preferred_codes or ())
    direct_match_codes = set(direct_match_codes or ())
    if len(preferred_codes) <= 1:
        return set()
    if candidate_code not in preferred_codes:
        return set()
    if candidate_code not in direct_match_codes:
        return set()
    return {candidate_code}


def build_lexical_lookup(index):
    lexical_index = {}
    for term, values in index.items():
        lexical_term = lexical_lookup_key(term)
        if not lexical_term:
            continue
        lexical_index.setdefault(lexical_term, set()).update(values)
    return lexical_index


def build_token_set_lookup(index):
    token_set_index = {}
    for term, values in index.items():
        token_set_term = lexical_token_set_key(term)
        if not token_set_term:
            continue
        token_set_index.setdefault(token_set_term, set()).update(values)
    return token_set_index


def load_text_lookup_indexes_cached(
    cache_path,
    dependency_paths,
    term_to_cuis,
    snomed_by_cui,
    known_snomed_codes,
):
    payload = load_or_build_gzip_pickle(
        cache_path,
        dependency_paths,
        lambda: {
            "snomed_string_codes": build_snomed_string_codes(
                term_to_cuis,
                snomed_by_cui,
                known_snomed_codes,
            ),
            "lexical_term_to_cuis": build_lexical_lookup(term_to_cuis),
            "token_set_term_to_cuis": build_token_set_lookup(term_to_cuis),
        },
    )
    snomed_string_codes = payload["snomed_string_codes"]
    return (
        snomed_string_codes,
        payload["lexical_term_to_cuis"],
        build_lexical_lookup(snomed_string_codes),
        payload["token_set_term_to_cuis"],
        build_token_set_lookup(snomed_string_codes),
    )


def lookup_variant_terms(effect_name):
    lower = effect_name.lower().strip()
    variants = set()

    if lower.endswith(" increased"):
        variants.add(effect_name[: -len(" increased")] + " above reference range")
    if lower.endswith(" decreased"):
        variants.add(effect_name[: -len(" decreased")] + " below reference range")
    if lower.endswith(" abnormal"):
        base = effect_name[: -len(" abnormal")]
        variants.add("Abnormal " + base)
    if lower.endswith(" test positive"):
        base = effect_name[: -len(" test positive")]
        variants.add(base + " positive")
        variants.add("Positive " + base)
    if lower.endswith(" test negative"):
        base = effect_name[: -len(" test negative")]
        variants.add(base + " negative")
        variants.add("Negative " + base)

    return [variant for variant in variants if variant and variant != effect_name]


def collect_codes_for_term(
    effect_name,
    norm_effect_name,
    lexical_effect_name,
    token_set_effect_name,
    known_snomed_codes,
    snomed_string_codes,
    lexical_snomed_string_codes,
    token_set_snomed_string_codes,
    term_to_cuis,
    lexical_term_to_cuis,
    token_set_term_to_cuis,
    snomed_by_cui,
):
    string_codes = {
        code
        for code in snomed_string_codes.get(norm_effect_name, set())
        if code in known_snomed_codes
    }
    cui_codes = set()
    for cui in term_to_cuis.get(norm_effect_name, set()):
        for snomed_entry in snomed_by_cui.get(cui, []):
            code = snomed_entry.get("code")
            if code and code in known_snomed_codes:
                cui_codes.add(code)

    if not string_codes and lexical_effect_name:
        string_codes = {
            code
            for code in lexical_snomed_string_codes.get(lexical_effect_name, set())
            if code in known_snomed_codes
        }
    if not cui_codes and lexical_effect_name:
        for cui in lexical_term_to_cuis.get(lexical_effect_name, set()):
            for snomed_entry in snomed_by_cui.get(cui, []):
                code = snomed_entry.get("code")
                if code and code in known_snomed_codes:
                    cui_codes.add(code)

    if not string_codes and token_set_effect_name:
        string_codes = {
            code
            for code in token_set_snomed_string_codes.get(token_set_effect_name, set())
            if code in known_snomed_codes
        }
    if not cui_codes and token_set_effect_name:
        for cui in token_set_term_to_cuis.get(token_set_effect_name, set()):
            for snomed_entry in snomed_by_cui.get(cui, []):
                code = snomed_entry.get("code")
                if code and code in known_snomed_codes:
                    cui_codes.add(code)

    if not string_codes and not cui_codes:
        for variant in lookup_variant_terms(effect_name):
            variant_norm = norm_text(variant)
            variant_lexical = lexical_lookup_key(variant)
            variant_token_set = lexical_token_set_key(variant)
            variant_string_codes = {
                code
                for code in snomed_string_codes.get(variant_norm, set())
                if code in known_snomed_codes
            }
            variant_cui_codes = set()
            for cui in term_to_cuis.get(variant_norm, set()):
                for snomed_entry in snomed_by_cui.get(cui, []):
                    code = snomed_entry.get("code")
                    if code and code in known_snomed_codes:
                        variant_cui_codes.add(code)
            if not variant_string_codes and variant_lexical:
                variant_string_codes = {
                    code
                    for code in lexical_snomed_string_codes.get(variant_lexical, set())
                    if code in known_snomed_codes
                }
            if not variant_cui_codes and variant_lexical:
                for cui in lexical_term_to_cuis.get(variant_lexical, set()):
                    for snomed_entry in snomed_by_cui.get(cui, []):
                        code = snomed_entry.get("code")
                        if code and code in known_snomed_codes:
                            variant_cui_codes.add(code)
            if not variant_string_codes and variant_token_set:
                variant_string_codes = {
                    code
                    for code in token_set_snomed_string_codes.get(variant_token_set, set())
                    if code in known_snomed_codes
                }
            if not variant_cui_codes and variant_token_set:
                for cui in token_set_term_to_cuis.get(variant_token_set, set()):
                    for snomed_entry in snomed_by_cui.get(cui, []):
                        code = snomed_entry.get("code")
                        if code and code in known_snomed_codes:
                            variant_cui_codes.add(code)
            if variant_string_codes or variant_cui_codes:
                return variant_string_codes, variant_cui_codes

    return string_codes, cui_codes


def preferred_source_name(method_codes):
    priorities = [
        ("cui", "UMLS CUI synonymy"),
        ("string", "String match"),
        ("meddra_map", "MedDRA->SNOMED map"),
        ("snomed_map", "SNOMED->MedDRA map"),
        ("umls_api", "Local UMLS search"),
        ("snomed_broader", "SNOMED broader concept fallback"),
        ("ohdsi", "OHDSI"),
        ("pubmedbert", "PubMedBERT semantic similarity"),
    ]
    for method_key, label in priorities:
        if method_codes.get(method_key):
            return method_key, label
    return None, ""


def mapping_confidence(preferred_codes, method_codes, keep_mdr_parent_suggestion, mdr_parent_suggestion):
    if preferred_codes:
        primary_method, primary_label = preferred_source_name(method_codes)
        base_scores = {
            "meddra_map": 0.93,
            "snomed_map": 0.90,
            "ohdsi": 0.84,
            "cui": 0.86,
            "string": 0.68,
            "umls_api": 0.70,
            "snomed_broader": 0.58,
            "pubmedbert": 0.62,
        }
        score = base_scores.get(primary_method, 0.60)
        supporting_labels = []
        for method_key, label in [
            ("cui", "UMLS CUI synonymy"),
            ("string", "String match"),
            ("meddra_map", "MedDRA->SNOMED map"),
            ("snomed_map", "SNOMED->MedDRA map"),
            ("ohdsi", "OHDSI"),
            ("umls_api", "Local UMLS search"),
            ("snomed_broader", "SNOMED broader concept fallback"),
            ("pubmedbert", "PubMedBERT semantic similarity"),
        ]:
            if preferred_codes & set(method_codes.get(method_key, set())):
                supporting_labels.append(label)
        support_count = len(set(supporting_labels))
        score += min(max(support_count - 1, 0) * 0.03, 0.09)
        if len(preferred_codes) == 1:
            score += 0.03
        else:
            score -= 0.12
        if primary_method == "string" and support_count == 1:
            score -= 0.04
        score = max(0.0, min(score, 0.99))
        if score >= 0.85:
            label = "high"
        elif score >= 0.65:
            label = "medium"
        else:
            label = "low"
        basis = primary_label
        if support_count > 1:
            basis += f" with {support_count} supporting source signals"
        if len(preferred_codes) > 1:
            basis += "; multiple preferred codes retained"
        else:
            basis += "; single preferred code retained"
        return label, f"{score:.2f}", basis

    if keep_mdr_parent_suggestion and mdr_parent_suggestion:
        label = (mdr_parent_suggestion.get("confidence") or "low").strip() or "low"
        score_map = {
            "high": 0.68,
            "medium": 0.50,
            "low": 0.32,
        }
        score = score_map.get(label, 0.32)
        basis = "MedDRA parent fallback suggestion"
        reason = (mdr_parent_suggestion.get("reason") or "").strip()
        if reason:
            basis += f" ({reason})"
        return label, f"{score:.2f}", basis

    return "none", "0.00", "No retained MedDRA-SNOMED mapping"


def local_umls_codes_for_effect_name(
    effect_name,
    known_snomed_codes,
    name_by_code,
    concept_metadata_by_code,
    standard_replacement_by_code,
    search_url,
    limit,
    timeout_seconds,
):
    umls_api_codes = set()
    umls_api_candidate_names = {}
    for umls_api_candidate in local_umls_top_snomed_candidates(
        effect_name,
        search_url=search_url,
        limit=limit,
        timeout_seconds=timeout_seconds,
        max_candidates=limit,
        require_name_match=True,
    ):
        candidate_code = canonical_standard_snomed_code(
            umls_api_candidate.get("code"),
            known_snomed_codes,
            standard_replacement_by_code,
        )
        candidate_name = (umls_api_candidate.get("name") or "").strip()
        metadata = concept_metadata_by_code.get(candidate_code) or {}
        concept_class = (metadata.get("concept_class_id") or "").strip()
        if (
            candidate_code
            and candidate_code in known_snomed_codes
            and not is_non_clinical_artifact_concept(metadata)
            and not (metadata.get("invalid_reason") or "").strip()
            and (metadata.get("standard_concept") or "").strip() == "S"
            and concept_class in LOCAL_UMLS_ALLOWED_SNOMED_CLASSES
        ):
            umls_api_codes.add(candidate_code)
            if candidate_name:
                umls_api_candidate_names[candidate_code] = candidate_name
    for candidate_code, candidate_name in umls_api_candidate_names.items():
        name_by_code.setdefault(candidate_code, candidate_name)
    return umls_api_codes


def main():
    args = parse_args()
    if not args.snapshot_root:
        raise SystemExit("SNOMED snapshot root is required; no candidate-generation fallback is allowed.")
    requirements = [
        {
            "path": args.in_path,
            "label": "Base nSIDES drug/effect CSV",
            "source_key": "derived_nsides_pairs",
            "flag": "--in",
            "note": "Build the upstream nSIDES table before running this mapping step.",
        },
        {
            "path": args.mrconso_cache,
            "label": "Cached MRCONSO synonym index",
            "source_key": "umls_mrconso",
            "flag": "--mrconso-cache",
            "note": "This cache is expected under outputs/cache/ for the current workspace.",
        },
        {
            "path": args.meddra_map,
            "label": "MedDRA -> SNOMED map CSV",
            "source_key": "meddra_snomed_map",
            "flag": "--meddra-map",
        },
        {
            "path": args.snomed_map,
            "label": "SNOMED -> MedDRA map CSV",
            "source_key": "snomed_meddra_map",
            "flag": "--snomed-map",
        },
        {"path": args.ohdsi_concept, "label": "OHDSI CONCEPT.csv", "source_key": "ohdsi_vocab", "flag": "--ohdsi-concept"},
        {
            "path": args.ohdsi_relationship,
            "label": "OHDSI CONCEPT_RELATIONSHIP.csv",
            "source_key": "ohdsi_vocab",
            "flag": "--ohdsi-relationship",
        },
    ]
    if args.snapshot_root:
        requirements.extend(
            [
                {
                    "path": args.concept_synonym,
                    "label": "OHDSI CONCEPT_SYNONYM.csv",
                    "source_key": "ohdsi_vocab",
                    "flag": "--concept-synonym",
                },
                {"path": args.mrconso, "label": "UMLS MRCONSO.RRF", "source_key": "umls_mrconso", "flag": "--mrconso"},
                {"path": args.mrrel, "label": "UMLS MRREL.RRF", "source_key": "umls_mrrel", "flag": "--mrrel"},
            ]
        )
    require_sources("scripts/map_drug_effect_pairs_snomed.py", requirements)
    in_delimiter = args.in_delimiter.encode("utf-8").decode("unicode_escape")
    out_delimiter = args.out_delimiter.encode("utf-8").decode("unicode_escape")

    concept_metadata_by_code = load_snomed_concept_metadata(args.ohdsi_concept)
    term_to_cuis, snomed_by_cui, mdr_by_cui = load_mrconso_cache_sections(args.mrconso_cache)
    allowed_snomed_codes = {
        code
        for code, metadata in concept_metadata_by_code.items()
        if (metadata.get("standard_concept") or "").strip() == "S"
        and not (metadata.get("invalid_reason") or "").strip()
    }
    standard_replacement_by_code = load_snomed_standard_replacement_map(
        args.ohdsi_concept,
        args.ohdsi_relationship,
        concept_metadata_by_code,
    )
    snomed_by_cui = normalize_snomed_by_cui_entries(
        snomed_by_cui,
        allowed_snomed_codes,
        standard_replacement_by_code,
    )
    name_by_code, lexical_forms_by_code, known_snomed_codes = load_snomed_metadata(
        snomed_by_cui,
        concept_metadata_by_code,
    )
    mdr_sense_snomed_codes = load_mdr_sense_snomed_codes(
        snomed_by_cui,
        mdr_by_cui,
        known_snomed_codes,
    )
    mdr_to_snomed_meddra_map = load_mdr_to_snomed_from_meddra_map(args.meddra_map)
    mdr_to_snomed_snomed_map = load_mdr_to_snomed_from_snomed_map(args.snomed_map)
    mdr_to_snomed_ohdsi = load_mdr_to_snomed_from_ohdsi_cached(
        args.ohdsi_concept,
        args.ohdsi_relationship,
        args.ohdsi_map_cache,
    )
    (
        snomed_string_codes,
        lexical_term_to_cuis,
        lexical_snomed_string_codes,
        token_set_term_to_cuis,
        token_set_snomed_string_codes,
    ) = load_text_lookup_indexes_cached(
        derived_text_lookup_cache_path(args.mrconso_cache),
        [args.mrconso_cache, args.ohdsi_concept, args.ohdsi_relationship],
        term_to_cuis,
        snomed_by_cui,
        known_snomed_codes,
    )
    semantic_enabled = pubmedbert_available(args.pubmedbert_python, args.pubmedbert_model)

    with open(args.in_path, "r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f, delimiter=in_delimiter)
        rows = list(reader)
        fieldnames = output_fieldnames(reader.fieldnames)

    effect_term_cache = {}
    for effect_name in sorted({(row.get(args.effect_name_column) or "").strip() for row in rows}):
        norm_effect_name = norm_text(effect_name)
        lexical_effect_name = lexical_lookup_key(effect_name)
        token_set_effect_name = lexical_token_set_key(effect_name)
        string_codes, cui_codes = collect_codes_for_term(
            effect_name,
            norm_effect_name,
            lexical_effect_name,
            token_set_effect_name,
            known_snomed_codes,
            snomed_string_codes,
            lexical_snomed_string_codes,
            token_set_snomed_string_codes,
            term_to_cuis,
            lexical_term_to_cuis,
            token_set_term_to_cuis,
            snomed_by_cui,
        )
        umls_api_codes = set()
        if not string_codes and not cui_codes:
            umls_api_codes = local_umls_codes_for_effect_name(
                effect_name,
                known_snomed_codes=known_snomed_codes,
                name_by_code=name_by_code,
                concept_metadata_by_code=concept_metadata_by_code,
                standard_replacement_by_code=standard_replacement_by_code,
                search_url=args.local_umls_search_url,
                limit=args.local_umls_search_limit,
                timeout_seconds=args.local_umls_search_timeout,
            )
        effect_term_cache[effect_name] = {
            "string_codes": frozenset(string_codes),
            "cui_codes": frozenset(cui_codes),
            "umls_api_codes": frozenset(umls_api_codes),
        }

    prepared_rows = []
    for row_index, row in enumerate(rows):
        mdr_code = (row.get(args.meddra_code_column) or "").strip()
        effect_name = (row.get(args.effect_name_column) or "").strip()
        base_term_data = effect_term_cache.get(effect_name, {})
        string_codes = set(base_term_data.get("string_codes", ()))
        cui_codes = set(base_term_data.get("cui_codes", ()))
        umls_api_codes = set(base_term_data.get("umls_api_codes", ()))
        mdr_sense_codes = set(mdr_sense_snomed_codes.get(mdr_code, set()))
        if mdr_sense_codes:
            string_overlap = string_codes & mdr_sense_codes
            if string_overlap:
                string_codes = string_overlap
            cui_overlap = cui_codes & mdr_sense_codes
            if cui_overlap:
                cui_codes = cui_overlap
            umls_api_overlap = umls_api_codes & mdr_sense_codes
            if umls_api_overlap:
                umls_api_codes = umls_api_overlap

        (
            meddra_map_codes,
            snomed_map_codes,
            ohdsi_relationship_codes,
            _manual_parent_fallback,
        ) = lookup_map_backed_codes(
            mdr_code,
            effect_name,
            mdr_to_snomed_meddra_map,
            mdr_to_snomed_snomed_map,
            mdr_to_snomed_ohdsi,
        )
        ohdsi_codes = union_ohdsi_codes(ohdsi_relationship_codes)
        direct_match_codes = union_codes(
            string_codes,
            cui_codes,
            meddra_map_codes,
            snomed_map_codes,
            ohdsi_codes,
            umls_api_codes,
        )
        fallback_only = not direct_match_codes
        method_codes = {
            "string": string_codes,
            "cui": cui_codes,
            "meddra_map": meddra_map_codes,
            "snomed_map": snomed_map_codes,
            "ohdsi": ohdsi_codes,
            "umls_api": umls_api_codes,
            "snomed_broader": set(),
            "pubmedbert": set(),
        }
        preferred_codes = preferred_mapping_codes(
            effect_name,
            method_codes,
            lexical_forms_by_code,
            concept_metadata_by_code,
        )
        manual_preferred_code = manual_preferred_snomed_override(mdr_code, effect_name)
        if manual_preferred_code and manual_preferred_code in preferred_codes:
            preferred_codes = {manual_preferred_code}

        prepared_row = {
            "row": row,
            "mdr_code": mdr_code,
            "effect_name": effect_name,
            "string_codes": string_codes,
            "cui_codes": cui_codes,
            "meddra_map_codes": meddra_map_codes,
            "snomed_map_codes": snomed_map_codes,
            "ohdsi_codes": ohdsi_codes,
            "umls_api_codes": umls_api_codes,
            "direct_match_codes": direct_match_codes,
            "pubmedbert_codes": set(),
            "preferred_codes": preferred_codes,
            "method_codes": method_codes,
            "existing_mdr_parent_suggestion": existing_mdr_parent_suggestion(row),
            "fallback_only": fallback_only,
        }
        prepared_rows.append(prepared_row)

    needs_semantic_candidates = semantic_enabled and any(
        prepared["effect_name"] and len(prepared["preferred_codes"]) > 1
        for prepared in prepared_rows
    )
    hierarchy_target_codes = {
        prepared["mdr_code"]
        for prepared in prepared_rows
        if prepared["fallback_only"] and not prepared["preferred_codes"] and prepared["mdr_code"]
    }
    broader_effect_names = sorted(
        {
            prepared["effect_name"]
            for prepared in prepared_rows
            if prepared["fallback_only"] and not prepared["preferred_codes"] and prepared["effect_name"]
        }
    )
    needs_snomed_broader = bool(args.snapshot_root and broader_effect_names)
    needs_mdr_parent_index = bool(
        args.snapshot_root and args.mrconso and args.mrrel and hierarchy_target_codes
    )

    concepts = {}
    candidate_idf = {}
    candidate_by_token = {}
    concepts_by_code = {}
    semantic_concepts = {}
    semantic_idf = {}
    semantic_by_token = {}
    if args.snapshot_root and (needs_semantic_candidates or needs_mdr_parent_index or needs_snomed_broader):
        concepts, candidate_idf, candidate_by_token = load_snomed_candidates_cached(
            args.snapshot_root,
            args.ohdsi_concept,
            args.concept_synonym,
            args.mrconso,
            args.candidate_cache,
        )
        concepts_by_code = build_concepts_by_code(concepts)
    if needs_semantic_candidates:
        if concepts:
            semantic_concepts, semantic_idf, semantic_by_token = (
                concepts,
                candidate_idf,
                candidate_by_token,
            )
        else:
            semantic_concepts, semantic_idf, semantic_by_token = load_snomed_candidates_cached(
                "",
                args.ohdsi_concept,
                args.concept_synonym,
                args.mrconso if Path(args.mrconso).exists() else "",
                args.candidate_cache,
            )

    def cached_dependency_fallback(*paths):
        return [path for path in paths if path and Path(path).exists()]

    def safe_candidate_dependencies():
        try:
            return candidate_cache_dependencies(
                args.snapshot_root,
                args.ohdsi_concept,
                args.concept_synonym,
                args.mrconso,
            )
        except (FileNotFoundError, SystemExit):
            return cached_dependency_fallback(args.mrconso)

    mdr_parent_index = {}
    if needs_mdr_parent_index:
        mdr_parent_index = load_meddra_parent_index_cached(
            args.mrconso,
            args.mrrel,
            hierarchy_target_codes,
            concepts_by_code,
            args.mdr_parent_cache_dir,
            safe_candidate_dependencies(),
        )

    broader_candidates_by_effect = {}
    broader_target_codes = set()
    if needs_snomed_broader:
        for effect_name in broader_effect_names:
            candidates = collect_term_candidates(
                effect_name,
                concepts,
                candidate_idf,
                candidate_by_token,
                mode="best_effort",
                limit=args.snomed_broader_candidate_limit,
            )
            shortlisted = [
                {
                    "code": candidate["code"],
                    "name": candidate["name"],
                    "lexical_score": candidate["lexical_score"],
                }
                for candidate in candidates[: args.snomed_broader_candidate_limit]
            ]
            if shortlisted:
                broader_candidates_by_effect[effect_name] = shortlisted
                broader_target_codes.update(candidate["code"] for candidate in shortlisted)

    snomed_parent_index = {}
    if broader_target_codes:
        snomed_parent_index = load_snomed_parent_index_cached(
            args.snapshot_root,
            broader_target_codes,
            concepts_by_code,
            args.mdr_parent_cache_dir,
            safe_candidate_dependencies(),
        )

    semantic_specs = []
    semantic_candidates_by_effect = {}
    if needs_semantic_candidates:
        for row_index, prepared in enumerate(prepared_rows):
            effect_name = prepared["effect_name"]
            if not effect_name or len(prepared["preferred_codes"]) <= 1:
                continue
            candidates = semantic_candidates_by_effect.get(effect_name)
            if candidates is None:
                candidates = collect_term_candidates(
                    effect_name,
                    semantic_concepts,
                    semantic_idf,
                    semantic_by_token,
                    mode="best_effort",
                    limit=args.pubmedbert_candidate_limit,
                )
                semantic_candidates_by_effect[effect_name] = [
                    {
                        "code": candidate["code"],
                        "name": candidate["name"],
                        "lexical_score": candidate["lexical_score"],
                    }
                    for candidate in candidates[: args.pubmedbert_candidate_limit]
                ]
                candidates = semantic_candidates_by_effect[effect_name]
            if candidates:
                semantic_specs.append(
                    {
                        "row_index": row_index,
                        "term": effect_name,
                        "candidates": candidates,
                    }
                )

    semantic_matches_by_row = rerank_candidate_specs_with_pubmedbert(
        semantic_specs,
        args.pubmedbert_python,
        args.pubmedbert_model,
    )

    with open(args.out_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=out_delimiter)
        writer.writeheader()
        for row_index, prepared in enumerate(prepared_rows):
            row = prepared["row"]
            mdr_code = prepared["mdr_code"]
            effect_name = prepared["effect_name"]
            string_codes = prepared["string_codes"]
            cui_codes = prepared["cui_codes"]
            meddra_map_codes = prepared["meddra_map_codes"]
            snomed_map_codes = prepared["snomed_map_codes"]
            ohdsi_codes = prepared["ohdsi_codes"]
            umls_api_codes = prepared["umls_api_codes"]
            direct_match_codes = prepared["direct_match_codes"]
            method_codes = prepared["method_codes"]
            preferred_codes = set(prepared["preferred_codes"])
            existing_parent_suggestion = prepared["existing_mdr_parent_suggestion"]
            fallback_only = prepared["fallback_only"]

            semantic_match = semantic_matches_by_row.get(row_index)
            prepared["pubmedbert_codes"] = retained_pubmedbert_codes(
                preferred_codes,
                direct_match_codes,
                semantic_match,
                args.pubmedbert_threshold,
            )
            if prepared["pubmedbert_codes"]:
                method_codes["pubmedbert"] = set(prepared["pubmedbert_codes"])
                preferred_codes = set(prepared["pubmedbert_codes"])

            pubmedbert_codes = set(prepared["pubmedbert_codes"])
            snomed_broader_suggestion = None
            keep_snomed_broader_suggestion = False
            if fallback_only and not preferred_codes and snomed_parent_index:
                snomed_broader_suggestion = suggest_from_snomed_broader(
                    effect_name,
                    broader_candidates_by_effect.get(effect_name, ()),
                    snomed_parent_index,
                    concepts_by_code,
                    candidate_idf,
                )
            keep_snomed_broader_suggestion = (
                snomed_broader_suggestion
                and snomed_broader_suggestion.get("source") == "snomed_broader"
                and float(snomed_broader_suggestion.get("score") or 0.0) >= args.snomed_broader_min_score
            )
            snomed_broader_codes = set()
            if keep_snomed_broader_suggestion:
                snomed_broader_codes = {snomed_broader_suggestion["code"]}
                method_codes["snomed_broader"] = set(snomed_broader_codes)
                preferred_codes = set(snomed_broader_codes)

            any_codes = union_codes(
                string_codes,
                cui_codes,
                meddra_map_codes,
                snomed_map_codes,
                ohdsi_codes,
                umls_api_codes,
                pubmedbert_codes,
                snomed_broader_codes,
            )
            mdr_parent_suggestion = None
            if fallback_only and not preferred_codes and mdr_parent_index and mdr_code:
                mdr_parent_suggestion = suggest_from_meddra_parents(
                    effect_name,
                    [mdr_code],
                    mdr_parent_index,
                    concepts_by_code,
                    candidate_idf,
                    row_cui_codes=cui_codes,
                    row_string_codes=string_codes,
                )
            if fallback_only and not preferred_codes and not mdr_parent_suggestion and existing_parent_suggestion:
                mdr_parent_suggestion = existing_parent_suggestion
            keep_mdr_parent_suggestion = (
                mdr_parent_suggestion
                and mdr_parent_suggestion.get("source") == "mdr_parent"
                and mdr_parent_suggestion["score"] >= args.mdr_parent_min_score
            )
            if existing_parent_suggestion and mdr_parent_suggestion == existing_parent_suggestion:
                keep_mdr_parent_suggestion = True

            row["string_codes"] = format_codes(string_codes)
            row["string_strings"] = format_code_names(string_codes, name_by_code)
            row["cui_codes"] = format_codes(cui_codes)
            row["cui_strings"] = format_code_names(cui_codes, name_by_code)
            row["meddra_map_codes"] = format_codes(meddra_map_codes)
            row["meddra_map_strings"] = format_code_names(meddra_map_codes, name_by_code)
            row["snomed_map_codes"] = format_codes(snomed_map_codes)
            row["snomed_map_strings"] = format_code_names(snomed_map_codes, name_by_code)
            row["ohdsi_codes"] = format_codes(ohdsi_codes)
            row["ohdsi_strings"] = format_code_names(ohdsi_codes, name_by_code)
            row["umls_api_codes"] = format_codes(umls_api_codes)
            row["umls_api_strings"] = format_code_names(umls_api_codes, name_by_code)
            row["pubmedbert_codes"] = format_codes(pubmedbert_codes)
            row["pubmedbert_strings"] = format_code_names(pubmedbert_codes, name_by_code)
            row[SNOMED_BROADER_CODE_COLUMN] = format_codes(snomed_broader_codes)
            row[SNOMED_BROADER_STRING_COLUMN] = format_code_names(snomed_broader_codes, name_by_code)
            row[SNOMED_BROADER_CONFIDENCE_COLUMN] = (
                snomed_broader_suggestion["confidence"] if keep_snomed_broader_suggestion else ""
            )
            row[SNOMED_BROADER_REASON_COLUMN] = (
                snomed_broader_suggestion["reason"] if keep_snomed_broader_suggestion else ""
            )
            row[SNOMED_BROADER_CHILD_CODE_COLUMN] = (
                snomed_broader_suggestion.get("child_code", "") if keep_snomed_broader_suggestion else ""
            )
            row[SNOMED_BROADER_CHILD_STRING_COLUMN] = (
                snomed_broader_suggestion.get("child_name", "") if keep_snomed_broader_suggestion else ""
            )
            row["preferred_mapping_codes"] = format_codes(preferred_codes)
            row["preferred_mapping_strings"] = format_code_names(preferred_codes, name_by_code)
            (
                row["meddra_snomed_mapping_confidence"],
                row["meddra_snomed_mapping_confidence_score"],
                row["meddra_snomed_mapping_confidence_basis"],
            ) = mapping_confidence(
                preferred_codes,
                method_codes,
                keep_mdr_parent_suggestion,
                mdr_parent_suggestion,
            )
            row["meddra_snomed_mapping_quality_rating"] = mapping_quality_rating_from_score(
                row["meddra_snomed_mapping_confidence_score"]
            )
            row[MDR_PARENT_CODE_COLUMN] = (
                mdr_parent_suggestion["code"] if keep_mdr_parent_suggestion else ""
            )
            row[MDR_PARENT_STRING_COLUMN] = (
                mdr_parent_suggestion["name"] if keep_mdr_parent_suggestion else ""
            )
            row[MDR_PARENT_CONFIDENCE_COLUMN] = (
                mdr_parent_suggestion["confidence"] if keep_mdr_parent_suggestion else ""
            )
            row[MDR_PARENT_REASON_COLUMN] = (
                mdr_parent_suggestion["reason"] if keep_mdr_parent_suggestion else ""
            )
            row[MDR_PARENT_PARENT_CODE_COLUMN] = (
                mdr_parent_suggestion.get("parent_code", "") if keep_mdr_parent_suggestion else ""
            )
            row[MDR_PARENT_PARENT_TERM_COLUMN] = (
                mdr_parent_suggestion.get("parent_term", "") if keep_mdr_parent_suggestion else ""
            )
            row[MDR_PARENT_PARENT_TTY_COLUMN] = (
                mdr_parent_suggestion.get("parent_tty", "") if keep_mdr_parent_suggestion else ""
            )
            row["any_codes"] = format_codes(any_codes)
            row["any_strings"] = format_code_names(any_codes, name_by_code)
            writer.writerow(row)

    print(f"Wrote {args.out_path} with {len(rows)} mapped rows.")


if __name__ == "__main__":
    main()
