#!/usr/bin/env python3
"""Build MONDO-to-MedDRA direct and UMLS/source-xref bridge reports."""

from __future__ import annotations

import argparse
import csv
import html
from collections import defaultdict
from pathlib import Path

from _mondo_xref_mapping import mondo_component_prefixes_by_source_id


REPO_ROOT = Path(__file__).resolve().parents[1]

PREFIX_SABS = {
    "SCTID": ["SNOMEDCT_US"],
    "NCIT": ["NCI"],
    "mesh": ["MSH"],
    "ICD10CM": ["ICD10CM"],
    "ICD10WHO": ["ICD10"],
    "ICD9": ["ICD9CM"],
    "ICD9CM": ["ICD9CM"],
    "OMIM": ["OMIM"],
    "Orphanet": ["ORPHANET"],
    "HP": ["HPO"],
    "CSP": ["CSP"],
    "HGNC": ["HGNC"],
    "MTH": ["MTH"],
}

INCLUDED_PREFIXES = set(PREFIX_SABS) | {"UMLS"}
PREDICATE_ORDER = [
    "hasDbXref",
    "exactMatch",
    "closeMatch",
    "broadMatch",
    "narrowMatch",
    "relatedMatch",
]


def repo_path(*parts: str) -> Path:
    return REPO_ROOT.joinpath(*parts)


def rel(path: Path) -> str:
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def predicate_label(predicate_id: str) -> str:
    if predicate_id == "oboInOwl:hasDbXref":
        return "hasDbXref"
    if predicate_id.startswith("skos:"):
        return predicate_id.split(":", 1)[1]
    return predicate_id


def predicate_sort_key(value: str) -> tuple[int, str]:
    try:
        return (PREDICATE_ORDER.index(value), value)
    except ValueError:
        return (len(PREDICATE_ORDER), value)


def source_variants(prefix: str, code: str) -> list[str]:
    values = [code]
    if prefix == "HP" and not code.startswith("HP:"):
        values.append(f"HP:{code}")
    if prefix == "HGNC" and not code.startswith("HGNC:"):
        values.append(f"HGNC:{code}")
    return values


def add_set_values(target: set[str], values) -> None:
    for value in values:
        if value is not None and value != "":
            target.add(str(value))


def join_values(values, limit: int | None = None) -> str:
    items = sorted((str(v) for v in values if v is not None and str(v) != ""))
    if limit is not None and len(items) > limit:
        shown = items[:limit]
        shown.append(f"... (+{len(items) - limit} more)")
        return " | ".join(shown)
    return " | ".join(items)


def best_name(info: dict[str, set[str]]) -> str:
    pt = sorted(info.get("PT_strings", set()))
    if pt:
        return pt[0]
    strings = sorted(info.get("strings", set()))
    return strings[0] if strings else ""


def load_faers(faers_all_sources: Path, faers_source_pairs: Path) -> dict[str, dict[str, set[str] | int]]:
    faers: dict[str, dict[str, set[str] | int]] = defaultdict(
        lambda: {
            "names": set(),
            "ingredients": set(),
            "rxcuis": set(),
            "all_sources_rows": 0,
            "source_pair_rows": 0,
            "case_count_sum": 0.0,
        }
    )
    if faers_all_sources.exists():
        with faers_all_sources.open(newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                code = (row.get("meddra_code") or "").strip()
                if not code:
                    continue
                entry = faers[code]
                entry["all_sources_rows"] = int(entry["all_sources_rows"]) + 1
                add_set_values(entry["names"], [(row.get("meddra_name") or "").strip()])
                add_set_values(entry["ingredients"], [(row.get("ingredient_name") or "").strip()])
                add_set_values(entry["rxcuis"], [(row.get("rxcui") or "").strip()])
    if faers_source_pairs.exists():
        with faers_source_pairs.open(newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                code = (row.get("effect_meddra_id") or "").strip()
                if not code:
                    continue
                entry = faers[code]
                entry["source_pair_rows"] = int(entry["source_pair_rows"]) + 1
                add_set_values(entry["names"], [(row.get("effect_name") or "").strip()])
                add_set_values(entry["ingredients"], [(row.get("ingredient_names") or "").strip()])
                add_set_values(entry["rxcuis"], [(row.get("rxcui") or "").strip()])
                try:
                    entry["case_count_sum"] = float(entry["case_count_sum"]) + float(row.get("faers_case_count") or 0)
                except ValueError:
                    pass
    return faers


def parse_mondo_mappings(mapping_dir: Path):
    records: list[dict[str, str]] = []
    target_by_sab_field: dict[str, dict[str, set[int]]] = defaultdict(lambda: defaultdict(set))
    umls_records_by_cui: dict[str, set[int]] = defaultdict(set)
    direct_record_ids: list[int] = []
    direct_codes: set[str] = set()

    for path in sorted(mapping_dir.glob("mondo_*.sssom.tsv")):
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader((line for line in handle if not line.startswith("#")), delimiter="\t")
            for row in reader:
                object_id = (row.get("object_id") or "").strip()
                if ":" not in object_id:
                    continue
                prefix, code = object_id.split(":", 1)
                if prefix != "MedDRA" and prefix not in INCLUDED_PREFIXES:
                    continue
                record_id = len(records)
                predicate_id = (row.get("predicate_id") or "").strip()
                record = {
                    "record_id": str(record_id),
                    "mondo_id": (row.get("subject_id") or "").strip(),
                    "mondo_name": (row.get("subject_label") or "").strip(),
                    "predicate_id": predicate_id,
                    "predicate_label": predicate_label(predicate_id),
                    "object_id": object_id,
                    "object_prefix": prefix,
                    "object_code": code,
                    "mapping_justification": (row.get("mapping_justification") or "").strip(),
                    "mapping_file": rel(path),
                }
                records.append(record)
                if prefix == "MedDRA":
                    direct_record_ids.append(record_id)
                    direct_codes.add(code)
                elif prefix == "UMLS" and code.startswith("C"):
                    umls_records_by_cui[code].add(record_id)
                elif prefix in PREFIX_SABS:
                    for sab in PREFIX_SABS[prefix]:
                        for value in source_variants(prefix, code):
                            target_by_sab_field[sab][value].add(record_id)
    return records, target_by_sab_field, umls_records_by_cui, direct_record_ids, direct_codes


def resolve_source_records(
    mrconso: Path,
    target_by_sab_field: dict[str, dict[str, set[int]]],
    umls_records_by_cui: dict[str, set[int]],
):
    matched_record_cui: dict[tuple[int, str], dict[str, set[str]]] = defaultdict(
        lambda: {
            "source_sabs": set(),
            "source_match_fields": set(),
            "source_scuis": set(),
            "source_sduis": set(),
            "source_codes": set(),
            "source_ttys": set(),
            "source_strings": set(),
            "source_auis": set(),
            "source_suppress": set(),
        }
    )
    cui_record_ids: dict[str, set[int]] = defaultdict(set)

    for cui, record_ids in umls_records_by_cui.items():
        for record_id in record_ids:
            key = (record_id, cui)
            matched_record_cui[key]["source_match_fields"].add("CUI")
            cui_record_ids[cui].add(record_id)

    with mrconso.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            fields = line.rstrip("\n").split("|")
            if len(fields) < 18:
                continue
            cui, aui, scui, sdui, sab, tty, code, string, suppress = (
                fields[0],
                fields[7],
                fields[9],
                fields[10],
                fields[11],
                fields[12],
                fields[13],
                fields[14],
                fields[16],
            )
            targets = target_by_sab_field.get(sab)
            if not targets:
                continue
            record_fields: dict[int, set[str]] = defaultdict(set)
            for field_name, value in (("SCUI", scui), ("SDUI", sdui), ("CODE", code)):
                if value and value in targets:
                    for record_id in targets[value]:
                        record_fields[record_id].add(field_name)
            for record_id, match_fields in record_fields.items():
                key = (record_id, cui)
                agg = matched_record_cui[key]
                agg["source_sabs"].add(sab)
                add_set_values(agg["source_match_fields"], match_fields)
                add_set_values(agg["source_scuis"], [scui])
                add_set_values(agg["source_sduis"], [sdui])
                add_set_values(agg["source_codes"], [code])
                add_set_values(agg["source_ttys"], [tty])
                add_set_values(agg["source_strings"], [string])
                add_set_values(agg["source_auis"], [aui])
                add_set_values(agg["source_suppress"], [suppress])
                cui_record_ids[cui].add(record_id)
    return matched_record_cui, cui_record_ids


def collect_meddra_atoms(mrconso: Path, cui_record_ids: dict[str, set[int]], direct_codes: set[str]):
    mdr_by_cui: dict[str, dict[str, dict[str, set[str]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(set))
    )
    direct_code_atoms: dict[str, dict[str, dict[str, set[str]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(set))
    )

    with mrconso.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            fields = line.rstrip("\n").split("|")
            if len(fields) < 18:
                continue
            cui, aui, sdui, sab, tty, code, string, suppress = (
                fields[0],
                fields[7],
                fields[10],
                fields[11],
                fields[12],
                fields[13],
                fields[14],
                fields[16],
            )
            if sab != "MDR" or not code:
                continue
            targets = []
            if cui in cui_record_ids:
                targets.append(mdr_by_cui[cui][code])
            if code in direct_codes:
                targets.append(direct_code_atoms[code][cui])
            for target in targets:
                add_set_values(target["cuis"], [cui])
                add_set_values(target["sduis"], [sdui])
                add_set_values(target["ttys"], [tty])
                add_set_values(target["strings"], [string])
                add_set_values(target["auis"], [aui])
                add_set_values(target["suppress"], [suppress])
                if tty == "PT":
                    add_set_values(target["PT_strings"], [string])
    return mdr_by_cui, direct_code_atoms


def empty_summary() -> dict[str, set[str] | int]:
    return {
        "meddra_names": set(),
        "meddra_ttys": set(),
        "meddra_sduis": set(),
        "cuis": set(),
        "path_kinds": set(),
        "predicates": set(),
        "direct_predicates": set(),
        "indirect_predicates": set(),
        "mondo_ids": set(),
        "mondo_names": set(),
        "source_ids": set(),
        "source_prefixes": set(),
        "source_sabs": set(),
        "mapping_files": set(),
        "path_count": 0,
        "direct_path_count": 0,
        "indirect_path_count": 0,
    }


def update_summary(summary, code: str, row: dict[str, str]) -> None:
    entry = summary[code]
    entry["path_count"] = int(entry["path_count"]) + 1
    if row["path_kind"] == "direct_mondo_meddra":
        entry["direct_path_count"] = int(entry["direct_path_count"]) + 1
        entry["direct_predicates"].add(row["predicate_label"])
    else:
        entry["indirect_path_count"] = int(entry["indirect_path_count"]) + 1
        entry["indirect_predicates"].add(row["predicate_label"])
    add_set_values(entry["path_kinds"], [row["path_kind"]])
    add_set_values(entry["predicates"], [row["predicate_label"]])
    add_set_values(entry["mondo_ids"], [row["mondo_id"]])
    add_set_values(entry["mondo_names"], [row["mondo_name"]])
    add_set_values(entry["source_ids"], [row["source_id"]])
    add_set_values(entry["source_prefixes"], row["source_prefixes"].split(" | "))
    add_set_values(entry["source_sabs"], row["source_sabs"].split(" | "))
    add_set_values(entry["mapping_files"], [row["mapping_file"]])
    add_set_values(entry["cuis"], [row["umls_cui"]])
    add_set_values(entry["meddra_names"], row["meddra_strings"].split(" | "))
    add_set_values(entry["meddra_ttys"], row["meddra_ttys"].split(" | "))
    add_set_values(entry["meddra_sduis"], row["meddra_sduis"].split(" | "))


def path_description(row: dict[str, str]) -> str:
    left = f"{row['mondo_id']} --{row['predicate_id']}--> {row['source_id']}"
    if row["path_kind"] == "direct_mondo_meddra":
        return left
    return (
        f"{left} --UMLS {row['source_sabs']} {row['source_match_fields']}--> "
        f"{row['umls_cui']} --MDR CODE--> MedDRA:{row['meddra_code']}"
    )


def write_reports(
    records,
    matched_record_cui,
    mdr_by_cui,
    direct_record_ids,
    direct_code_atoms,
    faers,
    source_prefixes_for,
    detail_csv: Path,
    summary_csv: Path,
    counts_csv: Path,
    html_report: Path,
):
    detail_fields = [
        "path_kind",
        "meddra_code",
        "meddra_preferred_name",
        "meddra_strings",
        "meddra_ttys",
        "meddra_sduis",
        "meddra_auis",
        "meddra_suppress_flags",
        "umls_cui",
        "mondo_id",
        "mondo_name",
        "predicate_id",
        "predicate_label",
        "is_skos",
        "mapping_justification",
        "mapping_file",
        "source_prefix",
        "source_prefixes",
        "source_id",
        "source_sabs",
        "source_match_fields",
        "source_scuis",
        "source_sduis",
        "source_codes",
        "source_ttys",
        "source_strings",
        "source_auis",
        "source_suppress_flags",
        "faers_present",
        "faers_names",
        "faers_ingredients",
        "faers_rxcuis",
        "faers_all_sources_rows",
        "faers_source_pair_rows",
        "faers_case_count_sum",
        "path_description",
    ]
    summary = defaultdict(empty_summary)

    detail_csv.parent.mkdir(parents=True, exist_ok=True)
    with detail_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=detail_fields)
        writer.writeheader()

        for record_id in direct_record_ids:
            record = records[record_id]
            code = record["object_code"]
            atoms_by_cui = direct_code_atoms.get(code) or {"": defaultdict(set)}
            for cui, atoms in atoms_by_cui.items():
                faers_entry = faers.get(code, {})
                row = {
                    "path_kind": "direct_mondo_meddra",
                    "meddra_code": code,
                    "meddra_preferred_name": best_name(atoms),
                    "meddra_strings": join_values(atoms.get("strings", set())),
                    "meddra_ttys": join_values(atoms.get("ttys", set())),
                    "meddra_sduis": join_values(atoms.get("sduis", set())),
                    "meddra_auis": join_values(atoms.get("auis", set())),
                    "meddra_suppress_flags": join_values(atoms.get("suppress", set())),
                    "umls_cui": cui,
                    "mondo_id": record["mondo_id"],
                    "mondo_name": record["mondo_name"],
                    "predicate_id": record["predicate_id"],
                    "predicate_label": record["predicate_label"],
                    "is_skos": str(record["predicate_id"].startswith("skos:")),
                    "mapping_justification": record["mapping_justification"],
                    "mapping_file": record["mapping_file"],
                    "source_prefix": "MedDRA",
                    "source_prefixes": join_values(source_prefixes_for(record["object_id"])),
                    "source_id": record["object_id"],
                    "source_sabs": "MDR" if cui else "",
                    "source_match_fields": "CODE" if cui else "",
                    "source_scuis": "",
                    "source_sduis": join_values(atoms.get("sduis", set())),
                    "source_codes": code,
                    "source_ttys": join_values(atoms.get("ttys", set())),
                    "source_strings": join_values(atoms.get("strings", set())),
                    "source_auis": join_values(atoms.get("auis", set())),
                    "source_suppress_flags": join_values(atoms.get("suppress", set())),
                    "faers_present": "yes" if code in faers else "no",
                    "faers_names": join_values(faers_entry.get("names", set())),
                    "faers_ingredients": join_values(faers_entry.get("ingredients", set())),
                    "faers_rxcuis": join_values(faers_entry.get("rxcuis", set())),
                    "faers_all_sources_rows": str(faers_entry.get("all_sources_rows", 0)),
                    "faers_source_pair_rows": str(faers_entry.get("source_pair_rows", 0)),
                    "faers_case_count_sum": f"{float(faers_entry.get('case_count_sum', 0.0)):.0f}",
                    "path_description": "",
                }
                row["path_description"] = path_description(row)
                writer.writerow(row)
                update_summary(summary, code, row)

        for (record_id, cui), source in matched_record_cui.items():
            record = records[record_id]
            for code, atoms in sorted(mdr_by_cui.get(cui, {}).items()):
                faers_entry = faers.get(code, {})
                row = {
                    "path_kind": "indirect_umls_source_xref",
                    "meddra_code": code,
                    "meddra_preferred_name": best_name(atoms),
                    "meddra_strings": join_values(atoms.get("strings", set())),
                    "meddra_ttys": join_values(atoms.get("ttys", set())),
                    "meddra_sduis": join_values(atoms.get("sduis", set())),
                    "meddra_auis": join_values(atoms.get("auis", set())),
                    "meddra_suppress_flags": join_values(atoms.get("suppress", set())),
                    "umls_cui": cui,
                    "mondo_id": record["mondo_id"],
                    "mondo_name": record["mondo_name"],
                    "predicate_id": record["predicate_id"],
                    "predicate_label": record["predicate_label"],
                    "is_skos": str(record["predicate_id"].startswith("skos:")),
                    "mapping_justification": record["mapping_justification"],
                    "mapping_file": record["mapping_file"],
                    "source_prefix": record["object_prefix"],
                    "source_prefixes": join_values(source_prefixes_for(record["object_id"])),
                    "source_id": record["object_id"],
                    "source_sabs": join_values(source["source_sabs"]),
                    "source_match_fields": join_values(source["source_match_fields"]),
                    "source_scuis": join_values(source["source_scuis"]),
                    "source_sduis": join_values(source["source_sduis"]),
                    "source_codes": join_values(source["source_codes"]),
                    "source_ttys": join_values(source["source_ttys"]),
                    "source_strings": join_values(source["source_strings"]),
                    "source_auis": join_values(source["source_auis"]),
                    "source_suppress_flags": join_values(source["source_suppress"]),
                    "faers_present": "yes" if code in faers else "no",
                    "faers_names": join_values(faers_entry.get("names", set())),
                    "faers_ingredients": join_values(faers_entry.get("ingredients", set())),
                    "faers_rxcuis": join_values(faers_entry.get("rxcuis", set())),
                    "faers_all_sources_rows": str(faers_entry.get("all_sources_rows", 0)),
                    "faers_source_pair_rows": str(faers_entry.get("source_pair_rows", 0)),
                    "faers_case_count_sum": f"{float(faers_entry.get('case_count_sum', 0.0)):.0f}",
                    "path_description": "",
                }
                row["path_description"] = path_description(row)
                writer.writerow(row)
                update_summary(summary, code, row)

    summary_fields = [
        "meddra_code",
        "meddra_preferred_name",
        "meddra_all_strings",
        "faers_present",
        "faers_names",
        "faers_ingredients",
        "faers_rxcuis",
        "faers_all_sources_rows",
        "faers_source_pair_rows",
        "faers_case_count_sum",
        "path_count",
        "direct_path_count",
        "indirect_path_count",
        "path_kinds",
        "predicate_combination",
        "direct_predicates",
        "indirect_predicates",
        "umls_cuis",
        "mondo_ids",
        "mondo_names",
        "source_prefixes",
        "source_ids",
        "source_sabs",
        "mapping_files",
    ]
    with summary_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=summary_fields)
        writer.writeheader()
        for code in sorted(summary):
            entry = summary[code]
            faers_entry = faers.get(code, {})
            preferred = sorted(entry["meddra_names"])[0] if entry["meddra_names"] else ""
            predicates = sorted(entry["predicates"], key=predicate_sort_key)
            row = {
                "meddra_code": code,
                "meddra_preferred_name": preferred,
                "meddra_all_strings": join_values(entry["meddra_names"], limit=80),
                "faers_present": "yes" if code in faers else "no",
                "faers_names": join_values(faers_entry.get("names", set()), limit=40),
                "faers_ingredients": join_values(faers_entry.get("ingredients", set()), limit=40),
                "faers_rxcuis": join_values(faers_entry.get("rxcuis", set()), limit=40),
                "faers_all_sources_rows": str(faers_entry.get("all_sources_rows", 0)),
                "faers_source_pair_rows": str(faers_entry.get("source_pair_rows", 0)),
                "faers_case_count_sum": f"{float(faers_entry.get('case_count_sum', 0.0)):.0f}",
                "path_count": str(entry["path_count"]),
                "direct_path_count": str(entry["direct_path_count"]),
                "indirect_path_count": str(entry["indirect_path_count"]),
                "path_kinds": join_values(entry["path_kinds"]),
                "predicate_combination": " + ".join(predicates),
                "direct_predicates": join_values(sorted(entry["direct_predicates"], key=predicate_sort_key)),
                "indirect_predicates": join_values(sorted(entry["indirect_predicates"], key=predicate_sort_key)),
                "umls_cuis": join_values(entry["cuis"], limit=80),
                "mondo_ids": join_values(entry["mondo_ids"], limit=80),
                "mondo_names": join_values(entry["mondo_names"], limit=80),
                "source_prefixes": join_values(entry["source_prefixes"]),
                "source_ids": join_values(entry["source_ids"], limit=80),
                "source_sabs": join_values(entry["source_sabs"]),
                "mapping_files": join_values(entry["mapping_files"], limit=80),
            }
            writer.writerow(row)

    counts = compute_counts(summary, faers)
    with counts_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["metric", "value"])
        for key, value in counts["metrics"]:
            writer.writerow([key, value])
        writer.writerow([])
        writer.writerow(["predicate", "all_meddra_ids", "faers_meddra_ids"])
        for predicate in PREDICATE_ORDER:
            writer.writerow(
                [
                    predicate,
                    counts["predicate_all"].get(predicate, 0),
                    counts["predicate_faers"].get(predicate, 0),
                ]
            )
        writer.writerow([])
        writer.writerow(["predicate_combination", "all_meddra_ids", "faers_meddra_ids"])
        for combo in sorted(counts["combo_all"], key=lambda x: (-counts["combo_all"][x], x)):
            writer.writerow([combo, counts["combo_all"][combo], counts["combo_faers"].get(combo, 0)])

    write_html_report(html_report, counts, summary, faers, detail_csv, summary_csv, counts_csv)
    return counts


def compute_counts(summary, faers):
    direct = {code for code, entry in summary.items() if int(entry["direct_path_count"]) > 0}
    indirect = {code for code, entry in summary.items() if int(entry["indirect_path_count"]) > 0}
    all_codes = set(summary)
    faers_codes = set(faers)
    predicate_all = defaultdict(int)
    predicate_faers = defaultdict(int)
    combo_all = defaultdict(int)
    combo_faers = defaultdict(int)

    for code, entry in summary.items():
        predicates = sorted(entry["predicates"], key=predicate_sort_key)
        combo = " + ".join(predicates) if predicates else "none"
        combo_all[combo] += 1
        if code in faers_codes:
            combo_faers[combo] += 1
        for predicate in predicates:
            predicate_all[predicate] += 1
            if code in faers_codes:
                predicate_faers[predicate] += 1

    metrics = [
        ("all_report_meddra_ids", len(all_codes)),
        ("direct_mondo_meddra_ids", len(direct)),
        ("indirect_umls_source_bridge_meddra_ids", len(indirect)),
        ("direct_or_indirect_meddra_ids", len(direct | indirect)),
        ("faers_unique_meddra_ids", len(faers_codes)),
        ("faers_direct_mondo_meddra_ids", len(direct & faers_codes)),
        ("faers_indirect_umls_source_bridge_meddra_ids", len(indirect & faers_codes)),
        ("faers_direct_or_indirect_meddra_ids", len((direct | indirect) & faers_codes)),
    ]
    return {
        "metrics": metrics,
        "predicate_all": predicate_all,
        "predicate_faers": predicate_faers,
        "combo_all": combo_all,
        "combo_faers": combo_faers,
    }


def html_table(headers, rows) -> str:
    out = ["<table>", "<thead><tr>"]
    for header in headers:
        out.append(f"<th>{html.escape(str(header))}</th>")
    out.append("</tr></thead><tbody>")
    for row in rows:
        out.append("<tr>")
        for cell in row:
            out.append(f"<td>{html.escape(str(cell))}</td>")
        out.append("</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def write_html_report(html_report: Path, counts, summary, faers, detail_csv: Path, summary_csv: Path, counts_csv: Path) -> None:
    metrics = counts["metrics"]
    pred_rows = [
        [
            predicate,
            counts["predicate_all"].get(predicate, 0),
            counts["predicate_faers"].get(predicate, 0),
        ]
        for predicate in PREDICATE_ORDER
    ]
    combo_rows = [
        [combo, count, counts["combo_faers"].get(combo, 0)]
        for combo, count in sorted(counts["combo_all"].items(), key=lambda item: (-item[1], item[0]))[:50]
    ]
    faers_preview = []
    for code in sorted(c for c in summary if c in faers)[:300]:
        entry = summary[code]
        faers_entry = faers.get(code, {})
        faers_preview.append(
            [
                code,
                sorted(entry["meddra_names"])[0] if entry["meddra_names"] else "",
                "yes" if int(entry["direct_path_count"]) else "no",
                "yes" if int(entry["indirect_path_count"]) else "no",
                " + ".join(sorted(entry["predicates"], key=predicate_sort_key)),
                faers_entry.get("all_sources_rows", 0),
                faers_entry.get("source_pair_rows", 0),
            ]
        )

    css = """
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 24px; color: #202124; }
    h1 { font-size: 24px; margin-bottom: 4px; }
    h2 { font-size: 18px; margin-top: 28px; }
    p { max-width: 960px; line-height: 1.45; }
    code { background: #f1f3f4; padding: 2px 4px; border-radius: 4px; }
    table { border-collapse: collapse; width: 100%; margin: 12px 0 24px; font-size: 13px; }
    th, td { border: 1px solid #dadce0; padding: 6px 8px; text-align: left; vertical-align: top; }
    th { background: #f8f9fa; position: sticky; top: 0; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; max-width: 1100px; }
    .metric { border: 1px solid #dadce0; border-radius: 6px; padding: 10px 12px; background: #fff; }
    .metric strong { display: block; font-size: 22px; margin-top: 4px; }
    .note { color: #5f6368; }
    """
    metric_cards = []
    for key, value in metrics:
        metric_cards.append(
            f"<div class='metric'><span>{html.escape(key.replace('_', ' '))}</span><strong>{value}</strong></div>"
        )
    content = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>MONDO MedDRA UMLS Xref Bridge Report</title>
  <style>{css}</style>
</head>
<body>
  <h1>MONDO MedDRA UMLS Xref Bridge Report</h1>
  <p class="note">Generated from local MONDO SSSOM mapping files and UMLS MRCONSO only. OHDSI is not used.</p>
  <p>
    Detail CSV: <code>{html.escape(rel(detail_csv))}</code><br>
    MedDRA summary CSV: <code>{html.escape(rel(summary_csv))}</code><br>
    Counts CSV: <code>{html.escape(rel(counts_csv))}</code>
  </p>
  <div class="grid">{''.join(metric_cards)}</div>
  <h2>Predicate Counts</h2>
  {html_table(["MONDO predicate", "All distinct MedDRA IDs", "FAERS distinct MedDRA IDs"], pred_rows)}
  <h2>Predicate Combination Counts</h2>
  {html_table(["Predicate combination", "All distinct MedDRA IDs", "FAERS distinct MedDRA IDs"], combo_rows)}
  <h2>FAERS-Linked Preview</h2>
  <p class="note">First 300 FAERS MedDRA IDs with direct or indirect MONDO paths. Use the CSV files for the full report.</p>
  {html_table(["MedDRA code", "MedDRA name", "Direct", "Indirect", "Predicates", "FAERS all-source rows", "FAERS source-pair rows"], faers_preview)}
</body>
</html>
"""
    html_report.write_text(content, encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mapping-dir",
        type=Path,
        default=repo_path("outputs", "cache", "mondo_mappings"),
        help="Directory containing MONDO SSSOM mapping files.",
    )
    parser.add_argument(
        "--mrconso",
        type=Path,
        default=repo_path("nSIDES for REAL-KG", "MRCONSO.RRF"),
        help="UMLS MRCONSO.RRF path.",
    )
    parser.add_argument(
        "--faers-all-sources",
        type=Path,
        default=repo_path("outputs", "reports", "faers_glp1_meddra_all_with_all_sources.csv"),
        help="Optional FAERS all-source MedDRA report for flags/counts.",
    )
    parser.add_argument(
        "--faers-source-pairs",
        type=Path,
        default=repo_path("outputs", "reports", "faers_glp1_meddra_all_source_pairs.csv"),
        help="Optional FAERS source-pair report for flags/counts.",
    )
    parser.add_argument(
        "--output-prefix",
        type=Path,
        default=repo_path("outputs", "reports", "mondo_meddra_umls_xref_bridge"),
        help="Output prefix without extension/suffix.",
    )
    parser.add_argument(
        "--hpo-obo",
        type=Path,
        default=repo_path("outputs", "cache", "hp.obo"),
        help="HPO OBO path used to expand HPO xrefs into MONDO bridge components.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    records, target_by_sab_field, umls_records_by_cui, direct_record_ids, direct_codes = parse_mondo_mappings(
        args.mapping_dir
    )
    matched_record_cui, cui_record_ids = resolve_source_records(
        args.mrconso, target_by_sab_field, umls_records_by_cui
    )
    mdr_by_cui, direct_code_atoms = collect_meddra_atoms(args.mrconso, cui_record_ids, direct_codes)
    faers = load_faers(args.faers_all_sources, args.faers_source_pairs)
    source_prefixes_by_source_id = mondo_component_prefixes_by_source_id(records, args.hpo_obo)
    source_prefixes_for = lambda source_id, cache=source_prefixes_by_source_id: cache.get(source_id, set())

    prefix = args.output_prefix
    counts = write_reports(
        records,
        matched_record_cui,
        mdr_by_cui,
        direct_record_ids,
        direct_code_atoms,
        faers,
        source_prefixes_for,
        prefix.with_name(prefix.name + "_paths.csv"),
        prefix.with_name(prefix.name + "_meddra_summary.csv"),
        prefix.with_name(prefix.name + "_counts.csv"),
        prefix.with_name(prefix.name + "_report.html"),
    )
    for key, value in counts["metrics"]:
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
