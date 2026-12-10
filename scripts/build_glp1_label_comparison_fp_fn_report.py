#!/usr/bin/env python3

import csv
import importlib.util
from collections import Counter, defaultdict
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
BASE_SCRIPT = REPO_ROOT / "scripts/build_glp1_dailymed_vs_triple_label_side_by_side.py"
OUT_HTML = REPO_ROOT / "outputs/reports/glp1_label_comparison_fp_fn_report.html"
OUT_CSV = REPO_ROOT / "outputs/reports/glp1_label_comparison_fp_fn_summary.csv"
OUT_SIMPLE_CSV = REPO_ROOT / "outputs/reports/glp1_label_comparison_simplified_summary.csv"
OUT_EMAIL_HTML = REPO_ROOT / "outputs/reports/glp1_label_comparison_email_copy.html"
OUT_TOTAL_EMAIL_HTML = REPO_ROOT / "outputs/reports/glp1_label_comparison_total_concepts_email_copy.html"

spec = importlib.util.spec_from_file_location("side_by_side", BASE_SCRIPT)
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)


def group_by_key(rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["alignment_key"]].append(row)
    return grouped


def percentage(numerator, denominator):
    if denominator == 0:
        return "n/a"
    return f"{(numerator / denominator) * 100:.1f}%"


def title_for_type(concept_type):
    return base.TYPE_TITLES.get(concept_type, concept_type)


def compact_label(label):
    title = label.get("title") or ""
    ingredient = label.get("ingredient_name") or ""
    return f"{ingredient}: {title}" if ingredient and title else title or ingredient


def evidence_text(row):
    evidence = row.get("evidence") or {}
    return base.norm_text(" ".join([evidence.get("section", ""), evidence.get("text", "")]))


def adjudicate_row(row):
    key = row["alignment_key"]
    concept_type = row["concept_type"]
    text = evidence_text(row)

    if concept_type == "boxed_warning":
        contextual_reasons = {
            "animal-study tumor detail": "Valid boxed-warning context: animal-study evidence nested inside the thyroid C-cell tumor warning.",
            "calcitonin monitoring mention": "Valid boxed-warning context: monitoring/lab-test statement.",
            "men2 contraindication context": "Valid boxed-warning context: contraindication or high-risk population.",
            "symptoms/signs mentioned in warning": "Valid boxed-warning context: patient warning signs for thyroid tumors.",
        }
        false_positive_reasons = {
            "product/drug name mention": "Drug or product name mention, not a clinical label concept or contextual relationship.",
            "rybelsus": "Product name mention, not a clinical boxed-warning concept or contextual relationship.",
        }
        if key in contextual_reasons:
            return "valid_context", contextual_reasons[key]
        if key in false_positive_reasons:
            return "false_positive", false_positive_reasons[key]
        if key == "risk of thyroid c-cell tumors":
            return "valid_primary", "Primary boxed-warning risk described in label text."
        return "false_positive", "Not a recognized boxed-warning clinical concept or contextual relationship for these labels."

    if concept_type == "indication":
        if key == "death":
            return "false_positive", "Endpoint fragment; cardiovascular death belongs under cardiovascular risk reduction, not a standalone indication."
        if key == "diabetes" and any(token in text for token in ("not established", "not been established", "not recommended", "not indicated")):
            return "false_positive", "Negated or limitation-of-use statement, not an indicated condition."
        if key == "diabetic ketoacidosis":
            return "false_positive", "The label says the product is not recommended for diabetic ketoacidosis."
        return "valid_primary", "Condition, population, objective, or endpoint stated in the indications section."

    if concept_type == "contraindication":
        if key in {"product/drug name mention", "rybelsus"}:
            return "false_positive", "Drug or product name mention, not a contraindication concept."
        return "valid_primary", "Condition, history, reaction, or high-risk population stated in the contraindications section."

    if concept_type == "warning_precaution":
        false_positive_reasons = {
            "product/drug name mention": "Drug or product name mention, not a warning/precaution concept.",
            "non-clinical warning text mention": "Formatting, device, population, or unit fragment rather than a clinical warning/precaution concept.",
            "discontinue instruction": "Required action fragment, not a clinical warning/precaution concept.",
            "lab/analyte context mention": "Lab/analyte context fragment, not a warning/precaution concept by itself.",
            "concomitant drug or drug class mention": "Concomitant drug or drug-class context, not a clinical warning/precaution concept by itself.",
        }
        if key in false_positive_reasons:
            return "false_positive", false_positive_reasons[key]
        return "valid_primary", "Risk, safety finding, symptom context, monitoring issue, or precaution stated in warnings and precautions."

    if concept_type == "adverse_reaction":
        if key == "type 2 diabetes mentioned as reaction":
            return "false_positive", "Patient population/context, not an adverse reaction."
        if key == "thyroid c-cell tumor / medullary thyroid carcinoma":
            return "false_positive", "Boxed-warning safety risk cross-referenced from section 6, not an adverse-reaction concept in this comparison."
        return "valid_primary", "Reaction, reaction group, postmarketing event, or serious reaction cross-reference stated in section 6."

    return "valid_primary", "Observed label concept."


def annotate_rows(rows):
    for row in rows:
        status, reason = adjudicate_row(row)
        row["adjudication_status"] = status
        row["adjudicated_valid"] = status == "valid_primary"
        row["adjudicated_context"] = status == "valid_context"
        row["adjudication_reason"] = reason


def valid_keys(by_key):
    return {key for key, rows in by_key.items() if any(row["adjudicated_valid"] for row in rows)}


def invalid_keys(by_key):
    return {
        key
        for key, rows in by_key.items()
        if rows and not any(row["adjudicated_valid"] or row["adjudicated_context"] for row in rows)
    }


def contextual_keys(by_key):
    return {key for key, rows in by_key.items() if any(row["adjudicated_context"] for row in rows)}


def valid_rows_for_keys(*groups, keys):
    rows = []
    key_set = set(keys)
    for group in groups:
        for key in key_set:
            rows.extend(row for row in group.get(key, []) if row["adjudicated_valid"])
    return rows


def empty_concept_stats():
    return {
        "concepts": set(),
        "labels_by_concept": defaultdict(set),
        "terms_by_concept": defaultdict(Counter),
        "statuses_by_concept": defaultdict(set),
        "snomed_by_concept": defaultdict(bool),
    }


def add_concept_stat(stats, source, row):
    concept_type = row["concept_type"]
    if concept_type not in base.KEEP_TYPES:
        return
    key = row["alignment_key"]
    entry = stats[concept_type][source]
    entry["concepts"].add(key)
    entry["labels_by_concept"][key].add(row["set_id"])
    if row.get("term"):
        entry["terms_by_concept"][key][row["term"]] += 1
    if row.get("adjudication_status"):
        entry["statuses_by_concept"][key].add(row["adjudication_status"])
    if (
        (row.get("target_vocab") or "").strip().upper() == "SNOMEDCT_US"
        and (row.get("mapping_status") or "").strip().lower() == "mapped"
        and (row.get("target_code") or "").strip()
    ):
        entry["snomed_by_concept"][key] = True


def build_concept_coverage(david_rows, chandra_rows):
    stats = defaultdict(lambda: {"David": empty_concept_stats(), "Chandra": empty_concept_stats()})
    for row in david_rows:
        add_concept_stat(stats, "David", row)
    for row in chandra_rows:
        add_concept_stat(stats, "Chandra", row)
    return [
        {
            "concept_type": concept_type,
            "label": title_for_type(concept_type),
            "David": stats[concept_type]["David"],
            "Chandra": stats[concept_type]["Chandra"],
        }
        for concept_type in base.TYPE_ORDER
    ]


def label_record(set_id, label, david_rows, chandra_rows, concept_type):
    david_type_rows = [row for row in david_rows if row["concept_type"] == concept_type]
    chandra_type_rows = [row for row in chandra_rows if row["concept_type"] == concept_type]
    david_by_key = group_by_key(david_type_rows)
    chandra_by_key = group_by_key(chandra_type_rows)
    david_keys = set(david_by_key)
    chandra_keys = set(chandra_by_key)
    david_valid_keys = valid_keys(david_by_key)
    chandra_valid_keys = valid_keys(chandra_by_key)
    david_contextual_keys = sorted(contextual_keys(david_by_key))
    chandra_contextual_keys = sorted(contextual_keys(chandra_by_key))
    gold_keys = sorted(david_valid_keys | chandra_valid_keys)
    shared_valid_keys = sorted(david_valid_keys & chandra_valid_keys)
    david_false_positive_keys = sorted(invalid_keys(david_by_key))
    chandra_false_positive_keys = sorted(invalid_keys(chandra_by_key))
    david_false_negative_keys = sorted(set(gold_keys) - david_valid_keys)
    chandra_false_negative_keys = sorted(set(gold_keys) - chandra_valid_keys)

    return {
        "set_id": set_id,
        "ingredient": label.get("ingredient_name", ""),
        "title": label.get("title", ""),
        "concept_type": concept_type,
        "section": title_for_type(concept_type),
        "david_rows": len(david_type_rows),
        "chandra_rows": len(chandra_type_rows),
        "adjudicated_label_concepts": len(gold_keys),
        "shared_valid_label_concepts": len(shared_valid_keys),
        "david_extracted_label_concepts": len(david_keys),
        "david_valid_label_concepts": len(david_valid_keys),
        "david_contextual_components": len(david_contextual_keys),
        "david_false_positives": len(david_false_positive_keys),
        "david_false_negatives": len(david_false_negative_keys),
        "chandra_extracted_label_concepts": len(chandra_keys),
        "chandra_valid_label_concepts": len(chandra_valid_keys),
        "chandra_contextual_components": len(chandra_contextual_keys),
        "chandra_false_positives": len(chandra_false_positive_keys),
        "chandra_false_negatives": len(chandra_false_negative_keys),
        "gold_keys": gold_keys,
        "shared_valid_keys": shared_valid_keys,
        "david_contextual_keys": david_contextual_keys,
        "chandra_contextual_keys": chandra_contextual_keys,
        "david_false_positive_keys": david_false_positive_keys,
        "david_false_negative_keys": david_false_negative_keys,
        "chandra_false_positive_keys": chandra_false_positive_keys,
        "chandra_false_negative_keys": chandra_false_negative_keys,
        "david_by_key": david_by_key,
        "chandra_by_key": chandra_by_key,
    }


def aggregate_records(records, concept_type=None):
    filtered = [record for record in records if concept_type is None or record["concept_type"] == concept_type]
    total = {
        "section": "Total" if concept_type is None else title_for_type(concept_type),
        "david_rows": 0,
        "chandra_rows": 0,
        "adjudicated_label_concepts": 0,
        "shared_valid_label_concepts": 0,
        "david_extracted_label_concepts": 0,
        "david_valid_label_concepts": 0,
        "david_contextual_components": 0,
        "david_false_positives": 0,
        "david_false_negatives": 0,
        "chandra_extracted_label_concepts": 0,
        "chandra_valid_label_concepts": 0,
        "chandra_contextual_components": 0,
        "chandra_false_positives": 0,
        "chandra_false_negatives": 0,
    }
    for record in filtered:
        for key in (
            "david_rows",
            "chandra_rows",
            "adjudicated_label_concepts",
            "shared_valid_label_concepts",
            "david_extracted_label_concepts",
            "david_valid_label_concepts",
            "david_contextual_components",
            "david_false_positives",
            "david_false_negatives",
            "chandra_extracted_label_concepts",
            "chandra_valid_label_concepts",
            "chandra_contextual_components",
            "chandra_false_positives",
            "chandra_false_negatives",
        ):
            total[key] += record[key]
    return total


def metric_row_cells(record):
    return [
        record["section"],
        record["adjudicated_label_concepts"],
        record["shared_valid_label_concepts"],
        record["david_extracted_label_concepts"],
        record["david_valid_label_concepts"],
        record["david_contextual_components"],
        record["david_false_positives"],
        record["david_false_negatives"],
        record["chandra_extracted_label_concepts"],
        record["chandra_valid_label_concepts"],
        record["chandra_contextual_components"],
        record["chandra_false_positives"],
        record["chandra_false_negatives"],
    ]


def render_metric_table(records, include_label=False):
    label_heads = "<th>Ingredient</th><th>Label</th>" if include_label else ""
    out = [
        '<table class="metrics">',
        "<thead><tr>",
        label_heads,
        "<th>Section</th><th>Adjudicated label concepts</th><th>Shared valid label concepts</th>"
        "<th>David extracted label concepts</th><th>David valid label concepts</th>"
        "<th>David contextual components</th>"
        "<th>David false positives</th><th>David false negatives</th>"
        "<th>Chandra extracted label concepts</th><th>Chandra valid label concepts</th>"
        "<th>Chandra contextual components</th>"
        "<th>Chandra false positives</th><th>Chandra false negatives</th>",
        "</tr></thead><tbody>",
    ]
    for record in records:
        out.append("<tr>")
        if include_label:
            out.append(f"<td>{base.escape(record['ingredient'])}</td>")
            out.append(f"<td>{base.escape(record['title'])}</td>")
        for index, value in enumerate(metric_row_cells(record)):
            klass = " class=\"gap\"" if index in (6, 7, 11, 12) and value else ""
            out.append(f"<td{klass}>{base.escape(value)}</td>")
        out.append("</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def rows_for_keys(record, source, keys):
    grouped = record["chandra_by_key"] if source == "Chandra" else record["david_by_key"]
    rows = []
    for key in keys:
        rows.extend(grouped[key])
    return rows


def error_details(records, source, key_field, use_source_rows):
    details = {}
    for record in records:
        for key in record[key_field]:
            if use_source_rows:
                rows = rows_for_keys(record, source, [key])
            else:
                rows = valid_rows_for_keys(record["david_by_key"], record["chandra_by_key"], keys=[key])
            detail = details.setdefault(
                (record["concept_type"], key),
                {
                    "concept_type": record["concept_type"],
                    "section": record["section"],
                    "concept": key,
                    "labels": set(),
                    "label_instances": 0,
                    "source_rows": 0,
                    "terms": Counter(),
                    "reasons": Counter(),
                    "examples": [],
                    "seen_examples": set(),
                },
            )
            detail["labels"].add(compact_label(record))
            detail["label_instances"] += 1
            detail["source_rows"] += len(rows)
            for row in rows:
                if row.get("term"):
                    detail["terms"][row["term"]] += 1
                if row.get("adjudication_reason"):
                    detail["reasons"][row["adjudication_reason"]] += 1
                evidence = row.get("evidence") or {}
                example_key = (compact_label(record), evidence.get("section", ""), evidence.get("text", ""))
                if evidence and len(detail["examples"]) < 2 and example_key not in detail["seen_examples"]:
                    detail["seen_examples"].add(example_key)
                    detail["examples"].append(
                        (
                            compact_label(record),
                            row.get("adjudication_reason", ""),
                            evidence.get("section", ""),
                            evidence.get("text", ""),
                        )
                    )
    for detail in details.values():
        detail.pop("seen_examples", None)
    return sorted(
        details.values(),
        key=lambda detail: (
            base.TYPE_ORDER.index(detail["concept_type"]),
            -len(detail["labels"]),
            -detail["label_instances"],
            detail["concept"],
        ),
    )


def render_error_table(details, title, empty_text):
    out = [f"<h2>{base.escape(title)}</h2>"]
    if not details:
        out.append(f'<p class="muted">{base.escape(empty_text)}</p>')
        return "".join(out)
    out.append(
        '<table class="details"><thead><tr>'
        "<th>Section</th><th>Aligned concept</th><th>Label instances</th><th>Labels</th><th>Terms</th><th>Adjudication and evidence</th>"
        "</tr></thead><tbody>"
    )
    for detail in details:
        labels = sorted(detail["labels"])
        terms = ", ".join(term for term, _ in detail["terms"].most_common(8))
        reasons = "; ".join(reason for reason, _ in detail["reasons"].most_common(3))
        examples = []
        for label, reason, section, text in detail["examples"]:
            examples.append(
                '<div class="example">'
                f'<strong>{base.escape(label)}</strong>'
                f'<em>{base.escape(reason)}</em>'
                f'<span>{base.escape(section)}</span>'
                f'<p>{base.escape(text)}</p>'
                "</div>"
            )
        out.append(
            "<tr>"
            f"<td>{base.escape(detail['section'])}</td>"
            f"<td>{base.escape(base.display_key(detail['concept']))}</td>"
            f"<td>{detail['label_instances']}</td>"
            f"<td>{len(labels)}<br><span>{base.escape('; '.join(labels[:4]))}{' ...' if len(labels) > 4 else ''}</span></td>"
            f"<td>{base.escape(terms)}</td>"
            f"<td><span>{base.escape(reasons)}</span>{''.join(examples)}</td>"
            "</tr>"
        )
    out.append("</tbody></table>")
    return "".join(out)


def concept_status_label(statuses):
    if "false_positive" in statuses:
        return "false positive"
    if "valid_context" in statuses:
        return "context"
    return "valid"


def concept_classification_counts(stats):
    counts = Counter()
    counts["detected"] = len(stats["concepts"])
    for concept in stats["concepts"]:
        status = concept_status_label(stats["statuses_by_concept"][concept])
        counts[status] += 1
    return counts


def concept_classifications(concept_type):
    classifications = [
        ("detected", "Detected concepts"),
        ("valid", "Valid primary concepts"),
    ]
    if concept_type in ("boxed_warning", "all_sections"):
        classifications.append(("context", "Valid contextual components"))
    classifications.append(("false positive", "False positive concepts"))
    return classifications


def combine_concept_coverage(concept_coverage):
    combined = {"David": empty_concept_stats(), "Chandra": empty_concept_stats()}
    for row in concept_coverage:
        for source in ("David", "Chandra"):
            source_stats = row[source]
            combined_stats = combined[source]
            for concept in source_stats["concepts"]:
                combined_stats["concepts"].add(concept)
                combined_stats["labels_by_concept"][concept].update(source_stats["labels_by_concept"][concept])
                combined_stats["terms_by_concept"][concept].update(source_stats["terms_by_concept"][concept])
                combined_stats["statuses_by_concept"][concept].update(source_stats["statuses_by_concept"][concept])
                if source_stats["snomed_by_concept"][concept]:
                    combined_stats["snomed_by_concept"][concept] = True
    return {
        "concept_type": "all_sections",
        "label": "Total concepts across sections",
        "David": combined["David"],
        "Chandra": combined["Chandra"],
    }


MAPPING_ASSESSMENT = {
    "David": {
        "acceptable": {
            "anxiety",
            "cardiovascular risk reduction / mace endpoints",
            "chronic weight management",
            "colorectal neoplasms",
            "feeling jittery",
            "fractures",
            "gallbladder disease / cholelithiasis / cholecystitis",
            "immunogenicity",
            "injection site reaction",
            "kidney injury / renal failure",
            "overweight with weight-related comorbidity",
            "pancreatitis",
            "risk of thyroid c-cell tumors",
        },
    },
    "Chandra": {
        "acceptable": {
            "animal-study tumor detail",
            "cardiovascular risk reduction / mace endpoints",
            "end-stage kidney disease",
            "kidney injury / renal failure",
            "men2 contraindication context",
            "nash / mash / liver fibrosis",
            "overweight with weight-related comorbidity",
            "risk of thyroid c-cell tumors",
            "symptoms/signs mentioned in warning",
            "thrombocytopenia",
        },
        "unmapped": {
            "calcitonin monitoring mention",
            "gastrointestinal adverse reactions",
        },
    },
}


def assessed_mapping_quality(source, stats, concept):
    status = concept_status_label(stats["statuses_by_concept"][concept])
    if status == "false positive":
        return "false positive"
    assessment = MAPPING_ASSESSMENT.get(source, {})
    if concept in assessment.get("unmapped", set()):
        return "unmapped"
    if concept in assessment.get("acceptable", set()):
        return "acceptable"
    if not stats["snomed_by_concept"][concept]:
        return "unmapped"
    return "exact"


def assessed_mapping_counts(source, stats, include_false_positives):
    counts = Counter()
    for concept in stats["concepts"]:
        quality = assessed_mapping_quality(source, stats, concept)
        if quality == "false positive" and not include_false_positives:
            continue
        counts[quality] += 1
    counts["denominator"] = sum(counts.values())
    return counts


def snomed_mapped_count(stats, concepts=None):
    concept_set = stats["concepts"] if concepts is None else set(concepts)
    return sum(1 for concept in concept_set if stats["snomed_by_concept"][concept])


def write_simplified_csv(labels, concept_coverage):
    total_row = combine_concept_coverage(concept_coverage)
    david_stats = total_row["David"]
    chandra_stats = total_row["Chandra"]
    david_counts = concept_classification_counts(david_stats)
    chandra_counts = concept_classification_counts(chandra_stats)
    david_concepts = set(david_stats["concepts"])
    chandra_concepts = set(chandra_stats["concepts"])
    david_valid = {
        concept
        for concept in david_concepts
        if concept_status_label(david_stats["statuses_by_concept"][concept]) == "valid"
    }
    chandra_valid = {
        concept
        for concept in chandra_concepts
        if concept_status_label(chandra_stats["statuses_by_concept"][concept]) == "valid"
    }
    david_valid_context_count = david_counts["valid"] + david_counts["context"]
    chandra_valid_context_count = chandra_counts["valid"] + chandra_counts["context"]
    david_all_assessment = assessed_mapping_counts("David", david_stats, include_false_positives=True)
    chandra_all_assessment = assessed_mapping_counts("Chandra", chandra_stats, include_false_positives=True)
    david_valid_assessment = assessed_mapping_counts("David", david_stats, include_false_positives=False)
    chandra_valid_assessment = assessed_mapping_counts("Chandra", chandra_stats, include_false_positives=False)
    overlap = david_concepts & chandra_concepts
    union = david_concepts | chandra_concepts
    valid_overlap = david_valid & chandra_valid
    valid_union = david_valid | chandra_valid

    rows = []

    def add(metric_group, metric, david_count="", david_percent="", chandra_count="", chandra_percent="", combined_count="", combined_percent="", notes=""):
        rows.append(
            {
                "metric_group": metric_group,
                "metric": metric,
                "david_count": david_count,
                "david_percent": david_percent,
                "chandra_count": chandra_count,
                "chandra_percent": chandra_percent,
                "combined_count": combined_count,
                "combined_percent": combined_percent,
                "notes": notes,
            }
        )

    add(
        "Scope",
        "Shared labels",
        len(labels),
        "",
        "",
        "",
        "",
        "",
        "All metrics use the labels present in both outputs and only black box warnings, contraindications, warnings and precautions, indications, and adverse reactions.",
    )
    add(
        "Total concepts",
        "Detected concepts",
        david_counts["detected"],
        "",
        chandra_counts["detected"],
        "",
        len(union),
        "",
        "Unique normalized concept keys; combined count is the David/Chandra union.",
    )
    add("Total concepts", "Valid primary concepts", david_counts["valid"], percentage(david_counts["valid"], david_counts["detected"]), chandra_counts["valid"], percentage(chandra_counts["valid"], chandra_counts["detected"]))
    add("Total concepts", "Valid contextual components", david_counts["context"], percentage(david_counts["context"], david_counts["detected"]), chandra_counts["context"], percentage(chandra_counts["context"], chandra_counts["detected"]), notes="Contextual components are only relevant to boxed warnings.")
    add("Total concepts", "False positive concepts", david_counts["false positive"], percentage(david_counts["false positive"], david_counts["detected"]), chandra_counts["false positive"], percentage(chandra_counts["false positive"], chandra_counts["detected"]))
    add("SNOMED mapping", "Mapped detected concepts", snomed_mapped_count(david_stats), percentage(snomed_mapped_count(david_stats), david_counts["detected"]), snomed_mapped_count(chandra_stats), percentage(snomed_mapped_count(chandra_stats), chandra_counts["detected"]))
    add("SNOMED mapping", "Mapped valid primary concepts", snomed_mapped_count(david_stats, david_valid), percentage(snomed_mapped_count(david_stats, david_valid), len(david_valid)), snomed_mapped_count(chandra_stats, chandra_valid), percentage(snomed_mapped_count(chandra_stats, chandra_valid), len(chandra_valid)))
    add("Manual mapping assessment", "Exact valid/contextual mappings", david_valid_assessment["exact"], percentage(david_valid_assessment["exact"], david_valid_context_count), chandra_valid_assessment["exact"], percentage(chandra_valid_assessment["exact"], chandra_valid_context_count), notes="Manual semantic assessment; false positives excluded.")
    add("Manual mapping assessment", "Acceptable but not exact valid/contextual mappings", david_valid_assessment["acceptable"], percentage(david_valid_assessment["acceptable"], david_valid_context_count), chandra_valid_assessment["acceptable"], percentage(chandra_valid_assessment["acceptable"], chandra_valid_context_count), notes="Usable but broader, narrower, grouped, or partial.")
    add("Manual mapping assessment", "Unmapped valid/contextual concepts", david_valid_assessment["unmapped"], percentage(david_valid_assessment["unmapped"], david_valid_context_count), chandra_valid_assessment["unmapped"], percentage(chandra_valid_assessment["unmapped"], chandra_valid_context_count))
    add("Manual mapping assessment", "Usable valid/contextual mappings", david_valid_assessment["exact"] + david_valid_assessment["acceptable"], percentage(david_valid_assessment["exact"] + david_valid_assessment["acceptable"], david_valid_context_count), chandra_valid_assessment["exact"] + chandra_valid_assessment["acceptable"], percentage(chandra_valid_assessment["exact"] + chandra_valid_assessment["acceptable"], chandra_valid_context_count), notes="Exact plus acceptable mappings.")
    add("Manual mapping assessment", "Exact all detected mappings", david_all_assessment["exact"], percentage(david_all_assessment["exact"], david_counts["detected"]), chandra_all_assessment["exact"], percentage(chandra_all_assessment["exact"], chandra_counts["detected"]))
    add("Manual mapping assessment", "Acceptable but not exact all detected mappings", david_all_assessment["acceptable"], percentage(david_all_assessment["acceptable"], david_counts["detected"]), chandra_all_assessment["acceptable"], percentage(chandra_all_assessment["acceptable"], chandra_counts["detected"]))
    add("Manual mapping assessment", "Unmapped all detected concepts", david_all_assessment["unmapped"], percentage(david_all_assessment["unmapped"], david_counts["detected"]), chandra_all_assessment["unmapped"], percentage(chandra_all_assessment["unmapped"], chandra_counts["detected"]))
    add("Manual mapping assessment", "False positive all detected concepts", david_all_assessment["false positive"], percentage(david_all_assessment["false positive"], david_counts["detected"]), chandra_all_assessment["false positive"], percentage(chandra_all_assessment["false positive"], chandra_counts["detected"]))
    add(
        "Overlap",
        "Detected concept overlap",
        len(overlap),
        percentage(len(overlap), david_counts["detected"]),
        len(overlap),
        percentage(len(overlap), chandra_counts["detected"]),
        len(union),
        percentage(len(overlap), len(union)),
        "David/Chandra intersection over each source count; combined count is the union.",
    )
    add(
        "Overlap",
        "Valid primary concept overlap",
        len(valid_overlap),
        percentage(len(valid_overlap), len(david_valid)),
        len(valid_overlap),
        percentage(len(valid_overlap), len(chandra_valid)),
        len(valid_union),
        percentage(len(valid_overlap), len(valid_union)),
        "Both sources detected the concept and both were adjudicated valid primary.",
    )
    add("Overlap", "Overlapping detected concept names", "", "", "", "", "", "", " | ".join(base.display_key(concept) for concept in sorted(overlap)))
    add("Overlap", "Overlapping valid primary concept names", "", "", "", "", "", "", " | ".join(base.display_key(concept) for concept in sorted(valid_overlap)))

    OUT_SIMPLE_CSV.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "metric_group",
        "metric",
        "david_count",
        "david_percent",
        "chandra_count",
        "chandra_percent",
        "combined_count",
        "combined_percent",
        "notes",
    ]
    with OUT_SIMPLE_CSV.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def render_concept_coverage_table(concept_coverage):
    out = [
        "<h2>Detected Concept Classifications by Source</h2>",
        '<div class="section-card-grid">',
    ]
    for row in concept_coverage:
        classifications = concept_classifications(row["concept_type"])
        david_counts = concept_classification_counts(row["David"])
        chandra_counts = concept_classification_counts(row["Chandra"])
        out.append(
            '<section class="section-card">'
            f"<h3>{base.escape(row['label'])}</h3>"
            '<div class="source-subcards">'
        )
        for source, counts in (("David", david_counts), ("Chandra", chandra_counts)):
            items = []
            for key, label in classifications:
                klass = ' class="flag"' if key == "false positive" and counts[key] else ""
                items.append(f"<li>{base.escape(label)}: <strong{klass}>{counts[key]}</strong></li>")
            out.append(
                '<div class="source-tile">'
                f"<h4>{source}</h4>"
                f"<ul>{''.join(items)}</ul>"
                "</div>"
            )
        out.append("</div></section>")
    out.append("</div>")
    return "".join(out)


def email_count_list(concept_type, counts):
    items = []
    for key, label in concept_classifications(concept_type):
        value = counts[key]
        value_style = "color:#9f1239;" if key == "false positive" and value else "color:#18181b;"
        items.append(
            '<li style="margin:0 0 7px 0; padding:0; color:#3f3f46; font-size:14px; line-height:1.35;">'
            f"{base.escape(label)}: "
            f'<strong style="font-size:15px; font-weight:700; {value_style}">{value}</strong>'
            "</li>"
        )
    return "".join(items)


def email_source_card(source, concept_type, counts, accent_color):
    return (
        '<td valign="top" width="50%" style="padding:0 5px;">'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
        'style="border-collapse:separate; border-spacing:0; background:#ffffff; border:1px solid #e6dfd3; border-radius:6px;">'
        "<tr>"
        '<td style="padding:9px 11px; background:#faf7f0; border-bottom:1px solid #ece4d8;">'
        f'<div style="font-family:Aptos, Arial, sans-serif; font-size:14px; line-height:1.2; font-weight:700; color:{accent_color};">{source}</div>'
        "</td>"
        "</tr>"
        "<tr>"
        '<td style="padding:10px 12px;">'
        '<ul style="margin:0 0 0 18px; padding:0; font-family:Aptos, Arial, sans-serif;">'
        f"{email_count_list(concept_type, counts)}"
        "</ul>"
        "</td>"
        "</tr>"
        "</table>"
        "</td>"
    )


def email_section_card(row):
    david_counts = concept_classification_counts(row["David"])
    chandra_counts = concept_classification_counts(row["Chandra"])
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="700" '
        'style="border-collapse:separate; border-spacing:0; width:700px; max-width:700px; background:#fffdf9; '
        'border:1px solid #d9d4ca; border-radius:7px; margin:0 0 12px 0;">'
        "<tr>"
        '<td style="padding:10px 12px; background:#fff8ec; border-bottom:1px solid #d9d4ca;">'
        f'<div style="font-family:Aptos, Arial, sans-serif; font-size:17px; line-height:1.25; font-weight:700; color:#18181b;">{base.escape(row["label"])}</div>'
        "</td>"
        "</tr>"
        "<tr>"
        '<td style="padding:10px 7px;">'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="border-collapse:collapse;">'
        "<tr>"
        f'{email_source_card("David", row["concept_type"], david_counts, "#0f766e")}'
        f'{email_source_card("Chandra", row["concept_type"], chandra_counts, "#b45309")}'
        "</tr>"
        "</table>"
        "</td>"
        "</tr>"
        "</table>"
    )


def build_email_html(labels, concept_coverage):
    out = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>GLP-1 Label Comparison Email Copy View</title>",
        "</head>",
        '<body style="margin:0; padding:24px; background:#f5f0e8; color:#18181b; font-family:Aptos, Arial, sans-serif;">',
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="700" '
        'style="border-collapse:separate; border-spacing:0; width:700px; max-width:700px; background:#ffffff; '
        'border:1px solid #d9d4ca; border-radius:7px; margin:0 0 12px 0;">',
        "<tr>",
        '<td style="padding:14px 16px;">',
        '<div style="font-family:Aptos, Arial, sans-serif; font-size:21px; line-height:1.25; font-weight:700; color:#18181b; margin:0 0 5px 0;">GLP-1 Label Concept Comparison</div>',
        f'<div style="font-family:Aptos, Arial, sans-serif; font-size:13px; line-height:1.4; color:#62646b;">DailyMed evidence across {len(labels)} shared labels. Counts are normalized detected concepts; David and Chandra are evaluated independently.</div>',
        "</td>",
        "</tr>",
        "</table>",
    ]
    out.extend(email_section_card(row) for row in concept_coverage)
    out.extend(["</body>", "</html>", ""])
    OUT_EMAIL_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUT_EMAIL_HTML.write_text("\n".join(out), encoding="utf-8")


def build_total_concepts_email_html(labels, concept_coverage):
    total_row = combine_concept_coverage(concept_coverage)
    out = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>GLP-1 Total Concepts Email Copy View</title>",
        "</head>",
        '<body style="margin:0; padding:24px; background:#f5f0e8; color:#18181b; font-family:Aptos, Arial, sans-serif;">',
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="700" '
        'style="border-collapse:separate; border-spacing:0; width:700px; max-width:700px; background:#ffffff; '
        'border:1px solid #d9d4ca; border-radius:7px; margin:0 0 12px 0;">',
        "<tr>",
        '<td style="padding:14px 16px;">',
        '<div style="font-family:Aptos, Arial, sans-serif; font-size:21px; line-height:1.25; font-weight:700; color:#18181b; margin:0 0 5px 0;">GLP-1 Total Concept Comparison</div>',
        f'<div style="font-family:Aptos, Arial, sans-serif; font-size:13px; line-height:1.4; color:#62646b;">DailyMed evidence across {len(labels)} shared labels. Counts collapse black box warnings, contraindications, warnings and precautions, indications, and adverse reactions into one concept set.</div>',
        "</td>",
        "</tr>",
        "</table>",
        email_section_card(total_row),
        "</body>",
        "</html>",
        "",
    ]
    OUT_TOTAL_EMAIL_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUT_TOTAL_EMAIL_HTML.write_text("\n".join(out), encoding="utf-8")


def render_label_gap_details(records):
    by_label = defaultdict(list)
    for record in records:
        if (
            record["david_contextual_components"]
            or record["david_false_positives"]
            or record["david_false_negatives"]
            or record["chandra_contextual_components"]
            or record["chandra_false_positives"]
            or record["chandra_false_negatives"]
        ):
            by_label[(record["ingredient"], record["title"], record["set_id"])].append(record)
    out = ["<h2>Per-label gap detail</h2>"]
    for (ingredient, title, set_id), label_records in sorted(by_label.items()):
        out.append("<details class=\"label-detail\">")
        out.append(
            "<summary>"
            f"<span>{base.escape(ingredient)}</span>"
            f"<strong>{base.escape(title)}</strong>"
            f"<code>{base.escape(set_id)}</code>"
            "</summary>"
        )
        out.append(
            '<table class="details compact"><thead><tr><th>Section</th>'
            "<th>David contextual components</th>"
            "<th>David false positives</th><th>David false negatives</th>"
            "<th>Chandra contextual components</th>"
            "<th>Chandra false positives</th><th>Chandra false negatives</th>"
            "</tr></thead><tbody>"
        )
        for record in sorted(label_records, key=lambda value: base.TYPE_ORDER.index(value["concept_type"])):
            out.append(
                "<tr>"
                f"<td>{base.escape(record['section'])}</td>"
                f"<td>{base.escape('; '.join(base.display_key(key) for key in record['david_contextual_keys']) or 'none')}</td>"
                f"<td>{base.escape('; '.join(base.display_key(key) for key in record['david_false_positive_keys']) or 'none')}</td>"
                f"<td>{base.escape('; '.join(base.display_key(key) for key in record['david_false_negative_keys']) or 'none')}</td>"
                f"<td>{base.escape('; '.join(base.display_key(key) for key in record['chandra_contextual_keys']) or 'none')}</td>"
                f"<td>{base.escape('; '.join(base.display_key(key) for key in record['chandra_false_positive_keys']) or 'none')}</td>"
                f"<td>{base.escape('; '.join(base.display_key(key) for key in record['chandra_false_negative_keys']) or 'none')}</td>"
                "</tr>"
            )
        out.append("</tbody></table></details>")
    return "".join(out)


def render_adjudication_rules():
    return (
        "<h2>Adjudication Rules</h2>"
        '<div class="rules">'
        "<p>A false positive is an extracted concept that is not valid for the requested label section/type. "
        "A false negative is a valid concept found by at least one output that the evaluated source did not extract.</p>"
        "<p>For boxed warnings, the counted clinical concept is the primary thyroid C-cell tumor risk. "
        "Contraindication context, monitoring statements, patient warning signs, and animal-study evidence are reported as contextual components rather than false positives. "
        "Drug and product names are still treated as false positives.</p>"
        "<p>For contraindications and warnings and precautions, clinical conditions, safety risks, high-risk histories, serious reactions, and warning symptom context are counted. "
        "Drug/product-only mentions, isolated action fragments, device/unit fragments, and standalone concomitant-drug context are treated as false positives.</p>"
        "<p>For indications, negated limitation statements are false positives. Endpoint fragments such as death are folded into the broader cardiovascular risk reduction concept.</p>"
        "<p>For adverse reactions, section 6 reactions, reaction groups, postmarketing events, and serious-reaction cross-references are counted. "
        "Patient population mentions are not counted as reactions, and thyroid C-cell tumor risk is kept under boxed warnings rather than adverse reactions.</p>"
        "</div>"
    )


def page_style():
    return """
:root { --ink:#18181b; --muted:#62646b; --line:#d9d4ca; --paper:#fffdf9; --bg:#f5f0e8; --head:#fff8ec; --david:#0f766e; --chandra:#b45309; --gap:#9f1239; }
* { box-sizing:border-box; }
body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; color:var(--ink); background:var(--bg); }
header { padding:26px 28px 18px; border-bottom:1px solid var(--line); background:#fffaf0; }
main { max-width:1500px; margin:0 auto; padding:20px 22px 56px; }
h1 { margin:0 0 8px; font-size:24px; letter-spacing:0; }
h2 { margin:28px 0 10px; font-size:19px; letter-spacing:0; }
p { margin:.35rem 0; color:var(--muted); line-height:1.45; }
.summary-grid { display:grid; grid-template-columns:repeat(4,minmax(150px,1fr)); gap:10px; margin-top:16px; }
.summary-grid div { background:var(--paper); border:1px solid var(--line); border-radius:6px; padding:10px 12px; }
.summary-grid span { display:block; font-size:12px; color:var(--muted); }
.summary-grid b { font-size:22px; }
.note { max-width:960px; }
.rules { max-width:1100px; background:var(--paper); border:1px solid var(--line); border-radius:7px; padding:10px 12px; margin-bottom:18px; }
.rules p { margin:.25rem 0; }
table { width:100%; border-collapse:separate; border-spacing:0; background:white; border:1px solid var(--line); border-radius:7px; overflow:hidden; }
th,td { text-align:left; vertical-align:top; border-bottom:1px solid #ece4d8; padding:8px 9px; font-size:13px; }
tr:last-child td, tr:last-child th { border-bottom:0; }
thead th { background:#efe6d5; color:#52525b; font-size:12px; text-transform:uppercase; letter-spacing:.03em; }
.metrics td:nth-child(n+2), .metrics th:nth-child(n+2) { text-align:right; }
.metrics td:first-child, .metrics th:first-child { text-align:left; }
.metrics .gap { color:var(--gap); font-weight:700; }
.metrics + .metrics { margin-top:14px; }
.section-card-grid { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:12px; margin-bottom:18px; }
.section-card { background:var(--paper); border:1px solid var(--line); border-radius:7px; overflow:hidden; }
.section-card h3 { margin:0; padding:10px 12px; background:var(--head); border-bottom:1px solid var(--line); font-size:16px; }
.source-subcards { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; padding:10px; }
.source-tile { border:1px solid #e6dfd3; border-radius:6px; background:white; overflow:hidden; }
.source-tile h4 { margin:0; padding:8px 9px; background:#faf7f0; border-bottom:1px solid #ece4d8; font-size:13px; }
.source-tile ul { margin:0; padding:8px 10px 8px 24px; }
.source-tile li { padding:3px 0; font-size:13px; color:#3f3f46; }
.source-tile li strong { font-size:14px; font-variant-numeric:tabular-nums; }
.source-tile .flag { color:var(--gap); }
.details span, .muted { color:var(--muted); }
.empty { color:var(--muted); }
.details .example + .example { margin-top:8px; padding-top:8px; border-top:1px solid #eee; }
.details .example strong { display:block; }
.details .example em { display:block; color:#3f3f46; font-style:normal; margin-top:2px; }
.details .example span { display:block; font-size:12px; margin-top:2px; }
.details .example p { color:#3f3f46; margin:3px 0 0; font-size:12px; }
.compact td { width:14.285%; }
.label-detail { margin:10px 0; border:1px solid var(--line); border-radius:7px; background:var(--paper); overflow:hidden; }
.label-detail summary { cursor:pointer; display:grid; grid-template-columns:140px 1fr auto; gap:10px; padding:10px 12px; background:var(--head); align-items:baseline; }
.label-detail summary span { color:var(--david); font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-weight:700; }
.label-detail summary code { color:var(--muted); font-size:12px; }
.label-detail table { border:0; border-top:1px solid var(--line); border-radius:0; }
a { color:var(--david); }
@media (max-width:900px) {
  .summary-grid,.section-card-grid { grid-template-columns:1fr; }
  .label-detail summary { grid-template-columns:1fr; }
  table, thead, tbody, tr, th, td { display:block; width:100%; }
  thead { display:none; }
  td, th { text-align:left !important; }
}
"""


def write_csv(records):
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "set_id",
        "ingredient",
        "title",
        "concept_type",
        "section",
        "david_rows",
        "chandra_rows",
        "adjudicated_label_concepts",
        "shared_valid_label_concepts",
        "david_extracted_label_concepts",
        "david_valid_label_concepts",
        "david_contextual_components",
        "david_false_positive_label_concepts",
        "david_false_negative_label_concepts",
        "chandra_extracted_label_concepts",
        "chandra_valid_label_concepts",
        "chandra_contextual_components",
        "chandra_false_positive_label_concepts",
        "chandra_false_negative_label_concepts",
        "david_contextual_component_concepts",
        "david_false_positive_concepts",
        "david_false_negative_concepts",
        "chandra_contextual_component_concepts",
        "chandra_false_positive_concepts",
        "chandra_false_negative_concepts",
    ]
    with OUT_CSV.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for record in records:
            writer.writerow(
                {
                    "set_id": record["set_id"],
                    "ingredient": record["ingredient"],
                    "title": record["title"],
                    "concept_type": record["concept_type"],
                    "section": record["section"],
                    "david_rows": record["david_rows"],
                    "chandra_rows": record["chandra_rows"],
                    "adjudicated_label_concepts": record["adjudicated_label_concepts"],
                    "shared_valid_label_concepts": record["shared_valid_label_concepts"],
                    "david_extracted_label_concepts": record["david_extracted_label_concepts"],
                    "david_valid_label_concepts": record["david_valid_label_concepts"],
                    "david_contextual_components": record["david_contextual_components"],
                    "david_false_positive_label_concepts": record["david_false_positives"],
                    "david_false_negative_label_concepts": record["david_false_negatives"],
                    "chandra_extracted_label_concepts": record["chandra_extracted_label_concepts"],
                    "chandra_valid_label_concepts": record["chandra_valid_label_concepts"],
                    "chandra_contextual_components": record["chandra_contextual_components"],
                    "chandra_false_positive_label_concepts": record["chandra_false_positives"],
                    "chandra_false_negative_label_concepts": record["chandra_false_negatives"],
                    "david_contextual_component_concepts": " | ".join(base.display_key(key) for key in record["david_contextual_keys"]),
                    "david_false_positive_concepts": " | ".join(base.display_key(key) for key in record["david_false_positive_keys"]),
                    "david_false_negative_concepts": " | ".join(base.display_key(key) for key in record["david_false_negative_keys"]),
                    "chandra_contextual_component_concepts": " | ".join(base.display_key(key) for key in record["chandra_contextual_keys"]),
                    "chandra_false_positive_concepts": " | ".join(base.display_key(key) for key in record["chandra_false_positive_keys"]),
                    "chandra_false_negative_concepts": " | ".join(base.display_key(key) for key in record["chandra_false_negative_keys"]),
                }
            )


def build_records():
    reference_labels = base.load_reference_labels()
    david_rows_all = base.load_david_rows()
    chandra_rows_all = base.load_chandra_rows()

    common_set_ids = {row["set_id"] for row in david_rows_all} & {row["set_id"] for row in chandra_rows_all}
    david_rows = [row for row in david_rows_all if row["set_id"] in common_set_ids]
    chandra_rows = [row for row in chandra_rows_all if row["set_id"] in common_set_ids]

    sections_by_set_id = base.load_sections()
    base.add_evidence(david_rows, sections_by_set_id)
    base.add_evidence(chandra_rows, sections_by_set_id)
    annotate_rows(david_rows)
    annotate_rows(chandra_rows)

    david_by_set = defaultdict(list)
    chandra_by_set = defaultdict(list)
    for row in david_rows:
        david_by_set[row["set_id"]].append(row)
    for row in chandra_rows:
        chandra_by_set[row["set_id"]].append(row)

    labels = []
    for set_id in common_set_ids:
        label = reference_labels.get(set_id)
        if not label:
            first = next((row for row in chandra_by_set[set_id] if row.get("label_title")), {})
            label = {
                "ingredient_name": first.get("ingredient_name", ""),
                "title": first.get("label_title", ""),
                "drugs": set(),
                "product_rxcuis": set(first.get("product_rxcuis", [])),
            }
        labels.append((set_id, label))
    labels.sort(key=lambda item: (base.norm_text(item[1].get("ingredient_name")), base.norm_text(item[1].get("title")), item[0]))

    records = []
    for set_id, label in labels:
        for concept_type in base.TYPE_ORDER:
            records.append(label_record(set_id, label, david_by_set[set_id], chandra_by_set[set_id], concept_type))
    concept_coverage = build_concept_coverage(david_rows, chandra_rows)
    return labels, records, concept_coverage


def build_html(labels, records, concept_coverage):
    summary_records = [aggregate_records(records, concept_type) for concept_type in base.TYPE_ORDER]
    total = aggregate_records(records)
    david_contextual_details = error_details(records, "David", "david_contextual_keys", use_source_rows=True)
    david_false_positive_details = error_details(records, "David", "david_false_positive_keys", use_source_rows=True)
    david_false_negative_details = error_details(records, "David", "david_false_negative_keys", use_source_rows=False)
    chandra_contextual_details = error_details(records, "Chandra", "chandra_contextual_keys", use_source_rows=True)
    chandra_false_positive_details = error_details(records, "Chandra", "chandra_false_positive_keys", use_source_rows=True)
    chandra_false_negative_details = error_details(records, "Chandra", "chandra_false_negative_keys", use_source_rows=False)

    out = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>GLP-1 Label Comparison: False Positive and False Negative Counts</title>",
        "<style>",
        page_style(),
        "</style>",
        "</head>",
        "<body>",
        "<header>",
        "<h1>GLP-1 Label Comparison: False Positive and False Negative Counts</h1>",
        f'<p class="note">Adjudicated against DailyMed label evidence across {len(labels)} labels present in both outputs, covering black box warnings, contraindications, warnings and precautions, indications, and adverse reactions. David and Chandra are evaluated independently; neither source is treated as the reference.</p>',
        '<p class="note">The adjudicated concept set is the union of valid concepts found by either output. Concepts missed by both outputs cannot be counted from these files. Counts are per-label aligned-concept instances, so the same concept on 12 labels counts 12 times.</p>',
        '<p class="note"><a href="glp1_label_comparison_email_copy.html">Open the email-copy card view</a>, <a href="glp1_label_comparison_total_concepts_email_copy.html">open the total-concepts copy view</a>, or <a href="glp1_label_comparison_simplified_summary.csv">download the simplified CSV</a>.</p>',
        '<div class="summary-grid">',
        f"<div><span>David false positives</span><b>{total['david_false_positives']}</b></div>",
        f"<div><span>David false negatives</span><b>{total['david_false_negatives']}</b></div>",
        f"<div><span>Chandra false positives</span><b>{total['chandra_false_positives']}</b></div>",
        f"<div><span>Chandra false negatives</span><b>{total['chandra_false_negatives']}</b></div>",
        "</div>",
        "</header>",
        "<main>",
        render_adjudication_rules(),
        render_concept_coverage_table(concept_coverage),
        "<h2>Section Summary</h2>",
        render_metric_table(summary_records + [total]),
        "<h2>Per-label Summary</h2>",
        render_metric_table(records, include_label=True),
        render_error_table(david_contextual_details, "David Valid Contextual Components", "No David contextual components found."),
        render_error_table(david_false_positive_details, "David False Positive Concepts", "No David false positives found."),
        render_error_table(david_false_negative_details, "David False Negative Concepts", "No David false negatives found."),
        render_error_table(chandra_contextual_details, "Chandra Valid Contextual Components", "No Chandra contextual components found."),
        render_error_table(chandra_false_positive_details, "Chandra False Positive Concepts", "No Chandra false positives found."),
        render_error_table(chandra_false_negative_details, "Chandra False Negative Concepts", "No Chandra false negatives found."),
        render_label_gap_details(records),
        "</main>",
        "</body>",
        "</html>",
        "",
    ]
    OUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUT_HTML.write_text("\n".join(out), encoding="utf-8")


def build_report():
    labels, records, concept_coverage = build_records()
    write_csv(records)
    write_simplified_csv(labels, concept_coverage)
    build_html(labels, records, concept_coverage)
    build_email_html(labels, concept_coverage)
    build_total_concepts_email_html(labels, concept_coverage)
    total = aggregate_records(records)
    return labels, records, concept_coverage, total


def main():
    labels, records, concept_coverage, total = build_report()
    print(f"Wrote {OUT_HTML}")
    print(f"Wrote {OUT_CSV}")
    print(f"Wrote {OUT_SIMPLE_CSV}")
    print(f"Wrote {OUT_EMAIL_HTML}")
    print(f"Wrote {OUT_TOTAL_EMAIL_HTML}")
    print(f"labels: {len(labels)}")
    print(f"summary rows: {len(records)}")
    print(f"David false positives: {total['david_false_positives']}")
    print(f"David false negatives: {total['david_false_negatives']}")
    print(f"Chandra false positives: {total['chandra_false_positives']}")
    print(f"Chandra false negatives: {total['chandra_false_negatives']}")


if __name__ == "__main__":
    main()
