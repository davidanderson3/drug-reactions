#!/usr/bin/env python3

import argparse
import csv
import html
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from _paths import default_mrconso_path, repo_path
from snomed_combined_coverage import load_active_snomedct_us_codes_cached, load_cache, norm_text


INDICATIONS_SECTION_CODE = "34067-9"
BEST_MATCH_INDICATION_CODES = {
    "cardiovascular risk reduction": "395112001",
    "chronic weight management": "388976009",
    "overweight with weight-related comorbidity": "238131007",
}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Fetch current DailyMed indication sections for the GLP-1 reference labels."
    )
    parser.add_argument(
        "--reference",
        type=Path,
        default=repo_path("data", "reference", "glp1_target_drugs.csv"),
        help="Reference CSV with DailyMed SetIDs.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=repo_path("outputs", "cache", "dailymed_indications.csv"),
        help="Output CSV path.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=20.0,
        help="Timeout in seconds for each DailyMed request.",
    )
    parser.add_argument(
        "--mrconso-cache",
        type=Path,
        default=repo_path("outputs", "cache", "mrconso_cache.pkl.gz"),
        help="Cached MRCONSO synonym index used for local SNOMED/UMLS matching.",
    )
    parser.add_argument(
        "--ohdsi-concept",
        type=Path,
        default=repo_path("data", "reference", "ohdsi", "CONCEPT.csv"),
        help="Unused legacy argument retained for CLI compatibility.",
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
    return parser.parse_args()


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def normalize_snomed_atom_text(value: str) -> str:
    text = normalize_space(value).lower()
    text = re.sub(r"\s*\([^)]*\)\s*$", "", text)
    return normalize_space(text)


def local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def child_text(element) -> str:
    return normalize_space(" ".join(part for part in element.itertext()))


def fetch_label_xml(set_id: str, timeout: float) -> bytes:
    url = f"https://dailymed.nlm.nih.gov/dailymed/services/v2/spls/{set_id}.xml"
    request = Request(url, headers={"User-Agent": "faers-dailymed-indications"})
    with urlopen(request, timeout=timeout) as response:
        return response.read()


def fetch_label_html(set_id: str, timeout: float) -> str:
    url = f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={set_id}"
    request = Request(url, headers={"User-Agent": "faers-dailymed-indications"})
    with urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="ignore")


def extract_indication_chunks(xml_bytes: bytes):
    root = ET.fromstring(xml_bytes)
    for section in root.iter():
        if local_name(section.tag) != "section":
            continue
        has_indications_code = any(
            local_name(node.tag) == "code" and (node.attrib.get("code") or "").strip() == INDICATIONS_SECTION_CODE
            for node in section.iter()
        )
        if not has_indications_code:
            continue
        text_node = next((node for node in section if local_name(node.tag) == "text"), None)
        if text_node is None:
            continue
        chunks = []
        for child in text_node:
            text = child_text(child)
            if not text:
                continue
            if "Limitations of Use" in text:
                break
            child_name = local_name(child.tag)
            if child_name == "list":
                for item in child:
                    if local_name(item.tag) != "item":
                        continue
                    item_text = child_text(item)
                    if item_text:
                        chunks.append(item_text.lstrip("• ").strip())
            else:
                chunks.append(text)
        return [normalize_space(chunk) for chunk in chunks if normalize_space(chunk)]
    return []


def strip_html_to_text(fragment: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?>.*?</\\1>", " ", fragment)
    text = re.sub(r"(?i)<br\\s*/?>", "\n", text)
    text = re.sub(r"(?i)</p>", "\n", text)
    text = re.sub(r"(?i)</dd>", "\n", text)
    text = re.sub(r"(?i)</dt>", " ", text)
    text = re.sub(r"(?i)</li>", "\n", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text)
    return normalize_space(text.replace("\xa0", " "))


def extract_html_section_fragment(html_text: str, start_anchor: str, end_anchor: str) -> str:
    start_match = re.search(re.escape(start_anchor), html_text, flags=re.IGNORECASE)
    if not start_match:
        return ""
    end_match = re.search(re.escape(end_anchor), html_text[start_match.end():], flags=re.IGNORECASE)
    if end_match:
        return html_text[start_match.end(): start_match.end() + end_match.start()]
    return html_text[start_match.end():]


def extract_indication_chunks_from_html(html_text: str):
    fragment = extract_html_section_fragment(html_text, 'name="section-1"', 'name="section-2"')
    if not fragment:
        return []
    chunks = []
    for paragraph in re.findall(r"(?is)<p[^>]*>(.*?)</p>", fragment):
        text = strip_html_to_text(paragraph)
        if not text:
            continue
        if "Limitations of Use" in text:
            break
        chunks.append(text)
    for dd in re.findall(r"(?is)<dd[^>]*>(.*?)</dd>", fragment):
        text = strip_html_to_text(dd)
        if text and "Limitations of Use" not in text:
            chunks.append(text.lstrip("• ").strip())
    return [normalize_space(chunk) for chunk in chunks if normalize_space(chunk)]


def normalize_indication_terms(chunks):
    terms = []

    def add(value: str):
        if value not in terms:
            terms.append(value)

    for chunk in chunks:
        lower = chunk.lower()
        if "improve glycemic control" in lower and "type 2 diabetes" in lower:
            add("Type 2 diabetes mellitus")
        if "reduce the risk of major adverse cardiovascular events" in lower or "major adverse cardiovascular event" in lower:
            add("Cardiovascular risk reduction")
        if "reduce excess body weight" in lower or "chronic weight management" in lower:
            add("Chronic weight management")
        if "obesity" in lower:
            add("Obesity")
        if "overweight" in lower and "weight-related comorbid" in lower:
            add("Overweight with weight-related comorbidity")

    if terms:
        return terms

    for chunk in chunks:
        cleaned = re.sub(r"^[A-Z0-9 /(),.-]+ is indicated\b", "", chunk).strip(" :;-")
        cleaned = normalize_space(cleaned)
        if cleaned:
            add(cleaned)
    return terms[:3]


def snomed_tty_priority(tty: str) -> int:
    order = {
        "PT": 0,
        "FN": 1,
        "SY": 2,
        "ET": 3,
        "IS": 4,
    }
    return order.get((tty or "").strip(), 9)


def choose_best_snomed_code(term, term_to_cuis, snomed_by_cui, active_snomed_codes):
    normalized_term = norm_text(term)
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
    manual_code = BEST_MATCH_INDICATION_CODES.get(normalized_term)
    if manual_code and manual_code in active_snomed_codes:
        return manual_code
    return ""


def resolve_indication_snomed_codes(terms, term_to_cuis, snomed_by_cui, active_snomed_codes):
    resolved_codes = []
    for term in terms:
        resolved_codes.append(
            choose_best_snomed_code(term, term_to_cuis, snomed_by_cui, active_snomed_codes)
        )
    return resolved_codes


def load_reference_rows(path: Path):
    grouped = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            ingredient_id = (row.get("RxCUI") or "").strip()
            ingredient_name = (row.get("Ingredient") or "").strip()
            set_id = (row.get("SetID") or "").strip()
            if not ingredient_id or not set_id:
                continue
            key = (ingredient_id, set_id)
            entry = grouped.setdefault(
                key,
                {
                    "ingredient_id": ingredient_id,
                    "ingredient_name": ingredient_name,
                    "set_id": set_id,
                    "drugs": set(),
                },
            )
            drug = (row.get("Drug") or "").strip()
            if drug:
                entry["drugs"].add(drug)
    return list(grouped.values())


def main():
    args = parse_args()
    reference_rows = load_reference_rows(args.reference)
    ingredient_terms = defaultdict(set)
    term_to_cuis, snomed_by_cui = load_cache(args.mrconso_cache)
    active_snomed_codes = load_active_snomedct_us_codes_cached(
        args.mrconso,
        args.active_snomed_cache,
    )
    output_rows = []

    for entry in reference_rows:
        ingredient_id = entry["ingredient_id"]
        ingredient_name = entry["ingredient_name"]
        set_id = entry["set_id"]
        try:
            xml_bytes = fetch_label_xml(set_id, timeout=args.timeout)
            chunks = extract_indication_chunks(xml_bytes)
            terms = normalize_indication_terms(chunks)
        except (HTTPError, URLError, TimeoutError, ET.ParseError):
            try:
                html_text = fetch_label_html(set_id, timeout=args.timeout)
                chunks = extract_indication_chunks_from_html(html_text)
                terms = normalize_indication_terms(chunks)
            except (HTTPError, URLError, TimeoutError):
                chunks = []
                terms = []
        resolved_codes = resolve_indication_snomed_codes(
            terms,
            term_to_cuis=term_to_cuis,
            snomed_by_cui=snomed_by_cui,
            active_snomed_codes=active_snomed_codes,
        )
        for term in terms:
            ingredient_terms[ingredient_id].add(term)
        output_rows.append(
            {
                "ingredient_id": ingredient_id,
                "ingredient_name": ingredient_name,
                "set_id": set_id,
                "drugs": "|".join(sorted(entry["drugs"])),
                "indication_terms": "|".join(terms),
                "indication_snomed_codes": "|".join(resolved_codes),
                "indication_source_text": " | ".join(chunks),
            }
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "ingredient_id",
        "ingredient_name",
        "set_id",
        "drugs",
        "indication_terms",
        "indication_snomed_codes",
        "indication_source_text",
    ]
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(output_rows)

    print(f"Wrote {len(output_rows)} rows to: {args.out}")
    for ingredient_id, terms in sorted(ingredient_terms.items()):
        print(f"{ingredient_id}: {' | '.join(sorted(terms))}")


if __name__ == "__main__":
    main()
