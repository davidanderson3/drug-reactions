#!/usr/bin/env python3
import argparse
import csv
import re
import time
from collections import defaultdict
from pathlib import Path

from export_glp1_faers_pairs_from_source_csv import (
    COUNT_ONLY_FIELDNAMES,
    as_int,
    count_output_row,
    first_present,
    load_source_rows,
    load_target_drugs,
    sort_rows,
)


ALL_FAERS_COUNT_FIELDNAMES = COUNT_ONLY_FIELDNAMES + [
    "all_faers_primary_suspect_case_count",
    "all_faers_primary_suspect_adverse_event_case_count",
    "non_target_primary_suspect_case_count",
    "non_target_primary_suspect_adverse_event_case_count",
    "non_target_primary_suspect_without_adverse_event_case_count",
]
ALL_FAERS_COUNT_FIELDNAMES = [
    "other_target_case_count" if fieldname == "comparator_case_count"
    else "other_target_adverse_event_case_count" if fieldname == "comparator_adverse_event_case_count"
    else "other_target_without_adverse_event_case_count" if fieldname == "comparator_without_adverse_event_case_count"
    else fieldname
    for fieldname in ALL_FAERS_COUNT_FIELDNAMES
]


def norm_text(value):
    return " ".join("".join(char.lower() if char.isalnum() else " " for char in (value or "")).split())


def case_key(primaryid, caseid):
    return (caseid or "").strip() or (primaryid or "").strip()


def prefixed_case_key(primaryid, caseid, prefix=""):
    key = case_key(primaryid, caseid)
    prefix = (prefix or "").strip()
    if not prefix or not key:
        return key
    return f"{prefix}:{key}"


def quarter_prefix_from_path(path):
    match = re.search(r"faers_ascii_(\d{4}q[1-4])", str(path), flags=re.IGNORECASE)
    if match:
        return match.group(1).lower()
    match = re.search(r"(?:DEMO|DRUG|REAC|INDI|OUTC|RPSR|THER)(\d{2})Q([1-4])", str(path), flags=re.IGNORECASE)
    if match:
        return f"20{match.group(1)}q{match.group(2)}"
    return ""


def normalize_paths(paths):
    if isinstance(paths, (str, Path)):
        return [paths]
    return list(paths)


def split_pipe_values(value):
    return [part.strip() for part in (value or "").split(" | ") if part.strip()]


def load_target_match_terms(source_rows):
    terms = set()
    for row in source_rows:
        for column in ("matched_faers_drugnames", "matched_faers_prod_ai", "expanded_brand_names", "ingredient_names"):
            for value in split_pipe_values(row.get(column)):
                normalized = norm_text(value)
                if normalized:
                    terms.add(normalized)
    return terms


def load_event_name_index(source_rows):
    event_name_by_norm = {}
    for row in source_rows:
        event_name = first_present(row, "effect_name")
        normalized = norm_text(event_name)
        if normalized:
            event_name_by_norm[normalized] = event_name
    return event_name_by_norm


def scan_primary_suspect_cases(drug_paths, target_match_terms):
    all_ps_cases = set()
    target_ps_cases = set()
    total_scanned = 0

    for drug_path in normalize_paths(drug_paths):
        last_log = time.time()
        prefix = quarter_prefix_from_path(drug_path)

        with open(drug_path, "r", encoding="latin-1", errors="replace", newline="") as handle:
            reader = csv.reader(handle, delimiter="$")
            header = next(reader)
            idx_primaryid = header.index("primaryid")
            idx_caseid = header.index("caseid")
            idx_role = header.index("role_cod")
            idx_drugname = header.index("drugname")
            idx_prod_ai = header.index("prod_ai")

            for row in reader:
                if not row:
                    continue
                total_scanned += 1
                if total_scanned % 1_000_000 == 0 and time.time() - last_log >= 2:
                    print(f"[progress] DRUG rows scanned: {total_scanned:,}")
                    last_log = time.time()
                role = (row[idx_role] if idx_role < len(row) else "").strip().upper()
                if role != "PS":
                    continue
                current_case = prefixed_case_key(row[idx_primaryid], row[idx_caseid], prefix)
                if not current_case:
                    continue
                all_ps_cases.add(current_case)

                drugname = norm_text(row[idx_drugname] if idx_drugname < len(row) else "")
                prod_ai = norm_text(row[idx_prod_ai] if idx_prod_ai < len(row) else "")
                if drugname in target_match_terms or prod_ai in target_match_terms:
                    target_ps_cases.add(current_case)

    return all_ps_cases, target_ps_cases


def scan_reaction_cases(reac_paths, event_name_by_norm, all_ps_cases):
    event_cases = defaultdict(set)
    total_scanned = 0

    for reac_path in normalize_paths(reac_paths):
        last_log = time.time()
        prefix = quarter_prefix_from_path(reac_path)

        with open(reac_path, "r", encoding="latin-1", errors="replace", newline="") as handle:
            reader = csv.reader(handle, delimiter="$")
            header = next(reader)
            idx_primaryid = header.index("primaryid")
            idx_caseid = header.index("caseid")
            idx_pt = header.index("pt")

            for row in reader:
                if not row:
                    continue
                total_scanned += 1
                if total_scanned % 1_000_000 == 0 and time.time() - last_log >= 2:
                    print(f"[progress] REAC rows scanned: {total_scanned:,}")
                    last_log = time.time()
                current_case = prefixed_case_key(row[idx_primaryid], row[idx_caseid], prefix)
                if current_case not in all_ps_cases:
                    continue
                event_norm = norm_text(row[idx_pt] if idx_pt < len(row) else "")
                if event_norm in event_name_by_norm:
                    event_cases[event_norm].add(current_case)

    return event_cases


def compute_universe_counts(rows):
    ingredient_exposure_counts = {}
    reaction_case_counts = {}
    for row in rows:
        rxcui = (row.get("rxcui") or "").strip()
        effect_code = (row.get("effect_meddra_id") or "").strip()
        ingredient_exposure_counts[rxcui] = max(
            ingredient_exposure_counts.get(rxcui, 0),
            as_int(row.get("faers_exposed_case_count")),
        )
        reaction_case_counts[effect_code] = reaction_case_counts.get(effect_code, 0) + as_int(row.get("faers_case_count"))
    return ingredient_exposure_counts, reaction_case_counts, sum(ingredient_exposure_counts.values())


def export_counts(input_csv, drug_list, drug_path, reac_path, output_tsv):
    target_names = load_target_drugs(drug_list)
    if not target_names:
        raise SystemExit(f"No target RxCUIs found in drug list: {drug_list}")

    source_rows = load_source_rows(input_csv, set(target_names))
    target_match_terms = load_target_match_terms(source_rows)
    event_name_by_norm = load_event_name_index(source_rows)
    ingredient_exposure_counts, reaction_case_counts, total_exposed_case_count = compute_universe_counts(source_rows)

    all_ps_cases, target_ps_cases = scan_primary_suspect_cases(drug_path, target_match_terms)
    non_target_ps_cases = all_ps_cases - target_ps_cases
    event_cases = scan_reaction_cases(reac_path, event_name_by_norm, all_ps_cases)

    rows = []
    for source_row in source_rows:
        row = count_output_row(
            source_row,
            target_names,
            ingredient_exposure_counts,
            reaction_case_counts,
            total_exposed_case_count,
        )
        row["other_target_case_count"] = row.pop("comparator_case_count")
        row["other_target_adverse_event_case_count"] = row.pop("comparator_adverse_event_case_count")
        row["other_target_without_adverse_event_case_count"] = row.pop("comparator_without_adverse_event_case_count")
        event_norm = norm_text(row["adverse_event_name"])
        all_event_cases = event_cases.get(event_norm, set())
        non_target_event_case_count = len(all_event_cases & non_target_ps_cases)
        row.update(
            {
                "all_faers_primary_suspect_case_count": len(all_ps_cases),
                "all_faers_primary_suspect_adverse_event_case_count": len(all_event_cases),
                "non_target_primary_suspect_case_count": len(non_target_ps_cases),
                "non_target_primary_suspect_adverse_event_case_count": non_target_event_case_count,
                "non_target_primary_suspect_without_adverse_event_case_count": (
                    len(non_target_ps_cases) - non_target_event_case_count
                ),
            }
        )
        rows.append(row)

    sort_rows(rows)
    output_path = Path(output_tsv)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=ALL_FAERS_COUNT_FIELDNAMES, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)

    return {
        "rows": len(rows),
        "all_ps_cases": len(all_ps_cases),
        "target_ps_cases": len(target_ps_cases),
        "non_target_ps_cases": len(non_target_ps_cases),
        "tracked_event_names": len(event_name_by_norm),
        "matched_event_names": sum(1 for event_norm in event_name_by_norm if event_cases.get(event_norm)),
    }


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Write GLP-1 target ingredient/adverse-event counts with all-FAERS non-target comparator counts. "
            "The non-target comparator is primary-suspect FAERS cases that do not mention any target ingredient."
        )
    )
    parser.add_argument("--input-csv", required=True, help="Pair-level source CSV, such as glp1_target_faers.csv.")
    parser.add_argument("--drug-list", required=True, help="CSV with target ingredient RxCUIs.")
    parser.add_argument("--drug", action="append", required=True, help="Raw FAERS DRUG ASCII file. Repeat for multiple quarters.")
    parser.add_argument("--reac", action="append", required=True, help="Raw FAERS REAC ASCII file. Repeat for multiple quarters.")
    parser.add_argument("--output", required=True, help="Output TSV path.")
    args = parser.parse_args()

    summary = export_counts(args.input_csv, args.drug_list, args.drug, args.reac, args.output)
    print(f"Exported unique ingredient/adverse-event pairs: {summary['rows']}")
    print(f"All FAERS primary-suspect cases: {summary['all_ps_cases']:,}")
    print(f"Target primary-suspect cases detected: {summary['target_ps_cases']:,}")
    print(f"Non-target primary-suspect cases: {summary['non_target_ps_cases']:,}")
    print(f"Tracked target adverse-event names: {summary['tracked_event_names']:,}")
    print(f"Matched target adverse-event names in REAC: {summary['matched_event_names']:,}")
    print(f"Wrote: {args.output}")


if __name__ == "__main__":
    main()
