#!/usr/bin/env python3
import argparse
import csv
import difflib
import re
from collections import defaultdict
from pathlib import Path

from _drug_matching import (
    TARGET_ALIAS_FUZZY_CUTOFF,
    TARGET_ALIAS_FUZZY_MIN_LEN,
    compact_drug_name,
    normalize_drug_name,
    normalized_word_tokens,
    resolve_drug_list_to_ingredients,
    resolve_drug_row_ingredient_ids,
)
from _paths import repo_path


KNOWN_TARGET_ALIASES = {
    "1551291": ("dulaglutide", "trulicity"),
    "60548": ("exenatide", "byetta", "bydureon"),
    "475968": ("liraglutide", "victoza", "saxenda"),
    "1991302": ("semaglutide", "ozempic", "rybelsus", "wegovy"),
}
FUZZY_ALIAS_MIN_LEN = TARGET_ALIAS_FUZZY_MIN_LEN
FUZZY_ALIAS_CUTOFF = TARGET_ALIAS_FUZZY_CUTOFF


def compact(value):
    return re.sub(r"[^a-z0-9]+", "", (value or "").lower())


def build_target_match_aliases(allowed_ingredient_ids, ingredient_name, ingredient_brand_names=None):
    aliases = set()
    for ingredient_id in allowed_ingredient_ids:
        name = ingredient_name.get(ingredient_id)
        if name:
            aliases.add(normalize_drug_name(name))
        for brand_name in (ingredient_brand_names or {}).get(ingredient_id, []):
            aliases.add(normalize_drug_name(brand_name))
    expanded = set()
    for alias in aliases:
        normalized = normalize_drug_name(alias)
        if len(normalized) >= 3:
            expanded.add(normalized)
        alias_compact = compact_drug_name(normalized)
        if alias_compact.endswith("e") and len(alias_compact) >= 8:
            expanded.add(alias_compact[:-1])
    return tuple(sorted({alias for alias in expanded if len(alias) >= 3}))


def plausible_prefilter_fuzzy_token(token, alias_compact):
    if len(alias_compact) < TARGET_ALIAS_FUZZY_MIN_LEN:
        return False
    if len(token) < TARGET_ALIAS_FUZZY_MIN_LEN:
        return False
    if token[0] != alias_compact[0]:
        return False
    if abs(len(token) - len(alias_compact)) > 3:
        return False
    if not (token.startswith(alias_compact[:3]) or alias_compact.startswith(token[:3])):
        return False
    return True


def row_may_match_target_alias(drugname, prod_ai, target_aliases):
    if not target_aliases:
        return True
    text = normalize_drug_name(f"{drugname or ''} {prod_ai or ''}")
    if not text:
        return False
    padded_text = f" {text} "
    compact_text = compact_drug_name(text)
    tokens = [
        token
        for token in text.replace("-", " ").replace("/", " ").replace(",", " ").split()
        if token
    ]
    for alias in target_aliases:
        alias_compact = compact_drug_name(alias)
        if f" {alias} " in padded_text:
            return True
        if alias_compact and alias_compact in compact_text:
            return True
        for token in tokens:
            if not plausible_prefilter_fuzzy_token(token, alias_compact):
                continue
            if difflib.SequenceMatcher(None, token, alias_compact).ratio() >= TARGET_ALIAS_FUZZY_CUTOFF:
                return True
    return False


def quarter_drug_paths(start_year=2018, end_year=2025, extra_quarters=("2026q1",)):
    quarters = [f"{year}q{q}" for year in range(start_year, end_year + 1) for q in range(1, 5)]
    quarters.extend(extra_quarters)
    for quarter in quarters:
        yy = quarter[2:4]
        q = quarter[-1]
        yield quarter, repo_path("data", "raw", f"faers_ascii_{quarter}", "ASCII", f"DRUG{yy}Q{q}.txt")


def build_aliases_by_ingredient(resolution):
    aliases_by_id = defaultdict(set)
    for ingredient_id in resolution["selected_ingredient_ids"]:
        name = resolution["ingredient_name"].get(ingredient_id)
        if name:
            aliases_by_id[ingredient_id].add(name)
        aliases_by_id[ingredient_id].update(resolution["ingredient_brand_names"].get(ingredient_id, []))
        aliases_by_id[ingredient_id].update(KNOWN_TARGET_ALIASES.get(ingredient_id, ()))
    return {
        ingredient_id: sorted({normalize_drug_name(alias) for alias in aliases if normalize_drug_name(alias)})
        for ingredient_id, aliases in aliases_by_id.items()
    }


def build_alias_records(aliases_by_id):
    records = []
    for ingredient_id, aliases in aliases_by_id.items():
        for alias in aliases:
            alias_compact = compact(alias)
            if not alias_compact:
                continue
            records.append(
                {
                    "ingredient_id": ingredient_id,
                    "alias": alias,
                    "alias_compact": alias_compact,
                    "first": alias_compact[0],
                    "prefix3": alias_compact[:3],
                    "prefix4": alias_compact[:4],
                }
            )
    return records


def plausible_fuzzy_token(token, alias_record):
    alias_compact = alias_record["alias_compact"]
    if len(alias_compact) < FUZZY_ALIAS_MIN_LEN:
        return False
    if len(token) < FUZZY_ALIAS_MIN_LEN:
        return False
    if token[0] != alias_record["first"]:
        return False
    if abs(len(token) - len(alias_compact)) > 3:
        return False
    if not (token.startswith(alias_record["prefix3"]) or alias_compact.startswith(token[:3])):
        return False
    return True


def broad_signals(drugname, prod_ai, alias_records):
    text = normalize_drug_name(f"{drugname or ''} {prod_ai or ''}")
    compact_text = compact(text)
    token_set = set(text.split())
    tokens = [token for token in normalized_word_tokens(text) if len(token) >= FUZZY_ALIAS_MIN_LEN]
    signals = []

    for record in alias_records:
        ingredient_id = record["ingredient_id"]
        alias = record["alias"]
        alias_compact = record["alias_compact"]
        if alias in token_set:
            signals.append((ingredient_id, alias, "token_exact"))
            continue
        if alias_compact in compact_text:
            signals.append((ingredient_id, alias, "compact_contains"))
            continue
        for token in tokens:
            if not plausible_fuzzy_token(token, record):
                continue
            if difflib.SequenceMatcher(None, token, alias_compact).ratio() >= FUZZY_ALIAS_CUTOFF:
                signals.append((ingredient_id, alias, f"fuzzy_token:{token}"))
                break

    deduped = []
    seen = set()
    for signal in signals:
        key = signal
        if key in seen:
            continue
        seen.add(key)
        deduped.append(signal)
    return deduped


def summarize_examples(values, limit=5):
    return " | ".join(values[:limit])


def main():
    parser = argparse.ArgumentParser(
        description="Audit broad FAERS GLP-1 ingredient/brand text signals against the pipeline resolver."
    )
    parser.add_argument(
        "--drug-list",
        default=repo_path("data", "reference", "glp1_faers_target_drugs.csv"),
    )
    parser.add_argument(
        "--ingredient-vocab",
        default=repo_path("nSIDES for REAL-KG", "vocab_rxnorm_ingredient.csv"),
    )
    parser.add_argument(
        "--ingredient-to-product",
        default=repo_path("nSIDES for REAL-KG", "vocab_rxnorm_ingredient_to_product.csv"),
    )
    parser.add_argument(
        "--product-vocab",
        default=repo_path("nSIDES for REAL-KG", "vocab_rxnorm_product.csv"),
    )
    parser.add_argument(
        "--out",
        default=repo_path("outputs", "reports", "faers_glp1_drug_name_matching_audit_2018q1_2026q1.csv"),
    )
    args = parser.parse_args()

    resolution = resolve_drug_list_to_ingredients(
        args.drug_list,
        ingredient_vocab_path=args.ingredient_vocab,
        ingredient_to_product_path=args.ingredient_to_product,
        product_vocab_path=args.product_vocab,
    )
    allowed_ingredient_ids = resolution["selected_ingredient_ids"]
    ingredient_name = resolution["ingredient_name"]
    ingredient_name_index = resolution["ingredient_name_index"]
    brand_name_index = resolution["brand_name_index"]
    aliases_by_id = build_aliases_by_ingredient(resolution)
    alias_records = build_alias_records(aliases_by_id)
    target_aliases = build_target_match_aliases(
        allowed_ingredient_ids,
        ingredient_name,
        ingredient_brand_names=resolution["ingredient_brand_names"],
    )

    aggregate = {}
    total_rows = 0
    broad_rows = 0
    suspect_rows = 0
    prefilter_miss_resolver_hit_rows = 0

    for quarter, drug_path in quarter_drug_paths():
        if not Path(drug_path).exists():
            raise SystemExit(f"Missing DRUG file: {drug_path}")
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
                total_rows += 1
                drugname = row[idx_drugname] if idx_drugname < len(row) else ""
                prod_ai = row[idx_prod_ai] if idx_prod_ai < len(row) else ""
                signals = broad_signals(drugname, prod_ai, alias_records)
                if not signals:
                    continue
                broad_rows += 1

                prefilter_match = row_may_match_target_alias(drugname, prod_ai, target_aliases)
                resolver_ids = set(
                    resolve_drug_row_ingredient_ids(
                        drugname,
                        prod_ai,
                        [],
                        allowed_ingredient_ids,
                        ingredient_name,
                        ingredient_name_index,
                        brand_name_index=brand_name_index,
                    )
                )
                pipeline_ids = resolver_ids if prefilter_match else set()
                case_key = f"{quarter}:{row[idx_primaryid]}:{row[idx_caseid]}"
                row_key = f"{quarter}:{row[idx_primaryid]}:{row[idx_caseid]}:{row[idx_drug_seq] if idx_drug_seq < len(row) else ''}"
                normalized = normalize_drug_name(f"{drugname or ''} {prod_ai or ''}")

                for ingredient_id, alias, signal_type in signals:
                    key = (ingredient_id, alias, signal_type, drugname, prod_ai)
                    item = aggregate.setdefault(
                        key,
                        {
                            "quarters": set(),
                            "rows": 0,
                            "cases": set(),
                            "row_keys": set(),
                            "prefilter_rows": 0,
                            "resolver_rows": 0,
                            "pipeline_rows": 0,
                            "examples": [],
                            "normalized_examples": [],
                        },
                    )
                    item["quarters"].add(quarter)
                    item["rows"] += 1
                    item["cases"].add(case_key)
                    item["row_keys"].add(row_key)
                    if prefilter_match:
                        item["prefilter_rows"] += 1
                    if ingredient_id in resolver_ids:
                        item["resolver_rows"] += 1
                    if ingredient_id in pipeline_ids:
                        item["pipeline_rows"] += 1
                    if len(item["examples"]) < 5:
                        item["examples"].append(row_key)
                        item["normalized_examples"].append(normalized)

                signal_ids = {ingredient_id for ingredient_id, _alias, _signal_type in signals}
                if signal_ids - pipeline_ids:
                    suspect_rows += 1
                if resolver_ids and not prefilter_match:
                    prefilter_miss_resolver_hit_rows += 1

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "ingredient_name",
        "ingredient_rxcui",
        "alias",
        "signal_type",
        "drugname",
        "prod_ai",
        "quarters",
        "row_count",
        "case_count",
        "prefilter_match_rows",
        "resolver_match_rows",
        "pipeline_match_rows",
        "suspected_missed_rows",
        "example_rows",
        "normalized_examples",
    ]
    rows = []
    for (ingredient_id, alias, signal_type, drugname, prod_ai), item in aggregate.items():
        suspected_missed = item["rows"] - item["pipeline_rows"]
        rows.append(
            {
                "ingredient_name": ingredient_name.get(ingredient_id, ""),
                "ingredient_rxcui": ingredient_id,
                "alias": alias,
                "signal_type": signal_type,
                "drugname": drugname,
                "prod_ai": prod_ai,
                "quarters": " ".join(sorted(item["quarters"])),
                "row_count": item["rows"],
                "case_count": len(item["cases"]),
                "prefilter_match_rows": item["prefilter_rows"],
                "resolver_match_rows": item["resolver_rows"],
                "pipeline_match_rows": item["pipeline_rows"],
                "suspected_missed_rows": suspected_missed,
                "example_rows": summarize_examples(item["examples"]),
                "normalized_examples": summarize_examples(item["normalized_examples"]),
            }
        )
    rows.sort(
        key=lambda row: (
            -int(row["suspected_missed_rows"]),
            -int(row["row_count"]),
            row["ingredient_name"],
            row["drugname"],
            row["prod_ai"],
        )
    )
    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"DRUG rows scanned: {total_rows:,}")
    print(f"Broad target-signal rows: {broad_rows:,}")
    print(f"Rows with broad signal not included by current pipeline: {suspect_rows:,}")
    print(f"Rows resolver would match but fast prefilter would skip: {prefilter_miss_resolver_hit_rows:,}")
    print(f"Variant rows written: {len(rows):,}")
    print(f"Wrote: {out_path}")


if __name__ == "__main__":
    main()
