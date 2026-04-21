#!/usr/bin/env python3

import argparse
import csv
import re
from pathlib import Path

from _drug_matching import (
    build_brand_name_index,
    expand_family_ingredient_ids,
    load_ingredient_vocab,
    load_product_to_ingredients,
    load_product_vocab,
    load_rxnorm_release_min_index,
    lookup_rxnorm_min_rxcuis,
    norm_key,
    resolve_drug_row_ingredient_ids,
    resolve_name_to_ingredients,
    split_components,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DRUG_PATH = REPO_ROOT / "data" / "raw" / "faers_ascii_2025q3" / "ASCII" / "DRUG25Q3.txt"
DEFAULT_SUBSET_PATH = REPO_ROOT / "outputs" / "tables" / "glp1_target_faers.csv"
DEFAULT_MISSED_PATH = REPO_ROOT / "outputs" / "tables" / "glp1_target_missed_drug_name_candidates.tsv"
DEFAULT_FALSE_POSITIVE_PATH = (
    REPO_ROOT / "outputs" / "tables" / "glp1_target_possible_false_positive_candidates.tsv"
)
DEFAULT_SUMMARY_PATH = REPO_ROOT / "outputs" / "reports" / "glp1_target_drug_normalization_audit.txt"
DEFAULT_INGREDIENT_VOCAB = REPO_ROOT / "nSIDES for REAL-KG" / "vocab_rxnorm_ingredient.csv"
DEFAULT_INGREDIENT_TO_PRODUCT = (
    REPO_ROOT / "nSIDES for REAL-KG" / "vocab_rxnorm_ingredient_to_product.csv"
)
DEFAULT_PRODUCT_VOCAB = REPO_ROOT / "nSIDES for REAL-KG" / "vocab_rxnorm_product.csv"
DEFAULT_RXNORM_RELEASE_CANDIDATES = [
    Path.home() / "RxNorm_full_03022026",
    Path.home() / "Downloads" / "RxNorm_full_03022026",
]

GLP1_FAMILY_IDS = {"1440051", "1551291", "1991302", "2601723", "475968", "60548"}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Regenerate GLP-1 drug-name normalization audit files."
    )
    parser.add_argument("--drug-path", default=str(DEFAULT_DRUG_PATH))
    parser.add_argument("--subset-path", default=str(DEFAULT_SUBSET_PATH))
    parser.add_argument("--missed-path", default=str(DEFAULT_MISSED_PATH))
    parser.add_argument("--false-positive-path", default=str(DEFAULT_FALSE_POSITIVE_PATH))
    parser.add_argument("--summary-path", default=str(DEFAULT_SUMMARY_PATH))
    parser.add_argument("--ingredient-vocab", default=str(DEFAULT_INGREDIENT_VOCAB))
    parser.add_argument("--ingredient-to-product", default=str(DEFAULT_INGREDIENT_TO_PRODUCT))
    parser.add_argument("--product-vocab", default=str(DEFAULT_PRODUCT_VOCAB))
    parser.add_argument("--rxnorm-release-dir", default=default_rxnorm_release_dir())
    return parser.parse_args()


def default_rxnorm_release_dir():
    for candidate in DEFAULT_RXNORM_RELEASE_CANDIDATES:
        if candidate.exists():
            return str(candidate)
    return ""


def load_target_ids(path):
    with open(path, newline="", encoding="utf-8") as f:
        return sorted({row["rxcui"] for row in csv.DictReader(f) if row.get("rxcui")})


def build_alias_patterns(target_names):
    alias_to_ids = {}
    for rxcui, name in target_names.items():
        key = norm_key(name)
        if key:
            alias_to_ids[key] = [rxcui]
    for alias in ("glp 1", "glucagon like peptide 1"):
        alias_to_ids[alias] = sorted(GLP1_FAMILY_IDS)

    patterns = []
    for alias, ids in sorted(alias_to_ids.items()):
        patterns.append((alias, re.compile(rf"(^| ){re.escape(alias)}($| )"), ids))
    return patterns


def alias_hits(drugname, prod_ai, alias_patterns):
    combined = " ".join(norm_key(value) for value in (drugname, prod_ai) if value)
    if not combined:
        return []

    hits = []
    for alias, pattern, ids in alias_patterns:
        if pattern.search(combined):
            hits.append((alias, ids))
    return hits


def iter_resolution_inputs(drugname, prod_ai):
    seen = set()
    for field, value in (("prod_ai", prod_ai), ("drugname", drugname)):
        cleaned = (value or "").strip()
        if not cleaned:
            continue
        keys = [(field, "whole", cleaned)]
        keys.extend((field, "component", part) for part in split_components(cleaned))
        for input_field, input_kind, input_value in keys:
            dedupe_key = (input_field, input_kind, norm_key(input_value))
            if not dedupe_key[2] or dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            yield input_field, input_kind, input_value


def pre_policy_resolution(drugname, prod_ai, ingredient_name_index, brand_name_index, ingredient_name):
    resolved_ids = set()
    methods = []

    for input_field, input_kind, input_value in iter_resolution_inputs(drugname, prod_ai):
        ids, method = resolve_name_to_ingredients(
            input_value,
            ingredient_name_index,
            brand_name_index=brand_name_index,
        )
        if not ids:
            continue
        resolved_ids.update(ids)
        methods.append(f"{input_field}:{input_kind}:{method}")

    expanded_ids = expand_family_ingredient_ids(resolved_ids, prod_ai or drugname, ingredient_name)
    if expanded_ids != resolved_ids:
        methods.append("family_expansion")

    return sorted(expanded_ids), methods


def join_names(ids, ingredient_name):
    return " | ".join(ingredient_name[code] for code in ids if code in ingredient_name)


def scan_pair_stats(drug_path):
    pair_stats = {}
    scanned_rows = 0

    with open(drug_path, "r", encoding="latin-1", errors="replace", newline="") as f:
        reader = csv.reader(f, delimiter="$")
        header = next(reader)
        idx_primaryid = header.index("primaryid")
        idx_caseid = header.index("caseid")
        idx_drug_seq = header.index("drug_seq")
        idx_drugname = header.index("drugname")
        idx_prod_ai = header.index("prod_ai")

        for row in reader:
            if not row:
                continue
            scanned_rows += 1
            drugname = row[idx_drugname] if idx_drugname < len(row) else ""
            prod_ai = row[idx_prod_ai] if idx_prod_ai < len(row) else ""
            key = ((drugname or "").strip(), (prod_ai or "").strip())

            rec = pair_stats.get(key)
            if rec is None:
                rec = {
                    "drugname": drugname,
                    "prod_ai": prod_ai,
                    "row_count": 0,
                    "primaryid": row[idx_primaryid],
                    "caseid": row[idx_caseid],
                    "drug_seq": row[idx_drug_seq] if idx_drug_seq < len(row) else "",
                }
                pair_stats[key] = rec
            rec["row_count"] += 1

    return scanned_rows, pair_stats


def main():
    args = parse_args()

    ingredient_name, ingredient_name_index = load_ingredient_vocab(args.ingredient_vocab)
    product_to_ingredients = load_product_to_ingredients(args.ingredient_to_product)
    product_name, product_term_type = load_product_vocab(args.product_vocab)
    brand_name_index, _ = build_brand_name_index(
        product_to_ingredients,
        product_name,
        product_term_type,
    )

    target_ids = load_target_ids(args.subset_path)
    target_ids_set = set(target_ids)
    target_names = {rxcui: ingredient_name[rxcui] for rxcui in target_ids}
    alias_patterns = build_alias_patterns(target_names)
    rxnorm_min_lookup = (
        load_rxnorm_release_min_index(args.rxnorm_release_dir)
        if args.rxnorm_release_dir
        else None
    )

    scanned_rows, pair_stats = scan_pair_stats(args.drug_path)

    missed_rows = []
    false_positive_rows = []
    allowed_ingredient_ids = set(ingredient_name)
    unique_min_available = 0
    resolved_by_multi_in = 0

    for rec in pair_stats.values():
        drugname = rec["drugname"]
        prod_ai = rec["prod_ai"]
        hits = alias_hits(drugname, prod_ai, alias_patterns)
        alias_ids = sorted({code for _alias, ids in hits for code in ids})

        pre_ids, methods = pre_policy_resolution(
            drugname,
            prod_ai,
            ingredient_name_index,
            brand_name_index,
            ingredient_name,
        )
        pre_target_ids = [code for code in pre_ids if code in target_ids_set]
        final_ids = resolve_drug_row_ingredient_ids(
            drugname,
            prod_ai,
            [],
            allowed_ingredient_ids,
            ingredient_name,
            ingredient_name_index,
            brand_name_index=brand_name_index,
        )
        final_target_ids = [code for code in final_ids if code in target_ids_set]
        if len(final_ids) > 1:
            resolved_by_multi_in += 1

        why_unresolved = ""
        if not final_target_ids:
            if len(pre_ids) > 1 and (pre_target_ids or hits):
                why_unresolved = "multiple_target_candidates_but_no_specific_combo_resolution"
            elif hits:
                why_unresolved = "target_alias_present_but_no_single_ingredient_match"

        min_rxcuis = lookup_rxnorm_min_rxcuis(pre_ids, rxnorm_min_lookup)
        min_names = [
            (rxnorm_min_lookup.get("min_name") or {}).get(code, code)
            for code in min_rxcuis
        ] if min_rxcuis else []

        if len(final_ids) > 1 and len(min_rxcuis) == 1:
            unique_min_available += 1

        if why_unresolved:
            candidate_target_ids = pre_target_ids or alias_ids
            missed_rows.append(
                {
                    **rec,
                    "why_unresolved": why_unresolved,
                    "alias_hits": " | ".join(alias for alias, _ids in hits),
                    "pre_policy_all_rxcuis": " | ".join(pre_ids),
                    "pre_policy_all_names": join_names(pre_ids, ingredient_name),
                    "pre_policy_target_rxcuis": " | ".join(pre_target_ids),
                    "pre_policy_target_names": join_names(pre_target_ids, ingredient_name),
                    "candidate_target_rxcuis": " | ".join(candidate_target_ids),
                    "candidate_target_names": join_names(candidate_target_ids, ingredient_name),
                    "rxnorm_min_rxcuis": " | ".join(min_rxcuis),
                    "rxnorm_min_names": " | ".join(min_names),
                    "methods": " | ".join(methods),
                }
            )

        suspicion_reasons = []
        if any("approximate" in method for method in methods):
            suspicion_reasons.append("approximate_match")
        if "family_expansion" in methods and final_target_ids:
            suspicion_reasons.append("family_expansion")

        if final_target_ids and suspicion_reasons:
            false_positive_rows.append(
                {
                    **rec,
                    "why_flagged": " | ".join(suspicion_reasons),
                    "matched_target_rxcuis": " | ".join(final_target_ids),
                    "matched_target_names": join_names(final_target_ids, ingredient_name),
                    "pre_policy_all_rxcuis": " | ".join(pre_ids),
                    "pre_policy_all_names": join_names(pre_ids, ingredient_name),
                    "pre_policy_target_rxcuis": " | ".join(pre_target_ids),
                    "pre_policy_target_names": join_names(pre_target_ids, ingredient_name),
                    "alias_hits": " | ".join(alias for alias, _ids in hits),
                    "methods": " | ".join(methods),
                }
            )

    missed_rows.sort(key=lambda row: (-row["row_count"], row["why_unresolved"], row["drugname"], row["prod_ai"]))
    false_positive_rows.sort(
        key=lambda row: (-row["row_count"], row["why_flagged"], row["drugname"], row["prod_ai"])
    )

    with open(args.missed_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "drugname",
                "prod_ai",
                "row_count",
                "why_unresolved",
                "alias_hits",
                "pre_policy_all_rxcuis",
                "pre_policy_all_names",
                "pre_policy_target_rxcuis",
                "pre_policy_target_names",
                "candidate_target_rxcuis",
                "candidate_target_names",
                "rxnorm_min_rxcuis",
                "rxnorm_min_names",
                "methods",
                "primaryid",
                "caseid",
                "drug_seq",
            ],
            delimiter="\t",
        )
        writer.writeheader()
        writer.writerows(missed_rows)

    with open(args.false_positive_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "drugname",
                "prod_ai",
                "row_count",
                "why_flagged",
                "matched_target_rxcuis",
                "matched_target_names",
                "pre_policy_all_rxcuis",
                "pre_policy_all_names",
                "pre_policy_target_rxcuis",
                "pre_policy_target_names",
                "alias_hits",
                "methods",
                "primaryid",
                "caseid",
                "drug_seq",
            ],
            delimiter="\t",
        )
        writer.writeheader()
        writer.writerows(false_positive_rows)

    with open(args.summary_path, "w", encoding="utf-8") as f:
        f.write(f"Scanned DRUG rows: {scanned_rows}\n")
        f.write(f"Unique drugname/prod_ai pairs: {len(pair_stats)}\n")
        f.write(f"Target ingredient RxCUIs: {len(target_ids)}\n")
        f.write(f"Potential false negatives: {len(missed_rows)}\n")
        f.write(f"Potential false positives: {len(false_positive_rows)}\n")
        f.write(
            "Multi-ingredient handling: preserve multiple ingredient RxCUIs together when the label resolves "
            "cleanly to a specific combo; generic insulin labels such as Insulin (NOS) may still expand to "
            "the insulin family.\n"
        )
        f.write(
            "Interpretation: rows in the missed file are labels that still fail to resolve to either a single "
            "target ingredient or a clean multi-ingredient target set.\n"
        )
        if args.rxnorm_release_dir:
            f.write(f"RxNorm release for MIN lookup: {args.rxnorm_release_dir}\n")
            f.write(
                "Rows with a unique MIN also available in the release: "
                f"{unique_min_available}\n"
            )
        f.write(
            "Rows treated as resolved because they cleanly map to multiple IN concepts: "
            f"{resolved_by_multi_in}\n"
        )
        f.write(f"False negative file: {args.missed_path}\n")
        f.write(f"False positive file: {args.false_positive_path}\n")

    print(
        f"scanned_rows={scanned_rows} unique_pairs={len(pair_stats)} "
        f"false_negatives={len(missed_rows)} false_positives={len(false_positive_rows)}"
    )


if __name__ == "__main__":
    main()
