#!/usr/bin/env python3

import argparse
import csv
import html
import json
from collections import Counter, defaultdict
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from _paths import repo_path


SECTION_SPECS = [
    {
        "key": "boxed_warning",
        "label": "Boxed warning",
        "openfda_fields": ("boxed_warning", "boxed_warning_table"),
        "local_types": ("boxed_warning",),
        "is_core": True,
    },
    {
        "key": "indications",
        "label": "Indications and usage",
        "openfda_fields": ("indications_and_usage", "indications_and_usage_table"),
        "local_types": ("indication",),
        "is_core": True,
    },
    {
        "key": "contraindications",
        "label": "Contraindications",
        "openfda_fields": ("contraindications", "contraindications_table"),
        "local_types": ("contraindication",),
        "is_core": True,
    },
    {
        "key": "warnings",
        "label": "Warnings and precautions",
        "openfda_fields": (
            "warnings_and_cautions",
            "warnings_and_cautions_table",
            "warnings",
            "warnings_table",
            "precautions",
            "precautions_table",
        ),
        "local_types": ("warning", "warning_precaution"),
        "is_core": True,
    },
    {
        "key": "adverse_reactions",
        "label": "Adverse reactions",
        "openfda_fields": ("adverse_reactions", "adverse_reactions_table"),
        "local_types": ("adverse_reaction",),
        "is_core": True,
    },
    {
        "key": "drug_interactions",
        "label": "Drug interactions",
        "openfda_fields": (
            "drug_interactions",
            "drug_interactions_table",
            "drug_and_or_laboratory_test_interactions",
            "drug_and_or_laboratory_test_interactions_table",
        ),
        "local_types": ("drug_interaction", "drug_interaction_effect"),
        "is_core": True,
    },
    {
        "key": "use_in_specific_populations",
        "label": "Use in specific populations",
        "openfda_fields": (
            "use_in_specific_populations",
            "use_in_specific_populations_table",
            "pregnancy",
            "pregnancy_table",
            "pregnancy_or_breast_feeding",
            "pregnancy_or_breast_feeding_table",
            "geriatric_use",
            "geriatric_use_table",
            "pediatric_use",
            "pediatric_use_table",
            "lactation",
            "lactation_table",
            "nursing_mothers",
            "nursing_mothers_table",
        ),
        "local_types": ("use_in_specific_populations",),
        "is_core": True,
    },
    {
        "key": "overdosage",
        "label": "Overdosage",
        "openfda_fields": ("overdosage", "overdosage_table"),
        "local_types": ("overdosage_effect",),
        "is_core": False,
    },
    {
        "key": "clinical_pharmacology",
        "label": "Clinical pharmacology",
        "openfda_fields": (
            "clinical_pharmacology",
            "clinical_pharmacology_table",
            "mechanism_of_action",
            "mechanism_of_action_table",
            "pharmacodynamics",
            "pharmacodynamics_table",
            "pharmacokinetics",
            "pharmacokinetics_table",
        ),
        "local_types": ("clinical_pharmacology",),
        "is_core": True,
    },
    {
        "key": "patient_counseling",
        "label": "Patient counseling",
        "openfda_fields": (
            "information_for_patients",
            "information_for_patients_table",
            "patient_medication_information",
            "patient_medication_information_table",
            "spl_medguide",
            "spl_medguide_table",
        ),
        "local_types": ("patient_counseling",),
        "is_core": False,
    },
]

STATUS_LABELS = {
    "matched_yes": "present in both",
    "matched_no": "absent in both",
    "openfda_only": "openFDA only",
    "local_only": "local only",
    "no_openfda_record": "openFDA record missing",
    "error": "openFDA fetch error",
}

REFERENCE_ALIAS_PRIORITY = {
    "dailymed_title": 0,
    "generic_title": 1,
    "brand": 2,
    "combo_brand": 3,
    "manual_ingredient": 4,
}
EXCLUDED_SET_IDS = {
    "7b11f6ac-4c27-4748-9e65-22d4cf3adfb4",  # WEIGHT MANAGEMENT SAXENDA
}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Build third-party QA artifacts by comparing local DailyMed label extraction against openFDA label sections."
    )
    parser.add_argument(
        "--reference",
        type=Path,
        default=repo_path("data", "reference", "glp1_target_drugs.csv"),
        help="Reference CSV with DailyMed SetIDs.",
    )
    parser.add_argument(
        "--concepts",
        type=Path,
        default=repo_path("outputs", "cache", "dailymed_label_concepts.csv"),
        help="Unified local DailyMed concept CSV.",
    )
    parser.add_argument(
        "--out-csv",
        type=Path,
        default=repo_path("outputs", "reviews", "dailymed_openfda_label_qa.csv"),
        help="Output CSV path.",
    )
    parser.add_argument(
        "--out-html",
        type=Path,
        default=repo_path("outputs", "reports", "dailymed_openfda_label_qa.html"),
        help="Output HTML report path.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=20.0,
        help="Timeout in seconds for each openFDA request.",
    )
    parser.add_argument(
        "--api-base",
        default="https://api.fda.gov/drug/label.json",
        help="openFDA drug label endpoint base URL.",
    )
    return parser.parse_args()


def escape(value):
    return html.escape(str(value), quote=True)


def normalize_space(value):
    return " ".join((value or "").split())


def load_reference_labels(path: Path):
    by_set_id = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            set_id = normalize_space(row.get("SetID") or "")
            if not set_id:
                continue
            if set_id in EXCLUDED_SET_IDS:
                continue
            candidate = {
                "set_id": set_id,
                "ingredient_id": normalize_space(row.get("RxCUI") or ""),
                "ingredient_name": normalize_space(row.get("Ingredient") or ""),
                "alias_type": normalize_space(row.get("AliasType") or ""),
                "drug_name": normalize_space(row.get("Drug") or ""),
                "title": normalize_space(row.get("Title") or ""),
                "published_date": normalize_space(row.get("PublishedDate") or ""),
            }
            existing = by_set_id.get(set_id)
            if existing is None or reference_sort_key(candidate) < reference_sort_key(existing):
                by_set_id[set_id] = candidate
    return [by_set_id[key] for key in sorted(by_set_id)]


def reference_sort_key(entry):
    return (
        REFERENCE_ALIAS_PRIORITY.get(entry.get("alias_type") or "", 99),
        entry.get("title") or entry.get("drug_name") or "",
    )


def load_local_concept_index(path: Path):
    grouped = defaultdict(list)
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            set_id = normalize_space(row.get("set_id") or "")
            if not set_id:
                continue
            grouped[set_id].append(row)
    return grouped


def local_section_presence(rows):
    types = Counter()
    for row in rows:
        concept_type = normalize_space(row.get("concept_type") or "")
        if concept_type:
            types[concept_type] += 1
    presence = {}
    for spec in SECTION_SPECS:
        presence[spec["key"]] = any(types.get(concept_type, 0) > 0 for concept_type in spec["local_types"])
    return presence, types


def has_openfda_content(record, field_names):
    for field_name in field_names:
        value = record.get(field_name)
        if isinstance(value, list) and any(normalize_space(str(item)) for item in value):
            return True
        if isinstance(value, str) and normalize_space(value):
            return True
    return False


def extract_openfda_presence(record):
    return {spec["key"]: has_openfda_content(record, spec["openfda_fields"]) for spec in SECTION_SPECS}


def compare_section_presence(local_presence, openfda_presence, openfda_available=True, error_message=""):
    comparison = {}
    mismatch_count = 0
    core_mismatch_count = 0
    supplemental_mismatch_count = 0
    for spec in SECTION_SPECS:
        key = spec["key"]
        if error_message:
            status = "error"
        elif not openfda_available:
            status = "no_openfda_record"
        else:
            local_present = bool(local_presence.get(key))
            openfda_present = bool(openfda_presence.get(key))
            if local_present and openfda_present:
                status = "matched_yes"
            elif not local_present and not openfda_present:
                status = "matched_no"
            elif openfda_present:
                status = "openfda_only"
                mismatch_count += 1
                if spec["is_core"]:
                    core_mismatch_count += 1
                else:
                    supplemental_mismatch_count += 1
            else:
                status = "local_only"
                mismatch_count += 1
                if spec["is_core"]:
                    core_mismatch_count += 1
                else:
                    supplemental_mismatch_count += 1
        comparison[key] = status
    return comparison, mismatch_count, core_mismatch_count, supplemental_mismatch_count


def fetch_openfda_label(set_id, timeout, api_base):
    query = urlencode({"search": f'set_id:"{set_id}"', "limit": 1})
    url = f"{api_base}?{query}"
    request = Request(url, headers={"User-Agent": "faers-openfda-label-qa"})
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.load(response)
    except HTTPError as exc:
        if exc.code == 404:
            return None, ""
        return None, f"HTTP {exc.code}"
    except URLError as exc:
        return None, str(exc.reason or exc)
    except json.JSONDecodeError as exc:
        return None, f"JSON decode error: {exc}"
    results = payload.get("results") or []
    if not results:
        return None, ""
    return results[0], ""


def build_qa_rows(reference_entries, concept_index, timeout, api_base):
    rows = []
    for entry in reference_entries:
        set_id = entry["set_id"]
        local_rows = concept_index.get(set_id, [])
        local_presence, local_type_counts = local_section_presence(local_rows)
        openfda_record, error_message = fetch_openfda_label(set_id, timeout, api_base)
        openfda_available = openfda_record is not None and not error_message
        openfda_presence = extract_openfda_presence(openfda_record or {}) if openfda_available else {}
        comparison, mismatch_count, core_mismatch_count, supplemental_mismatch_count = compare_section_presence(
            local_presence,
            openfda_presence,
            openfda_available=openfda_available,
            error_message=error_message,
        )

        row = {
            "ingredient_id": entry["ingredient_id"],
            "ingredient_name": entry["ingredient_name"],
            "set_id": set_id,
            "label_title": entry["title"] or entry["drug_name"],
            "label_url": f"https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid={set_id}",
            "reference_published_date": entry["published_date"],
            "openfda_found": "yes" if openfda_available else "no",
            "openfda_error": error_message,
            "openfda_effective_time": normalize_space((openfda_record or {}).get("effective_time") or ""),
            "local_total_concepts": str(len(local_rows)),
            "local_concept_types": "|".join(
                f"{concept_type}:{count}" for concept_type, count in sorted(local_type_counts.items())
            ),
            "openfda_sections_present": "|".join(
                spec["label"] for spec in SECTION_SPECS if openfda_presence.get(spec["key"])
            ),
            "section_mismatch_count": str(mismatch_count),
            "core_section_mismatch_count": str(core_mismatch_count),
            "supplemental_section_mismatch_count": str(supplemental_mismatch_count),
        }

        if error_message:
            overall_status = "openfda_fetch_error"
        elif not openfda_available:
            overall_status = "openfda_record_missing"
        elif core_mismatch_count:
            overall_status = "core_section_mismatch"
        elif supplemental_mismatch_count:
            overall_status = "supplemental_only_mismatch"
        else:
            overall_status = "aligned"
        row["overall_status"] = overall_status

        for spec in SECTION_SPECS:
            key = spec["key"]
            row[f"{key}_status"] = comparison[key]
            row[f"{key}_local_present"] = "yes" if local_presence.get(key) else "no"
            row[f"{key}_openfda_present"] = "yes" if openfda_presence.get(key) else "no"

        rows.append(row)
    return rows


def render_summary_table(rows):
    status_counts = Counter(row["overall_status"] for row in rows)
    sections = [
        "<table>",
        "<thead><tr><th>Status</th><th>Label count</th></tr></thead>",
        "<tbody>",
    ]
    for status in (
        "aligned",
        "supplemental_only_mismatch",
        "core_section_mismatch",
        "openfda_record_missing",
        "openfda_fetch_error",
    ):
        sections.append(
            f"<tr><td><code>{escape(status)}</code></td><td>{status_counts.get(status, 0)}</td></tr>"
        )
    sections.extend(["</tbody>", "</table>"])
    return "\n".join(sections)


def render_mismatch_table(rows):
    mismatch_rows = [
        row
        for row in rows
        if row["overall_status"] in {
            "supplemental_only_mismatch",
            "core_section_mismatch",
            "openfda_record_missing",
            "openfda_fetch_error",
        }
    ]
    sections = [
        "<table>",
        (
            "<thead><tr><th>Ingredient</th><th>Label</th><th>Overall status</th><th>Mismatched sections</th>"
            "<th>Core mismatches</th><th>Supplemental mismatches</th><th>openFDA effective time</th><th>Error</th></tr></thead>"
        ),
        "<tbody>",
    ]
    for row in mismatch_rows:
        mismatched = [
            spec
            for spec in SECTION_SPECS
            if row[f"{spec['key']}_status"] in {"openfda_only", "local_only", "no_openfda_record", "error"}
        ]
        core_mismatched = [spec["label"] for spec in mismatched if spec["is_core"]]
        supplemental_mismatched = [spec["label"] for spec in mismatched if not spec["is_core"]]
        sections.append(
            "".join(
                [
                    "<tr>",
                    f"<td><code>{escape(row['ingredient_name'])}</code></td>",
                    f"<td><a href=\"{escape(row['label_url'])}\">{escape(row['label_title'])}</a></td>",
                    f"<td><code>{escape(row['overall_status'])}</code></td>",
                    f"<td>{escape(', '.join(spec['label'] for spec in mismatched) or 'None')}</td>",
                    f"<td>{escape(', '.join(core_mismatched) or 'None')}</td>",
                    f"<td>{escape(', '.join(supplemental_mismatched) or 'None')}</td>",
                    f"<td><code>{escape(row['openfda_effective_time'])}</code></td>",
                    f"<td>{escape(row['openfda_error'])}</td>",
                    "</tr>",
                ]
            )
        )
    if not mismatch_rows:
        sections.append("<tr><td colspan=\"8\">No mismatches found.</td></tr>")
    sections.extend(["</tbody>", "</table>"])
    return "\n".join(sections)


def render_section_matrix(rows):
    sections = [
        "<table>",
        "<thead><tr><th>Section</th><th>Present in both</th><th>Absent in both</th><th>openFDA only</th><th>Local only</th></tr></thead>",
        "<tbody>",
    ]
    for spec in SECTION_SPECS:
        counts = Counter(row[f"{spec['key']}_status"] for row in rows)
        sections.append(
            "".join(
                [
                    "<tr>",
                    f"<td>{escape(spec['label'])}</td>",
                    f"<td>{counts.get('matched_yes', 0)}</td>",
                    f"<td>{counts.get('matched_no', 0)}</td>",
                    f"<td>{counts.get('openfda_only', 0)}</td>",
                    f"<td>{counts.get('local_only', 0)}</td>",
                    "</tr>",
                ]
            )
        )
    sections.extend(["</tbody>", "</table>"])
    return "\n".join(sections)


def write_csv(path: Path, rows):
    fieldnames = [
        "ingredient_id",
        "ingredient_name",
        "set_id",
        "label_title",
        "label_url",
        "reference_published_date",
        "overall_status",
        "section_mismatch_count",
        "core_section_mismatch_count",
        "supplemental_section_mismatch_count",
        "openfda_found",
        "openfda_error",
        "openfda_effective_time",
        "local_total_concepts",
        "local_concept_types",
        "openfda_sections_present",
    ]
    for spec in SECTION_SPECS:
        fieldnames.extend(
            [
                f"{spec['key']}_status",
                f"{spec['key']}_local_present",
                f"{spec['key']}_openfda_present",
            ]
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_html(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    html_output = [
        "<!DOCTYPE html>",
        "<html lang=\"en\">",
        "<head>",
        "<meta charset=\"utf-8\">",
        "<title>GLP-1 openFDA Label QA</title>",
        "<style>",
        "body { font-family: Georgia, serif; margin: 2rem; color: #222; background: #f7f4ee; }",
        "h1, h2 { color: #2e4638; }",
        "table { border-collapse: collapse; width: 100%; margin: 1rem 0 2rem; background: #fffdf8; }",
        "th, td { border: 1px solid #d8cfbf; padding: 0.55rem 0.65rem; text-align: left; vertical-align: top; }",
        "th { background: #efe7d8; }",
        "code { font-size: 0.92em; }",
        "a, a:visited { color: #1f5e3b; text-decoration: none; }",
        ".note { max-width: 68rem; line-height: 1.45; }",
        "</style>",
        "</head>",
        "<body>",
        "<h1>GLP-1 openFDA Label QA</h1>",
        (
            "<p class=\"note\">This report cross-checks the local DailyMed label-concepts output against "
            "openFDA drug label records by <code>set_id</code>. It is intended as third-party QA for section "
            "presence and label freshness, not as independent semantic ground truth.</p>"
        ),
        "<h2>Overall Status</h2>",
        render_summary_table(rows),
        "<h2>Section Matrix</h2>",
        render_section_matrix(rows),
        "<h2>Mismatches</h2>",
        render_mismatch_table(rows),
        "</body>",
        "</html>",
    ]
    path.write_text("\n".join(html_output), encoding="utf-8")


def main():
    args = parse_args()
    reference_entries = load_reference_labels(args.reference)
    concept_index = load_local_concept_index(args.concepts)
    rows = build_qa_rows(reference_entries, concept_index, args.timeout, args.api_base)
    write_csv(args.out_csv, rows)
    write_html(args.out_html, rows)
    print(f"Wrote {args.out_csv}")
    print(f"Wrote {args.out_html}")


if __name__ == "__main__":
    main()
