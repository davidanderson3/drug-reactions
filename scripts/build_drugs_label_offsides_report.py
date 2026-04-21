#!/usr/bin/env python3
"""
Build a drugs-list evidence report using label data + OFFSIDES only.

The script seeds from drugs.csv (or another drug-list CSV), resolves each row
to ingredient RxCUI(s), then evaluates ingredient/effect pairs supported by:
- label-derived evidence from product_adverse_effect
- OFFSIDES reporting-signal evidence

No high_confidence file is used.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import quote
from urllib.request import Request, urlopen

from _paths import repo_path
from _source_requirements import require_sources


Pair = Tuple[str, str]  # (ingredient_id, effect_meddra_id)

DASH_TRANSLATION = str.maketrans({"–": "-", "—": "-", "‑": "-"})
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
FAMILY_EXPANSION_RULES = {
    "insulin": lambda normalized_name: normalized_name.startswith("insulin"),
}
RXNAV_PRODUCT_TTYS = {
    "SCD",
    "SBD",
    "GPCK",
    "BPCK",
    "SCDG",
    "SBDG",
    "SCDGP",
    "SBDGP",
    "SCDC",
    "SBDC",
    "SCDF",
    "SBDF",
    "SCDFP",
    "SBDFP",
}
MANUAL_MEDDRA_NAME_OVERRIDES = {
    "10006068": "Bromides measurement",
    "10009226": "Chloride measurement",
    "10011612": "Copper measurement",
    "10012769": "Disseminated intravascular coagulation",
    "10014139": "Electroconvulsive therapy",
    "10016272": "Iron measurement",
    "10017735": "Passing flatus",
    "10018213": "Glomerular filtration rate",
    "10021270": "Immunoglobulin G measurement",
    "10022400": "International normalized ratio",
    "10023271": "Potassium measurement",
    "10024054": "Low density lipoprotein cholesterol measurement",
    "10024985": "Lumbar puncture",
    "10033336": "Phosphorus measurement",
    "10033746": "Parity finding",
    "10034772": "Hydrogen ion concentration",
    "10039249": "Respiratory tract infection",
    "10039769": "Selenium measurement",
    "10041458": "Single photon emission computed tomography",
    "10046848": "Urinary tract infection",
    "10047667": "VLDL cholesterol measurement",
    "10087193": "Next generation sequencing",
}
NON_REACTION_MEDDRA_IDS = {
    "10006068",  # Bromides measurement
    "10009226",  # Chloride measurement
    "10011612",  # Copper measurement
    "10014139",  # Electroconvulsive therapy
    "10016272",  # Iron measurement
    "10018213",  # Glomerular filtration rate
    "10021270",  # Immunoglobulin G measurement
    "10022400",  # International normalized ratio
    "10023271",  # Potassium measurement
    "10024054",  # LDL measurement
    "10024985",  # Lumbar puncture
    "10033336",  # Phosphorus measurement
    "10033746",  # Parity finding
    "10034772",  # Hydrogen ion concentration
    "10039769",  # Selenium measurement
    "10041458",  # SPECT
    "10047667",  # VLDL measurement
    "10087193",  # NGS
}
NON_REACTION_EFFECT_NAMES = {
    "Adverse drug reaction",
    "Adverse reaction",
    "Amylase",
    "Amylase increased",
    "Anesthesia",
    "Blood calcitonin",
    "Blood calcitonin increased",
    "Blood glucose",
    "Blood pressure",
    "Cardiac disorder",
    "Cardiovascular evaluation",
    "Coronary revascularization",
    "Diabetes",
    "Diabetic",
    "Elderly",
    "Eye disorder",
    "Fasting",
    "Gastrointestinal disorder",
    "Glucagon",
    "Glucose",
    "Heart rate",
    "Heart rate increased",
    "Hospitalisation",
    "Hospitalization",
    "Immune system disorder",
    "Infant",
    "Injection",
    "Injury",
    "Insulin",
    "Investigation",
    "LDL cholesterol",
    "Lipase",
    "Lipase increased",
    "Magnesium",
    "Missed dose",
    "Nervous",
    "Nervous system disorder",
    "Oral contraceptive",
    "Overdose",
    "Pancreatic enzymes",
    "Paracetamol",
    "Plasma glucose",
    "Pregnancy",
    "Sedation",
    "Sodium",
    "Thyroxine",
    "Vascular disorder",
    "Weight",
}
ONSIDES_SECTION_GROUP_LABELS = {
    "adverse_reactions": "Adverse reactions",
    "warnings": "Warnings",
    "contraindications": "Contraindications",
    "indications": "Indications",
    "drug_interactions": "Drug interactions",
}
ONSIDES_SECTION_GROUP_CODES = {
    "adverse_reactions": {"AR", "AE", "NA"},
    "warnings": {"BW", "WP", "WA", "PR"},
    "contraindications": {"CI"},
    "indications": {"IND"},
    "drug_interactions": {"DI"},
}
ONSIDES_SECTION_GROUP_ORDER = tuple(ONSIDES_SECTION_GROUP_LABELS.keys())
ONSIDES_LABEL_SECTION_TO_GROUP = {
    section_code: group
    for group, codes in ONSIDES_SECTION_GROUP_CODES.items()
    for section_code in codes
}


@dataclass
class OffsidesStats:
    prr: Optional[float]
    prr_error: Optional[float]
    mean_reporting_frequency: Optional[float]
    condition_name: str
    supporting_rows: int = 0


@dataclass
class DrugInputRow:
    row_index: int
    drug_name: str
    input_rxcui: str


@dataclass
class ResolvedDrugRow:
    row_index: int
    drug_name: str
    input_rxcui: str
    ingredient_ids: Set[str]
    match_method: str


def as_float(value: str) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def read_dict_csv(path: Path, encoding: str = "utf-8") -> Iterable[dict]:
    with path.open("r", newline="", encoding=encoding) as f:
        yield from csv.DictReader(f)


def _meddra_sort_key(value: str) -> Tuple[int, object]:
    return (0, int(value)) if value.isdigit() else (1, value)


def sorted_join(values: Iterable[str]) -> str:
    cleaned = [value for value in values if value]
    return " | ".join(sorted(cleaned, key=_meddra_sort_key))


def has_combo_context(ingredient_ids: Set[str], match_method: str) -> bool:
    return len(ingredient_ids) > 1 and "family_expand" not in (match_method or "")


def clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
    return max(lower, min(upper, value))


def compute_offsides_confidence(prr: Optional[float], prr_error: Optional[float]) -> float:
    """
    Convert OFFSIDES disproportionality into a 0..1 confidence-like score.

    The score is based on the 95% lower confidence bound of PRR on the log scale.
    A lower bound of 1.0 maps to 0, and a lower bound of 10.0 maps to 1.
    """
    if prr is None or prr <= 1.0:
        return 0.0

    log_prr = math.log(prr)
    if prr_error is not None and prr_error >= 0:
        log_prr -= 1.96 * prr_error

    if log_prr <= 0.0:
        return 0.0

    return clamp(log_prr / math.log(10.0))


def compute_ensemble_confidence(
    label_support_ratio: float,
    has_label_support: bool,
    off: Optional[OffsidesStats],
    in_offsides: bool,
) -> float:
    components: List[float] = []
    if has_label_support:
        components.append(label_support_ratio)
    if in_offsides:
        components.append(compute_offsides_confidence(off.prr if off else None, off.prr_error if off else None))
    return sum(components) / len(components) if components else 0.0


def normalize_drug_name(text: str) -> str:
    normalized = (text or "").lower().translate(DASH_TRANSLATION).strip()
    normalized = normalized.replace("&", " and ")
    normalized = re.sub(r"[^a-z0-9+\-/, ]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip(" ,")
    return normalized


def candidate_drug_name_variants(drug_name: str) -> List[str]:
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

    variants: List[str] = []
    seen: Set[str] = set()
    for candidate in candidates:
        norm = normalize_drug_name(candidate)
        if norm and norm not in seen:
            seen.add(norm)
            variants.append(norm)
    return variants


def split_combo_variant(normalized_variant: str) -> List[str]:
    parts = re.split(r"\s*(?:\+|/|\band\b|\bwith\b|\bplus\b)\s*", normalized_variant)
    if len(parts) <= 1 and " - " in normalized_variant:
        parts = [p.strip() for p in normalized_variant.split(" - ")]
    if len(parts) <= 1 and "-" in normalized_variant and " " not in normalized_variant:
        parts = [p.strip() for p in normalized_variant.split("-")]

    cleaned_parts = [p.strip(" ,") for p in parts if p.strip(" ,")]
    return cleaned_parts if len(cleaned_parts) > 1 else []


def build_meddra_name_cache_from_mrconso(mrconso_path: Path, cache_path: Path) -> None:
    tty_priority = {"PT": 0, "LLT": 1}
    best_rank: Dict[str, Tuple[int, int, str]] = {}
    names: Dict[str, str] = {}

    print(f"Building MedDRA cache from MRCONSO: {mrconso_path}")
    with mrconso_path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            parts = line.rstrip("\n").split("|")
            if len(parts) < 15:
                continue
            if parts[11] != "MDR":  # SAB
                continue
            if parts[1] != "ENG":  # LAT
                continue

            code = parts[13]
            term = parts[14]
            if not term:
                continue

            tty = parts[12]
            ispref_rank = 0 if parts[6] == "Y" else 1  # ISPREF
            rank = (tty_priority.get(tty, 2), ispref_rank, term)

            if code not in best_rank or rank < best_rank[code]:
                best_rank[code] = rank
                names[code] = term

    tmp_cache = cache_path.with_suffix(cache_path.suffix + ".tmp")
    with tmp_cache.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["meddra_id", "meddra_name"])
        for meddra_id in sorted(names, key=_meddra_sort_key):
            writer.writerow([meddra_id, names[meddra_id]])
    tmp_cache.replace(cache_path)
    print(f"Wrote {len(names)} MedDRA names to cache: {cache_path}")


def ensure_meddra_name_cache(mrconso_path: Path, cache_path: Path, rebuild_cache: bool = False) -> None:
    if cache_path.exists() and not rebuild_cache:
        if not mrconso_path.exists() or cache_path.stat().st_mtime >= mrconso_path.stat().st_mtime:
            return
        print(f"MRCONSO is newer than cache, rebuilding: {cache_path}")

    if not mrconso_path.exists():
        raise FileNotFoundError(
            (
                f"MRCONSO file not found at '{mrconso_path}' and MedDRA cache is missing/outdated at '{cache_path}'. "
                "Obtain a licensed UMLS release from NLM, extract MRCONSO.RRF, then pass --mrconso "
                "/path/to/MRCONSO.RRF or place it at the default path. See README.md: "
                "'Getting Missing External Sources'."
            )
        )

    build_meddra_name_cache_from_mrconso(mrconso_path, cache_path)


def load_meddra_name_map(
    mrconso_path: Path, cache_path: Path, meddra_ids: Set[str], rebuild_cache: bool = False
) -> Dict[str, str]:
    ensure_meddra_name_cache(mrconso_path=mrconso_path, cache_path=cache_path, rebuild_cache=rebuild_cache)

    names: Dict[str, str] = {}
    for row in read_dict_csv(cache_path):
        code = row["meddra_id"]
        if code in meddra_ids:
            names[code] = row["meddra_name"]
    for code, override_name in MANUAL_MEDDRA_NAME_OVERRIDES.items():
        if code in meddra_ids:
            names[code] = override_name
    return names


def canonicalize_effect_name(effect_id: str, effect_name: str) -> str:
    return (MANUAL_MEDDRA_NAME_OVERRIDES.get(effect_id) or effect_name or "").strip()


def is_non_reaction_effect(effect_id: str, effect_name: str) -> bool:
    if effect_id in NON_REACTION_MEDDRA_IDS:
        return True
    cleaned = (effect_name or "").strip()
    if cleaned in NON_REACTION_EFFECT_NAMES:
        return True
    normalized = cleaned.lower()
    return any(
        marker in normalized
        for marker in (
            " measurement",
            " concentration",
            " ratio",
            " puncture",
            " tomography",
            " therapy",
            " sequencing",
            " lipoprotein cholesterol",
            " parity finding",
        )
    )


def normalize_onsides_section_groups(raw_value: str) -> Tuple[str, ...]:
    if not raw_value.strip():
        return ONSIDES_SECTION_GROUP_ORDER
    values = []
    seen = set()
    for token in raw_value.replace("|", ",").split(","):
        normalized = token.strip().lower().replace(" ", "_")
        if not normalized:
            continue
        if normalized not in ONSIDES_SECTION_GROUP_LABELS:
            raise ValueError(
                "Unknown OnSIDES section group "
                f"'{token.strip()}'. Expected one of: {', '.join(ONSIDES_SECTION_GROUP_ORDER)}"
            )
        if normalized not in seen:
            seen.add(normalized)
            values.append(normalized)
    return tuple(values)


def load_drug_rows(
    path: Path, rxcui_column: Optional[str] = None, drug_name_column: Optional[str] = None
) -> Tuple[List[DrugInputRow], str, str]:
    with path.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        if not headers:
            raise ValueError(f"No headers found in drug list file: {path}")

        selected_rxcui_col = rxcui_column
        if selected_rxcui_col is None:
            for h in headers:
                h_lower = h.lower()
                if "rxcui" in h_lower or "rxnorm" in h_lower:
                    selected_rxcui_col = h
                    break
        if selected_rxcui_col is None:
            raise ValueError(
                "Could not auto-detect an RxCUI column in drug list file. "
                "Pass --drug-rxcui-column explicitly."
            )
        if selected_rxcui_col not in headers:
            raise ValueError(
                f"Requested RxCUI column '{selected_rxcui_col}' not found in {path}. Headers: {headers}"
            )

        selected_name_col = drug_name_column
        if selected_name_col is None:
            for h in headers:
                if h != selected_rxcui_col:
                    selected_name_col = h
                    break
        if selected_name_col is None:
            selected_name_col = selected_rxcui_col
        if selected_name_col not in headers:
            raise ValueError(
                f"Requested drug-name column '{selected_name_col}' not found in {path}. Headers: {headers}"
            )

        rows: List[DrugInputRow] = []
        for i, row in enumerate(reader, start=1):
            drug_name = (row.get(selected_name_col, "") or "").strip()
            input_rxcui = (row.get(selected_rxcui_col, "") or "").strip()
            if not drug_name and not input_rxcui:
                continue
            rows.append(DrugInputRow(row_index=i, drug_name=drug_name, input_rxcui=input_rxcui))

    return rows, selected_rxcui_col, selected_name_col


def load_ingredient_vocab(path: Path) -> Tuple[Dict[str, str], Dict[str, Set[str]]]:
    ingredient_name: Dict[str, str] = {}
    ingredient_name_index: Dict[str, Set[str]] = defaultdict(set)

    for row in read_dict_csv(path):
        ingredient_id = (row.get("rxnorm_id", "") or "").strip()
        name = (row.get("rxnorm_name", "") or "").strip()
        # Keep only numeric RxNorm IDs to avoid OMOP-prefixed values.
        if not ingredient_id or not ingredient_id.isdigit() or not name:
            continue

        ingredient_name[ingredient_id] = name
        norm_name = normalize_drug_name(name)
        if norm_name:
            ingredient_name_index[norm_name].add(ingredient_id)

    return ingredient_name, ingredient_name_index


def load_product_to_ingredients(path: Path) -> Dict[str, Set[str]]:
    product_to_ingredients: Dict[str, Set[str]] = defaultdict(set)
    for row in read_dict_csv(path):
        product_id = (row.get("product_id", "") or "").strip()
        ingredient_id = (row.get("ingredient_id", "") or "").strip()
        if product_id and ingredient_id:
            product_to_ingredients[product_id].add(ingredient_id)
    return product_to_ingredients


def resolve_name_to_ingredients(
    drug_name: str, ingredient_name_index: Dict[str, Set[str]]
) -> Tuple[Set[str], str]:
    variants = candidate_drug_name_variants(drug_name)

    for i, variant in enumerate(variants):
        ids = ingredient_name_index.get(variant, set())
        if len(ids) == 1:
            method = "drug_name_exact" if i == 0 else "drug_name_cleaned"
            return set(ids), method

    for variant in variants:
        parts = split_combo_variant(variant)
        if not parts:
            continue

        combo_ids: Set[str] = set()
        all_parts_match = True
        for part in parts:
            ids = ingredient_name_index.get(part, set())
            if len(ids) != 1:
                all_parts_match = False
                break
            combo_ids.update(ids)

        if all_parts_match and combo_ids:
            return combo_ids, "drug_name_combo_split"

    return set(), ""


def expand_family_ingredient_ids(
    ingredient_ids: Set[str],
    drug_name: str,
    ingredient_name: Dict[str, str],
) -> Set[str]:
    expanded = set(ingredient_ids)
    for variant in candidate_drug_name_variants(drug_name):
        rule = FAMILY_EXPANSION_RULES.get(variant)
        if rule is None:
            continue
        for ingredient_id, name in ingredient_name.items():
            if rule(normalize_drug_name(name)):
                expanded.add(ingredient_id)
    return expanded


def fetch_rxnav_json(url: str, timeout: float) -> dict:
    request = Request(url, headers={"User-Agent": "faers-rxnav-fallback"})
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def rxnav_name_lookup(query: str, timeout: float, cache: Dict[str, List[str]]) -> List[str]:
    if query in cache:
        return cache[query]

    data = fetch_rxnav_json(f"https://rxnav.nlm.nih.gov/REST/rxcui.json?name={quote(query)}", timeout=timeout)
    ids = data.get("idGroup", {}).get("rxnormId", []) or []
    cache[query] = [value for value in ids if value]
    return cache[query]


def rxnav_all_related(rxcui: str, timeout: float, cache: Dict[str, dict]) -> dict:
    if rxcui not in cache:
        cache[rxcui] = fetch_rxnav_json(
            f"https://rxnav.nlm.nih.gov/REST/rxcui/{quote(rxcui)}/allrelated.json",
            timeout=timeout,
        )
    return cache[rxcui]


def rxnav_related_to_local_ingredients(
    seed_rxcui: str,
    ingredient_name: Dict[str, str],
    ingredient_name_index: Dict[str, Set[str]],
    product_to_ingredients: Dict[str, Set[str]],
    timeout: float,
    related_cache: Dict[str, dict],
) -> Set[str]:
    out: Set[str] = set()
    related = rxnav_all_related(seed_rxcui, timeout=timeout, cache=related_cache)
    for group in related.get("allRelatedGroup", {}).get("conceptGroup", []):
        tty = (group.get("tty", "") or "").strip()
        for concept in group.get("conceptProperties") or []:
            concept_rxcui = (concept.get("rxcui", "") or "").strip()
            concept_name = (concept.get("name", "") or "").strip()

            if concept_rxcui in ingredient_name:
                out.add(concept_rxcui)

            if concept_rxcui in product_to_ingredients:
                out.update(product_to_ingredients[concept_rxcui])

            if concept_name:
                out.update(ingredient_name_index.get(normalize_drug_name(concept_name), set()))

            # Product-like concepts can often be back-mapped to local ingredients.
            if tty in RXNAV_PRODUCT_TTYS and concept_rxcui in product_to_ingredients:
                out.update(product_to_ingredients[concept_rxcui])
    return out


def resolve_with_rxnav_fallback(
    row: DrugInputRow,
    ingredient_name: Dict[str, str],
    ingredient_name_index: Dict[str, Set[str]],
    product_to_ingredients: Dict[str, Set[str]],
    timeout: float,
    name_cache: Dict[str, List[str]],
    related_cache: Dict[str, dict],
) -> Tuple[Set[str], str]:
    if row.input_rxcui.isdigit():
        ingredient_ids = rxnav_related_to_local_ingredients(
            row.input_rxcui,
            ingredient_name=ingredient_name,
            ingredient_name_index=ingredient_name_index,
            product_to_ingredients=product_to_ingredients,
            timeout=timeout,
            related_cache=related_cache,
        )
        if ingredient_ids:
            return ingredient_ids, "rxnav_input_rxcui_related"

    variants = candidate_drug_name_variants(row.drug_name)
    for variant in variants:
        for rxcui in rxnav_name_lookup(variant, timeout=timeout, cache=name_cache):
            ingredient_ids = rxnav_related_to_local_ingredients(
                rxcui,
                ingredient_name=ingredient_name,
                ingredient_name_index=ingredient_name_index,
                product_to_ingredients=product_to_ingredients,
                timeout=timeout,
                related_cache=related_cache,
            )
            if ingredient_ids:
                return ingredient_ids, "rxnav_drug_name_related"

    for variant in variants:
        parts = split_combo_variant(variant)
        if not parts:
            continue

        combo_ids: Set[str] = set()
        all_parts_match = True
        for part in parts:
            part_ids = set(ingredient_name_index.get(part, set()))
            if not part_ids:
                for rxcui in rxnav_name_lookup(part, timeout=timeout, cache=name_cache):
                    part_ids.update(
                        rxnav_related_to_local_ingredients(
                            rxcui,
                            ingredient_name=ingredient_name,
                            ingredient_name_index=ingredient_name_index,
                            product_to_ingredients=product_to_ingredients,
                            timeout=timeout,
                            related_cache=related_cache,
                        )
                    )
            if not part_ids:
                all_parts_match = False
                break
            combo_ids.update(part_ids)

        if all_parts_match and combo_ids:
            return combo_ids, "rxnav_drug_name_combo_related"

    return set(), ""


def resolve_drug_rows(
    drug_rows: List[DrugInputRow],
    ingredient_name: Dict[str, str],
    ingredient_name_index: Dict[str, Set[str]],
    product_to_ingredients: Dict[str, Set[str]],
    use_rxnav_fallback: bool = False,
    rxnav_timeout: float = 20.0,
) -> List[ResolvedDrugRow]:
    resolved: List[ResolvedDrugRow] = []
    rxnav_name_cache: Dict[str, List[str]] = {}
    rxnav_related_cache: Dict[str, dict] = {}
    for row in drug_rows:
        ingredient_ids: Set[str] = set()
        method = "unresolved"

        if row.input_rxcui and row.input_rxcui in ingredient_name:
            ingredient_ids = {row.input_rxcui}
            method = "input_rxcui_ingredient"
        elif row.input_rxcui and row.input_rxcui in product_to_ingredients:
            ingredient_ids = set(product_to_ingredients[row.input_rxcui])
            method = "input_rxcui_product_to_ingredient"
        else:
            ingredient_ids, name_method = resolve_name_to_ingredients(row.drug_name, ingredient_name_index)
            if ingredient_ids:
                method = name_method
            elif use_rxnav_fallback:
                ingredient_ids, fallback_method = resolve_with_rxnav_fallback(
                    row,
                    ingredient_name=ingredient_name,
                    ingredient_name_index=ingredient_name_index,
                    product_to_ingredients=product_to_ingredients,
                    timeout=rxnav_timeout,
                    name_cache=rxnav_name_cache,
                    related_cache=rxnav_related_cache,
                )
                if ingredient_ids:
                    method = fallback_method

        expanded_ids = expand_family_ingredient_ids(ingredient_ids, row.drug_name, ingredient_name)
        if expanded_ids != ingredient_ids:
            ingredient_ids = expanded_ids
            method = f"{method}_family_expand" if method and method != "unresolved" else "family_expand"

        resolved.append(
            ResolvedDrugRow(
                row_index=row.row_index,
                drug_name=row.drug_name,
                input_rxcui=row.input_rxcui,
                ingredient_ids=ingredient_ids,
                match_method=method,
            )
        )

    return resolved


def load_ingredient_to_products(path: Path, ingredients_of_interest: Set[str]) -> Dict[str, Set[str]]:
    ingredient_products: Dict[str, Set[str]] = defaultdict(set)
    if not ingredients_of_interest:
        return ingredient_products
    for row in read_dict_csv(path):
        ingredient = row["ingredient_id"]
        if ingredient in ingredients_of_interest:
            ingredient_products[ingredient].add(row["product_id"])
    return ingredient_products


def load_product_to_labels(path: Path, products_of_interest: Set[str]) -> Dict[str, Set[str]]:
    product_labels: Dict[str, Set[str]] = defaultdict(set)
    if not products_of_interest:
        return product_labels
    for row in read_dict_csv(path):
        product = row["rxnorm_product_id"]
        if product in products_of_interest:
            product_labels[product].add(row["label_id"])
    return product_labels


def ingredient_to_labels(
    ingredient_products: Dict[str, Set[str]], product_labels: Dict[str, Set[str]]
) -> Dict[str, Set[str]]:
    ingredient_labels: Dict[str, Set[str]] = {}
    for ingredient, products in ingredient_products.items():
        labels: Set[str] = set()
        for product in products:
            labels.update(product_labels.get(product, set()))
        ingredient_labels[ingredient] = labels
    return ingredient_labels


def build_label_effect_indices(
    path: Path, labels_of_interest: Set[str], allowed_section_groups: Tuple[str, ...]
) -> Tuple[
    Dict[str, Dict[str, Set[str]]],
    Dict[str, Dict[str, Set[str]]],
    Dict[str, Dict[str, Set[str]]],
]:
    effect_labels: Dict[str, Dict[str, Set[str]]] = {
        group: defaultdict(set) for group in allowed_section_groups
    }
    label_effects: Dict[str, Dict[str, Set[str]]] = {
        group: defaultdict(set) for group in allowed_section_groups
    }
    effect_section_codes: Dict[str, Dict[str, Set[str]]] = {
        group: defaultdict(set) for group in allowed_section_groups
    }
    if not labels_of_interest:
        return effect_labels, label_effects, effect_section_codes
    allowed_groups = set(allowed_section_groups)
    for row in read_dict_csv(path):
        label = row["product_label_id"]
        if label not in labels_of_interest:
            continue
        label_section = (row.get("label_section") or "").strip().upper()
        section_group = ONSIDES_LABEL_SECTION_TO_GROUP.get(label_section)
        if section_group is None or section_group not in allowed_groups:
            continue
        effect = row["effect_meddra_id"]
        effect_labels[section_group][effect].add(label)
        label_effects[section_group][label].add(effect)
        effect_section_codes[section_group][effect].add(label_section)
    return effect_labels, label_effects, effect_section_codes


def build_ingredient_label_effects(
    ingredient_labels: Dict[str, Set[str]],
    label_effects: Dict[str, Dict[str, Set[str]]],
) -> Dict[str, Dict[str, Set[str]]]:
    ingredient_effects: Dict[str, Dict[str, Set[str]]] = {}
    for section_group, group_label_effects in label_effects.items():
        ingredient_effects[section_group] = {}
        for ingredient, labels in ingredient_labels.items():
            effects: Set[str] = set()
            for label in labels:
                effects.update(group_label_effects.get(label, set()))
            ingredient_effects[section_group][ingredient] = effects
    return ingredient_effects


def load_offsides_stats_for_drugs(
    path: Path, ingredient_ids: Set[str]
) -> Tuple[Dict[Pair, OffsidesStats], Dict[str, Set[str]]]:
    stats: Dict[Pair, OffsidesStats] = {}
    ingredient_effects: Dict[str, Set[str]] = defaultdict(set)
    if not ingredient_ids:
        return stats, ingredient_effects

    for row in read_dict_csv(path):
        ingredient = row["drug_rxnorn_id"]
        if ingredient not in ingredient_ids:
            continue
        effect = row["condition_meddra_id"]
        pair = (ingredient, effect)
        ingredient_effects[ingredient].add(effect)

        row_prr = as_float(row.get("PRR", ""))
        row_prr_error = as_float(row.get("PRR_error", ""))
        row_mean_rf = as_float(row.get("mean_reporting_frequency", ""))
        row_condition_name = (row.get("condition_concept_name", "") or "").strip()

        if pair not in stats:
            stats[pair] = OffsidesStats(
                prr=row_prr,
                prr_error=row_prr_error,
                mean_reporting_frequency=row_mean_rf,
                condition_name=row_condition_name,
                supporting_rows=1,
            )
            continue

        existing = stats[pair]
        existing.supporting_rows += 1
        existing_prr = existing.prr if existing.prr is not None else float("-inf")
        current_prr = row_prr if row_prr is not None else float("-inf")
        if current_prr > existing_prr:
            existing.prr = row_prr
            existing.prr_error = row_prr_error
            existing.mean_reporting_frequency = row_mean_rf
            if row_condition_name:
                existing.condition_name = row_condition_name

    return stats, ingredient_effects


def evidence_tier(has_label_support: bool, in_offsides: bool) -> str:
    if has_label_support and in_offsides:
        return "both"
    if has_label_support:
        return "label_only"
    if in_offsides:
        return "offsides_only"
    return "neither"


def build_report(
    data_dir: Path,
    drug_list_path: Path,
    output_csv: Path,
    no_evidence_output: Optional[Path],
    mrconso_path: Path,
    meddra_cache_path: Path,
    rebuild_meddra_cache: bool,
    drug_rxcui_column: Optional[str],
    drug_name_column: Optional[str],
    use_rxnav_fallback: bool = False,
    rxnav_timeout: float = 20.0,
    onsides_section_groups: Tuple[str, ...] = ONSIDES_SECTION_GROUP_ORDER,
) -> None:
    ingredient_to_product_path = data_dir / "vocab_rxnorm_ingredient_to_product.csv"
    product_to_rxnorm_path = data_dir / "product_to_rxnorm.csv"
    product_adverse_effect_path = data_dir / "product_adverse_effect.csv"
    offsides_path = data_dir / "OFFSIDES.csv"
    ingredient_vocab_path = data_dir / "vocab_rxnorm_ingredient.csv"
    require_sources(
        "scripts/build_drugs_label_offsides_report.py",
        [
            {"path": drug_list_path, "label": "nSIDES drugs.csv", "source_key": "nsides_bundle", "flag": "--drug-list"},
            {
                "path": ingredient_to_product_path,
                "label": "RxNorm ingredient-to-product CSV",
                "source_key": "nsides_bundle",
                "note": "Expected under the selected --data-dir.",
            },
            {
                "path": product_to_rxnorm_path,
                "label": "product_to_rxnorm.csv",
                "source_key": "nsides_bundle",
                "note": "Expected under the selected --data-dir.",
            },
            {
                "path": product_adverse_effect_path,
                "label": "product_adverse_effect.csv",
                "source_key": "nsides_bundle",
                "note": "Expected under the selected --data-dir.",
            },
            {
                "path": offsides_path,
                "label": "OFFSIDES.csv",
                "source_key": "nsides_bundle",
                "note": "Expected under the selected --data-dir.",
            },
            {
                "path": ingredient_vocab_path,
                "label": "vocab_rxnorm_ingredient.csv",
                "source_key": "nsides_bundle",
                "note": "Expected under the selected --data-dir.",
            },
        ],
    )

    drug_rows, used_rxcui_col, used_name_col = load_drug_rows(
        drug_list_path, rxcui_column=drug_rxcui_column, drug_name_column=drug_name_column
    )
    unique_input_rxcuis = {row.input_rxcui for row in drug_rows if row.input_rxcui}

    ingredient_name, ingredient_name_index = load_ingredient_vocab(ingredient_vocab_path)
    product_to_ingredients = load_product_to_ingredients(ingredient_to_product_path)
    resolved_rows = resolve_drug_rows(
        drug_rows,
        ingredient_name,
        ingredient_name_index,
        product_to_ingredients,
        use_rxnav_fallback=use_rxnav_fallback,
        rxnav_timeout=rxnav_timeout,
    )
    selected_ingredients = {
        ingredient_id for row in resolved_rows for ingredient_id in row.ingredient_ids if ingredient_id.isdigit()
    }

    print(f"Loaded {len(drug_rows)} rows from: {drug_list_path}")
    print(f"Unique input RxCUIs: {len(unique_input_rxcuis)}")
    print(f"Using drug-list columns: rxcui='{used_rxcui_col}', name='{used_name_col}'")
    print(f"RxNav fallback enabled: {'yes' if use_rxnav_fallback else 'no'}")
    print(f"Resolved to {len(selected_ingredients)} unique ingredient RxCUIs")

    method_counts: Dict[str, int] = defaultdict(int)
    for row in resolved_rows:
        method_counts[row.match_method] += 1
    print(
        "Resolution methods: "
        + ", ".join(f"{method}={count}" for method, count in sorted(method_counts.items(), key=lambda x: x[0]))
    )

    ingredient_input_names: Dict[str, Set[str]] = defaultdict(set)
    ingredient_input_rxcuis: Dict[str, Set[str]] = defaultdict(set)
    ingredient_match_methods: Dict[str, Set[str]] = defaultdict(set)
    ingredient_combo_input_names: Dict[str, Set[str]] = defaultdict(set)
    ingredient_co_ingredient_ids: Dict[str, Set[str]] = defaultdict(set)
    for row in resolved_rows:
        combo_context = has_combo_context(row.ingredient_ids, row.match_method)
        for ingredient_id in row.ingredient_ids:
            ingredient_input_names[ingredient_id].add(row.drug_name)
            if row.input_rxcui:
                ingredient_input_rxcuis[ingredient_id].add(row.input_rxcui)
            ingredient_match_methods[ingredient_id].add(row.match_method)
            if combo_context:
                ingredient_combo_input_names[ingredient_id].add(row.drug_name)
                ingredient_co_ingredient_ids[ingredient_id].update(
                    other_id for other_id in row.ingredient_ids if other_id != ingredient_id
                )

    ingredient_products = load_ingredient_to_products(ingredient_to_product_path, selected_ingredients)
    all_relevant_products = set().union(*ingredient_products.values()) if ingredient_products else set()
    product_labels = load_product_to_labels(product_to_rxnorm_path, all_relevant_products)
    ingredient_labels = ingredient_to_labels(ingredient_products, product_labels)
    all_relevant_labels = set().union(*ingredient_labels.values()) if ingredient_labels else set()

    print(
        f"Label join scope: ingredients_with_products={len(ingredient_products)}, "
        f"products={len(all_relevant_products)}, labels={len(all_relevant_labels)}"
    )
    print(
        "OnSIDES section groups: "
        + ", ".join(ONSIDES_SECTION_GROUP_LABELS[group] for group in onsides_section_groups)
    )

    effect_labels, label_effects, effect_section_codes = build_label_effect_indices(
        product_adverse_effect_path,
        labels_of_interest=all_relevant_labels,
        allowed_section_groups=onsides_section_groups,
    )
    ingredient_label_effects = build_ingredient_label_effects(ingredient_labels, label_effects)

    offsides_stats, ingredient_offsides_effects = load_offsides_stats_for_drugs(offsides_path, selected_ingredients)
    print(f"OFFSIDES pairs for resolved ingredients: {len(offsides_stats)}")

    all_effects: Set[str] = set()
    for group_effects in effect_labels.values():
        all_effects.update(group_effects.keys())
    for effects in ingredient_offsides_effects.values():
        all_effects.update(effects)

    effect_name = load_meddra_name_map(
        mrconso_path=mrconso_path,
        cache_path=meddra_cache_path,
        meddra_ids=all_effects,
        rebuild_cache=rebuild_meddra_cache,
    )

    rows: List[dict] = []
    skipped_non_reaction_rows = 0
    skipped_blank_effect_name_rows = 0
    ingredient_has_evidence: Dict[str, bool] = {}
    section_group_priority = {group: index for index, group in enumerate(ONSIDES_SECTION_GROUP_ORDER)}

    def append_effect_row(
        ingredient: str,
        effect: str,
        labels_for_ingredient: Set[str],
        label_count: int,
        section_group: str,
        has_label_support: bool,
    ) -> None:
        nonlocal skipped_non_reaction_rows, skipped_blank_effect_name_rows

        supported_labels = (
            len(labels_for_ingredient & effect_labels.get(section_group, {}).get(effect, set()))
            if has_label_support
            else 0
        )
        support_ratio = (supported_labels / label_count) if label_count else 0.0
        off = offsides_stats.get((ingredient, effect))
        in_offsides = off is not None
        ensemble_score = compute_ensemble_confidence(
            label_support_ratio=support_ratio,
            has_label_support=has_label_support,
            off=off,
            in_offsides=in_offsides,
        )

        effect_name_value = canonicalize_effect_name(effect, effect_name.get(effect, ""))
        if not effect_name_value and off and off.condition_name:
            effect_name_value = canonicalize_effect_name(effect, off.condition_name)
        if not effect_name_value:
            skipped_blank_effect_name_rows += 1
            return
        if section_group == "adverse_reactions" and is_non_reaction_effect(effect, effect_name_value):
            skipped_non_reaction_rows += 1
            return

        rows.append(
            {
                "ingredient_id": ingredient,
                "input_drug_names": sorted_join(ingredient_input_names.get(ingredient, set())),
                "source_input_rxcuis": sorted_join(ingredient_input_rxcuis.get(ingredient, set())),
                "source_match_methods": sorted_join(ingredient_match_methods.get(ingredient, set())),
                "source_combo_input_drug_names": sorted_join(ingredient_combo_input_names.get(ingredient, set())),
                "source_co_ingredient_ids": sorted_join(ingredient_co_ingredient_ids.get(ingredient, set())),
                "source_co_ingredient_names": sorted_join(
                    ingredient_name.get(other_id, "")
                    for other_id in ingredient_co_ingredient_ids.get(ingredient, set())
                ),
                "ingredient_name": ingredient_name.get(ingredient, ""),
                "effect_meddra_id": effect,
                "effect_name": effect_name_value,
                "label_section_group": section_group if has_label_support else "",
                "label_section_label": ONSIDES_SECTION_GROUP_LABELS.get(section_group, "") if has_label_support else "",
                "label_section_codes": (
                    sorted_join(effect_section_codes.get(section_group, {}).get(effect, set()))
                    if has_label_support
                    else ""
                ),
                "product_count": len(ingredient_products.get(ingredient, set())),
                "label_count": label_count,
                "labels_with_effect_count": supported_labels,
                "label_support_ratio": f"{support_ratio:.6f}",
                "in_offsides": str(in_offsides).lower(),
                "offsides_supporting_rows": off.supporting_rows if off else 0,
                "offsides_prr": "" if not off or off.prr is None else f"{off.prr:.6f}",
                "offsides_prr_error": "" if not off or off.prr_error is None else f"{off.prr_error:.6f}",
                "offsides_mean_reporting_frequency": (
                    "" if not off or off.mean_reporting_frequency is None else f"{off.mean_reporting_frequency:.6f}"
                ),
                "ensemble_confidence_score": f"{ensemble_score:.6f}",
                "evidence_tier": evidence_tier(has_label_support, in_offsides),
            }
        )

    for ingredient in sorted(selected_ingredients, key=_meddra_sort_key):
        labels_for_ingredient = ingredient_labels.get(ingredient, set())
        label_count = len(labels_for_ingredient)
        offsides_effect_set = ingredient_offsides_effects.get(ingredient, set())
        grouped_label_effects = {
            group: ingredient_label_effects.get(group, {}).get(ingredient, set())
            for group in onsides_section_groups
        }
        labeled_effects_union: Set[str] = set()
        for effects in grouped_label_effects.values():
            labeled_effects_union.update(effects)
        ingredient_has_evidence[ingredient] = bool(labeled_effects_union or offsides_effect_set)

        if not ingredient_has_evidence[ingredient]:
            continue

        for section_group in onsides_section_groups:
            for effect in sorted(grouped_label_effects.get(section_group, set()), key=_meddra_sort_key):
                append_effect_row(
                    ingredient=ingredient,
                    effect=effect,
                    labels_for_ingredient=labels_for_ingredient,
                    label_count=label_count,
                    section_group=section_group,
                    has_label_support=True,
                )

        for effect in sorted(offsides_effect_set - labeled_effects_union, key=_meddra_sort_key):
            append_effect_row(
                ingredient=ingredient,
                effect=effect,
                labels_for_ingredient=labels_for_ingredient,
                label_count=label_count,
                section_group="",
                has_label_support=False,
            )

    tier_priority = {"both": 0, "label_only": 1, "offsides_only": 2, "neither": 3}
    rows.sort(
        key=lambda r: (
            tier_priority.get(r["evidence_tier"], 99),
            section_group_priority.get(r.get("label_section_group") or "", 99),
            -float(r["ensemble_confidence_score"]),
            -float(r["label_support_ratio"]),
            _meddra_sort_key(r["ingredient_id"]),
            _meddra_sort_key(r["effect_meddra_id"]),
        )
    )

    fieldnames = [
        "ingredient_id",
        "input_drug_names",
        "source_input_rxcuis",
        "source_match_methods",
        "source_combo_input_drug_names",
        "source_co_ingredient_ids",
        "source_co_ingredient_names",
        "ingredient_name",
        "effect_meddra_id",
        "effect_name",
        "label_section_group",
        "label_section_label",
        "label_section_codes",
        "product_count",
        "label_count",
        "labels_with_effect_count",
        "label_support_ratio",
        "in_offsides",
        "offsides_supporting_rows",
        "offsides_prr",
        "offsides_prr_error",
        "offsides_mean_reporting_frequency",
        "ensemble_confidence_score",
        "evidence_tier",
    ]
    with output_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    no_evidence_rows: List[dict] = []
    for row in resolved_rows:
        if not row.ingredient_ids:
            no_evidence_rows.append(
                {
                    "input_drug_name": row.drug_name,
                    "input_rxcui": row.input_rxcui,
                    "resolved_ingredient_ids": "",
                    "resolution_method": row.match_method,
                    "reason": "could_not_map_to_ingredient",
                }
            )
            continue

        has_any_evidence = any(ingredient_has_evidence.get(i, False) for i in row.ingredient_ids)
        if not has_any_evidence:
            no_evidence_rows.append(
                {
                    "input_drug_name": row.drug_name,
                    "input_rxcui": row.input_rxcui,
                    "resolved_ingredient_ids": "|".join(sorted(row.ingredient_ids, key=_meddra_sort_key)),
                    "resolution_method": row.match_method,
                    "reason": "mapped_ingredient_has_no_label_or_offsides_evidence",
                }
            )

    if no_evidence_output is not None:
        with no_evidence_output.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=[
                    "input_drug_name",
                    "input_rxcui",
                    "resolved_ingredient_ids",
                    "resolution_method",
                    "reason",
                ],
            )
            writer.writeheader()
            writer.writerows(no_evidence_rows)
        print(f"Wrote {len(no_evidence_rows)} no-evidence input rows to: {no_evidence_output}")

    both = sum(1 for r in rows if r["evidence_tier"] == "both")
    label_only = sum(1 for r in rows if r["evidence_tier"] == "label_only")
    offsides_only = sum(1 for r in rows if r["evidence_tier"] == "offsides_only")
    neither = sum(1 for r in rows if r["evidence_tier"] == "neither")
    ingredients_with_evidence = sum(1 for i in selected_ingredients if ingredient_has_evidence.get(i, False))
    print(f"Wrote {len(rows)} rows to: {output_csv}")
    print(f"Skipped non-reaction effect rows: {skipped_non_reaction_rows}")
    print(f"Skipped rows without a usable effect name: {skipped_blank_effect_name_rows}")
    print(f"Evidence tiers: both={both}, label_only={label_only}, offsides_only={offsides_only}, neither={neither}")
    print(
        f"Resolved ingredients with evidence: {ingredients_with_evidence} / {len(selected_ingredients)}"
    )
    print(
        f"Input rows with evidence: {len(resolved_rows) - len(no_evidence_rows)} / {len(resolved_rows)}"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a drug-list evidence report using label data + OFFSIDES (no high_confidence input)."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=repo_path("nSIDES for REAL-KG"),
        help="Directory containing source CSV files.",
    )
    parser.add_argument(
        "--drug-list",
        type=Path,
        default=repo_path("nSIDES for REAL-KG", "drugs.csv"),
        help="Drug list CSV path containing RxCUIs.",
    )
    parser.add_argument(
        "--drug-rxcui-column",
        type=str,
        default=None,
        help="Column in --drug-list containing RxCUIs. Auto-detected if omitted.",
    )
    parser.add_argument(
        "--drug-name-column",
        type=str,
        default=None,
        help="Optional column in --drug-list to carry through to output as input name.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=repo_path("nSIDES for REAL-KG", "drugs_label_offsides_evidence_report.csv"),
        help="Output report CSV path.",
    )
    parser.add_argument(
        "--no-evidence-output",
        type=Path,
        default=repo_path("nSIDES for REAL-KG", "drugs_no_label_or_offsides_evidence.csv"),
        help="Output CSV for input rows with no label/OFFSIDES evidence.",
    )
    parser.add_argument(
        "--mrconso",
        type=Path,
        default=repo_path("nSIDES for REAL-KG", "MRCONSO.RRF"),
        help="Path to MRCONSO.RRF for MedDRA names.",
    )
    parser.add_argument(
        "--meddra-cache",
        type=Path,
        default=repo_path("nSIDES for REAL-KG", "meddra_name_cache.csv"),
        help="Path to MedDRA cache CSV (reused between runs).",
    )
    parser.add_argument(
        "--rebuild-meddra-cache",
        action="store_true",
        help="Force rebuilding MedDRA cache from MRCONSO before running report.",
    )
    parser.add_argument(
        "--rxnav-fallback",
        action="store_true",
        help="Use the live RxNav API to resolve rows that remain unresolved after local vocab matching.",
    )
    parser.add_argument(
        "--rxnav-timeout",
        type=float,
        default=20.0,
        help="Timeout in seconds for each RxNav API request when --rxnav-fallback is enabled.",
    )
    parser.add_argument(
        "--onsides-section-groups",
        type=str,
        default=",".join(ONSIDES_SECTION_GROUP_ORDER),
        help=(
            "Comma-separated OnSIDES section groups to include. "
            f"Choices: {', '.join(ONSIDES_SECTION_GROUP_ORDER)}."
        ),
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    build_report(
        data_dir=args.data_dir,
        drug_list_path=args.drug_list,
        output_csv=args.output,
        no_evidence_output=args.no_evidence_output,
        mrconso_path=args.mrconso,
        meddra_cache_path=args.meddra_cache,
        rebuild_meddra_cache=args.rebuild_meddra_cache,
        drug_rxcui_column=args.drug_rxcui_column,
        drug_name_column=args.drug_name_column,
        use_rxnav_fallback=args.rxnav_fallback,
        rxnav_timeout=args.rxnav_timeout,
        onsides_section_groups=normalize_onsides_section_groups(args.onsides_section_groups),
    )


if __name__ == "__main__":
    main()
