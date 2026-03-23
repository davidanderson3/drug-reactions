#!/usr/bin/env python3
import argparse
import csv
import gzip
import pickle

from _paths import repo_path
from _source_requirements import require_sources
from snomed_combined_coverage import (
    build_snomed_string_codes,
    empty_ohdsi_relationship_sets,
    format_codes,
    load_cache,
    load_snomed_concept_metadata,
    load_mdr_to_snomed_from_meddra_map,
    load_mdr_to_snomed_from_ohdsi_cached,
    load_mdr_to_snomed_from_snomed_map,
    lexical_lookup_key,
    lexical_token_set_key,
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
    build_concepts_by_code,
    candidate_cache_dependencies,
    load_meddra_parent_index_cached,
    load_snomed_candidates_cached,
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
    "preferred_mapping_codes",
    "preferred_mapping_strings",
    "meddra_snomed_mapping_confidence",
    "meddra_snomed_mapping_confidence_score",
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
        default="/Users/andersondm2/umls-2/data/MRCONSO.RRF",
        help="Optional MRCONSO.RRF path for MedDRA parent fallback suggestions",
    )
    parser.add_argument(
        "--mrrel",
        default="/Users/andersondm2/umls-2/data/MRREL.RRF",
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
        default="",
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
        default=0.55,
        help="Minimum score required to emit a MedDRA parent fallback suggestion",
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
    snomed_codes = set()
    for entries in snomed_by_cui.values():
        for entry in entries:
            code = (entry.get("code") or "").strip()
            name = (entry.get("str") or "").strip()
            tty = (entry.get("tty") or "").strip()
            if not code or not name:
                continue
            snomed_codes.add(code)
            lexical_forms_by_code.setdefault(code, set()).add(name)
            current = name_by_code.get(code)
            candidate_rank = (tty_rank.get(tty, 2), len(name), name)
            if current is None or candidate_rank < current[1]:
                name_by_code[code] = (name, candidate_rank)

    for code, metadata in concept_metadata_by_code.items():
        concept_name = (metadata.get("concept_name") or "").strip()
        if concept_name:
            name_by_code[code] = (concept_name, (-1, len(concept_name), concept_name))
            lexical_forms_by_code.setdefault(code, set()).add(concept_name)
    return (
        {code: value[0] for code, value in name_by_code.items()},
        {code: tuple(sorted(forms)) for code, forms in lexical_forms_by_code.items()},
        snomed_codes,
    )


def format_code_names(codes, name_by_code):
    if not codes:
        return ""
    ordered = sorted(codes, key=lambda code: (len(code), code))
    return ", ".join(name_by_code.get(code, code) for code in ordered)


def output_fieldnames(existing_fieldnames):
    fieldnames = list(existing_fieldnames or [])
    for column_name in NEW_COLUMNS:
        if column_name not in fieldnames:
            fieldnames.append(column_name)
    return fieldnames


def load_mdr_sense_snomed_codes(cache_path, known_snomed_codes):
    with gzip.open(cache_path, "rb") as f:
        index = pickle.load(f)

    mdr_by_cui = index.get("mdr_by_cui", {})
    snomed_by_cui = index.get("snomed_by_cui", {})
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
        ("meddra_map", "MedDRA->SNOMED map"),
        ("snomed_map", "SNOMED->MedDRA map"),
        ("ohdsi", "OHDSI"),
        ("cui", "UMLS/String text match"),
        ("string", "UMLS/String text match"),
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
            "cui": 0.74,
            "string": 0.68,
        }
        score = base_scores.get(primary_method, 0.60)
        supporting_labels = []
        for method_key, label in [
            ("meddra_map", "MedDRA->SNOMED map"),
            ("snomed_map", "SNOMED->MedDRA map"),
            ("ohdsi", "OHDSI"),
            ("cui", "UMLS/String text match"),
            ("string", "UMLS/String text match"),
        ]:
            if preferred_codes & set(method_codes.get(method_key, set())):
                supporting_labels.append(label)
        support_count = len(set(supporting_labels))
        score += min(max(support_count - 1, 0) * 0.03, 0.09)
        if len(preferred_codes) == 1:
            score += 0.03
        else:
            score -= 0.12
        if primary_method in {"cui", "string"} and support_count == 1:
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


def main():
    args = parse_args()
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

    term_to_cuis, snomed_by_cui = load_cache(args.mrconso_cache)
    concept_metadata_by_code = load_snomed_concept_metadata(args.ohdsi_concept)
    name_by_code, lexical_forms_by_code, known_snomed_codes = load_snomed_metadata(
        snomed_by_cui,
        concept_metadata_by_code,
    )
    mdr_sense_snomed_codes = load_mdr_sense_snomed_codes(
        args.mrconso_cache,
        known_snomed_codes,
    )
    mdr_to_snomed_meddra_map = load_mdr_to_snomed_from_meddra_map(args.meddra_map)
    mdr_to_snomed_snomed_map = load_mdr_to_snomed_from_snomed_map(args.snomed_map)
    mdr_to_snomed_ohdsi = load_mdr_to_snomed_from_ohdsi_cached(
        args.ohdsi_concept,
        args.ohdsi_relationship,
        args.ohdsi_map_cache,
    )
    snomed_string_codes = build_snomed_string_codes(
        term_to_cuis,
        snomed_by_cui,
        known_snomed_codes,
    )
    lexical_term_to_cuis = build_lexical_lookup(term_to_cuis)
    lexical_snomed_string_codes = build_lexical_lookup(snomed_string_codes)
    token_set_term_to_cuis = build_token_set_lookup(term_to_cuis)
    token_set_snomed_string_codes = build_token_set_lookup(snomed_string_codes)
    concepts_by_code = {}
    idf = {}
    if args.snapshot_root:
        concepts, idf, _by_token = load_snomed_candidates_cached(
            args.snapshot_root,
            args.ohdsi_concept,
            args.concept_synonym,
            args.mrconso,
            args.candidate_cache,
        )
        concepts_by_code = build_concepts_by_code(concepts)

    with open(args.in_path, "r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f, delimiter=in_delimiter)
        rows = list(reader)
        fieldnames = output_fieldnames(reader.fieldnames)

    hierarchy_target_codes = set()
    if args.snapshot_root and args.mrconso and args.mrrel:
        for row in rows:
            mdr_code = (row.get(args.meddra_code_column) or "").strip()
            if mdr_code:
                hierarchy_target_codes.add(mdr_code)
    mdr_parent_index = {}
    if args.snapshot_root and hierarchy_target_codes:
        mdr_parent_index = load_meddra_parent_index_cached(
            args.mrconso,
            args.mrrel,
            hierarchy_target_codes,
            concepts_by_code,
            args.mdr_parent_cache_dir,
            candidate_cache_dependencies(
                args.snapshot_root,
                args.ohdsi_concept,
                args.concept_synonym,
                args.mrconso,
            ),
        )

    with open(args.out_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=out_delimiter)
        writer.writeheader()
        for row in rows:
            mdr_code = (row.get(args.meddra_code_column) or "").strip()
            effect_name = (row.get(args.effect_name_column) or "").strip()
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
            mdr_sense_codes = set(mdr_sense_snomed_codes.get(mdr_code, set()))
            if mdr_sense_codes:
                string_overlap = string_codes & mdr_sense_codes
                if string_overlap:
                    string_codes = string_overlap
                cui_overlap = cui_codes & mdr_sense_codes
                if cui_overlap:
                    cui_codes = cui_overlap

            meddra_map_codes = set(mdr_to_snomed_meddra_map.get(mdr_code, set()))
            snomed_map_codes = set(mdr_to_snomed_snomed_map.get(mdr_code, set()))
            ohdsi_relationship_codes = mdr_to_snomed_ohdsi.get(
                mdr_code, empty_ohdsi_relationship_sets()
            )
            ohdsi_codes = union_ohdsi_codes(ohdsi_relationship_codes)

            method_codes = {
                "string": string_codes,
                "cui": cui_codes,
                "meddra_map": meddra_map_codes,
                "snomed_map": snomed_map_codes,
                "ohdsi": ohdsi_codes,
            }
            preferred_codes = preferred_mapping_codes(
                effect_name,
                method_codes,
                lexical_forms_by_code,
                concept_metadata_by_code,
            )
            any_codes = set().union(
                string_codes,
                cui_codes,
                meddra_map_codes,
                snomed_map_codes,
                ohdsi_codes,
            )
            mdr_parent_suggestion = None
            if not preferred_codes and mdr_parent_index and mdr_code:
                mdr_parent_suggestion = suggest_from_meddra_parents(
                    effect_name,
                    [mdr_code],
                    mdr_parent_index,
                    concepts_by_code,
                    idf,
                    row_cui_codes=cui_codes,
                    row_string_codes=string_codes,
                )
            permissive_reason = (
                mdr_parent_suggestion
                and mdr_parent_suggestion.get("reason")
                in {
                    MDR_PARENT_REASON_CUI,
                    MDR_PARENT_REASON_STRING,
                    MDR_PARENT_REASON_CUI_AND_STRING,
                }
            )
            keep_mdr_parent_suggestion = (
                mdr_parent_suggestion
                and mdr_parent_suggestion.get("source") == "mdr_parent"
                and (
                    permissive_reason
                    or mdr_parent_suggestion.get("reason") == MDR_PARENT_REASON
                    and mdr_parent_suggestion["score"] >= args.mdr_parent_min_score
                )
            )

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
