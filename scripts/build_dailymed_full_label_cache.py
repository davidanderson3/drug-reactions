#!/usr/bin/env python3

import argparse
import csv
import html
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from _paths import repo_path


EXCLUDED_DAILYMED_SET_IDS = {
    "7b11f6ac-4c27-4748-9e65-22d4cf3adfb4",  # WEIGHT MANAGEMENT SAXENDA
}
STANDARD_SECTION_TITLES = {
    "1": "Indications and Usage",
    "2": "Dosage and Administration",
    "3": "Dosage Forms and Strengths",
    "4": "Contraindications",
    "5": "Warnings and Precautions",
    "6": "Adverse Reactions",
    "7": "Drug Interactions",
    "8": "Use in Specific Populations",
    "9": "Drug Abuse and Dependence",
    "10": "Overdosage",
    "11": "Description",
    "12": "Clinical Pharmacology",
    "13": "Nonclinical Toxicology",
    "14": "Clinical Studies",
    "15": "References",
    "16": "How Supplied/Storage and Handling",
    "17": "Patient Counseling Information",
}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Fetch current DailyMed labels and build a section-level full-label cache."
    )
    parser.add_argument(
        "--reference",
        type=Path,
        default=repo_path("data", "reference", "glp1_target_drugs.csv"),
        help="Reference CSV with DailyMed labels and Product RXCUIs.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=repo_path("outputs", "cache", "dailymed_full_label_sections.csv"),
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


def fetch_label_xml(set_id: str, timeout: float) -> bytes:
    url = f"https://dailymed.nlm.nih.gov/dailymed/services/v2/spls/{set_id}.xml"
    request = Request(url, headers={"User-Agent": "faers-dailymed-full-labels"})
    with urlopen(request, timeout=timeout) as response:
        return response.read()


def fetch_label_html(set_id: str, timeout: float) -> str:
    url = f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={set_id}"
    request = Request(url, headers={"User-Agent": "faers-dailymed-full-labels"})
    with urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="ignore")


def dailymed_label_url(set_id):
    return f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={set_id}"


def split_pipe_values(value):
    return [part.strip() for part in (value or "").split("|") if part.strip()]


def parse_section_title(raw_title):
    raw_title = normalize_space(raw_title)
    if not raw_title:
        return "", raw_title
    match = re.match(r"^([0-9]+(?:\.[0-9]+)*)\s+(.*)$", raw_title)
    if match:
        return match.group(1), normalize_space(match.group(2))
    return "", raw_title


def standard_section_title(section_number: str) -> str:
    top_level = (section_number or "").split(".", 1)[0]
    return STANDARD_SECTION_TITLES.get(top_level, "")


def is_numeric_title(value: str) -> bool:
    return bool(re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", (value or "").strip()))


def iter_sections_xml(element, ancestry):
    for child in element:
        if local_name(child.tag) == "section":
            title_node = next((node for node in child if local_name(node.tag) == "title"), None)
            raw_title = child_text(title_node) if title_node is not None else ""
            section_number, section_title = parse_section_title(raw_title)
            text_node = next((node for node in child if local_name(node.tag) == "text"), None)
            section_text = child_text(text_node) if text_node is not None else ""
            current = {
                "raw_title": raw_title,
                "section_number": section_number,
                "section_title": section_title or raw_title,
                "section_text": section_text,
                "ancestry": list(ancestry),
            }
            yield current
            yield from iter_sections_xml(child, ancestry + [current])
            continue
        yield from iter_sections_xml(child, ancestry)


def extract_xml_sections(xml_bytes: bytes):
    root = ET.fromstring(xml_bytes)
    rows = []
    for section in iter_sections_xml(root, []):
        raw_title = section["raw_title"]
        section_title = section["section_title"]
        section_text = section["section_text"]
        if not raw_title or not section_text:
            continue
        top_level = section["ancestry"][0] if section["ancestry"] else section
        top_number = top_level["section_number"] or ""
        top_title = top_level["section_title"] or top_level["raw_title"] or standard_section_title(top_number)
        if not top_number and not normalize_space(top_title):
            continue
        rows.append(
            {
                "section_number": top_number,
                "section_title": top_title,
                "subsection_number": section["section_number"],
                "subsection_title": section_title,
                "section_text": section_text,
                "source_mode": "xml",
            }
        )
    deduped = []
    seen = set()
    for row in rows:
        key = (
            row["section_number"],
            row["section_title"],
            row["subsection_number"],
            row["subsection_title"],
            row["section_text"],
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    return deduped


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


def find_anchor_positions(html_text: str):
    positions = []
    for match in re.finditer(r'<a[^>]*name="section-([^"]+)"[^>]*>', html_text, flags=re.IGNORECASE):
        positions.append((match.start(), match.group(1)))
    return positions


def extract_html_sections(html_text: str):
    anchors = find_anchor_positions(html_text)
    if not anchors:
        return []
    rows = []
    for index, (start_pos, anchor_name) in enumerate(anchors):
        end_pos = anchors[index + 1][0] if index + 1 < len(anchors) else len(html_text)
        fragment = html_text[start_pos:end_pos]
        title_match = re.search(r"(?is)<h[1-6][^>]*>(.*?)</h[1-6]>", fragment)
        raw_title = strip_html_to_text(title_match.group(1)) if title_match else anchor_name
        section_number, section_title = parse_section_title(raw_title)
        section_text = strip_html_to_text(fragment)
        if not section_text:
            continue
        top_number = section_number.split(".", 1)[0] if section_number else anchor_name.split(".", 1)[0]
        if section_title and section_title != section_number and not is_numeric_title(section_title):
            top_title = section_title
        else:
            top_title = standard_section_title(top_number) or section_title or raw_title
        subsection_title = (
            section_title if section_title and section_title != section_number and not is_numeric_title(section_title)
            else standard_section_title(section_number or anchor_name) or raw_title or anchor_name
        )
        rows.append(
            {
                "section_number": top_number,
                "section_title": top_title,
                "subsection_number": section_number or anchor_name,
                "subsection_title": subsection_title,
                "section_text": section_text,
                "source_mode": "html",
            }
        )
    deduped = []
    seen = set()
    for row in rows:
        key = (
            row["section_number"],
            row["subsection_number"],
            row["subsection_title"],
            row["section_text"],
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    return deduped


def load_reference_labels(path):
    by_key = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            ingredient_id = (row.get("RxCUI") or "").strip()
            ingredient_name = (row.get("Ingredient") or "").strip()
            set_id = (row.get("SetID") or "").strip()
            if not ingredient_id or not set_id or set_id in EXCLUDED_DAILYMED_SET_IDS:
                continue
            key = (ingredient_id, set_id)
            entry = by_key.setdefault(
                key,
                {
                    "ingredient_id": ingredient_id,
                    "ingredient_name": ingredient_name,
                    "set_id": set_id,
                    "drugs": set(),
                    "product_rxcuis": set(),
                    "title": (row.get("Title") or "").strip(),
                },
            )
            drug = (row.get("Drug") or "").strip()
            if drug:
                entry["drugs"].add(drug)
            for product_rxcui in split_pipe_values(row.get("ProductRxCUI")):
                entry["product_rxcuis"].add(product_rxcui)
            if not entry["title"]:
                entry["title"] = (row.get("Title") or "").strip()
    return list(by_key.values())


def build_label_display_name(entry):
    drugs = sorted(entry.get("drugs") or ())
    return " / ".join(drugs)


def main():
    args = parse_args()
    reference_labels = load_reference_labels(args.reference)
    output_rows = []
    failures = []

    for entry in reference_labels:
        ingredient_id = entry["ingredient_id"]
        ingredient_name = entry["ingredient_name"]
        set_id = entry["set_id"]
        label_display_name = build_label_display_name(entry)
        product_rxcuis = "|".join(sorted(entry.get("product_rxcuis") or ()))
        source_mode = ""
        sections = []
        try:
            sections = extract_xml_sections(fetch_label_xml(set_id, timeout=args.timeout))
            source_mode = "xml" if sections else ""
        except (HTTPError, URLError, TimeoutError, ET.ParseError):
            sections = []
            source_mode = ""
        if not sections:
            try:
                sections = extract_html_sections(fetch_label_html(set_id, timeout=args.timeout))
                source_mode = "html"
            except (HTTPError, URLError, TimeoutError) as exc:
                failures.append((set_id, str(exc)))
                sections = []
                source_mode = "error"
        if not sections:
            output_rows.append(
                {
                    "ingredient_id": ingredient_id,
                    "ingredient_name": ingredient_name,
                    "set_id": set_id,
                    "label_display_name": label_display_name,
                    "product_rxcuis": product_rxcuis,
                    "label_title": entry.get("title") or "",
                    "label_url": dailymed_label_url(set_id),
                    "fetch_status": source_mode,
                    "section_number": "",
                    "section_title": "",
                    "subsection_number": "",
                    "subsection_title": "",
                    "section_text": "",
                }
            )
            continue
        for section in sections:
            output_rows.append(
                {
                    "ingredient_id": ingredient_id,
                    "ingredient_name": ingredient_name,
                    "set_id": set_id,
                    "label_display_name": label_display_name,
                    "product_rxcuis": product_rxcuis,
                    "label_title": entry.get("title") or "",
                    "label_url": dailymed_label_url(set_id),
                    "fetch_status": source_mode,
                    "section_number": section["section_number"],
                    "section_title": section["section_title"],
                    "subsection_number": section["subsection_number"],
                    "subsection_title": section["subsection_title"],
                    "section_text": section["section_text"],
                }
            )

    output_rows.sort(
        key=lambda row: (
            row["ingredient_name"].lower(),
            row["label_display_name"].lower(),
            row["section_number"],
            row["subsection_number"],
            row["subsection_title"].lower(),
        )
    )

    fieldnames = [
        "ingredient_id",
        "ingredient_name",
        "set_id",
        "label_display_name",
        "product_rxcuis",
        "label_title",
        "label_url",
        "fetch_status",
        "section_number",
        "section_title",
        "subsection_number",
        "subsection_title",
        "section_text",
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(output_rows)

    print(f"Wrote {len(output_rows)} rows to: {args.out}")
    print(f"Labels processed: {len(reference_labels)}")
    print(f"Label fetch failures: {len(failures)}")
    for set_id, message in failures[:10]:
        print(f"FAILED {set_id}: {message}")


if __name__ == "__main__":
    main()
