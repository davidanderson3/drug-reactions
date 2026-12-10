#!/usr/bin/env python3
import argparse
import csv
import re
from collections import defaultdict
from pathlib import Path

from _paths import default_mrconso_path
from map_drug_effect_pairs_snomed import (
    automatic_guardrail_flags,
    format_code_names,
    mapping_quality_rating_from_score,
    select_preferred_codes,
)


EVIDENCE_COLUMNS = {
    "string": "string_codes",
    "cui": "cui_codes",
    "meddra_map": "meddra_map_codes",
    "snomed_map": "snomed_map_codes",
    "mondo": "mondo_codes",
    "umls_api": "umls_api_codes",
}


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Repair false-unmatched FAERS mappings using active UMLS MedDRA/SNOMED same-CUI, "
            "exact-term, and existing UMLS-validated SNOMED evidence."
        )
    )
    parser.add_argument("--in", dest="in_path", required=True)
    parser.add_argument("--out", dest="out_path", required=True)
    parser.add_argument("--mrconso", default=default_mrconso_path())
    return parser.parse_args()


def configure_csv_limits():
    limit = 1024 * 1024
    while True:
        try:
            csv.field_size_limit(limit)
            return
        except OverflowError:
            limit //= 2


def split_codes(value):
    return {
        part.strip()
        for part in re.split(r"\s*[,|]\s*", (value or "").strip())
        if part.strip()
    }


def normalize_term(value):
    text = (value or "").lower()
    replacements = {
        "haemoglobin": "hemoglobin",
        "haematocrit": "hematocrit",
        "haemorrhage": "hemorrhage",
        "oedema": "edema",
        "hypoglycaemic": "hypoglycemic",
        "glycosylated": "glycosylated",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def has_manual_review_disposition(row):
    decision = (row.get("mapping_decision") or "").strip()
    return decision == "accepted_manual_review" or decision.startswith("manual_review_")


def read_rows(path):
    configure_csv_limits()
    with Path(path).open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return reader.fieldnames or [], list(reader)


def collect_unmatched_concepts(rows):
    grouped = defaultdict(list)
    for row in rows:
        code = (row.get("effect_meddra_id") or "").strip()
        if not code:
            continue
        if (row.get("preferred_mapping_codes") or "").strip():
            continue
        if has_manual_review_disposition(row):
            continue
        grouped[code].append(row)
    return grouped


def scan_umls(mrconso_path, grouped):
    target_codes = set(grouped)
    med_cuis = defaultdict(set)
    with Path(mrconso_path).open("r", encoding="latin-1", errors="replace") as handle:
        for line in handle:
            fields = line.rstrip("\n").split("|")
            if len(fields) < 17:
                continue
            if (
                fields[13] in target_codes
                and fields[11] == "MDR"
                and fields[1] == "ENG"
                and fields[16] == "N"
            ):
                med_cuis[fields[13]].add(fields[0])

    cui_to_meddra = defaultdict(set)
    for meddra_code, cuis in med_cuis.items():
        for cui in cuis:
            cui_to_meddra[cui].add(meddra_code)

    evidence_codes = set()
    normalized_names = defaultdict(set)
    for meddra_code, concept_rows in grouped.items():
        normalized_names[normalize_term(concept_rows[0].get("effect_name"))].add(meddra_code)
        for row in concept_rows:
            for column in EVIDENCE_COLUMNS.values():
                evidence_codes.update(split_codes(row.get(column)))

    direct_codes = defaultdict(set)
    exact_codes = defaultdict(set)
    names_by_code = {}
    name_ranks = {}
    lexical_forms = defaultdict(dict)
    active_evidence_codes = set()
    with Path(mrconso_path).open("r", encoding="latin-1", errors="replace") as handle:
        for line in handle:
            fields = line.rstrip("\n").split("|")
            if len(fields) < 17:
                continue
            if fields[11] != "SNOMEDCT_US" or fields[1] != "ENG" or fields[16] != "N":
                continue
            cui, is_pref, tty, code, name = fields[0], fields[6], fields[12], fields[13], fields[14]
            relevant_meddra = cui_to_meddra.get(cui, set())
            exact_meddra = normalized_names.get(normalize_term(name), set())
            if not relevant_meddra and not exact_meddra and code not in evidence_codes:
                continue
            for meddra_code in relevant_meddra:
                direct_codes[meddra_code].add(code)
            for meddra_code in exact_meddra:
                exact_codes[meddra_code].add(code)
            if code in evidence_codes:
                active_evidence_codes.add(code)
            lexical_forms[code][name] = "preferred" if is_pref == "Y" or tty == "PT" else "synonym"
            rank = (0 if is_pref == "Y" else 1, {"PT": 0, "FN": 1}.get(tty, 2), len(name), name)
            if code not in name_ranks or rank < name_ranks[code]:
                name_ranks[code] = rank
                names_by_code[code] = name

    return {
        "direct_codes": direct_codes,
        "exact_codes": exact_codes,
        "active_evidence_codes": active_evidence_codes,
        "names_by_code": names_by_code,
        "lexical_forms": {
            code: tuple(sorted(forms.items())) for code, forms in lexical_forms.items()
        },
    }


def evidence_methods(rows, active_codes):
    methods = {key: set() for key in EVIDENCE_COLUMNS}
    methods["ohdsi"] = set()
    for row in rows:
        for method, column in EVIDENCE_COLUMNS.items():
            methods[method].update(split_codes(row.get(column)) & active_codes)
    return methods


def choose_repairs(grouped, umls):
    repairs = {}
    for meddra_code, rows in grouped.items():
        effect_name = (rows[0].get("effect_name") or "").strip()
        direct = set(umls["direct_codes"].get(meddra_code, set()))
        methods = evidence_methods(rows, umls["active_evidence_codes"])
        selected = set()
        source = ""
        if direct:
            selected = select_preferred_codes(
                effect_name,
                methods,
                umls["lexical_forms"],
                direct,
            )
            source = "UMLS MedDRA/SNOMED same CUI"
        elif (rows[0].get("mapping_decision") or "").strip() == "wrong_vocabulary_for_snomed":
            combined_evidence = set().union(*methods.values())
            selected = select_preferred_codes(
                effect_name,
                {
                    "cui": combined_evidence,
                    "string": set(),
                    "meddra_map": set(),
                    "snomed_map": set(),
                    "ohdsi": set(),
                    "mondo": set(),
                    "umls_api": set(),
                },
                umls["lexical_forms"],
            )
            source = "UMLS-validated SNOMED mapping evidence"
        elif umls["exact_codes"].get(meddra_code):
            selected = select_preferred_codes(
                effect_name,
                methods,
                umls["lexical_forms"],
                umls["exact_codes"][meddra_code],
            )
            source = "UMLS exact SNOMED term"
        if selected:
            repairs[meddra_code] = {"codes": selected, "source": source}
    return repairs


def merge_codes(value, added):
    return ", ".join(sorted(split_codes(value) | set(added), key=lambda code: (len(code), code)))


def apply_repairs(rows, repairs, umls):
    repaired_rows = 0
    for row in rows:
        meddra_code = (row.get("effect_meddra_id") or "").strip()
        repair = repairs.get(meddra_code)
        if not repair or (row.get("preferred_mapping_codes") or "").strip() or has_manual_review_disposition(row):
            continue
        codes = repair["codes"]
        names = umls["names_by_code"]
        flags = automatic_guardrail_flags(row.get("effect_name"))
        row["preferred_mapping_codes"] = ", ".join(sorted(codes, key=lambda code: (len(code), code)))
        row["preferred_mapping_strings"] = format_code_names(codes, names)
        row["mapping_decision"] = "accepted_automatic_with_warnings" if flags else "accepted_automatic"
        row["mapping_target_vocab"] = "SNOMEDCT"
        row["mapping_guardrail_flags"] = " | ".join(flags)
        row["meddra_snomed_mapping_confidence"] = "high"
        score = "0.98" if repair["source"] == "UMLS MedDRA/SNOMED same CUI" else "0.95"
        row["meddra_snomed_mapping_confidence_score"] = score
        row["meddra_snomed_mapping_quality_rating"] = mapping_quality_rating_from_score(score)
        row["meddra_snomed_mapping_confidence_basis"] = repair["source"]
        row["any_codes"] = merge_codes(row.get("any_codes"), codes)
        row["any_strings"] = format_code_names(split_codes(row["any_codes"]), names)
        if repair["source"] == "UMLS MedDRA/SNOMED same CUI":
            row["cui_codes"] = merge_codes(row.get("cui_codes"), codes)
            row["cui_strings"] = format_code_names(split_codes(row["cui_codes"]), names)
        elif repair["source"] == "UMLS exact SNOMED term":
            row["string_codes"] = merge_codes(row.get("string_codes"), codes)
            row["string_strings"] = format_code_names(split_codes(row["string_codes"]), names)
        repaired_rows += 1
    return repaired_rows


def migrate_legacy_lab_guardrails(rows):
    migrated = 0
    for row in rows:
        legacy_flag = "lab_qualitative_result_wrong_vocabulary" in (
            row.get("mapping_guardrail_flags") or ""
        )
        legacy_decision = (
            (row.get("mapping_decision") or "").strip() == "wrong_vocabulary_for_snomed"
            and not (row.get("preferred_mapping_codes") or "").strip()
            and not has_manual_review_disposition(row)
        )
        if not legacy_flag and not legacy_decision:
            continue
        if legacy_flag:
            row["mapping_guardrail_flags"] = " | ".join(
                automatic_guardrail_flags(row.get("effect_name"))
            )
        if legacy_decision:
            row["mapping_decision"] = "review_needed"
            row["mapping_target_vocab"] = ""
            row["meddra_snomed_mapping_confidence"] = "none"
            row["meddra_snomed_mapping_confidence_score"] = "0.00"
            row["meddra_snomed_mapping_quality_rating"] = mapping_quality_rating_from_score("0.00")
            row["meddra_snomed_mapping_confidence_basis"] = (
                "No retained MedDRA-SNOMED mapping; qualitative laboratory context requires review"
            )
        migrated += 1
    return migrated


def write_rows(path, fieldnames, rows):
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main():
    args = parse_args()
    fieldnames, rows = read_rows(args.in_path)
    grouped = collect_unmatched_concepts(rows)
    umls = scan_umls(args.mrconso, grouped)
    repairs = choose_repairs(grouped, umls)
    repaired_rows = apply_repairs(rows, repairs, umls)
    migrated_rows = migrate_legacy_lab_guardrails(rows)
    write_rows(args.out_path, fieldnames, rows)
    source_counts = defaultdict(int)
    for repair in repairs.values():
        source_counts[repair["source"]] += 1
    print(
        f"Repaired {len(repairs)} concepts across {repaired_rows} rows; "
        f"migrated {migrated_rows} legacy lab-guardrail rows: "
        + ", ".join(f"{source}={count}" for source, count in sorted(source_counts.items()))
    )


if __name__ == "__main__":
    main()
