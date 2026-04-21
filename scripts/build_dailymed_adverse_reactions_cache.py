#!/usr/bin/env python3

import argparse
import csv
import html
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from _paths import default_mrconso_path, repo_path
from snomed_combined_coverage import load_active_snomedct_us_codes_cached, load_cache, norm_text


LIST_INTRO_PATTERNS = [
    re.compile(
        r"(?:most common|most frequently reported|common)\s+adverse reactions?.*?(?:are|were|include|included)\s*[:\-]?\s*(.+?)(?:\.|$)",
        re.IGNORECASE,
    ),
    re.compile(
        r"adverse reactions?.*?(?:reported|observed).+?(?:are|were|include|included)\s*[:\-]?\s*(.+?)(?:\.|$)",
        re.IGNORECASE,
    ),
]
SECTION_HEADING_STOPLIST = {
    "pool of placebo-controlled trials",
    "pool of placebo- and active-controlled trials",
    "adverse reaction",
    "common adverse reactions",
    "common adverse reaction",
    "other adverse reactions",
    "other adverse reaction",
    "gastrointestinal adverse reactions",
    "gastrointestinal adverse reaction",
    "clinical trial experience",
    "postmarketing experience",
    "monotherapy",
    "combination therapy",
    "add-on to metformin and/or sulfonylurea",
    "add-on to thiazolidinedione with or without metformin",
    "add-on to thiazolidinedione with or without metformin",
    "add-on to thiazolidinedione",
    "with a tzd or tzd/met",
    "with insulin glargine with or without oral antihyperglycemic medications",
    "with insulin glargine and metformin",
    "active-controlled trials with semaglutide tablets",
    "laboratory tests",
    "laboratory abnormalities",
    "vital signs",
    "gastrointestinal disorders",
    "general disorders and administration site conditions",
    "hepatobiliary disorders",
    "immune system disorders",
    "metabolism and nutrition disorders",
    "neoplasms",
    "renal and urinary disorders",
    "liver enzymes",
    "liver tests",
    "bilirubin",
    "calcitonin",
    "serum calcitonin",
    "increased lipase",
    "lipase and amylase",
    "serum lipase and amylase",
    "increased serum creatinine",
    "increases in amylase and lipase",
    "increase in heart rate",
    "increases in heart rate",
    "with insulin glargine",
    "documented symptomatic",
    "mild",
    "moderate",
    "severe",
    "related to gastrointestinal adverse reaction",
    "volume loss associated with wegovy",
}
TERM_STOP_PHRASES = [
    "adverse reaction",
    "most common adverse reactions",
    "most frequently reported adverse reactions",
    "to report suspected adverse reactions",
    "fda at",
    "www.fda.gov",
    "clinical trial",
    "clinical studies",
    "placebo",
    "patients treated",
    "patients receiving",
    "adults with",
    "including ",
    "as an adjunct",
    "see ",
    "reported more frequently",
    "reported during",
    "reported in",
    "table ",
    "placebo-controlled",
    "may not reflect the rates observed in practice",
    "reported voluntarily from a population of uncertain size",
    "to establish a causal relationship to drug exposure",
    "establish a causal relationship to drug exposure",
    "general anesthesia",
    "deep sedation",
    "at least one weight-related comorbidity",
    "cardiovascular safety",
    "comparable to that observed in the adult population",
    "with insulin glargine",
    "related to gastrointestinal adverse reaction",
    "volume loss associated with wegovy",
]
TERM_STOP_PATTERNS = [
    re.compile(r"^(?:albiglutide|dulaglutide|exenatide|liraglutide|lixisenatide|semaglutide|tirzepatide)$", re.IGNORECASE),
    re.compile(r"\b(?:monotherapy|combination therapy|add-on)\b", re.IGNORECASE),
    re.compile(r"\b(?:metformin|sulfonylurea|thiazolidinedione|tzd|oral antihyperglycemic)\b", re.IGNORECASE),
    re.compile(r"\b(?:placebo|trial|study|studies|week|weeks|day|days)\b", re.IGNORECASE),
    re.compile(r"\b(?:controlled|open-label|extension|randomized|randomly assigned)\b", re.IGNORECASE),
    re.compile(r"\b(?:population of uncertain size|practice|causal relationship)\b", re.IGNORECASE),
    re.compile(r"\b(?:african american|white|hispanic|adult population|pediatric)\b", re.IGNORECASE),
    re.compile(r"\b(?:table|caption|footnote|revised)\b", re.IGNORECASE),
    re.compile(r"\b(?:distributed by|fda|www\.fda\.gov|suspected adverse reactions)\b", re.IGNORECASE),
    re.compile(r"\b(?:laboratory|vital signs|general disorders|hepatobiliary disorders|immune system disorders|metabolism and nutrition disorders|renal and urinary disorders)\b", re.IGNORECASE),
    re.compile(r"\b(?:bilirubin|calcitonin|creatinine|amylase|lipase|liver enzymes|liver tests|heart rate)\b", re.IGNORECASE),
    re.compile(r"^(?:with|without)\b", re.IGNORECASE),
    re.compile(r"\b(?:mild|moderate|severe|documented symptomatic)\b", re.IGNORECASE),
    re.compile(r"\b(?:related to gastrointestinal adverse reaction|volume loss associated with wegovy)\b", re.IGNORECASE),
    re.compile(r"\b(?:kidney transplant|papular rash|macular)\b", re.IGNORECASE),
    re.compile(r"\bapplicable to both\b", re.IGNORECASE),
    re.compile(r"\bwegovy tablets?\b", re.IGNORECASE),
]
TERM_NORMALIZATIONS = {
    "diarrhoea": "diarrhea",
    "hypoglycaemia": "hypoglycemia",
    "angioneurotic oedema": "angioedema",
    "angiedema": "angioedema",
    "oedema": "edema",
    "tumour": "tumor",
    "tumours": "tumors",
    "dysaesthesia": "dysesthesia",
    "injection-site reaction": "injection site reaction",
    "injection-site pain": "injection site pain",
    "hypersensitivity reactions": "hypersensitivity reaction",
    "severe gastrointestinal adverse reactions": "severe gastrointestinal adverse reaction",
    "thyroid c-cell tumors": "thyroid c-cell tumor",
    "risk for hypoglycemia": "hypoglycemia",
    "risk of thyroid c-cell tumors": "thyroid c-cell tumor",
    "drug induced thrombocytopenia": "drug-induced thrombocytopenia",
    "drug-induced thrombocytopenia": "thrombocytopenia",
    "acute kidney injury due to volume depletion": "acute kidney injury",
    "acute gallbladder disease": "gallbladder disease",
    "pulmonary aspiration during general anesthesia or deep sedation": "pulmonary aspiration",
    "hypoglycemia with concomitant use of insulin secretagogues or insulin": "hypoglycemia",
    "worsening of chronic renal failure": "chronic renal failure",
    "worsened chronic renal failure": "chronic renal failure",
}
TERM_EXPANSIONS = {
    "anaphylaxis and hypersensitivity": ("anaphylaxis", "hypersensitivity reaction"),
    "hypotension and syncope": ("hypotension", "syncope"),
    "cholelithiasis and cholecystitis": ("cholelithiasis", "cholecystitis"),
    "cholelithiasis requiring cholecystectomy": ("cholelithiasis", "cholecystectomy"),
    "diarrhea leading to dehydration": ("diarrhea", "dehydration"),
}
TABLE_TERM_STOPLIST = {
    "n",
    "% overall",
    "% severe",
    "rate (episodes/patient-year)",
    "rate (episodes/patient-years)",
    "rate",
    "placebo bid",
    "all byetta bid",
    "monotherapy",
    "with a tzd or tzd/met",
    "with insulin glargine",
    "bid = twice daily",
}
POSTMARKETING_CATEGORY_SKIP = {
    "drug interactions",
}
BEST_MATCH_REACTION_CODES = {
    "altered renal function": "39539005",
    "immunogenicity": "35024006",
    "increased blood creatine kinase": "432352001",
    "injection site nodule": "95395009",
}
REACTION_CATEGORY_COMMON = "common_clinical"
REACTION_CATEGORY_CLINICAL_OTHER = "other_clinical"
REACTION_CATEGORY_SPECIAL = "special_safety"
REACTION_CATEGORY_POSTMARKETING = "postmarketing"
REACTION_CATEGORY_PRIORITY = {
    REACTION_CATEGORY_COMMON: 0,
    REACTION_CATEGORY_CLINICAL_OTHER: 1,
    REACTION_CATEGORY_SPECIAL: 2,
    REACTION_CATEGORY_POSTMARKETING: 3,
}
SPECIAL_SAFETY_FINDING_TERMS = {
    "breast cancer",
    "cardiac conduction disorders",
    "colorectal neoplasms",
    "immunogenicity",
    "increased blood creatine kinase",
    "medullary thyroid carcinoma",
    "papillary thyroid cancer",
    "papillary thyroid carcinoma",
}
# Label-by-label review overrides for terms that need human judgment beyond the parser.
MANUAL_REACTION_CATEGORY_OVERRIDES = {
    "2d18cfc4-e0de-4814-a712-c1b7c504bff5": {
        "injection site nodule": REACTION_CATEGORY_COMMON,
        "injection site reaction": REACTION_CATEGORY_COMMON,
        "nausea": REACTION_CATEGORY_COMMON,
    },
    "53d03c03-ebf7-418d-88a8-533eabd2ee4f": {
        "immunogenicity": REACTION_CATEGORY_SPECIAL,
    },
    "e6cb5c8f-e97f-4a6a-95a4-939fd2393949": {
        "immunogenicity": REACTION_CATEGORY_SPECIAL,
    },
    "14bf9812-14ee-46ce-93b1-686e4906cbbc": {
        "constipation": REACTION_CATEGORY_COMMON,
        "decreased appetite": REACTION_CATEGORY_COMMON,
        "diarrhea": REACTION_CATEGORY_COMMON,
        "dyspepsia": REACTION_CATEGORY_COMMON,
        "headache": REACTION_CATEGORY_COMMON,
        "nasopharyngitis": REACTION_CATEGORY_COMMON,
        "nausea": REACTION_CATEGORY_COMMON,
        "vomiting": REACTION_CATEGORY_COMMON,
    },
    "5a9ef4ea-c76a-4d34-a604-27c5b505f5a4": {
        "constipation": REACTION_CATEGORY_COMMON,
        "decreased appetite": REACTION_CATEGORY_COMMON,
        "diarrhea": REACTION_CATEGORY_COMMON,
        "dyspepsia": REACTION_CATEGORY_COMMON,
        "headache": REACTION_CATEGORY_COMMON,
        "nasopharyngitis": REACTION_CATEGORY_COMMON,
        "nausea": REACTION_CATEGORY_COMMON,
        "vomiting": REACTION_CATEGORY_COMMON,
    },
    "3946d389-0926-4f77-a708-0acb8153b143": {
        "breast cancer": REACTION_CATEGORY_SPECIAL,
        "cardiac conduction disorders": REACTION_CATEGORY_SPECIAL,
        "colorectal neoplasms": REACTION_CATEGORY_SPECIAL,
        "immunogenicity": REACTION_CATEGORY_SPECIAL,
        "increased blood creatine kinase": REACTION_CATEGORY_SPECIAL,
        "papillary thyroid cancer": REACTION_CATEGORY_SPECIAL,
    },
    "625ac780-70a9-41e4-a892-bcba0f803f1c": {
        "increased blood creatine kinase": REACTION_CATEGORY_SPECIAL,
    },
    "463050bd-2b1c-40f5-b3c3-0a04bb433309": {
        "abdominal pain": REACTION_CATEGORY_COMMON,
        "decreased appetite": REACTION_CATEGORY_COMMON,
        "diarrhea": REACTION_CATEGORY_COMMON,
        "dyspepsia": REACTION_CATEGORY_COMMON,
        "fatigue": REACTION_CATEGORY_COMMON,
        "nausea": REACTION_CATEGORY_COMMON,
        "vomiting": REACTION_CATEGORY_COMMON,
    },
    "27f15fac-7d98-4114-a2ec-92494a91da98": {
        "abdominal pain": REACTION_CATEGORY_COMMON,
        "constipation": REACTION_CATEGORY_COMMON,
        "decreased appetite": REACTION_CATEGORY_COMMON,
        "diarrhea": REACTION_CATEGORY_COMMON,
        "nausea": REACTION_CATEGORY_COMMON,
        "vomiting": REACTION_CATEGORY_COMMON,
    },
    "adec4fd2-6858-4c99-91d4-531f5f2a2d79": {
        "abdominal pain": REACTION_CATEGORY_COMMON,
        "constipation": REACTION_CATEGORY_COMMON,
        "diarrhea": REACTION_CATEGORY_COMMON,
        "eructation": REACTION_CATEGORY_COMMON,
        "flatulence": REACTION_CATEGORY_COMMON,
        "gastritis": REACTION_CATEGORY_COMMON,
        "gastroesophageal reflux disease": REACTION_CATEGORY_COMMON,
        "nausea": REACTION_CATEGORY_COMMON,
        "vomiting": REACTION_CATEGORY_COMMON,
    },
}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Extract adverse reactions directly from current DailyMed labels for the GLP-1 reference set."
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
        default=repo_path("outputs", "cache", "dailymed_adverse_reactions.csv"),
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


def local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def child_text(element) -> str:
    return normalize_space(" ".join(part for part in element.itertext()))


def normalize_section_title(value: str) -> str:
    title = normalize_space(value).lower()
    title = re.sub(r"^[0-9. ]+", "", title)
    return title.strip()


def fetch_label_xml(set_id: str, timeout: float) -> bytes:
    url = f"https://dailymed.nlm.nih.gov/dailymed/services/v2/spls/{set_id}.xml"
    request = Request(url, headers={"User-Agent": "faers-dailymed-adverse-reactions"})
    with urlopen(request, timeout=timeout) as response:
        return response.read()


def fetch_label_html(set_id: str, timeout: float) -> str:
    url = f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={set_id}"
    request = Request(url, headers={"User-Agent": "faers-dailymed-adverse-reactions"})
    with urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="ignore")


def load_reference_rows(path: Path):
    grouped = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            ingredient_id = (row.get("RxCUI") or "").strip()
            ingredient_name = (row.get("Ingredient") or "").strip()
            set_id = (row.get("SetID") or "").strip()
            drug = (row.get("Drug") or "").strip()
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
            if drug:
                entry["drugs"].add(drug)
    return list(grouped.values())


def extract_adverse_reaction_chunks(xml_bytes: bytes):
    root = ET.fromstring(xml_bytes)
    chunks = []
    in_adverse_block = False
    current_section_title = ""
    for section in root.iter():
        if local_name(section.tag) != "section":
            continue
        code_node = next((node for node in section if local_name(node.tag) == "code"), None)
        section_code = (code_node.attrib.get("code") or "").strip() if code_node is not None else ""
        title_node = next((node for node in section if local_name(node.tag) == "title"), None)
        raw_title = child_text(title_node) if title_node is not None else ""
        title = normalize_section_title(raw_title)
        if raw_title.startswith("6 ADVERSE REACTIONS") or section_code == "34084-4":
            in_adverse_block = True
            current_section_title = "adverse reactions"
            continue
        if not in_adverse_block:
            continue
        if raw_title.startswith("7 ") or section_code == "34073-7":
            in_adverse_block = False
            current_section_title = ""
            continue
        if (
            raw_title.startswith("6.1 ")
            or title == "clinical trials experience"
            or section_code == "90374-0"
        ):
            current_section_title = "clinical trials experience"
        elif (
            raw_title.startswith("6.2 ")
            or title == "postmarketing experience"
            or section_code == "90375-7"
        ):
            current_section_title = "postmarketing experience"
        text_node = next((node for node in section if local_name(node.tag) == "text"), None)
        if text_node is None:
            continue
        chunks.append({"title": current_section_title or title, "entries": list(text_node)})
    return [chunk for chunk in chunks if chunk]


def normalize_reaction_term(value: str) -> str:
    term = normalize_space(value).lower()
    term = re.sub(r"\[[^\]]*\]", "", term)
    term = re.sub(r"\([^)]*\)", "", term)
    term = re.sub(r"^[a-z]\s+", "", term)
    term = re.sub(r"\s+[a-z]$", "", term)
    term = re.sub(
        r"\b(with concomitant use of|due to|in patients with|in patients|during|under)\b.*$",
        "",
        term,
    )
    term = re.sub(r"\b(?:sometimes resulting in death|sometimes requiring hemodialysis)\b.*$", "", term)
    term = re.sub(r"\bhas occurred\b.*$", "", term)
    term = re.sub(r"\bresulting in dehydration\b", "", term)
    term = re.sub(r"\bincluding increased serum creatinine\b", "", term)
    term = re.sub(r"\bconfirmed by\b.*$", "", term)
    term = re.sub(r"^risk of ", "", term)
    term = re.sub(r"\breactions\b$", "reaction", term)
    term = term.strip(" .,:;*-")
    for source, target in TERM_NORMALIZATIONS.items():
        term = term.replace(source, target)
    term = term.replace("angiedema", "angioedema")
    term = normalize_space(term)
    return term


def normalize_snomed_atom_text(value: str) -> str:
    text = normalize_space(value).lower()
    text = re.sub(r"\s*\([^)]*\)\s*$", "", text)
    return normalize_space(text)


def display_reaction_term(term: str) -> str:
    if not term:
        return ""
    return term[0].upper() + term[1:]


def split_candidate_terms(raw: str):
    cleaned = normalize_space(raw)
    cleaned = re.sub(r"\[[^\]]*\]", "", cleaned)
    cleaned = re.sub(r"\([^)]*\)", "", cleaned)
    cleaned = re.sub(
        r"\bhemorrhagic and necrotizing pancreatitis\b",
        "hemorrhagic pancreatitis, necrotizing pancreatitis",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\bmacular or papular rash\b",
        "rash",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\bhypotension and syncope\b",
        "hypotension, syncope",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\banaphylaxis and hypersensitivity\b",
        "anaphylaxis, hypersensitivity reaction",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = cleaned.replace(" and/or ", ", ")
    cleaned = cleaned.replace(" or ", ", ")
    cleaned = cleaned.replace(" and ", ", ")
    parts = re.split(r"[;,•]", cleaned)
    return [normalize_space(part) for part in parts if normalize_space(part)]


def is_reasonable_reaction_term(term: str) -> bool:
    lower = normalize_reaction_term(term)
    if not lower:
        return False
    if lower in {
        "blood glucose confirmed symptomatic",
        "glimepiride",
        "glucagon",
        "other resuscitative actions",
        "plasma glucose",
        "prompt recovery after treatment for hypoglycemia",
        "rate",
        "victoza treatment",
    }:
        return False
    if any(phrase in lower for phrase in TERM_STOP_PHRASES):
        return False
    if any(pattern.search(lower) for pattern in TERM_STOP_PATTERNS):
        return False
    if any(char.isdigit() for char in lower):
        return False
    word_count = len(lower.split())
    if word_count == 0 or word_count > 8:
        return False
    if len(lower) > 60:
        return False
    if not re.fullmatch(r"[a-z][a-z /-]*", lower):
        return False
    return True


def reaction_category_for_text(title: str, text: str) -> str:
    if title == "postmarketing experience":
        return REACTION_CATEGORY_POSTMARKETING
    lower = (text or "").lower()
    if (
        "common adverse reaction" in lower
        or "most common adverse reaction" in lower
        or "adverse reactions occurring in ≥" in lower
        or "adverse reactions occurring in >=" in lower
        or "adverse reactions reported in greater than or equal to" in lower
        or "more frequently than placebo" in lower
    ):
        return REACTION_CATEGORY_COMMON
    return REACTION_CATEGORY_CLINICAL_OTHER


def parse_table_first_column(table_node):
    rows = []
    for node in table_node.iter():
        if local_name(node.tag) != "tr":
            continue
        cells = []
        for child in list(node):
            if local_name(child.tag) not in {"td", "th"}:
                continue
            text = child_text(child)
            if text:
                cells.append(text)
        if cells:
            rows.append(cells)
    return rows


def table_caption_text(table_node):
    captions = []
    for node in table_node.iter():
        if local_name(node.tag) == "caption":
            text = child_text(node)
            if text:
                captions.append(text)
    return normalize_space(" ".join(captions))


def add_candidate(found, value, category=""):
    normalized = normalize_reaction_term(value)
    expansions = TERM_EXPANSIONS.get(normalized)
    if expansions:
        for part in expansions:
            add_candidate(found, part, category)
        return
    if not is_reasonable_reaction_term(normalized):
        return
    entry = found.setdefault(
        normalized,
        {
            "display": display_reaction_term(normalized),
            "categories": set(),
        },
    )
    if category:
        entry["categories"].add(category)


def parse_colon_reaction_line(text, found, category):
    if ":" not in text:
        return
    label, remainder = text.split(":", 1)
    normalized_label = normalize_reaction_term(label)
    if normalized_label in POSTMARKETING_CATEGORY_SKIP:
        return
    if normalized_label == "pulmonary":
        add_candidate(found, "pulmonary aspiration", category)
        return
    for part in split_candidate_terms(remainder):
        add_candidate(found, part, category)


def parse_include_sentence(text, found, category):
    lower = text.lower()
    if not (
        "reported more frequently" in lower
        or "most common adverse reaction" in lower
        or "most frequently reported adverse reaction" in lower
        or "adverse reactions reported in" in lower
    ):
        return
    match = re.search(r"\binclude(?:s|d)?\b\s+(.+?)(?:\.|$)", text, flags=re.IGNORECASE)
    if not match:
        return
    for part in split_candidate_terms(match.group(1)):
        add_candidate(found, part, category)


def is_heading_paragraph(entry, text):
    if "." in text or ":" in text:
        return False
    children = [child for child in list(entry) if child_text(child)]
    if not children:
        return False
    return all(local_name(child.tag) == "content" for child in children)


def parse_heading_paragraph(entry, text, found, category):
    normalized = normalize_reaction_term(text)
    if normalized in SECTION_HEADING_STOPLIST:
        return
    if normalized in {"clinical trials experience", "postmarketing experience"}:
        return
    if not is_heading_paragraph(entry, text):
        return
    if len(normalized.split()) <= 6 and normalized:
        add_candidate(found, normalized, category)


def parse_special_clinical_paragraph(text, found, category):
    lower = text.lower()
    if "acute event of gallbladder disease" in lower:
        add_candidate(found, "acute gallbladder disease", category)
        add_candidate(found, "cholelithiasis", category)
        add_candidate(found, "cholecystitis", category)
    if "most frequently reported adverse reaction" in lower and "nausea" in lower:
        add_candidate(found, "nausea", category)
    if "leading to withdrawal" in lower:
        match = re.search(r"were\s+(.+?)\.", text, flags=re.IGNORECASE)
        if match:
            for part in split_candidate_terms(match.group(1)):
                add_candidate(found, part, category)


def extract_reaction_terms(section_chunks):
    found = {}
    for chunk in section_chunks:
        title = chunk.get("title", "")
        entries = chunk.get("entries", [])
        previous_paragraph = ""
        for entry in entries:
            tag = local_name(entry.tag)
            text = child_text(entry)
            if not text:
                continue
            if tag == "paragraph":
                if title == "postmarketing experience":
                    parse_colon_reaction_line(text, found, REACTION_CATEGORY_POSTMARKETING)
                else:
                    category = reaction_category_for_text(title, text)
                    parse_include_sentence(text, found, category)
                    parse_heading_paragraph(entry, text, found, category)
                    parse_special_clinical_paragraph(text, found, category)
                    for pattern in LIST_INTRO_PATTERNS:
                        for match in pattern.finditer(text):
                            for part in split_candidate_terms(match.group(1)):
                                add_candidate(found, part, category)
                previous_paragraph = text
                continue
            if tag == "list":
                for item in entry:
                    if local_name(item.tag) != "item":
                        continue
                    item_text = child_text(item)
                    if not item_text:
                        continue
                    if title == "postmarketing experience":
                        parse_colon_reaction_line(item_text, found, REACTION_CATEGORY_POSTMARKETING)
                continue
            if tag == "table":
                rows = parse_table_first_column(entry)
                heading = normalize_space(previous_paragraph).lower()
                caption = table_caption_text(entry).lower()
                table_context = f"{caption} {heading}"
                if "adverse reactions" not in table_context:
                    continue
                table_category = reaction_category_for_text(title, table_context)
                for row in rows:
                    if not row:
                        continue
                    candidate = normalize_reaction_term(row[0])
                    if candidate in TABLE_TERM_STOPLIST:
                        continue
                    add_candidate(found, row[0], table_category)
    return found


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


def parse_html_table_first_column(table_html: str):
    rows = []
    for tr in re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", table_html):
        cells = []
        for cell_html in re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", tr):
            cell_text = strip_html_to_text(cell_html)
            if cell_text:
                cells.append(cell_text)
        if cells:
            rows.append(cells)
    return rows


def extract_reaction_terms_from_html_section(section_html: str, title: str, found):
    previous_paragraph = ""
    for paragraph_html in re.findall(r"(?is)<p[^>]*>(.*?)</p>", section_html):
        text = strip_html_to_text(paragraph_html)
        if not text:
            continue
        if title == "postmarketing experience":
            parse_colon_reaction_line(text, found, REACTION_CATEGORY_POSTMARKETING)
        else:
            category = reaction_category_for_text(title, text)
            parse_include_sentence(text, found, category)
            parse_special_clinical_paragraph(text, found, category)
            for pattern in LIST_INTRO_PATTERNS:
                for match in pattern.finditer(text):
                    for part in split_candidate_terms(match.group(1)):
                        add_candidate(found, part, category)
        previous_paragraph = text
    for dd_html in re.findall(r"(?is)<dd[^>]*>(.*?)</dd>", section_html):
        text = strip_html_to_text(dd_html)
        if not text:
            continue
        if title == "postmarketing experience":
            parse_colon_reaction_line(text, found, REACTION_CATEGORY_POSTMARKETING)
        else:
            category = reaction_category_for_text(title, text)
            for part in split_candidate_terms(text):
                add_candidate(found, part, category)
    for table_html in re.findall(r"(?is)<table[^>]*>.*?</table>", section_html):
        caption_match = re.search(r"(?is)<caption[^>]*>(.*?)</caption>", table_html)
        caption = strip_html_to_text(caption_match.group(1)) if caption_match else ""
        table_context = f"{caption.lower()} {previous_paragraph.lower()}"
        if "adverse reactions" not in table_context:
            continue
        table_category = reaction_category_for_text(title, table_context)
        rows = parse_html_table_first_column(table_html)
        for row in rows:
            if not row:
                continue
            candidate = normalize_reaction_term(row[0])
            if candidate in TABLE_TERM_STOPLIST:
                continue
            add_candidate(found, row[0], table_category)


def extract_adverse_reaction_chunks_from_html(html_text: str):
    chunks = []
    clinical_html = extract_html_section_fragment(html_text, 'name="section-6.1"', 'name="section-6.2"')
    if clinical_html:
        chunks.append({"title": "clinical trials experience", "html": clinical_html})
    postmarketing_html = extract_html_section_fragment(html_text, 'name="section-6.2"', 'name="section-7"')
    if postmarketing_html:
        chunks.append({"title": "postmarketing experience", "html": postmarketing_html})
    return chunks


def extract_reaction_terms_from_html_chunks(section_chunks):
    found = {}
    for chunk in section_chunks:
        extract_reaction_terms_from_html_section(chunk.get("html", ""), chunk.get("title", ""), found)
    return found


def merge_reaction_entries(*entry_dicts):
    merged = {}
    for entries in entry_dicts:
        for normalized, entry in entries.items():
            target = merged.setdefault(
                normalized,
                {"display": entry["display"], "categories": set()},
            )
            target["categories"].update(entry.get("categories") or ())
    return merged


def primary_reaction_category(categories):
    if not categories:
        return REACTION_CATEGORY_CLINICAL_OTHER
    return sorted(categories, key=lambda value: REACTION_CATEGORY_PRIORITY.get(value, 99))[0]


def finalize_reaction_entries(entries):
    ordered = sorted(entries.values(), key=lambda value: value["display"].lower())
    terms = [entry["display"] for entry in ordered]
    categories = [primary_reaction_category(entry.get("categories") or set()) for entry in ordered]
    return terms, categories


def apply_manual_reaction_review(set_id, entries):
    overrides = MANUAL_REACTION_CATEGORY_OVERRIDES.get(set_id, {})
    reviewed = {}
    for normalized, entry in entries.items():
        if normalized in SPECIAL_SAFETY_FINDING_TERMS:
            entry["categories"] = {REACTION_CATEGORY_SPECIAL}
        override_category = overrides.get(normalized)
        if override_category:
            entry["categories"] = {override_category}
        reviewed[normalized] = entry
    return reviewed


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
    manual_code = BEST_MATCH_REACTION_CODES.get(normalized_term)
    if manual_code and manual_code in active_snomed_codes:
        return manual_code
    return ""


def resolve_reaction_snomed_codes(terms, term_to_cuis, snomed_by_cui, active_snomed_codes):
    resolved_codes = []
    for term in terms:
        resolved_codes.append(
            choose_best_snomed_code(term, term_to_cuis, snomed_by_cui, active_snomed_codes)
        )
    return resolved_codes


def main():
    args = parse_args()
    reference_rows = load_reference_rows(args.reference)
    term_to_cuis, snomed_by_cui = load_cache(args.mrconso_cache)
    active_snomed_codes = load_active_snomedct_us_codes_cached(
        args.mrconso,
        args.active_snomed_cache,
    )
    output_rows = []
    fetch_successes = 0
    fetch_failures = 0

    for entry in reference_rows:
        ingredient_id = entry["ingredient_id"]
        ingredient_name = entry["ingredient_name"]
        set_id = entry["set_id"]
        xml_chunks = []
        html_chunks = []
        terms = []
        categories = []
        try:
            xml_bytes = fetch_label_xml(set_id, timeout=args.timeout)
            xml_chunks = extract_adverse_reaction_chunks(xml_bytes)
            xml_entries = extract_reaction_terms(xml_chunks)
            merged_entries = dict(xml_entries)
            try:
                html_text = fetch_label_html(set_id, timeout=args.timeout)
                html_chunks = extract_adverse_reaction_chunks_from_html(html_text)
                html_entries = extract_reaction_terms_from_html_chunks(html_chunks)
                if html_entries:
                    merged_entries = merge_reaction_entries(merged_entries, html_entries)
            except (HTTPError, URLError, TimeoutError):
                html_chunks = []
            merged_entries = apply_manual_reaction_review(set_id, merged_entries)
            terms, categories = finalize_reaction_entries(merged_entries)
            fetch_successes += 1
            fetch_status = "ok"
        except (HTTPError, URLError, TimeoutError, ET.ParseError):
            try:
                html_text = fetch_label_html(set_id, timeout=args.timeout)
                html_chunks = extract_adverse_reaction_chunks_from_html(html_text)
                html_entries = extract_reaction_terms_from_html_chunks(html_chunks)
                html_entries = apply_manual_reaction_review(set_id, html_entries)
                terms, categories = finalize_reaction_entries(html_entries)
                if terms:
                    fetch_successes += 1
                    fetch_status = "ok-html-fallback"
                else:
                    fetch_failures += 1
                    fetch_status = "error"
            except (HTTPError, URLError, TimeoutError):
                terms = []
                fetch_failures += 1
                fetch_status = "error"
        resolved_codes = resolve_reaction_snomed_codes(
            terms,
            term_to_cuis=term_to_cuis,
            snomed_by_cui=snomed_by_cui,
            active_snomed_codes=active_snomed_codes,
        )
        output_rows.append(
            {
                "ingredient_id": ingredient_id,
                "ingredient_name": ingredient_name,
                "set_id": set_id,
                "drugs": "|".join(sorted(entry["drugs"])),
                "fetch_status": fetch_status,
                "reaction_terms": "|".join(terms),
                "reaction_categories": "|".join(categories),
                "reaction_snomed_codes": "|".join(resolved_codes),
                "reaction_source_text": " | ".join(
                    f"{chunk.get('title', '')}: "
                    + " || ".join(
                        child_text(node)[:220]
                        for node in chunk.get("entries", [])[:4]
                        if child_text(node)
                    )
                    for chunk in xml_chunks[:4]
                )
                + (
                    (" | " if xml_chunks and html_chunks else "")
                    + " | ".join(
                        f"{chunk.get('title', '')}: "
                        + strip_html_to_text(chunk.get("html", ""))[:500]
                        for chunk in html_chunks[:4]
                    )
                    if html_chunks
                    else ""
                ),
            }
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "ingredient_id",
        "ingredient_name",
        "set_id",
        "drugs",
        "fetch_status",
        "reaction_terms",
        "reaction_categories",
        "reaction_snomed_codes",
        "reaction_source_text",
    ]
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(output_rows)

    if fetch_successes == 0 and fetch_failures:
        raise RuntimeError("Failed to fetch all DailyMed labels; adverse-reaction cache was not refreshed.")

    print(f"Wrote {len(output_rows)} rows to: {args.out}")
    print(f"Fetched labels successfully: {fetch_successes}")
    print(f"Failed label fetches: {fetch_failures}")


if __name__ == "__main__":
    main()
