#!/usr/bin/env python3
"""Evaluate one-hop UMLS broader relations as an experimental MONDO fallback."""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from pathlib import Path

from _medgen_mapping import load_medgen_cui_index
from _mondo_xref_mapping import load_active_mondo_ids
from build_faers_snomed_candidates_by_source_csv import load_mondo_mapping_index
from build_glp1_snomed_parent_review import (
    load_meddra_names_by_snomed,
    load_snomed_name_hints,
    load_snomed_without_pre_parent_mondo,
)


def clean_bytes(value: bytes) -> str:
    return value.decode("latin-1", errors="replace").strip()


def load_source_cuis(
    mrconso: Path, snomed_codes: set[str]
) -> tuple[dict[str, set[str]], dict[str, str]]:
    """Use the active SNOMED fully specified-name CUI for each source code."""
    wanted = {code.encode("ascii") for code in snomed_codes}
    cuis: dict[str, set[str]] = defaultdict(set)
    labels: dict[str, str] = {}
    with mrconso.open("rb") as handle:
        for line in handle:
            row = line.rstrip(b"\r\n").split(b"|")
            if len(row) < 17 or row[11] != b"SNOMEDCT_US" or row[16] != b"N":
                continue
            code_value = row[9] if row[9] in wanted else row[13]
            if code_value not in wanted:
                continue
            code = clean_bytes(code_value)
            if row[12] == b"FN":
                cui = clean_bytes(row[0])
                cuis[code].add(cui)
                labels.setdefault(code, clean_bytes(row[14]))
    return cuis, labels


def load_broader_relations(
    mrrel: Path, source_cuis: set[str]
) -> dict[tuple[str, str], dict[str, set[str]]]:
    """Load one broader hop from right-hand sources on CHD/RN rows.

    MRREL's REL value describes CUI2 (right) relative to CUI1 (left).  A CHD
    or RN row therefore places the narrower/source concept in CUI2 and its
    broader concept in CUI1.  Restricting the scan to that canonical direction
    also avoids treating reciprocal PAR/RB rows as separate evidence.
    """
    wanted = {cui.encode("ascii") for cui in source_cuis}
    records: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(
        lambda: {"sabs": set(), "rels": set(), "relas": set()}
    )
    with mrrel.open("rb") as handle:
        for line in handle:
            row = line.rstrip(b"\r\n").split(b"|")
            if len(row) < 15 or row[14] != b"N":
                continue
            cui1, rel, cui2 = row[0], row[3], row[4]
            if cui2 not in wanted or rel not in {b"CHD", b"RN"} or cui1 == cui2:
                continue
            source, broader = cui2, cui1
            key = (clean_bytes(source), clean_bytes(broader))
            record = records[key]
            record["sabs"].add(clean_bytes(row[10]))
            record["rels"].add(clean_bytes(rel))
            rela = clean_bytes(row[7])
            if rela:
                record["relas"].add(rela)
    return records


def load_cui_labels(mrconso: Path, cuis: set[str]) -> dict[str, str]:
    wanted = {cui.encode("ascii") for cui in cuis}
    candidates: dict[str, list[tuple[tuple[int, int, str], str]]] = defaultdict(list)
    with mrconso.open("rb") as handle:
        for line in handle:
            row = line.rstrip(b"\r\n").split(b"|")
            if (
                len(row) < 17
                or row[0] not in wanted
                or row[1] != b"ENG"
                or row[16] != b"N"
            ):
                continue
            cui = clean_bytes(row[0])
            label = clean_bytes(row[14])
            if not label:
                continue
            priority = (
                0 if row[6] == b"Y" else 1,
                0 if row[12] in {b"PT", b"PN"} else 1,
                label.casefold(),
            )
            candidates[cui].append((priority, label))
    return {
        cui: min(values, key=lambda item: item[0])[1]
        for cui, values in candidates.items()
    }


def load_semantic_types(mrsty: Path, cuis: set[str]) -> dict[str, set[str]]:
    wanted = {cui.encode("ascii") for cui in cuis}
    types: dict[str, set[str]] = defaultdict(set)
    with mrsty.open("rb") as handle:
        for line in handle:
            row = line.rstrip(b"\r\n").split(b"|")
            if len(row) >= 4 and row[0] in wanted:
                types[clean_bytes(row[0])].add(clean_bytes(row[3]))
    return types


def load_mondo_labels(mondo_obo: Path) -> dict[str, str]:
    labels = {}
    current = ""
    with mondo_obo.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.rstrip("\n")
            if line == "[Term]":
                current = ""
            elif line.startswith("id: MONDO:"):
                current = line.split("id: ", 1)[1].strip()
            elif current and line.startswith("name: "):
                labels[current] = line.split("name: ", 1)[1].strip()
    return labels


def current_full_unmapped_snomed(summary_csv: Path) -> set[str]:
    result = set()
    with summary_csv.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if row.get("source_vocab") == "SCTID" and row.get("maps_to_mondo") == "no":
                code = (row.get("source_code") or "").strip()
                if code:
                    result.add(code)
    return result


def evaluate(
    summary_csv: Path,
    mapped_csv: Path,
    mrconso: Path,
    mrrel: Path,
    mrsty: Path,
    medgen: Path,
    mondo_mapping_dir: Path,
    mondo_obo: Path,
    output_csv: Path,
) -> dict[str, int]:
    source_codes = load_snomed_without_pre_parent_mondo(summary_csv)
    still_unmapped = current_full_unmapped_snomed(summary_csv)
    meddra_names = load_meddra_names_by_snomed(mapped_csv, source_codes)
    snomed_hints = load_snomed_name_hints(mapped_csv, source_codes)
    source_cuis_by_code, umls_snomed_labels = load_source_cuis(mrconso, source_codes)
    source_cuis = {cui for values in source_cuis_by_code.values() for cui in values}
    relations = load_broader_relations(mrrel, source_cuis)
    broader_cuis = {broader for _, broader in relations}
    cui_labels = load_cui_labels(mrconso, source_cuis | broader_cuis)
    semantic_types = load_semantic_types(mrsty, source_cuis | broader_cuis)

    active_mondo = load_active_mondo_ids(mondo_obo)
    mondo_records = load_mondo_mapping_index(
        sorted(mondo_mapping_dir.glob("*.sssom.tsv")),
        active_mondo_ids=active_mondo,
    )
    medgen_index = load_medgen_cui_index(medgen, target_cuis=broader_cuis)
    mondo_labels = load_mondo_labels(mondo_obo)

    targets_by_cui: dict[str, dict[str, dict[str, set[str]]]] = defaultdict(
        lambda: defaultdict(lambda: {"sources": set(), "predicates": set()})
    )
    for cui in broader_cuis:
        for mapping in mondo_records["object_to_mondo"].get(f"UMLS:{cui}", []):
            target = mapping.get("mondo_id", "")
            if not target:
                continue
            record = targets_by_cui[cui][target]
            record["sources"].add(mapping.get("source_file", ""))
            record["predicates"].add(mapping.get("predicate", ""))
        for target in medgen_index.get(cui, {}).get("mondo_ids", set()):
            if target not in active_mondo:
                continue
            record = targets_by_cui[cui][target]
            record["sources"].add(medgen.name)
            record["predicates"].add("MedGen:same-CUI")

    source_codes_by_cui: dict[str, set[str]] = defaultdict(set)
    for code, cuis in source_cuis_by_code.items():
        for cui in cuis:
            source_codes_by_cui[cui].add(code)

    rows = []
    rescued_codes = set()
    incremental_codes = set()
    for (source_cui, broader_cui), relation in relations.items():
        targets = targets_by_cui.get(broader_cui, {})
        if not targets:
            continue
        shared_types = semantic_types.get(source_cui, set()) & semantic_types.get(
            broader_cui, set()
        )
        for code in sorted(source_codes_by_cui[source_cui]):
            rescued_codes.add(code)
            if code in still_unmapped:
                incremental_codes.add(code)
            source_names = sorted(meddra_names.get(code) or {""}, key=str.casefold)
            for target, target_evidence in sorted(targets.items()):
                for meddra_name in source_names:
                    rows.append(
                        {
                            "source_meddra_string": meddra_name,
                            "source_snomed_code": code,
                            "source_snomed_string": snomed_hints.get(code)
                            or umls_snomed_labels.get(code, ""),
                            "source_umls_cui": source_cui,
                            "source_semantic_types": " | ".join(
                                sorted(semantic_types.get(source_cui, set()))
                            ),
                            "broader_umls_cui": broader_cui,
                            "broader_umls_string": cui_labels.get(broader_cui, ""),
                            "broader_semantic_types": " | ".join(
                                sorted(semantic_types.get(broader_cui, set()))
                            ),
                            "shared_semantic_type": "yes" if shared_types else "no",
                            "shared_semantic_types": " | ".join(sorted(shared_types)),
                            "relationship_sources": " | ".join(
                                sorted(value for value in relation["sabs"] if value)
                            ),
                            "relationship_types": " | ".join(
                                sorted(relation["rels"] | relation["relas"])
                            ),
                            "mondo_id": target,
                            "mondo_string": mondo_labels.get(target, target),
                            "mondo_mapping_sources": " | ".join(
                                sorted(
                                    value
                                    for value in target_evidence["sources"]
                                    if value
                                )
                            ),
                            "mondo_mapping_predicates": " | ".join(
                                sorted(
                                    value
                                    for value in target_evidence["predicates"]
                                    if value
                                )
                            ),
                            "new_beyond_snomed_parent_graph": (
                                "yes" if code in still_unmapped else "no"
                            ),
                            "mapping_scope": "broader_or_related:umls_1_hop",
                        }
                    )

    rows.sort(
        key=lambda row: (
            row["source_meddra_string"].casefold(),
            row["source_snomed_code"],
            row["broader_umls_string"].casefold(),
            row["mondo_id"],
        )
    )
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["source_snomed_code"])
        writer.writeheader()
        writer.writerows(rows)

    return {
        "source_snomed_without_pre_parent_mondo": len(source_codes),
        "source_snomed_with_canonical_umls_cui": len(source_cuis_by_code),
        "source_snomed_missing_canonical_umls_cui": len(source_codes - set(source_cuis_by_code)),
        "distinct_umls_broader_concept_pairs": len(relations),
        "source_snomed_with_umls_broader_mondo_candidate": len(rescued_codes),
        "source_snomed_new_beyond_snomed_parent_graph": len(incremental_codes),
        "candidate_rows": len(rows),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary-csv", type=Path, required=True)
    parser.add_argument("--mapped-csv", type=Path, required=True)
    parser.add_argument("--mrconso", type=Path, required=True)
    parser.add_argument("--mrrel", type=Path, required=True)
    parser.add_argument("--mrsty", type=Path, required=True)
    parser.add_argument("--medgen", type=Path, required=True)
    parser.add_argument("--mondo-mapping-dir", type=Path, required=True)
    parser.add_argument("--mondo-obo", type=Path, required=True)
    parser.add_argument("--output-csv", type=Path, required=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    metrics = evaluate(
        args.summary_csv,
        args.mapped_csv,
        args.mrconso,
        args.mrrel,
        args.mrsty,
        args.medgen,
        args.mondo_mapping_dir,
        args.mondo_obo,
        args.output_csv,
    )
    for key, value in metrics.items():
        print(f"{key}={value}")
    print(f"Wrote {args.output_csv}")


if __name__ == "__main__":
    main()
