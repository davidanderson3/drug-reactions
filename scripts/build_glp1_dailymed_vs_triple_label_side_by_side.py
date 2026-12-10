#!/usr/bin/env python3

import csv
import html
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
DAVID_PATH = REPO_ROOT / "data/reference/dailymed_glp1_canonical_concepts.csv"
REFERENCE_PATH = REPO_ROOT / "data/reference/glp1_target_drugs.csv"
FULL_LABEL_PATH = REPO_ROOT / "outputs/cache/dailymed_full_label_sections.csv"
FULL_LABEL_HTML_PATH = REPO_ROOT / "outputs/cache/dailymed_full_label_html_sections.csv"
CHANDRA_PATH = Path.home() / "label_compare/dailymed_real_kg_data/drug_label_all_triples_core.xlsx"
CHANDRA_TSV_DIR = REPO_ROOT / "triples_from_chandra"
CHANDRA_EDGES_PATH = CHANDRA_TSV_DIR / "edges.tsv"
CHANDRA_NODES_PATH = CHANDRA_TSV_DIR / "nodes.tsv"
OUT_PATH = REPO_ROOT / "outputs/reports/glp1_dailymed_vs_triple_label_side_by_side.html"

KEEP_TYPES = {"boxed_warning", "contraindication", "warning_precaution", "indication", "adverse_reaction"}
TYPE_ORDER = ["boxed_warning", "contraindication", "warning_precaution", "indication", "adverse_reaction"]
TYPE_TITLES = {
    "boxed_warning": "Black box warnings",
    "contraindication": "Contraindications",
    "warning_precaution": "Warnings and precautions",
    "indication": "Indications",
    "adverse_reaction": "Adverse reactions",
}
TYPE_STAT_LABELS = {
    "boxed_warning": "Black box warnings",
    "contraindication": "Contraindications",
    "warning_precaution": "Warnings and precautions",
    "indication": "Indications",
    "adverse_reaction": "Adverse reactions",
}

RXNAV_URL = "https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm={code}"
DAILYMED_URL = "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={set_id}"
UMLS_SNOMED_URL = "https://uts.nlm.nih.gov/uts/umls/vocabulary/SNOMEDCT_US/{code}"

EVIDENCE_EXPANSIONS = {
    "risk of thyroid c-cell tumors": [
        "thyroid C-cell tumors",
        "medullary thyroid carcinoma",
        "MTC",
        "thyroid tumors",
    ],
    "cardiovascular risk reduction / mace endpoints": [
        "cardiovascular death",
        "major adverse cardiovascular events",
        "myocardial infarction",
        "stroke",
        "cardiovascular disease",
    ],
    "chronic weight management": [
        "chronic weight management",
        "weight management",
        "reduced calorie diet",
        "increased physical activity",
    ],
    "overweight with weight-related comorbidity": [
        "overweight",
        "weight-related comorbid condition",
        "weight-related comorbidity",
    ],
    "nash / mash / liver fibrosis": [
        "noncirrhotic metabolic dysfunction-associated steatohepatitis",
        "MASH",
        "nonalcoholic steatohepatitis",
        "NASH",
        "liver fibrosis",
        "fibrosis",
    ],
    "obstructive sleep apnea": ["obstructive sleep apnea", "OSA"],
    "chronic kidney disease": ["chronic kidney disease", "CKD"],
    "end-stage kidney disease": ["end-stage kidney disease", "ESKD"],
    "kidney injury / renal failure": [
        "acute kidney injury",
        "acute renal failure",
        "renal failure",
        "worsening chronic renal failure",
    ],
    "pancreatitis": [
        "acute pancreatitis",
        "pancreatitis",
        "hemorrhagic pancreatitis",
        "necrotizing pancreatitis",
    ],
    "gallbladder disease / cholelithiasis / cholecystitis": [
        "gallbladder disease",
        "cholelithiasis",
        "cholecystitis",
        "cholecystectomy",
    ],
    "hypersensitivity": ["hypersensitivity", "hypersensitivity reaction"],
    "anaphylaxis": ["anaphylaxis", "anaphylactic reaction"],
    "allergic reaction": ["allergic reaction", "allergic reactions", "hypersensitivity reactions"],
    "injection site reaction": [
        "injection site reaction",
        "injection site reactions",
        "injection-site reaction",
        "injection-site reactions",
    ],
    "alopecia / hair loss": ["alopecia", "hair loss"],
    "gastrointestinal adverse reactions": [
        "gastrointestinal adverse reactions",
        "gastrointestinal reactions",
        "severe gastrointestinal adverse reactions",
    ],
    "thyroid c-cell tumor / medullary thyroid carcinoma": [
        "thyroid C-cell tumors",
        "medullary thyroid carcinoma",
        "MTC",
    ],
    "type 2 diabetes mentioned as reaction": ["type 2 diabetes mellitus"],
    "animal-study tumor detail": ["adenomas", "carcinomas"],
    "men2 contraindication context": [
        "Multiple Endocrine Neoplasia syndrome type 2",
        "MEN 2",
    ],
    "symptoms/signs mentioned in warning": ["dysphagia", "dyspnea", "hoarseness", "neck mass"],
    "calcitonin monitoring mention": ["calcitonin"],
    "product/drug name mention": [
        "dulaglutide",
        "liraglutide",
        "semaglutide",
        "tirzepatide",
        "exenatide",
    ],
}


def normalize_space(value):
    return re.sub(r"\s+", " ", (value or "").replace("\xa0", " ")).strip()


def norm_text(value):
    return re.sub(r"[^a-z0-9]+", " ", normalize_space(value).lower()).strip()


def split_pipe(value):
    return [part.strip() for part in re.split(r"\s*\|\s*", value or "") if part.strip()]


def unique(values):
    seen = set()
    out = []
    for value in values:
        value = normalize_space(str(value or ""))
        key = value.lower()
        if not value or key in seen:
            continue
        seen.add(key)
        out.append(value)
    return out


def escape(value):
    return html.escape(str(value or ""), quote=True)


def read_csv(path):
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def read_tsv(path):
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def column_index(cell_ref):
    col = "".join(ch for ch in cell_ref if ch.isalpha())
    index = 0
    for ch in col:
        index = index * 26 + ord(ch.upper()) - 64
    return index - 1


def cell_text(cell, shared_strings, ns):
    cell_type = cell.attrib.get("t")
    if cell_type == "inlineStr":
        return "".join(node.text or "" for node in cell.findall(".//a:t", ns))
    value_node = cell.find("a:v", ns)
    value = "" if value_node is None else value_node.text or ""
    if cell_type == "s" and value:
        return shared_strings[int(value)]
    return value


def read_xlsx_first_sheet(path):
    ns = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rid_attr = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    with zipfile.ZipFile(path) as archive:
        shared_strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in root.findall("a:si", ns):
                shared_strings.append("".join(node.text or "" for node in item.findall(".//a:t", ns)))

        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        first_sheet = workbook.find("a:sheets/a:sheet", ns)
        rel_id = first_sheet.attrib[rid_attr]
        rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        target = next(rel.attrib["Target"] for rel in rels if rel.attrib["Id"] == rel_id)
        sheet_path = target.lstrip("/") if target.startswith("/xl/") else posixpath.normpath(posixpath.join("xl", target))
        sheet = ET.fromstring(archive.read(sheet_path))

        rows = []
        for row in sheet.findall("a:sheetData/a:row", ns):
            cells = []
            max_index = -1
            for cell in row.findall("a:c", ns):
                index = column_index(cell.attrib.get("r", "A1"))
                value = cell_text(cell, shared_strings, ns)
                cells.append((index, value))
                max_index = max(max_index, index)
            values = [""] * (max_index + 1)
            for index, value in cells:
                values[index] = value
            rows.append(values)

    if not rows:
        return []
    header = rows[0]
    records = []
    for values in rows[1:]:
        record = {header[index]: values[index] if index < len(values) else "" for index in range(len(header))}
        if any(record.values()):
            records.append(record)
    return records


def load_reference_labels():
    labels = {}
    for row in read_csv(REFERENCE_PATH):
        set_id = (row.get("SetID") or "").strip()
        if not set_id:
            continue
        entry = labels.setdefault(
            set_id,
            {
                "ingredient_name": (row.get("Ingredient") or "").strip(),
                "ingredient_id": (row.get("RxCUI") or "").strip(),
                "title": (row.get("Title") or "").strip(),
                "drugs": set(),
                "product_rxcuis": set(),
            },
        )
        if row.get("Drug"):
            entry["drugs"].add(row["Drug"].strip())
        for rxcui in split_pipe(row.get("ProductRxCUI")):
            entry["product_rxcuis"].add(rxcui)
        if not entry["title"] and row.get("Title"):
            entry["title"] = row["Title"].strip()
    return labels


def load_david_rows():
    rows = []
    for row in read_csv(DAVID_PATH):
        concept_type = (row.get("concept_type") or "").strip()
        if concept_type not in KEEP_TYPES:
            continue
        for set_id in split_pipe(row.get("set_ids")):
            rows.append(
                {
                    "source": "David",
                    "set_id": set_id,
                    "term": (row.get("canonical_term") or "").strip(),
                    "mapped_name": preferred_mapped_name(row),
                    "bucket": (row.get("concept_bucket") or "").strip(),
                    "concept_type": concept_type,
                    "target_vocab": (row.get("target_vocab") or "").strip(),
                    "target_code": (row.get("target_code") or "").strip(),
                    "mapping_status": (row.get("mapping_status") or "").strip(),
                    "quality": (row.get("mapping_quality_rating") or "").strip(),
                    "source_terms": split_pipe(row.get("source_terms")),
                    "supporting_sections": split_pipe(row.get("supporting_sections")),
                    "interaction_headings": split_pipe(row.get("interaction_headings")),
                }
            )
    return rows


def preferred_mapped_name(row):
    for field in (
        "resolver_preferred_strings",
        "resolver_cui_strings",
        "resolver_string_strings",
        "mapping_source_term",
    ):
        value = (row.get(field) or "").strip()
        if value and value.lower() != (row.get("canonical_term") or "").strip().lower():
            return split_pipe(value)[0]
    return ""


def load_chandra_rows():
    if CHANDRA_EDGES_PATH.exists() and CHANDRA_NODES_PATH.exists():
        return load_chandra_rows_from_tsv()
    return load_chandra_rows_from_xlsx()


def load_chandra_rows_from_xlsx():
    rows = []
    for row in read_xlsx_first_sheet(CHANDRA_PATH):
        concept_type = (row.get("concept_type") or "").strip()
        if concept_type == "warning":
            concept_type = "warning_precaution"
        if concept_type not in KEEP_TYPES:
            continue
        rows.append(
            {
                "source": "Chandra",
                "set_id": (row.get("set_id") or "").strip(),
                "term": (row.get("extracted_term") or "").strip(),
                "mapped_name": (row.get("snomed_name") or "").strip(),
                "bucket": (row.get("concept_bucket") or "").strip(),
                "concept_type": concept_type,
                "target_vocab": (row.get("target_vocab") or "").strip(),
                "target_code": (row.get("target_code") or "").strip(),
                "mapping_status": (row.get("mapping_status") or "").strip(),
                "quality": (row.get("mapping_quality_rating") or "").strip(),
                "source_terms": [(row.get("extracted_term") or "").strip()],
                "supporting_sections": [],
                "interaction_headings": [],
                "ingredient_name": (row.get("ingredient_name") or "").strip(),
                "label_title": (row.get("label_title") or "").strip(),
                "product_rxcuis": split_pipe(row.get("product_rxcuis")),
            }
        )
    return rows


def source_section_concept_types(source_section):
    concept_types = []
    for section in split_pipe(source_section):
        if section == "BOXED_WARNING":
            concept_types.append("boxed_warning")
        elif section == "INDICATIONS_AND_USAGE":
            concept_types.append("indication")
        elif section == "CONTRAINDICATIONS":
            concept_types.append("contraindication")
        elif section in {"WARNINGS_AND_PRECAUTIONS", "WARNINGS_AND_PRECAUTIONS_SECTION"}:
            concept_types.append("warning_precaution")
        elif section == "ADVERSE_REACTIONS":
            concept_types.append("adverse_reaction")
    return unique(concept_types)


def publications_set_ids(value):
    set_ids = []
    for publication in split_pipe(value):
        if publication.startswith("MTHSPL:"):
            set_ids.append(publication.removeprefix("MTHSPL:"))
    return unique(set_ids)


def target_vocab_code(curie):
    prefix, separator, code = (curie or "").partition(":")
    if not separator or not code:
        return "", ""
    vocab_map = {
        "SNOMEDCT": "SNOMEDCT_US",
        "RXCUI": "RXNORM",
        "RXNORM": "RXNORM",
        "UMLS": "UMLS",
        "MESH": "MESH",
        "MEDDRA": "MEDDRA",
    }
    return vocab_map.get(prefix, prefix), code


def confidence_tag(qualifications):
    for part in split_pipe(qualifications):
        key, separator, value = part.partition("=")
        if separator and key == "confidence" and value:
            return f"confidence {value}"
    return ""


def label_node_title(nodes_by_id, set_id):
    node = nodes_by_id.get(f"MTHSPL:{set_id}", {})
    return node.get("name", "")


def load_chandra_rows_from_tsv():
    nodes_by_id = {row["id"]: row for row in read_tsv(CHANDRA_NODES_PATH)}
    reference_labels = load_reference_labels()
    rows = []

    for edge in read_tsv(CHANDRA_EDGES_PATH):
        if not (edge.get("assertion_source") or "").startswith("llm_"):
            continue
        concept_types = source_section_concept_types(edge.get("source_section") or "")
        if not concept_types:
            continue
        set_ids = publications_set_ids(edge.get("publications") or "")
        if not set_ids:
            continue

        object_curie = (edge.get("object") or "").strip()
        target_vocab, target_code = target_vocab_code(object_curie)
        object_node = nodes_by_id.get(object_curie, {})
        object_name = normalize_space(object_node.get("name") or object_curie)
        subject_node = nodes_by_id.get((edge.get("subject") or "").strip(), {})
        quality = confidence_tag(edge.get("qualifications") or "")

        for set_id in set_ids:
            label = reference_labels.get(set_id, {})
            product_rxcuis = set(label.get("product_rxcuis", set()))
            subject = (edge.get("subject") or "").strip()
            if subject.startswith("RXCUI:"):
                product_rxcuis.add(subject.removeprefix("RXCUI:"))

            for concept_type in concept_types:
                rows.append(
                    {
                        "source": "Chandra",
                        "set_id": set_id,
                        "term": object_name,
                        "mapped_name": "",
                        "bucket": "",
                        "concept_type": concept_type,
                        "target_vocab": target_vocab,
                        "target_code": target_code,
                        "mapping_status": "mapped" if target_code else "unmapped",
                        "quality": quality,
                        "source_terms": [object_name],
                        "supporting_sections": [edge.get("source_section") or ""],
                        "interaction_headings": [],
                        "ingredient_name": label.get("ingredient_name", "") or subject_node.get("name", ""),
                        "label_title": label.get("title", "") or label_node_title(nodes_by_id, set_id),
                        "product_rxcuis": sorted(product_rxcuis),
                        "raw_evidence": normalize_space(edge.get("has_evidence") or ""),
                    }
                )
    return rows


def alignment_key(row):
    text = norm_text(" ".join([row.get("term", ""), row.get("mapped_name", ""), row.get("bucket", "")]))
    concept_type = row["concept_type"]

    drug_tokens = (
        "dulaglutide",
        "liraglutide",
        "semaglutide",
        "tirzepatide",
        "exenatide",
        "rybelsus",
        "kwikpen",
        "insulin degludec",
    )

    if concept_type == "boxed_warning":
        if any(token in text for token in ("adenoma", "carcinoma")) and "thyroid" not in text:
            return "animal-study tumor detail"
        if "calcitonin" in text:
            return "calcitonin monitoring mention"
        if "men 2" in text or "multiple endocrine neoplasia" in text:
            return "men2 contraindication context"
        if any(token in text.split() for token in ("dulaglutide", "liraglutide", "semaglutide", "tirzepatide", "exenatide")):
            return "product/drug name mention"
        if (
            "thyroid" in text
            or "medullary" in text
            or re.search(r"\bmtc\b", text)
            or "c cell tumor" in text
            or "risk of thyroid c cell tumors" in text
        ):
            return "risk of thyroid c-cell tumors"
        if any(token in text for token in ("dysphagia", "dyspnea", "hoarseness", "neck mass")):
            return "symptoms/signs mentioned in warning"
        return norm_text(row.get("term"))

    if concept_type == "contraindication":
        if any(token in text for token in drug_tokens):
            return "product/drug name mention"
        if "rybelsus" in text:
            return "rybelsus"
        if "hypoglycemia" in text:
            return "episodes of hypoglycemia"
        if "men 2" in text or "multiple endocrine neoplasia" in text:
            return "multiple endocrine neoplasia syndrome type 2"
        if "medullary" in text or re.search(r"\bmtc\b", text):
            return "personal or family history of medullary thyroid carcinoma"
        if "thrombocytopenia" in text or "bleeding" in text:
            return "drug-induced thrombocytopenia"
        if any(token in text for token in ("hypersensitivity", "anaphyl", "angioedema", "allergy")):
            return "serious hypersensitivity to product or components"
        return norm_text(row.get("term"))

    if concept_type == "warning_precaution":
        if (
            "thyroid" in text
            or "medullary" in text
            or re.search(r"\bmtc\b", text)
            or "c cell tumor" in text
            or "adenoma" in text
            or "carcinoma" in text
        ):
            return "risk of thyroid c-cell tumors"
        if "calcitonin" in text or "dysphagia" in text or "dyspnea" in text or "hoarseness" in text:
            return "risk of thyroid c-cell tumors"
        if "men 2" in text or "multiple endocrine neoplasia" in text:
            return "risk of thyroid c-cell tumors"
        if "pancreatitis" in text:
            if any(token in text for token in ("necrotizing", "necrosis", "hemorrhagic")):
                return "acute necrotizing pancreatitis"
            return "acute pancreatitis"
        if any(token in text for token in ("hemorrhagic", "necrosis", "death", "alcohol abuse")):
            return "acute pancreatitis context"
        if any(token in text for token in ("abdominal pain", "vomiting")):
            return "acute pancreatitis symptom context"
        if any(token in text for token in ("cholelithiasis", "cholecystitis", "gallbladder disease")):
            return "acute gallbladder disease"
        if any(token in text for token in ("kidney injury", "acute renal", "renal failure", "renal disease")):
            return "acute kidney injury due to volume depletion"
        if any(token in text for token in ("renal impairment", "dehydration", "diarrhea", "nausea vomiting", "nausea and vomiting")):
            return "acute kidney injury due to volume depletion"
        if any(token in text for token in ("hypersensitivity", "anaphyl", "angioedema", "allergy", "bronchospasm", "hypotension", "shock")):
            return "serious hypersensitivity reactions"
        if "diabetic retinopathy" in text or "macular edema" in text:
            return "diabetic retinopathy complications"
        if any(token in text for token in ("hypoglycemia unawareness", "hyperglycemia")):
            return "hyperglycemia or hypoglycemia with changes in insulin regimen"
        if "hypoglycemia" in text:
            return "hypoglycemia"
        if "hypokalemia" in text:
            return "hypokalemia"
        if any(token in text for token in ("fluid retention", "congestive heart failure", "heart failure")):
            return "fluid retention and heart failure with concomitant use of ppar-gamma agonists"
        if "heart rate" in text or "tachycardia" in text:
            return "heart rate increase"
        if "immunogenicity" in text:
            return "immunogenicity"
        if any(token in text for token in ("gastrointestinal adverse", "gastroparesis")):
            return "severe gastrointestinal adverse reactions"
        if "overdose" in text:
            return "overdose due to medication errors"
        if "pulmonary aspiration" in text:
            return "pulmonary aspiration during general anesthesia or deep sedation"
        if any(token in text for token in ("kwikpen", "pen", "adult", "ng l")):
            return "non-clinical warning text mention"
        if any(token in text for token in drug_tokens):
            return "product/drug name mention"
        if any(token in text for token in ("discontinue", "discontinued")):
            return "discontinue instruction"
        if any(token in text for token in ("glucose", "potassium")):
            return "lab/analyte context mention"
        if any(token in text for token in ("insulin", "sulfonylurea", "glimepiride", "metformin", "thiazolidinedione")):
            return "concomitant drug or drug class mention"
        return norm_text(row.get("term"))

    if concept_type == "indication":
        if "type 2 diabetes" in text:
            return "type 2 diabetes mellitus"
        if any(token in text for token in ("cardiovascular risk", "cardiovascular death", "myocardial infarction", "stroke", "cardiovascular disease", "mace")):
            return "cardiovascular risk reduction / mace endpoints"
        if "chronic weight management" in text or "weight management" in text:
            return "chronic weight management"
        if "overweight" in text:
            return "overweight with weight-related comorbidity"
        if "obesity" in text:
            return "obesity"
        if any(token in text for token in ("nash", "mash", "steatohepatitis", "fibrosis")):
            return "nash / mash / liver fibrosis"
        if "obstructive sleep apnea" in text or re.search(r"\bosa\b", text):
            return "obstructive sleep apnea"
        if "chronic kidney disease" in text or re.search(r"\bckd\b", text):
            return "chronic kidney disease"
        if "end stage kidney" in text or re.search(r"\beskd\b", text):
            return "end-stage kidney disease"
        return norm_text(row.get("term"))

    if concept_type == "adverse_reaction":
        if "type 2 diabetes" in text:
            return "type 2 diabetes mentioned as reaction"
        if "thyroid" in text or "medullary" in text or "c cell tumor" in text:
            return "thyroid c-cell tumor / medullary thyroid carcinoma"
        if "gastrointestinal adverse" in text or "severe gastrointestinal" in text:
            return "gastrointestinal adverse reactions"
        if "hypersensitivity" in text:
            return "hypersensitivity"
        if "anaphyl" in text:
            return "anaphylaxis"
        if "pancreatitis" in text:
            return "pancreatitis"
        if any(token in text for token in ("kidney injury", "renal failure", "acute renal", "chronic renal")):
            return "kidney injury / renal failure"
        if any(token in text for token in ("cholelithiasis", "cholecystitis", "gallbladder disease")):
            return "gallbladder disease / cholelithiasis / cholecystitis"
        if "alopecia" in text or "hair loss" in text:
            return "alopecia / hair loss"
        if "viral gastroenteritis" in text:
            return "viral gastroenteritis"
        return norm_text(row.get("term"))

    return norm_text(row.get("term"))


def display_key(key):
    return key or "unclassified"


def load_sections():
    by_set_id = defaultdict(list)
    for path in (FULL_LABEL_PATH, FULL_LABEL_HTML_PATH):
        if not path.exists():
            continue
        for row in read_csv(path):
            row["section_text"] = normalize_space(row.get("section_text") or "")
            by_set_id[row.get("set_id", "")].append(row)
    return by_set_id


def section_candidates(sections, concept_type):
    scored = []
    for index, section in enumerate(sections):
        title = norm_text(" ".join([section.get("section_title", ""), section.get("subsection_title", "")]))
        number = (section.get("section_number") or "").strip()
        score = 0
        if concept_type == "boxed_warning":
            if "warning risk of thyroid c cell tumors" in title:
                score = 120
            elif number == "" and "warning" in title:
                score = 100
            elif number == "5" and "thyroid" in title:
                score = 70
        elif concept_type == "indication":
            if number == "1":
                score = 100
            elif "indications and usage" in title:
                score = 90
        elif concept_type == "contraindication":
            if number == "4":
                score = 100
            elif "contraindications" in title:
                score = 90
        elif concept_type == "warning_precaution":
            if number == "5":
                score = 100
            elif "warnings and precautions" in title:
                score = 90
        elif concept_type == "adverse_reaction":
            if number == "6":
                score = 100
            elif "adverse reactions" in title:
                score = 90
        if score:
            scored.append((-score, index, section))
    return [section for _, _, section in sorted(scored)]


def flexible_pattern(term):
    term = normalize_space(term)
    if not term or len(term) < 2:
        return None
    parts = []
    for char in term:
        if char.isspace():
            parts.append(r"[-\s]+")
        elif char in "-\u2010\u2011\u2012\u2013\u2014":
            parts.append(r"[-\s]*")
        else:
            parts.append(re.escape(char))
    body = "".join(parts)
    if not term.lower().endswith("s"):
        body += "s?"
    return re.compile(r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9])", re.IGNORECASE)


def trim_span(text, start, end, limit=520):
    left_candidates = [text.rfind(marker, 0, start) for marker in (". ", "; ", ": ", " \u2022 ")]
    left = max(left_candidates)
    left = 0 if left < 0 else left + 1
    right_candidates = [text.find(marker, end) for marker in (". ", "; ", " \u2022 ")]
    right_candidates = [pos for pos in right_candidates if pos >= 0]
    right = min(right_candidates) + 1 if right_candidates else len(text)
    snippet = normalize_space(text[left:right])
    if len(snippet) <= limit:
        return snippet
    center = (start + end) // 2
    left = max(0, center - limit // 2)
    right = min(len(text), left + limit)
    snippet = normalize_space(text[left:right])
    if left:
        snippet = "..." + snippet
    if right < len(text):
        snippet = snippet + "..."
    return snippet


def evidence_terms(row, key):
    terms = []
    terms.extend(EVIDENCE_EXPANSIONS.get(key, []))
    terms.append(row.get("term", ""))
    terms.extend(row.get("source_terms", []))
    terms.append(row.get("mapped_name", ""))
    terms.extend(row.get("interaction_headings", []))
    return unique([term for term in terms if len(norm_text(term)) >= 2])


def find_evidence(row, key, sections_by_set_id):
    sections = section_candidates(sections_by_set_id.get(row["set_id"], []), row["concept_type"])
    terms = evidence_terms(row, key)
    for section in sections:
        text = section.get("section_text") or ""
        if not text:
            continue
        for term in terms:
            pattern = flexible_pattern(term)
            if not pattern:
                continue
            match = pattern.search(text)
            if match:
                label = section_label(section)
                return {
                    "section": label,
                    "term": term,
                    "text": trim_span(text, match.start(), match.end()),
                }

    # Heading-derived concepts do not always have a sentence with the canonical term.
    for section in sections:
        title = normalize_space(" ".join([section.get("section_title", ""), section.get("subsection_title", "")]))
        normalized_title = norm_text(title)
        for term in terms:
            if norm_text(term) and norm_text(term) in normalized_title:
                return {"section": section_label(section), "term": term, "text": title}
    return None


def section_label(section):
    number = section.get("subsection_number") or section.get("section_number") or ""
    title = section.get("subsection_title") or section.get("section_title") or ""
    if number and title:
        return f"DailyMed section {number}: {title}"
    if title:
        return f"DailyMed: {title}"
    return "DailyMed label text"


def add_evidence(rows, sections_by_set_id):
    for row in rows:
        key = alignment_key(row)
        row["alignment_key"] = key
        row["evidence"] = find_evidence(row, key, sections_by_set_id)
        if not row["evidence"] and row.get("raw_evidence"):
            row["evidence"] = {
                "section": "Chandra edge evidence",
                "term": row.get("term", ""),
                "text": row["raw_evidence"],
            }


def code_link(vocab, code):
    vocab = (vocab or "").strip()
    code = (code or "").strip()
    if not code:
        return ""
    label = f"{vocab}:{code}" if vocab else code
    if vocab == "SNOMEDCT_US":
        return f'<a class="tag code" href="{escape(UMLS_SNOMED_URL.format(code=code))}" target="_blank" rel="noopener">{escape(label)}</a>'
    if vocab == "RXNORM":
        return f'<a class="tag code" href="{escape(RXNAV_URL.format(code=code))}" target="_blank" rel="noopener">{escape(label)}</a>'
    return f'<span class="tag code">{escape(label)}</span>'


def render_concept(row):
    parts = ['<div class="concept">']
    parts.append(f'<span class="term">{escape(row.get("term"))}</span>')
    if row.get("mapped_name"):
        parts.append(f'<span class="mapped-name">{escape(row["mapped_name"])}</span>')
    if row.get("bucket"):
        parts.append(f'<span class="bucket-tag">{escape(row["bucket"])}</span>')
    tag_parts = []
    code = code_link(row.get("target_vocab"), row.get("target_code"))
    if code:
        tag_parts.append(code)
    elif row.get("mapping_status") and row.get("mapping_status") != "mapped":
        tag_parts.append(f'<span class="tag unmapped">{escape(row["mapping_status"])}</span>')
    elif not row.get("target_code"):
        tag_parts.append('<span class="tag unmapped">unmapped</span>')
    if row.get("quality"):
        tag_parts.append(f'<span class="tag quality">{escape(row["quality"])}</span>')
    if tag_parts:
        parts.append(f'<span class="tags">{"".join(tag_parts)}</span>')
    evidence = row.get("evidence")
    if evidence:
        parts.append(
            '<div class="evidence">'
            f'<span class="evidence-label">{escape(evidence["section"])}</span>'
            f'<p>{escape(evidence["text"])}</p>'
            "</div>"
        )
    else:
        parts.append('<div class="evidence missing">No exact source sentence recovered from cached section text.</div>')
    parts.append("</div>")
    return "".join(parts)


def render_cell(rows):
    if not rows:
        return '<span class="empty">none</span>'
    rows = sorted(rows, key=lambda row: (norm_text(row.get("term")), row.get("target_code", "")))
    return "".join(render_concept(row) for row in rows)


def render_product_rxcuis(values):
    links = []
    for code in sorted(values, key=lambda value: (len(value), value)):
        href = RXNAV_URL.format(code=code)
        links.append(f'<a href="{escape(href)}" target="_blank" rel="noopener"><code>{escape(code)}</code></a>')
    return ", ".join(links)


def label_meta(set_id, label):
    set_href = DAILYMED_URL.format(set_id=set_id)
    display = " / ".join(sorted(label.get("drugs") or []))
    if not display:
        display = label.get("title", "")
    return (
        '<div class="meta">'
        f'<span><strong>SetID</strong> <a href="{escape(set_href)}" target="_blank" rel="noopener"><code>{escape(set_id)}</code></a></span>'
        f'<span><strong>Drug aliases</strong> {escape(display)}</span>'
        f'<span><strong>Product RXCUIs</strong> {render_product_rxcuis(label.get("product_rxcuis") or [])}</span>'
        "</div>"
    )


def count_coded(rows):
    return sum(1 for row in rows if row.get("target_code"))


def rows_by_type(rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["concept_type"]].append(row)
    return grouped


def render_label(set_id, label, david_rows, chandra_rows):
    title = label.get("title") or next((row.get("label_title") for row in chandra_rows if row.get("label_title")), "")
    ingredient = label.get("ingredient_name") or next((row.get("ingredient_name") for row in chandra_rows if row.get("ingredient_name")), "")
    david_keys = {row["alignment_key"] for row in david_rows}
    chandra_keys = {row["alignment_key"] for row in chandra_rows}
    stats = [
        ("Rows", len(david_rows), len(chandra_rows)),
        ("Aligned concepts", len(david_keys), len(chandra_keys)),
    ]
    david_by_type = rows_by_type(david_rows)
    chandra_by_type = rows_by_type(chandra_rows)
    for concept_type in TYPE_ORDER:
        stats.append((TYPE_STAT_LABELS[concept_type], len(david_by_type[concept_type]), len(chandra_by_type[concept_type])))
    stats.append(("Coded rows", count_coded(david_rows), count_coded(chandra_rows)))

    out = [
        '<details class="label" open>',
        "<summary>",
        f'<span class="ingredient">{escape(ingredient)}</span>',
        f'<span class="title">{escape(title)}</span>',
        "</summary>",
        label_meta(set_id, label),
        '<div class="stats">',
    ]
    for label_text, david_count, chandra_count in stats:
        out.append(f"<div><span>{escape(label_text)}</span><b>{david_count}</b><b>{chandra_count}</b></div>")
    out.append("</div>")

    for concept_type in TYPE_ORDER:
        david_type_rows = david_by_type[concept_type]
        chandra_type_rows = chandra_by_type[concept_type]
        by_key_david = defaultdict(list)
        by_key_chandra = defaultdict(list)
        for row in david_type_rows:
            by_key_david[row["alignment_key"]].append(row)
        for row in chandra_type_rows:
            by_key_chandra[row["alignment_key"]].append(row)
        keys = sorted(set(by_key_david) | set(by_key_chandra), key=lambda key: (row_class_key(key, by_key_david, by_key_chandra), key))
        out.append('<section class="aligned-section">')
        out.append(
            f'<h3>{TYPE_TITLES[concept_type]} <span>David {len(david_type_rows)} / Chandra {len(chandra_type_rows)}</span></h3>'
        )
        out.append('<table class="compare-table"><thead><tr><th>Aligned concept</th><th>David</th><th>Chandra</th></tr></thead><tbody>')
        for key in keys:
            klass = "both" if by_key_david[key] and by_key_chandra[key] else "david-only" if by_key_david[key] else "chandra-only"
            out.append(
                f'<tr class="{klass}"><th>{escape(display_key(key))}</th>'
                f"<td>{render_cell(by_key_david[key])}</td>"
                f"<td>{render_cell(by_key_chandra[key])}</td></tr>"
            )
        out.append("</tbody></table></section>")
    out.append("</details>")
    return "".join(out)


def row_class_key(key, by_key_david, by_key_chandra):
    if by_key_david[key] and by_key_chandra[key]:
        return 0
    if by_key_david[key]:
        return 1
    return 2


def page_style():
    return """
:root { --david:#0f766e; --chandra:#b45309; --both:#334155; --ink:#18181b; --muted:#62646b; --line:#d9d4ca; --paper:#fffdf9; --bg:#f5f0e8; --soft-david:#e6f5f2; --soft-chandra:#fff0da; --soft-both:#eef2ff; }
* { box-sizing:border-box; }
body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; color:var(--ink); background:var(--bg); }
header { padding:26px 28px 18px; border-bottom:1px solid var(--line); background:#fffaf0; position:sticky; top:0; z-index:2; }
h1 { margin:0 0 8px; font-size:24px; letter-spacing:0; }
p { margin:0.35rem 0; color:var(--muted); line-height:1.45; }
main { max-width:1680px; margin:0 auto; padding:20px 22px 56px; }
.summary-grid { display:grid; grid-template-columns:repeat(6,minmax(130px,1fr)); gap:10px; margin-top:16px; }
.summary-grid div { background:var(--paper); border:1px solid var(--line); border-radius:6px; padding:10px 12px; }
.summary-grid span { display:block; font-size:12px; color:var(--muted); }
.summary-grid b { font-size:20px; }
.legend { display:flex; gap:8px; flex-wrap:wrap; margin-top:12px; }
.legend span { border:1px solid var(--line); border-radius:999px; padding:4px 8px; font-size:12px; background:white; }
.label { margin:18px 0; border:1px solid var(--line); border-radius:8px; background:var(--paper); overflow:hidden; }
summary { cursor:pointer; padding:14px 16px; display:grid; grid-template-columns:160px 1fr; gap:12px; align-items:baseline; background:#fff8ec; border-bottom:1px solid var(--line); }
.ingredient { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; color:var(--david); font-weight:700; }
.title { font-weight:650; }
.meta { display:flex; flex-wrap:wrap; gap:8px 16px; padding:10px 16px; color:var(--muted); font-size:13px; border-bottom:1px solid #e8e0d4; }
.meta strong { color:var(--ink); margin-right:4px; }
.stats { display:grid; grid-template-columns:repeat(6,minmax(120px,1fr)); gap:8px; padding:12px 16px; border-bottom:1px solid #e8e0d4; }
.stats div { border:1px solid #e4daca; border-radius:6px; padding:8px 10px; display:grid; grid-template-columns:1fr auto auto; gap:9px; align-items:baseline; background:#fffefd; }
.stats span { color:var(--muted); font-size:12px; }
.stats b:nth-of-type(1) { color:var(--david); }
.stats b:nth-of-type(2) { color:var(--chandra); }
.aligned-section { padding:14px 16px 4px; }
.aligned-section + .aligned-section { border-top:1px solid #e8e0d4; }
.aligned-section h3 { margin:0 0 10px; font-size:17px; display:flex; justify-content:space-between; gap:16px; }
.aligned-section h3 span { color:var(--muted); font-weight:500; font-size:13px; }
.compare-table { width:100%; border-collapse:separate; border-spacing:0; table-layout:fixed; border:1px solid var(--line); border-radius:7px; overflow:hidden; background:white; }
.compare-table th,.compare-table td { text-align:left; vertical-align:top; border-bottom:1px solid #ece4d8; padding:9px 10px; }
.compare-table tr:last-child th,.compare-table tr:last-child td { border-bottom:0; }
.compare-table thead th { background:#efe6d5; font-size:12px; color:#52525b; text-transform:uppercase; letter-spacing:.03em; }
.compare-table thead th:first-child { width:22%; }
.compare-table thead th:nth-child(2),.compare-table thead th:nth-child(3) { width:39%; }
.compare-table tbody th { font-size:13px; color:#3f3f46; background:#faf7f0; font-weight:650; }
.compare-table tr.both th { border-left:4px solid var(--both); }
.compare-table tr.david-only th { border-left:4px solid var(--david); }
.compare-table tr.chandra-only th { border-left:4px solid var(--chandra); }
.compare-table tr.david-only td:nth-child(2) { background:var(--soft-david); }
.compare-table tr.chandra-only td:nth-child(3) { background:var(--soft-chandra); }
.compare-table tr.both td:nth-child(2),.compare-table tr.both td:nth-child(3) { background:var(--soft-both); }
.concept { margin:0 0 8px; padding:7px 8px; border:1px solid #e5e7eb; border-radius:6px; background:#fff; }
.concept:last-child { margin-bottom:0; }
.term { display:block; font-weight:650; line-height:1.25; }
.mapped-name { display:block; color:var(--muted); font-size:12px; margin-top:1px; }
.bucket-tag { display:inline-block; margin-top:5px; margin-right:4px; border-radius:999px; background:#f4f4f5; color:#52525b; padding:1px 6px; font-size:11px; }
.tags { display:inline-flex; gap:4px; flex-wrap:wrap; margin-top:4px; }
.tag { border-radius:999px; padding:1px 5px; font-size:11px; background:#f4f4f5; color:#3f3f46; }
.tag.code { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; text-decoration:none; }
.meta a { color:var(--david); text-decoration:none; }
.meta a:hover,.tag.code:hover { text-decoration:underline; }
.tag.unmapped { color:#9f1239; background:#fff1f2; }
.tag.quality { color:#52525b; }
.evidence { margin-top:7px; padding-top:6px; border-top:1px solid #ececec; color:#3f3f46; font-size:12px; line-height:1.35; }
.evidence p { margin:3px 0 0; color:#3f3f46; }
.evidence-label { display:block; color:#71717a; font-weight:650; }
.evidence.missing { color:#9f1239; background:#fff7f7; border:1px solid #ffe4e6; border-radius:5px; padding:5px 6px; }
.empty { color:var(--muted); font-size:12px; }
@media (max-width:1100px) {
  header { position:static; }
  .summary-grid,.stats { grid-template-columns:1fr; }
  summary { grid-template-columns:1fr; }
  .compare-table,.compare-table thead,.compare-table tbody,.compare-table tr,.compare-table th,.compare-table td { display:block; width:100% !important; }
  .compare-table thead { display:none; }
  .compare-table tbody th { border-bottom:0; }
  .compare-table td::before { display:block; font-size:12px; color:var(--muted); text-transform:uppercase; letter-spacing:.03em; margin-bottom:6px; }
  .compare-table td:nth-child(2)::before { content:'David'; }
  .compare-table td:nth-child(3)::before { content:'Chandra'; }
}
"""


def build_report():
    reference_labels = load_reference_labels()
    david_rows_all = load_david_rows()
    chandra_rows_all = load_chandra_rows()

    david_set_ids = {row["set_id"] for row in david_rows_all}
    chandra_set_ids = {row["set_id"] for row in chandra_rows_all}
    common_set_ids = david_set_ids & chandra_set_ids

    david_rows = [row for row in david_rows_all if row["set_id"] in common_set_ids]
    chandra_rows = [row for row in chandra_rows_all if row["set_id"] in common_set_ids]
    sections_by_set_id = load_sections()
    add_evidence(david_rows, sections_by_set_id)
    add_evidence(chandra_rows, sections_by_set_id)

    david_by_set = defaultdict(list)
    chandra_by_set = defaultdict(list)
    for row in david_rows:
        david_by_set[row["set_id"]].append(row)
    for row in chandra_rows:
        chandra_by_set[row["set_id"]].append(row)

    labels = []
    for set_id in common_set_ids:
        label = reference_labels.get(set_id, {})
        if not label:
            first = next((row for row in chandra_rows if row["set_id"] == set_id), {})
            label = {
                "ingredient_name": first.get("ingredient_name", ""),
                "title": first.get("label_title", ""),
                "drugs": set(),
                "product_rxcuis": set(first.get("product_rxcuis", [])),
            }
        labels.append((set_id, label))
    labels.sort(key=lambda item: (norm_text(item[1].get("ingredient_name")), norm_text(item[1].get("title")), item[0]))

    david_keys = {row["alignment_key"] for row in david_rows}
    chandra_keys = {row["alignment_key"] for row in chandra_rows}
    summary = [
        ("David rows", len(david_rows)),
        ("Chandra rows", len(chandra_rows)),
        ("David aligned concepts", len(david_keys)),
        ("Chandra aligned concepts", len(chandra_keys)),
        ("David coded", count_coded(david_rows)),
        ("Chandra coded", count_coded(chandra_rows)),
    ]

    out = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>David vs Chandra: GLP-1 Label Concepts</title>",
        "<style>",
        page_style(),
        "</style>",
        "</head>",
        "<body>",
        "<header>",
        "<h1>David vs Chandra: GLP-1 Label Concepts</h1>",
        f"<p>Per-label aligned comparison for the {len(labels)} DailyMed labels present in both outputs. This report includes black box warnings, contraindications, warnings and precautions, indications, and adverse reactions.</p>",
        "<p>Rows are aligned by broad concept where possible, so section rows can be compared directly side by side.</p>",
        "<p>Source sentence/text snippets are recovered from the refreshed DailyMed section cache by matching the displayed term, source term, or an aligned synonym. Heading text is shown when the concept came from a heading.</p>",
        '<div class="legend"><span>Count pairs are David / Chandra</span><span>Blue rows have both</span><span>Green rows are David-only</span><span>Orange rows are Chandra-only</span></div>',
        '<div class="summary-grid">',
    ]
    for label, value in summary:
        out.append(f"<div><span>{escape(label)}</span><b>{value}</b></div>")
    out.extend(["</div>", "</header>", "<main>"])
    for set_id, label in labels:
        out.append(render_label(set_id, label, david_by_set[set_id], chandra_by_set[set_id]))
    out.extend(["</main>", "</body>", "</html>", ""])

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text("\n".join(out), encoding="utf-8")
    return {
        "labels": len(labels),
        "david_rows": len(david_rows),
        "chandra_rows": len(chandra_rows),
        "david_evidence": sum(1 for row in david_rows if row.get("evidence")),
        "chandra_evidence": sum(1 for row in chandra_rows if row.get("evidence")),
    }


def main():
    stats = build_report()
    print(f"Wrote {OUT_PATH}")
    for key, value in stats.items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
