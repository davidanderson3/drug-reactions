#!/usr/bin/env python3

import csv
import re
from collections import defaultdict


COMPONENT_SEPARATOR_RE = re.compile(r"[\\/;,]+|\s+\+\s+", re.IGNORECASE)
DRUG_SPLIT_RE = re.compile(r"\s*(?:\+|/|\band\b|\bwith\b|\bplus\b)\s*", re.IGNORECASE)
COMMON_RXNORM_SUFFIX_TOKENS = {
    "acetate",
    "aspartate",
    "besylate",
    "bitartrate",
    "citrate",
    "dihydrochloride",
    "edisylate",
    "fumarate",
    "glubionate",
    "hydrobromide",
    "hydrochloride",
    "maleate",
    "mesylate",
    "oxalate",
    "palmitate",
    "pamoate",
    "phosphate",
    "propionate",
    "saccharate",
    "succinate",
    "sulfate",
    "tartrate",
    "tosylate",
    "xinafoate",
}
DASH_TRANSLATION = str.maketrans({"-": "-", "\u2013": "-", "\u2014": "-", "\u2011": "-"})
NON_INGREDIENT_PATTERNS = [
    r"\bfor injection\b",
    r"\binjection\b",
    r"\bemergency kit\b",
    r"\bextended[- ]release\b",
    r"\bdelayed[- ]release\b",
    r"\boral glucose tolerance test\b",
    r"\bogtt\b",
    r"\bglucose load\b",
    r"\busp\b",
    r"\bgenerics?\b",
    r"\banalog\b",
]
BRAND_TERM_TYPES = {"BN", "Brand Name"}
FAMILY_EXPANSION_RULES = {
    "insulin": lambda normalized_name: normalized_name.startswith("insulin"),
}


def norm_key(value):
    return " ".join("".join(c.lower() if c.isalnum() else " " for c in value).split())


def split_components(value):
    if not value:
        return []
    cleaned = COMPONENT_SEPARATOR_RE.sub(",", value)
    parts = [part.strip() for part in cleaned.split(",")]
    return [part for part in parts if part]


def strip_common_rxnorm_suffixes(value):
    tokens = norm_key(value).split()
    if len(tokens) < 2:
        return ""
    original_len = len(tokens)
    while len(tokens) > 1 and tokens[-1] in COMMON_RXNORM_SUFFIX_TOKENS:
        tokens.pop()
    if len(tokens) == original_len:
        return ""
    return " ".join(tokens)


def normalized_component_key(value, strip_suffixes=False):
    parts = split_components(value)
    if len(parts) < 2:
        return ()

    normalized_parts = []
    for part in parts:
        key = ""
        if strip_suffixes:
            key = strip_common_rxnorm_suffixes(part)
        if not key:
            key = norm_key(part)
        if key:
            normalized_parts.append(key)

    normalized_parts = sorted(dict.fromkeys(normalized_parts))
    if len(normalized_parts) < 2:
        return ()
    return tuple(normalized_parts)


def iter_rxnorm_lookup_terms(value):
    seen = set()
    raw_terms = []
    if value:
        raw_terms.append(value)
        raw_terms.extend(split_components(value))

    for raw_term in raw_terms:
        candidates = [norm_key(raw_term)]
        if len(split_components(raw_term)) <= 1:
            candidates.append(strip_common_rxnorm_suffixes(raw_term))
        for candidate in candidates:
            if not candidate or candidate in seen:
                continue
            seen.add(candidate)
            yield candidate


def iter_label_match_keys(value):
    seen = set()
    candidates = [norm_key(value or "")]
    if len(split_components(value or "")) <= 1:
        candidates.append(strip_common_rxnorm_suffixes(value or ""))
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        yield candidate


def normalize_drug_name(text):
    normalized = (text or "").lower().translate(DASH_TRANSLATION).strip()
    normalized = normalized.replace("&", " and ")
    normalized = re.sub(r"[^a-z0-9+\-/, ]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip(" ,")
    return normalized


def candidate_drug_name_variants(drug_name):
    raw = (drug_name or "").strip()
    no_parenthetical = re.sub(r"\([^)]*\)", " ", raw)
    simplified = no_parenthetical
    for pattern in NON_INGREDIENT_PATTERNS:
        simplified = re.sub(pattern, " ", simplified, flags=re.IGNORECASE)

    candidates = [
        raw,
        no_parenthetical,
        no_parenthetical.split(",")[0],
        simplified,
        simplified.split(",")[0],
    ]

    variants = []
    seen = set()
    for candidate in candidates:
        norm = normalize_drug_name(candidate)
        if norm and norm not in seen:
            seen.add(norm)
            variants.append(norm)
    return variants


def split_combo_variant(normalized_variant):
    parts = DRUG_SPLIT_RE.split(normalized_variant)
    if len(parts) <= 1 and " - " in normalized_variant:
        parts = [part.strip() for part in normalized_variant.split(" - ")]
    if len(parts) <= 1 and "-" in normalized_variant and " " not in normalized_variant:
        parts = [part.strip() for part in normalized_variant.split("-")]

    cleaned_parts = [part.strip(" ,") for part in parts if part.strip(" ,")]
    return cleaned_parts if len(cleaned_parts) > 1 else []


def load_ingredient_vocab(path):
    ingredient_name = {}
    ingredient_name_index = defaultdict(set)

    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            ingredient_id = (row.get("rxnorm_id", "") or "").strip()
            name = (row.get("rxnorm_name", "") or "").strip()
            if not ingredient_id or not ingredient_id.isdigit() or not name:
                continue
            ingredient_name[ingredient_id] = name
            ingredient_name_index[normalize_drug_name(name)].add(ingredient_id)

    return ingredient_name, ingredient_name_index


def load_product_to_ingredients(path):
    product_to_ingredients = defaultdict(set)
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            product_id = (row.get("product_id", "") or "").strip()
            ingredient_id = (row.get("ingredient_id", "") or "").strip()
            if product_id and ingredient_id and ingredient_id.isdigit():
                product_to_ingredients[product_id].add(ingredient_id)
    return product_to_ingredients


def load_product_vocab(path):
    product_name = {}
    product_term_type = {}
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            product_id = (row.get("rxnorm_id", "") or "").strip()
            name = (row.get("rxnorm_name", "") or "").strip()
            term_type = (row.get("rxnorm_term_type", "") or "").strip()
            if not product_id or not name:
                continue
            product_name[product_id] = name
            product_term_type[product_id] = term_type
    return product_name, product_term_type


def build_brand_name_index(product_to_ingredients, product_name, product_term_type):
    brand_name_index = defaultdict(set)
    ingredient_brand_names = defaultdict(set)

    for product_id, ingredient_ids in product_to_ingredients.items():
        names = iter_product_brand_aliases(
            (product_name.get(product_id) or "").strip(),
            product_term_type.get(product_id),
        )
        if not names:
            continue
        for ingredient_id in ingredient_ids:
            for name in names:
                normalized = normalize_drug_name(name)
                if not normalized:
                    continue
                brand_name_index[normalized].add(ingredient_id)
                ingredient_brand_names[ingredient_id].add(name)

    return brand_name_index, ingredient_brand_names


def iter_product_brand_aliases(name, term_type):
    aliases = set()
    cleaned = (name or "").strip()
    if not cleaned:
        return []

    if term_type in BRAND_TERM_TYPES:
        aliases.add(cleaned)

    for bracketed in re.findall(r"\[([^\]]+)\]", cleaned):
        bracketed = bracketed.strip()
        if bracketed:
            aliases.add(bracketed)

    if term_type not in BRAND_TERM_TYPES:
        tokens = cleaned.split()
        prefix = []
        for token in tokens:
            if any(char.isdigit() for char in token):
                break
            prefix.append(token)
        candidate = " ".join(prefix).strip(" ,-/")
        if candidate and normalize_drug_name(candidate) != normalize_drug_name(cleaned):
            aliases.add(candidate)

    return sorted(aliases)


def expand_family_ingredient_ids(ingredient_ids, drug_name, ingredient_name):
    expanded = set(ingredient_ids)
    for variant in candidate_drug_name_variants(drug_name):
        rule = FAMILY_EXPANSION_RULES.get(variant)
        if rule is None:
            continue
        for ingredient_id, name in ingredient_name.items():
            if rule(normalize_drug_name(name)):
                expanded.add(ingredient_id)
    return expanded


def expand_family_ingredient_ids_with_flag(ingredient_ids, drug_name, ingredient_name):
    expanded = expand_family_ingredient_ids(ingredient_ids, drug_name, ingredient_name)
    return expanded, expanded != set(ingredient_ids)


def resolve_name_to_ingredients(drug_name, ingredient_name_index, brand_name_index=None):
    variants = candidate_drug_name_variants(drug_name)

    for index, variant in enumerate(variants):
        ids = ingredient_name_index.get(variant, set())
        if len(ids) == 1:
            method = "drug_name_exact" if index == 0 else "drug_name_cleaned"
            return set(ids), method

    for variant in variants:
        parts = split_combo_variant(variant)
        if not parts:
            continue

        combo_ids = set()
        all_parts_match = True
        for part in parts:
            ids = ingredient_name_index.get(part, set())
            if len(ids) != 1:
                all_parts_match = False
                break
            combo_ids.update(ids)

        if all_parts_match and combo_ids:
            return combo_ids, "drug_name_combo_split"

    if brand_name_index is not None:
        for index, variant in enumerate(variants):
            ids = brand_name_index.get(variant, set())
            if len(ids) == 1:
                method = "brand_name_exact" if index == 0 else "brand_name_cleaned"
                return set(ids), method

    return set(), ""


def resolve_drug_list_to_ingredients(
    path,
    ingredient_vocab_path,
    ingredient_to_product_path,
    product_vocab_path,
    rxcui_column=None,
    label_column=None,
):
    allowed_input_rxcuis, _, _ = load_drug_list(path, rxcui_column=rxcui_column, label_column=label_column)
    ingredient_name, ingredient_name_index = load_ingredient_vocab(ingredient_vocab_path)
    product_to_ingredients = load_product_to_ingredients(ingredient_to_product_path)
    product_name, product_term_type = load_product_vocab(product_vocab_path)
    brand_name_index, ingredient_brand_names = build_brand_name_index(
        product_to_ingredients,
        product_name,
        product_term_type,
    )

    selected_ingredient_ids = set()
    canonical_output_ids_by_member = defaultdict(set)
    output_labels_by_id = defaultdict(set)
    resolved_rows = []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        if not headers:
            raise ValueError(f"No headers found in drug list file: {path}")
        selected_rxcui_col, selected_label_col = select_drug_list_columns(
            headers, rxcui_column=rxcui_column, label_column=label_column
        )

        for row in reader:
            drug_name = (row.get(selected_label_col) or "").strip()
            input_rxcui = (row.get(selected_rxcui_col) or "").strip()
            ingredient_ids = set()
            method = "unresolved"

            if input_rxcui and input_rxcui in ingredient_name:
                ingredient_ids = {input_rxcui}
                method = "input_rxcui_ingredient"
            elif input_rxcui and input_rxcui in product_to_ingredients:
                ingredient_ids = set(product_to_ingredients[input_rxcui])
                method = "input_rxcui_product_to_ingredient"
            else:
                ingredient_ids, method = resolve_name_to_ingredients(
                    drug_name,
                    ingredient_name_index,
                    brand_name_index=brand_name_index,
                )

            ingredient_ids, family_expanded = expand_family_ingredient_ids_with_flag(
                ingredient_ids,
                drug_name,
                ingredient_name,
            )
            output_ids = set(ingredient_ids)
            if (
                input_rxcui
                and input_rxcui in ingredient_name
                and input_rxcui in ingredient_ids
                and len(ingredient_ids) > 1
                and not family_expanded
            ):
                output_ids = {input_rxcui}

            if ingredient_ids:
                selected_ingredient_ids.update(ingredient_ids)
            if output_ids:
                for ingredient_id in ingredient_ids:
                    if family_expanded:
                        canonical_output_ids_by_member[ingredient_id].add(ingredient_id)
                    else:
                        canonical_output_ids_by_member[ingredient_id].update(output_ids)
            if drug_name and len(output_ids) == 1:
                for output_id in output_ids:
                    output_labels_by_id[output_id].add(drug_name)
            resolved_rows.append(
                {
                    "drug_name": drug_name,
                    "input_rxcui": input_rxcui,
                    "ingredient_ids": sorted(ingredient_ids),
                    "output_ids": sorted(output_ids),
                    "method": method,
                }
            )

    return {
        "allowed_input_rxcuis": allowed_input_rxcuis,
        "selected_ingredient_ids": selected_ingredient_ids,
        "ingredient_name": ingredient_name,
        "ingredient_name_index": ingredient_name_index,
        "product_to_ingredients": product_to_ingredients,
        "brand_name_index": brand_name_index,
        "ingredient_brand_names": {
            ingredient_id: sorted(names)
            for ingredient_id, names in ingredient_brand_names.items()
        },
        "canonical_output_ids_by_member": {
            ingredient_id: sorted(output_ids)
            for ingredient_id, output_ids in canonical_output_ids_by_member.items()
        },
        "output_labels_by_id": {
            output_id: sorted(labels)
            for output_id, labels in output_labels_by_id.items()
        },
        "resolved_rows": resolved_rows,
    }


def select_drug_list_columns(headers, rxcui_column=None, label_column=None):
    selected_rxcui_col = rxcui_column
    selected_label_col = label_column

    if selected_rxcui_col is not None and selected_rxcui_col not in headers:
        raise ValueError(
            f"Requested RxCUI column '{selected_rxcui_col}' not found. Headers: {headers}"
        )
    if selected_label_col is not None and selected_label_col not in headers:
        raise ValueError(
            f"Requested label column '{selected_label_col}' not found. Headers: {headers}"
        )

    if selected_rxcui_col is None:
        for header in headers:
            header_lower = header.lower()
            if "rxcui" in header_lower or "rxnorm" in header_lower:
                selected_rxcui_col = header
    if selected_rxcui_col is None:
        raise ValueError(
            f"Could not auto-detect an RxCUI column. Headers: {headers}"
        )

    if selected_label_col is None:
        for header in headers:
            header_lower = header.lower()
            if "drug" in header_lower or "name" in header_lower:
                selected_label_col = header
                break
    if selected_label_col is None:
        selected_label_col = headers[0]

    return selected_rxcui_col, selected_label_col


def load_drug_list(path, rxcui_column=None, label_column=None):
    import csv

    allowed = set()
    label_to_rxcuis = {}
    component_to_rxcuis = {}
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        if not headers:
            raise ValueError(f"No headers found in drug list file: {path}")

        selected_rxcui_col, selected_label_col = select_drug_list_columns(
            headers, rxcui_column=rxcui_column, label_column=label_column
        )

        for row in reader:
            value = (row.get(selected_rxcui_col) or "").strip()
            if not value.isdigit():
                continue
            allowed.add(value)

            label = (row.get(selected_label_col) or "").strip()
            for key in iter_label_match_keys(label):
                label_to_rxcuis.setdefault(key, set()).add(value)

            component_key = normalized_component_key(label, strip_suffixes=True)
            if component_key:
                component_to_rxcuis.setdefault(component_key, set()).add(value)

    return allowed, label_to_rxcuis, component_to_rxcuis


def fallback_drug_list_rxcuis(
    drug_label, ingredient_name, label_to_rxcuis, component_to_rxcuis, max_matches=3
):
    candidate_sets = []
    for value in (drug_label, ingredient_name):
        if not value:
            continue
        for key in iter_label_match_keys(value):
            matches = label_to_rxcuis.get(key)
            if matches:
                candidate_sets.append(matches)
        component_key = normalized_component_key(value, strip_suffixes=True)
        if component_key:
            matches = component_to_rxcuis.get(component_key)
            if matches:
                candidate_sets.append(matches)

    if not candidate_sets:
        return []

    resolved = sorted({rxcui for matches in candidate_sets for rxcui in matches})
    if len(resolved) > max_matches:
        return []
    return resolved


def resolve_drug_row_rxcuis(
    drug_label,
    ingredient_name,
    source_rxcuis,
    allowed_rxcuis,
    label_to_rxcuis,
    component_to_rxcuis,
    explode_combo_ingredients=True,
):
    source_rxcuis = sorted({code for code in source_rxcuis if code})
    allowed_source_rxcuis = [code for code in source_rxcuis if code in allowed_rxcuis]
    if allowed_source_rxcuis:
        return allowed_source_rxcuis

    matched_allowed_rxcuis = [
        code
        for code in fallback_drug_list_rxcuis(
            drug_label,
            ingredient_name,
            label_to_rxcuis,
            component_to_rxcuis,
        )
        if code in allowed_rxcuis
    ]
    if explode_combo_ingredients and len(source_rxcuis) > 1 and matched_allowed_rxcuis:
        return source_rxcuis
    return matched_allowed_rxcuis


def resolve_drug_row_ingredient_ids(
    drug_label,
    ingredient_label,
    source_ingredient_ids,
    allowed_ingredient_ids,
    ingredient_name,
    ingredient_name_index,
    brand_name_index=None,
    canonical_output_ids_by_member=None,
):
    def canonicalize(ids):
        resolved = set()
        for code in ids:
            mapped = (canonical_output_ids_by_member or {}).get(code)
            if mapped:
                resolved.update(mapped)
            else:
                resolved.add(code)
        return sorted(resolved)

    source_ingredient_ids = sorted({code for code in source_ingredient_ids if code})
    allowed_source_ids = [code for code in source_ingredient_ids if code in allowed_ingredient_ids]
    if allowed_source_ids:
        return canonicalize(allowed_source_ids)

    resolved_ids = set()
    for value in (ingredient_label, drug_label):
        ids, _method = resolve_name_to_ingredients(
            value,
            ingredient_name_index,
            brand_name_index=brand_name_index,
        )
        resolved_ids.update(ids)
    if resolved_ids:
        resolved_ids = expand_family_ingredient_ids(
            resolved_ids,
            ingredient_label or drug_label,
            ingredient_name,
        )
    filtered_ids = [code for code in resolved_ids if code in allowed_ingredient_ids]
    return canonicalize(filtered_ids)
