#!/usr/bin/env python3
import argparse
import csv
import gzip
import pickle
from pathlib import Path

from _paths import default_mrconso_path, repo_path
from _source_requirements import require_sources
from map_drug_effect_pairs_snomed import (
    NEW_COLUMNS,
    manual_direct_meddra_map_alias,
    manual_meddra_parent_fallback,
    mapping_confidence,
    mapping_quality_rating_from_score,
)

CANONICAL_GLP1_OUTPUT_BASENAMES = {
    "glp1_target_faers_mapped.tsv",
    "faers_glp1_rxcui_meddra_snomed_pairs_mapped.tsv",
}


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Augment a FAERS RXCUI/MedDRA pair table with combined MedDRA->SNOMED mapping columns. "
            "This is a lower-fidelity overlay helper, not the canonical GLP-1 full mapper."
        )
    )
    parser.add_argument(
        "--input",
        default=repo_path("outputs", "tables", "faers_rxcui_meddra_snomed_pairs.tsv"),
        help="Input FAERS pair TSV",
    )
    parser.add_argument(
        "--combined",
        default=repo_path("outputs", "tables", "snomed_combined_codes.tsv"),
        help="Combined MedDRA/SNOMED mapping TSV",
    )
    parser.add_argument(
        "--mrconso-cache",
        default=repo_path("outputs", "cache", "mrconso_cache.pkl.gz"),
        help="Cached MRCONSO index for SNOMED names",
    )
    parser.add_argument(
        "--mrconso",
        default=default_mrconso_path(),
        help="MRCONSO.RRF path used to fill any SNOMED names missing from the cache",
    )
    parser.add_argument(
        "--output",
        default=repo_path("outputs", "tables", "faers_rxcui_meddra_snomed_pairs_mapped.tsv"),
        help="Output TSV path",
    )
    parser.add_argument(
        "--allow-canonical-overwrite",
        action="store_true",
        help="Allow writing canonical GLP-1 mapped outputs. Use only to bypass the overlay safety guard explicitly.",
    )
    return parser.parse_args()


def norm_text(value):
    return " ".join((value or "").strip().lower().split())


def parse_code_list(value):
    return [part.strip() for part in (value or "").split(",") if part.strip()]


def unique_codes(value):
    return set(parse_code_list(value))


def load_combined_rows(path):
    by_code = {}
    by_term = {}
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            if (row.get("type") or "").strip() != "REAC":
                continue
            term_key = norm_text(row.get("term"))
            if term_key:
                by_term.setdefault(term_key, []).append(row)
            for code in parse_code_list(row.get("meddra_codes")):
                by_code.setdefault(code, []).append(row)
    return by_code, by_term


def resolve_combined_row(effect_code, effect_name, by_code, by_term):
    candidates = by_code.get(effect_code, [])
    term_matches = by_term.get(norm_text(effect_name), [])
    if not candidates:
        return term_matches[0] if term_matches else None

    effect_name_key = norm_text(effect_name)
    for row in candidates:
        if norm_text(row.get("term")) == effect_name_key:
            return row

    if len(candidates) == 1:
        candidate = candidates[0]
        candidate_preferred = unique_codes(candidate.get("preferred_mapping_codes"))
        if term_matches:
            best_term_row = term_matches[0]
            term_preferred = unique_codes(best_term_row.get("preferred_mapping_codes"))
            if norm_text(candidate.get("term")) != effect_name_key and (
                not candidate_preferred
                or (term_preferred and len(term_preferred) < len(candidate_preferred))
            ):
                return best_term_row
        return candidate
    return candidates[0]


def resolve_alias_combined_row(effect_code, effect_name, by_code, by_term):
    alias = manual_direct_meddra_map_alias(effect_code, effect_name)
    if not alias:
        return None
    return resolve_combined_row(alias["code"], alias["term"], by_code, by_term)


def combined_row_has_mapping(row):
    if not row:
        return False
    direct_columns = [
        "string_codes",
        "cui_codes",
        "meddra_map_codes",
        "snomed_map_codes",
        "ohdsi_codes",
        "umls_api_codes",
        "snomed_broader_codes",
        "preferred_mapping_codes",
    ]
    return any((row.get(column) or "").strip() for column in direct_columns)


def load_snomed_names_from_cache(cache_path, target_codes):
    names = {}
    if not target_codes:
        return names
    with gzip.open(cache_path, "rb") as f:
        index = pickle.load(f)

    tty_rank = {
        "PT": 0,
        "FN": 1,
    }
    ranked = {}
    for entries in index.get("snomed_by_cui", {}).values():
        for entry in entries:
            code = (entry.get("code") or "").strip()
            name = (entry.get("str") or "").strip()
            tty = (entry.get("tty") or "").strip()
            if not code or code not in target_codes or not name:
                continue
            candidate_rank = (tty_rank.get(tty, 2), len(name), name)
            current = ranked.get(code)
            if current is None or candidate_rank < current[1]:
                ranked[code] = (name, candidate_rank)
    for code, value in ranked.items():
        names[code] = value[0]
    return names


def load_snomed_names_from_mrconso(mrconso_path, target_codes, existing_names):
    if not target_codes:
        return existing_names
    tty_rank = {
        "PT": 0,
        "FN": 1,
    }
    ranked = {code: (name, (-1, len(name), name)) for code, name in existing_names.items()}
    with open(mrconso_path, "r", encoding="latin-1", errors="replace", newline="") as f:
        for line in f:
            row = line.rstrip("\n").split("|")
            if len(row) < 17:
                continue
            sab = (row[11] or "").strip()
            lang = (row[1] or "").strip()
            tty = (row[12] or "").strip()
            code = (row[13] or "").strip()
            name = (row[14] or "").strip()
            suppress = (row[16] or "").strip()
            if code not in target_codes or code in existing_names:
                continue
            if sab not in {"SNOMEDCT_US", "SNOMEDCT"} or lang != "ENG":
                continue
            if suppress and suppress != "N":
                continue
            if not name:
                continue
            candidate_rank = (tty_rank.get(tty, 2), len(name), name)
            current = ranked.get(code)
            if current is None or candidate_rank < current[1]:
                ranked[code] = (name, candidate_rank)
    names = {}
    for code, value in ranked.items():
        names[code] = value[0]
    return names


def format_code_names(value, name_by_code):
    codes = sorted(unique_codes(value), key=lambda code: (len(code), code))
    names = []
    seen = set()
    for code in codes:
        name = (name_by_code.get(code) or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        names.append(name)
    return ", ".join(names)


def output_fieldnames(existing_fieldnames):
    fieldnames = list(existing_fieldnames or [])
    for column_name in NEW_COLUMNS:
        if column_name not in fieldnames:
            fieldnames.append(column_name)
    return fieldnames


def assert_safe_overlay_output(output_path, allow_canonical_overwrite=False):
    output_name = Path(output_path).name
    if output_name in CANONICAL_GLP1_OUTPUT_BASENAMES and not allow_canonical_overwrite:
        raise SystemExit(
            "Refusing to write canonical GLP-1 mapped output with the lower-fidelity overlay helper. "
            "Use `make glp1-map-full` or `scripts/map_drug_effect_pairs_snomed.py` for canonical GLP-1 rebuilds, "
            "or pass --allow-canonical-overwrite to bypass this guard explicitly."
        )


def manual_parent_confidence(source_confidence_label):
    label = (source_confidence_label or "").strip().lower()
    if label == "high":
        return "medium", "0.62"
    if label == "medium":
        return "low", "0.48"
    return "low", "0.32"


def manual_parent_confidence_basis(fallback, source_row):
    parent_term = (fallback or {}).get("parent_term") or "broader MedDRA parent"
    basis = f"Manual broader MedDRA parent fallback to {parent_term}"
    source_basis = (source_row.get("meddra_snomed_mapping_confidence_basis") or "").strip()
    if source_basis:
        basis += f"; parent mapping basis: {source_basis}"
    return basis


def apply_manual_parent_fallback_metadata(row, fallback, source_row):
    preferred_codes = parse_code_list(row.get("preferred_mapping_codes"))
    confidence_label, confidence_score = manual_parent_confidence(
        source_row.get("meddra_snomed_mapping_confidence")
    )
    row["mdr_parent_meddra_code"] = (fallback.get("parent_code") or "").strip()
    row["mdr_parent_meddra_term"] = (fallback.get("parent_term") or "").strip()
    row["mdr_parent_meddra_tty"] = (fallback.get("parent_tty") or "PT").strip()
    row["mdr_parent_snomed_code"] = preferred_codes[0] if len(preferred_codes) == 1 else ""
    row["mdr_parent_snomed_string"] = ""
    row["mdr_parent_snomed_confidence"] = confidence_label
    row["mdr_parent_snomed_reason"] = manual_parent_confidence_basis(fallback, source_row)
    row["meddra_snomed_mapping_confidence"] = confidence_label
    row["meddra_snomed_mapping_confidence_score"] = confidence_score
    row["meddra_snomed_mapping_confidence_basis"] = row["mdr_parent_snomed_reason"]
    row["meddra_snomed_mapping_quality_rating"] = mapping_quality_rating_from_score(confidence_score)


def main():
    args = parse_args()
    assert_safe_overlay_output(args.output, args.allow_canonical_overwrite)
    require_sources(
        "scripts/build_faers_rxcui_meddra_snomed_mapped.py",
        [
            {
                "path": args.input,
                "label": "FAERS RxCUI/MedDRA pair TSV",
                "source_key": "derived_faers_pairs",
                "flag": "--input",
            },
            {
                "path": args.combined,
                "label": "Combined MedDRA/SNOMED mapping TSV",
                "source_key": "combined_mapping_table",
                "flag": "--combined",
            },
            {
                "path": args.mrconso_cache,
                "label": "Cached MRCONSO synonym index",
                "source_key": "umls_mrconso",
                "flag": "--mrconso-cache",
                "note": "This cache is normally created by the shared mapping scripts under outputs/cache/.",
            },
            {"path": args.mrconso, "label": "UMLS MRCONSO.RRF", "source_key": "umls_mrconso", "flag": "--mrconso"},
        ],
    )
    csv.field_size_limit(10 * 1024 * 1024)
    by_code, by_term = load_combined_rows(args.combined)

    with open(args.input, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        rows = list(reader)
        fieldnames = output_fieldnames(reader.fieldnames)

    target_codes = set()
    for row in rows:
        manual_parent_used = False
        manual_parent_fallback = None
        effect_code = (row.get("effect_meddra_id") or "").strip()
        effect_name = row.get("effect_name") or ""
        combined_row = resolve_combined_row(
            effect_code,
            effect_name,
            by_code,
            by_term,
        )
        if not combined_row_has_mapping(combined_row):
            alias_row = resolve_alias_combined_row(effect_code, effect_name, by_code, by_term)
            if combined_row_has_mapping(alias_row):
                combined_row = alias_row
            else:
                fallback = manual_meddra_parent_fallback(effect_code, effect_name)
                if fallback:
                    fallback_row = resolve_combined_row(
                        fallback["parent_code"],
                        fallback["parent_term"],
                        by_code,
                        by_term,
                    )
                    if combined_row_has_mapping(fallback_row):
                        combined_row = fallback_row
                        manual_parent_used = True
                        manual_parent_fallback = fallback
        source_row = combined_row or {}
        for column in NEW_COLUMNS:
            row[column] = (source_row.get(column) or "").strip()

        method_codes = {
            "string": unique_codes(row.get("string_codes")),
            "cui": unique_codes(row.get("cui_codes")),
            "meddra_map": unique_codes(row.get("meddra_map_codes")),
            "snomed_map": unique_codes(row.get("snomed_map_codes")),
            "umls_api": unique_codes(row.get("umls_api_codes")),
            "snomed_broader": unique_codes(row.get("snomed_broader_codes")),
            "ohdsi": unique_codes(row.get("ohdsi_codes")),
        }
        preferred_codes = unique_codes(row.get("preferred_mapping_codes"))
        keep_mdr_parent_suggestion = bool((row.get("mdr_parent_snomed_code") or "").strip())
        mdr_parent_suggestion = None
        if keep_mdr_parent_suggestion:
            mdr_parent_suggestion = {
                "code": (row.get("mdr_parent_snomed_code") or "").strip(),
                "name": (row.get("mdr_parent_snomed_string") or "").strip(),
                "confidence": (row.get("mdr_parent_snomed_confidence") or "").strip(),
                "reason": (row.get("mdr_parent_snomed_reason") or "").strip(),
            }
        if manual_parent_used and manual_parent_fallback:
            apply_manual_parent_fallback_metadata(row, manual_parent_fallback, source_row)
        else:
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

        for column_name in [
            "string_codes",
            "cui_codes",
            "meddra_map_codes",
            "snomed_map_codes",
            "ohdsi_codes",
            "umls_api_codes",
            "snomed_broader_codes",
            "preferred_mapping_codes",
            "any_codes",
            "mdr_parent_snomed_code",
        ]:
            target_codes.update(unique_codes(row.get(column_name)))

    name_by_code = load_snomed_names_from_cache(args.mrconso_cache, target_codes)
    missing_codes = {code for code in target_codes if code not in name_by_code}
    if missing_codes:
        name_by_code = load_snomed_names_from_mrconso(args.mrconso, missing_codes, name_by_code)

    for row in rows:
        row["string_strings"] = format_code_names(row.get("string_codes"), name_by_code)
        row["cui_strings"] = format_code_names(row.get("cui_codes"), name_by_code)
        row["meddra_map_strings"] = format_code_names(row.get("meddra_map_codes"), name_by_code)
        row["snomed_map_strings"] = format_code_names(row.get("snomed_map_codes"), name_by_code)
        row["ohdsi_strings"] = format_code_names(row.get("ohdsi_codes"), name_by_code)
        row["umls_api_strings"] = format_code_names(row.get("umls_api_codes"), name_by_code)
        row["snomed_broader_strings"] = format_code_names(row.get("snomed_broader_codes"), name_by_code)
        row["preferred_mapping_strings"] = format_code_names(row.get("preferred_mapping_codes"), name_by_code)
        row["any_strings"] = format_code_names(row.get("any_codes"), name_by_code)
        if (row.get("mdr_parent_snomed_code") or "").strip() and not (row.get("mdr_parent_snomed_string") or "").strip():
            row["mdr_parent_snomed_string"] = format_code_names(row.get("mdr_parent_snomed_code"), name_by_code)

    with open(args.output, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {args.output} with {len(rows)} mapped FAERS rows.")


if __name__ == "__main__":
    main()
