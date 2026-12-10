#!/usr/bin/env python3

import argparse
import csv
import json
import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from _paths import repo_path


DEFAULT_OUT_PATH = repo_path("data", "reference", "glp1_target_drugs.csv")

GLP1_INGREDIENTS = [
    ("60548", "exenatide"),
    ("475968", "liraglutide"),
    ("1440051", "lixisenatide"),
    ("1551291", "dulaglutide"),
    ("1991302", "semaglutide"),
    ("2601723", "tirzepatide"),
    ("1534763", "albiglutide"),
]

RXNAV_PRODUCT_TTYS = ("SCD", "SBD", "GPCK", "BPCK")
BRANDED_PRODUCT_TTYS = {"SBD", "BPCK"}
ALIAS_TYPE_PRIORITY = {
    "brand": 0,
    "generic_title": 1,
    "combo_brand": 2,
    "dailymed_title": 3,
    "manual_ingredient": 4,
}
GENERIC_FORM_KEYWORDS = (
    "AUTO-INJECTOR",
    "PEN INJECTOR",
    "INJECTION",
    "TABLET",
    "CARTRIDGE",
    "SOLUTION",
    "SUSPENSION",
)


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Rebuild the GLP-1 DailyMed reference by walking RxNorm product concepts "
            "and collecting SPL Set IDs from the RxNorm API."
        )
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT_PATH,
        help="Output CSV path.",
    )
    parser.add_argument(
        "--existing",
        type=Path,
        default=DEFAULT_OUT_PATH,
        help=(
            "Existing reference CSV used as a metadata cache for already-known Set IDs. "
            "Missing Set IDs discovered live are synthesized and added."
        ),
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=20.0,
        help="Timeout in seconds for each RxNorm API request.",
    )
    return parser.parse_args()


def fetch_json(url: str, timeout: float) -> dict:
    request = Request(url, headers={"User-Agent": "faers-glp1-reference"})
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


@lru_cache(maxsize=None)
def rxnav_all_related(ingredient_rxcui: str, timeout: float) -> dict:
    return fetch_json(
        f"https://rxnav.nlm.nih.gov/REST/rxcui/{quote(ingredient_rxcui)}/allrelated.json",
        timeout=timeout,
    )


@lru_cache(maxsize=None)
def rxnav_all_properties(rxcui: str, timeout: float) -> dict:
    return fetch_json(
        f"https://rxnav.nlm.nih.gov/REST/rxcui/{quote(rxcui)}/allProperties.json?prop=all",
        timeout=timeout,
    )


@lru_cache(maxsize=None)
def rxnav_ndc_properties(rxcui: str, timeout: float) -> dict:
    return fetch_json(
        f"https://rxnav.nlm.nih.gov/REST/ndcproperties.json?id={quote(rxcui)}",
        timeout=timeout,
    )


def load_existing_reference(path: Path):
    cached_rows_by_setid = defaultdict(list)
    manual_rows_by_ingredient = defaultdict(list)
    if not path.exists():
        return cached_rows_by_setid, manual_rows_by_ingredient
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            ingredient_id = (row.get("RxCUI") or "").strip()
            set_id = (row.get("SetID") or "").strip()
            source = (row.get("Source") or "").strip()
            if set_id:
                if source != "RxNorm API":
                    cached_rows_by_setid[(ingredient_id, set_id)].append(dict(row))
            elif ingredient_id:
                manual_rows_by_ingredient[ingredient_id].append(dict(row))
    return cached_rows_by_setid, manual_rows_by_ingredient


def format_product_rxcuis(values):
    normalized = sorted({(value or "").strip() for value in values if (value or "").strip()})
    return "|".join(normalized)


def concept_groups_by_tty(all_related_payload: dict):
    groups = {}
    for group in all_related_payload.get("allRelatedGroup", {}).get("conceptGroup", []):
        tty = (group.get("tty") or "").strip()
        concepts = group.get("conceptProperties") or []
        if tty and concepts:
            groups[tty] = concepts
    return groups


def get_product_concepts(ingredient_rxcui: str, timeout: float):
    product_concepts = {}
    concept_groups = concept_groups_by_tty(rxnav_all_related(ingredient_rxcui, timeout))
    for tty in RXNAV_PRODUCT_TTYS:
        for concept in concept_groups.get(tty, []):
            product_rxcui = (concept.get("rxcui") or "").strip()
            if not product_rxcui:
                continue
            product_concepts[product_rxcui] = {
                "tty": tty,
                "name": (concept.get("name") or "").strip(),
                "synonym": (concept.get("synonym") or "").strip(),
            }
    return product_concepts


def properties_by_name(product_rxcui: str, timeout: float):
    payload = rxnav_all_properties(product_rxcui, timeout)
    grouped = defaultdict(list)
    for prop in payload.get("propConceptGroup", {}).get("propConcept", []):
        name = (prop.get("propName") or "").strip()
        value = (prop.get("propValue") or "").strip()
        if name and value:
            grouped[name].append(value)
    return grouped


def split_dose_suffix(text: str):
    value = re.sub(r"\s+", " ", (text or "").strip())
    if not value:
        return ""
    if "[" in value and "]" in value:
        bracket_match = re.search(r"\[([^\]]+)\]", value)
        if bracket_match:
            return bracket_match.group(1).strip().upper()
    match = re.match(r"^([A-Za-z][A-Za-z0-9/.\-]*(?: [A-Za-z][A-Za-z0-9/.\-]*)*)(?=\s+\d)", value)
    if match:
        return match.group(1).strip().upper()
    match = re.match(r"^([A-Za-z][A-Za-z0-9/.\-]*(?: [A-Za-z][A-Za-z0-9/.\-]*)*)", value)
    if match:
        return match.group(1).strip().upper()
    return ""


def infer_generic_alias(concept_name: str, ingredient_name: str):
    upper_name = (concept_name or "").upper()
    for keyword in GENERIC_FORM_KEYWORDS:
        if keyword in upper_name:
            if keyword == "SOLUTION" and "INJECTION" in upper_name:
                return f"{ingredient_name.upper()} INJECTION, SOLUTION"
            return f"{ingredient_name.upper()} {keyword}"
    return ingredient_name.upper()


def derive_aliases(product_rxcui: str, ingredient_name: str, product_concept: dict, timeout: float):
    props = properties_by_name(product_rxcui, timeout)
    tty = product_concept["tty"]
    aliases = set()

    if tty in BRANDED_PRODUCT_TTYS:
        for value in (
            props.get("Prescribable Synonym", [])
            + props.get("RxNorm Synonym", [])
            + props.get("RXNAV_STR", [])
            + [product_concept.get("synonym") or "", product_concept.get("name") or ""]
        ):
            alias = split_dose_suffix(value)
            if alias and not alias.startswith(ingredient_name.upper()):
                aliases.add(alias)
    else:
        generic_alias = infer_generic_alias(product_concept.get("name") or "", ingredient_name)
        if generic_alias:
            aliases.add(generic_alias)

    if not aliases:
        fallback = infer_generic_alias(product_concept.get("name") or "", ingredient_name)
        if fallback:
            aliases.add(fallback)
    return sorted(aliases)


def labeler_from_ndc_property(ndc_property: dict):
    for prop in ndc_property.get("propertyConceptList", {}).get("propertyConcept", []):
        if (prop.get("propName") or "").strip() == "LABELER":
            return (prop.get("propValue") or "").strip()
    return ""


def discover_setids_for_product(product_rxcui: str, timeout: float):
    payload = rxnav_ndc_properties(product_rxcui, timeout)
    discovered = {}
    for ndc_property in payload.get("ndcPropertyList", {}).get("ndcProperty", []):
        set_id = (ndc_property.get("splSetIdItem") or "").strip()
        if not set_id:
            continue
        labeler = labeler_from_ndc_property(ndc_property)
        existing = discovered.setdefault(
            set_id,
            {
                "set_id": set_id,
                "labelers": set(),
            },
        )
        if labeler:
            existing["labelers"].add(labeler)
    return discovered


def alias_type_for_value(alias: str, ingredient_name: str):
    upper_alias = alias.upper()
    if upper_alias.startswith(ingredient_name.upper()):
        return "generic_title"
    return "brand"


def synthesize_title(alias_values, labelers):
    alias_text = " / ".join(alias_values)
    labeler_text = " / ".join(sorted(labelers))
    if alias_text and labeler_text:
        return f"{alias_text} [{labeler_text.upper()}]"
    return alias_text


def sort_rows(rows):
    ingredient_order = {ingredient_id: index for index, (ingredient_id, _name) in enumerate(GLP1_INGREDIENTS)}

    def key(row):
        ingredient_id = (row.get("RxCUI") or "").strip()
        alias_type = (row.get("AliasType") or "").strip()
        set_id = (row.get("SetID") or "").strip()
        published = (row.get("PublishedDate") or "").strip()
        return (
            ingredient_order.get(ingredient_id, len(ingredient_order)),
            set_id or "~",
            ALIAS_TYPE_PRIORITY.get(alias_type, 99),
            -int(published.replace("-", "")) if published else 0,
            (row.get("Drug") or "").strip(),
        )

    return sorted(rows, key=key)


def build_reference_rows(existing_rows_by_setid, manual_rows_by_ingredient, timeout: float):
    output_rows = []
    fieldnames = [
        "Drug",
        "RxCUI",
        "Ingredient",
        "AliasType",
        "Source",
        "PublishedDate",
        "ProductRxCUI",
        "SetID",
        "Title",
    ]

    for ingredient_rxcui, ingredient_name in GLP1_INGREDIENTS:
        existing_aliases = {
            (row.get("Drug") or "").strip().upper()
            for (cached_ingredient_id, _set_id), cached_rows in existing_rows_by_setid.items()
            if cached_ingredient_id == ingredient_rxcui
            for row in cached_rows
            if (row.get("Drug") or "").strip()
        }
        existing_aliases.update(
            (row.get("Drug") or "").strip().upper()
            for row in manual_rows_by_ingredient.get(ingredient_rxcui, [])
            if (row.get("Drug") or "").strip()
        )
        product_concepts = get_product_concepts(ingredient_rxcui, timeout)
        discovered_setids = defaultdict(
            lambda: {
                "aliases": set(),
                "labelers": set(),
                "product_rxcuis": set(),
            }
        )

        for product_rxcui, product_concept in product_concepts.items():
            aliases = derive_aliases(product_rxcui, ingredient_name, product_concept, timeout)
            setids = discover_setids_for_product(product_rxcui, timeout)
            for set_id, info in setids.items():
                discovered_setids[set_id]["aliases"].update(aliases)
                discovered_setids[set_id]["labelers"].update(info["labelers"])
                discovered_setids[set_id]["product_rxcuis"].add(product_rxcui)

        if not discovered_setids and manual_rows_by_ingredient.get(ingredient_rxcui):
            output_rows.extend(manual_rows_by_ingredient[ingredient_rxcui])
            continue

        for set_id, discovered in discovered_setids.items():
            cached_rows = existing_rows_by_setid.get((ingredient_rxcui, set_id))
            if cached_rows:
                product_rxcuis = format_product_rxcuis(discovered["product_rxcuis"])
                for row in cached_rows:
                    cached_row = dict(row)
                    if product_rxcuis:
                        cached_row["ProductRxCUI"] = product_rxcuis
                    output_rows.append(cached_row)
                continue

            aliases = sorted(discovered["aliases"])
            novel_aliases = [alias for alias in aliases if alias.upper() not in existing_aliases]
            if aliases and not novel_aliases:
                continue
            aliases = novel_aliases or aliases
            if not aliases:
                aliases = [ingredient_name.upper()]
            title = synthesize_title(aliases, discovered["labelers"])
            for alias in aliases:
                output_rows.append(
                    {
                        "Drug": alias,
                        "RxCUI": ingredient_rxcui,
                        "Ingredient": ingredient_name,
                        "AliasType": alias_type_for_value(alias, ingredient_name),
                        "Source": "RxNorm API",
                        "PublishedDate": "",
                        "ProductRxCUI": format_product_rxcuis(discovered["product_rxcuis"]),
                        "SetID": set_id,
                        "Title": title,
                    }
                )
                existing_aliases.add(alias.upper())

        for manual_row in manual_rows_by_ingredient.get(ingredient_rxcui, []):
            output_rows.append(manual_row)

    return fieldnames, sort_rows(output_rows)


def main():
    args = parse_args()
    existing_rows_by_setid, manual_rows_by_ingredient = load_existing_reference(args.existing)
    fieldnames, rows = build_reference_rows(
        existing_rows_by_setid=existing_rows_by_setid,
        manual_rows_by_ingredient=manual_rows_by_ingredient,
        timeout=args.timeout,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} rows to: {args.out}")


if __name__ == "__main__":
    main()
