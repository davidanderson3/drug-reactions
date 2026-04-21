#!/usr/bin/env python3

import argparse
import csv
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from _paths import repo_path


SPELLING_NORMALIZATIONS = {
    "diarrhoea": "diarrhea",
    "hypoglycaemia": "hypoglycemia",
    "haemorrhage": "hemorrhage",
    "haematuria": "hematuria",
    "oedema": "edema",
    "oesophageal": "esophageal",
    "gastrooesophageal": "gastroesophageal",
    "faecal": "fecal",
    "tumour": "tumor",
    "tumours": "tumors",
    "dysaesthesia": "dysesthesia",
    "angioneurotic oedema": "angioedema",
}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Fetch current DailyMed adverse-reaction sections and compute per-label support for GLP-1 reaction terms."
    )
    parser.add_argument(
        "--reference",
        type=Path,
        default=repo_path("data", "reference", "glp1_target_drugs.csv"),
        help="Reference CSV with DailyMed SetIDs.",
    )
    parser.add_argument(
        "--reactions",
        type=Path,
        default=repo_path("outputs", "tables", "onsides_drug_effect_pairs_snomed.csv"),
        help="OnSIDES reaction CSV used to define the reaction terms to test.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=repo_path("outputs", "cache", "dailymed_adverse_reaction_support.csv"),
        help="Output CSV path.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=20.0,
        help="Timeout in seconds for each DailyMed request.",
    )
    return parser.parse_args()


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def child_text(element) -> str:
    return normalize_space(" ".join(part for part in element.itertext()))


def normalize_match_text(value: str) -> str:
    text = normalize_space(value).lower()
    for source, target in SPELLING_NORMALIZATIONS.items():
        text = text.replace(source, target)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    text = normalize_space(text)
    if not text:
        return ""
    return f" {text} "


def fetch_label_xml(set_id: str, timeout: float) -> bytes:
    url = f"https://dailymed.nlm.nih.gov/dailymed/services/v2/spls/{set_id}.xml"
    request = Request(url, headers={"User-Agent": "faers-dailymed-reactions"})
    with urlopen(request, timeout=timeout) as response:
        return response.read()


def extract_adverse_reaction_text(xml_bytes: bytes) -> str:
    root = ET.fromstring(xml_bytes)
    chunks = []
    for section in root.iter():
        if local_name(section.tag) != "section":
            continue
        title_node = next((node for node in section if local_name(node.tag) == "title"), None)
        title = child_text(title_node).lower() if title_node is not None else ""
        if "adverse reaction" not in title:
            continue
        text_node = next((node for node in section if local_name(node.tag) == "text"), None)
        if text_node is None:
            continue
        section_text = child_text(text_node)
        if section_text:
            chunks.append(section_text)
    return "\n".join(chunks)


def load_reference_labels(path: Path):
    grouped = defaultdict(dict)
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            ingredient_id = (row.get("RxCUI") or "").strip()
            ingredient_name = (row.get("Ingredient") or "").strip()
            set_id = (row.get("SetID") or "").strip()
            if not ingredient_id or not set_id:
                continue
            grouped[ingredient_id].setdefault(
                set_id,
                {
                    "ingredient_id": ingredient_id,
                    "ingredient_name": ingredient_name,
                    "set_id": set_id,
                },
            )
    return grouped


def load_reaction_terms(path: Path):
    grouped = defaultdict(dict)
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            ingredient_id = (row.get("ingredient_id") or "").strip()
            ingredient_name = (row.get("ingredient_name") or "").strip()
            effect_name = (row.get("effect_name") or "").strip()
            section_group = (row.get("label_section_group") or "").strip()
            if not ingredient_id or not effect_name or section_group != "adverse_reactions":
                continue
            grouped[ingredient_id].setdefault(
                effect_name,
                {
                    "ingredient_id": ingredient_id,
                    "ingredient_name": ingredient_name,
                    "effect_name": effect_name,
                    "normalized_effect_name": normalize_match_text(effect_name),
                },
            )
    return grouped


def main():
    args = parse_args()
    reference_labels = load_reference_labels(args.reference)
    reaction_terms = load_reaction_terms(args.reactions)
    output_rows = []
    fetch_successes = 0
    fetch_failures = 0

    for ingredient_id, effects in sorted(reaction_terms.items()):
        labels = reference_labels.get(ingredient_id, {})
        label_ids = sorted(labels)
        matched_sets_by_effect = defaultdict(list)
        for set_id in label_ids:
            try:
                xml_bytes = fetch_label_xml(set_id, timeout=args.timeout)
                normalized_text = normalize_match_text(extract_adverse_reaction_text(xml_bytes))
                fetch_successes += 1
            except (HTTPError, URLError, TimeoutError, ET.ParseError):
                normalized_text = ""
                fetch_failures += 1
            for effect_name, effect in effects.items():
                normalized_effect_name = effect["normalized_effect_name"]
                if normalized_effect_name and normalized_effect_name in normalized_text:
                    matched_sets_by_effect[effect_name].append(set_id)

        for effect_name, effect in sorted(effects.items()):
            matched_set_ids = matched_sets_by_effect.get(effect_name, [])
            label_total = len(label_ids)
            matched_count = len(matched_set_ids)
            support_ratio = (matched_count / label_total) if label_total else 0.0
            output_rows.append(
                {
                    "ingredient_id": ingredient_id,
                    "ingredient_name": effect["ingredient_name"],
                    "effect_name": effect_name,
                    "current_label_count": str(label_total),
                    "matched_label_count": str(matched_count),
                    "matched_label_ratio": f"{support_ratio:.6f}",
                    "matched_set_ids": "|".join(matched_set_ids),
                }
            )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "ingredient_id",
        "ingredient_name",
        "effect_name",
        "current_label_count",
        "matched_label_count",
        "matched_label_ratio",
        "matched_set_ids",
    ]
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(output_rows)

    if fetch_successes == 0 and fetch_failures:
        raise RuntimeError("Failed to fetch all DailyMed labels; adverse-reaction support cache was not refreshed.")

    print(f"Wrote {len(output_rows)} rows to: {args.out}")
    print(f"Fetched labels successfully: {fetch_successes}")
    print(f"Failed label fetches: {fetch_failures}")


if __name__ == "__main__":
    main()
