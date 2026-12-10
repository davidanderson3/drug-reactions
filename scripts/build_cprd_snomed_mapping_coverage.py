#!/usr/bin/env python3
"""Measure MedDRA and MONDO coverage for the current CPRD adverse-event list."""

import argparse
import csv
import gzip
import pickle
import re
from collections import defaultdict
from pathlib import Path

from _mapping_exclusions import (
    DEFAULT_MONDO_SNOMED_EXCLUSIONS,
    is_excluded_mondo_snomed_pair,
    load_mondo_snomed_exclusions,
)
from _medgen_mapping import DEFAULT_MEDGEN_ID_MAPPINGS, load_medgen_cui_index
from _mondo_xref_mapping import (
    load_active_mondo_ids,
    load_mondo_exact_mapping_index,
)
from build_faers_snomed_candidates_by_source_csv import load_mondo_mapping_index
from snomed_combined_coverage import (
    load_mdr_to_snomed_from_meddra_map,
    load_mdr_to_snomed_from_ohdsi_cached,
    load_mdr_to_snomed_from_snomed_map,
)


REPO_ROOT = Path(__file__).resolve().parents[1]


def direct_mondo_mappings_for_seeds(seeds, mondo_index):
    """Collect only seed-to-MONDO edges; MONDO terms are terminal nodes.

    A mapping target must never be traversed back through its other xrefs.  That
    recursive component behavior made shared ICD/MeSH identifiers act as
    equivalence junctions between unrelated diseases.
    """

    result: dict[str, set[str]] = defaultdict(set)
    for seed in sorted(set(seeds)):
        for mapping in mondo_index["object_to_mondo"].get(seed, ()):
            mondo_id = (mapping.get("mondo_id") or "").strip()
            if not mondo_id:
                continue
            predicate = (mapping.get("predicate") or "unspecified").strip()
            result[mondo_id].add(
                f"{seed} --{predicate}--> {mondo_id}"
            )
    return result


def parse_cprd_snomed(path: Path) -> dict[str, str]:
    result = {}
    invalid = []
    pattern = re.compile(r"^SNOMED-CT\s+(\d+):\s*(.+)$", re.IGNORECASE)
    for line_number, raw_line in enumerate(
        path.read_text(encoding="utf-8-sig").splitlines(), 1
    ):
        line = raw_line.strip().strip('"').strip()
        if not line:
            continue
        match = pattern.match(line)
        if not match:
            invalid.append(line_number)
            continue
        result.setdefault(match.group(1), match.group(2).strip())
    if invalid:
        raise ValueError(
            f"Unrecognized CPRD rows in {path} at lines: "
            + ", ".join(str(value) for value in invalid)
        )
    if not result:
        raise ValueError(f"No SNOMED CT codes found in {path}")
    return result


def load_umls_indexes(cache_path: Path):
    with gzip.open(cache_path, "rb") as handle:
        index = pickle.load(handle)
    snomed_by_cui = index.get("snomed_by_cui", {})
    mdr_by_cui = index.get("mdr_by_cui", {})
    if not snomed_by_cui or not mdr_by_cui:
        raise ValueError(f"SNOMED/MedDRA CUI sections missing from {cache_path}")

    cuis_by_snomed = defaultdict(set)
    cuis_by_meddra = defaultdict(set)
    active_snomed_codes = set()
    active_meddra_codes = set()
    meddra_names = {}
    for cui, entries in snomed_by_cui.items():
        for entry in entries:
            code = (entry.get("code") or "").strip()
            if code:
                active_snomed_codes.add(code)
                cuis_by_snomed[code].add(cui)
    for cui, entries in mdr_by_cui.items():
        for entry in entries:
            code = (entry.get("code") or "").strip()
            if not code:
                continue
            active_meddra_codes.add(code)
            cuis_by_meddra[code].add(cui)
            name = (entry.get("str") or "").strip()
            if name:
                meddra_names.setdefault(code, name)
    return (
        snomed_by_cui,
        mdr_by_cui,
        cuis_by_snomed,
        cuis_by_meddra,
        active_snomed_codes,
        active_meddra_codes,
        meddra_names,
    )


def collect_meddra_mappings(
    cprd_codes,
    snomed_by_cui,
    mdr_by_cui,
    active_meddra_codes,
    meddra_map_path,
    snomed_map_path,
    ohdsi_concept_path,
    ohdsi_relationship_path,
    ohdsi_cache_path,
):
    targets = defaultdict(set)
    sources = defaultdict(set)

    for cui, snomed_entries in snomed_by_cui.items():
        source_codes = {
            (entry.get("code") or "").strip() for entry in snomed_entries
        } & set(cprd_codes)
        if not source_codes:
            continue
        meddra_codes = {
            (entry.get("code") or "").strip()
            for entry in mdr_by_cui.get(cui, ())
            if (entry.get("code") or "").strip() in active_meddra_codes
        }
        for snomed_code in source_codes:
            targets[snomed_code].update(meddra_codes)
            if meddra_codes:
                sources[snomed_code].add("UMLS same CUI")

    mappings = [
        (
            "MedDRA-to-SNOMED map",
            load_mdr_to_snomed_from_meddra_map(meddra_map_path),
        ),
        (
            "SNOMED-to-MedDRA map",
            load_mdr_to_snomed_from_snomed_map(snomed_map_path),
        ),
    ]
    ohdsi = load_mdr_to_snomed_from_ohdsi_cached(
        ohdsi_concept_path,
        ohdsi_relationship_path,
        ohdsi_cache_path,
    )
    for label, mapping in mappings:
        for meddra_code, snomed_codes in mapping.items():
            if meddra_code not in active_meddra_codes:
                continue
            for snomed_code in set(snomed_codes) & set(cprd_codes):
                targets[snomed_code].add(meddra_code)
                sources[snomed_code].add(label)
    for meddra_code, relationship_groups in ohdsi.items():
        if meddra_code not in active_meddra_codes:
            continue
        for relationship, snomed_codes in relationship_groups.items():
            for snomed_code in set(snomed_codes) & set(cprd_codes):
                targets[snomed_code].add(meddra_code)
                sources[snomed_code].add(f"OHDSI {relationship}")
    return targets, sources


def write_coverage(args) -> None:
    required = [
        args.cprd,
        args.mrconso_cache,
        args.medgen_id_mappings,
        args.mondo_obo,
        args.meddra_map,
        args.snomed_map,
        args.ohdsi_concept,
        args.ohdsi_relationship,
    ]
    missing = [str(path) for path in required if not Path(path).exists()]
    mondo_paths = sorted(Path(args.mondo_mappings_dir).glob("*.sssom.tsv"))
    if not mondo_paths:
        missing.append(f"{args.mondo_mappings_dir}/*.sssom.tsv")
    if missing:
        raise FileNotFoundError("Missing CPRD mapping sources: " + ", ".join(missing))

    cprd = parse_cprd_snomed(Path(args.cprd))
    (
        snomed_by_cui,
        mdr_by_cui,
        cuis_by_snomed,
        _cuis_by_meddra,
        active_snomed_codes,
        active_meddra_codes,
        meddra_names,
    ) = load_umls_indexes(Path(args.mrconso_cache))
    meddra_targets, meddra_sources = collect_meddra_mappings(
        cprd,
        snomed_by_cui,
        mdr_by_cui,
        active_meddra_codes,
        Path(args.meddra_map),
        Path(args.snomed_map),
        Path(args.ohdsi_concept),
        Path(args.ohdsi_relationship),
        Path(args.ohdsi_cache),
    )

    relevant_cuis = {cui for code in cprd for cui in cuis_by_snomed.get(code, ())}
    medgen_index = load_medgen_cui_index(
        Path(args.medgen_id_mappings), target_cuis=relevant_cuis
    )
    active_mondo_ids = load_active_mondo_ids(Path(args.mondo_obo))
    expanded_index = load_mondo_mapping_index(
        mondo_paths,
        active_mondo_ids=active_mondo_ids,
        active_snomed_codes=active_snomed_codes,
    )
    exact_index = load_mondo_exact_mapping_index(
        mondo_paths,
        active_mondo_ids=active_mondo_ids,
        active_snomed_codes=active_snomed_codes,
    )
    exclusions = load_mondo_snomed_exclusions(args.mapping_exclusions)

    mondo_names = {}
    for index in (expanded_index, exact_index):
        for mappings in index["object_to_mondo"].values():
            for mapping in mappings:
                name = (mapping.get("mondo_name") or "").strip()
                if name:
                    mondo_names.setdefault(mapping["mondo_id"], name)

    output_rows = []
    for snomed_code, snomed_name in cprd.items():
        mapped_meddra = set(meddra_targets.get(snomed_code, ()))
        bridge_cuis = set(cuis_by_snomed.get(snomed_code, ()))
        # Only the source SNOMED code's own active CUIs are equivalence seeds.
        # MedDRA and arbitrary MedGen external IDs are useful evidence, but are
        # not safe endpoints for a second MONDO lookup.
        seeds = {f"SCTID:{snomed_code}"}
        seeds.update(f"UMLS:{cui}" for cui in bridge_cuis)
        expanded_evidence = direct_mondo_mappings_for_seeds(seeds, expanded_index)
        exact_evidence = direct_mondo_mappings_for_seeds(seeds, exact_index)
        for cui in bridge_cuis:
            for mondo_id in set(medgen_index.get(cui, {}).get("mondo_ids", ())):
                if mondo_id not in active_mondo_ids:
                    continue
                path = f"SCTID:{snomed_code} -> UMLS:{cui} --MedGen same-CUI--> {mondo_id}"
                expanded_evidence[mondo_id].add(path)
                exact_evidence[mondo_id].add(path)

        if snomed_code not in active_snomed_codes:
            expanded_evidence.clear()
            exact_evidence.clear()
        for mondo_id in list(expanded_evidence):
            if is_excluded_mondo_snomed_pair(exclusions, mondo_id, snomed_code):
                expanded_evidence.pop(mondo_id, None)
                exact_evidence.pop(mondo_id, None)

        expanded_mondo = set(expanded_evidence)
        exact_mondo = set(exact_evidence)
        broader_only = expanded_mondo - exact_mondo
        output_rows.append(
            {
                "cprd_snomed_code": snomed_code,
                "cprd_snomed_name": snomed_name,
                "active_in_umls_snomedct_us": (
                    "yes" if snomed_code in active_snomed_codes else "no"
                ),
                "maps_to_meddra": "yes" if mapped_meddra else "no",
                "meddra_code_count": str(len(mapped_meddra)),
                "meddra_codes": " | ".join(sorted(mapped_meddra)),
                "meddra_names": " | ".join(
                    meddra_names.get(code, code) for code in sorted(mapped_meddra)
                ),
                "meddra_mapping_sources": " | ".join(
                    sorted(meddra_sources.get(snomed_code, ()))
                ),
                "maps_to_mondo": "yes" if expanded_mondo else "no",
                "maps_to_mondo_exact": "yes" if exact_mondo else "no",
                "maps_to_mondo_broader_only": (
                    "yes" if expanded_mondo and not exact_mondo else "no"
                ),
                "mondo_target_count": str(len(expanded_mondo)),
                "mondo_ids": " | ".join(sorted(expanded_mondo)),
                "mondo_names": " | ".join(
                    mondo_names.get(code, code) for code in sorted(expanded_mondo)
                ),
                "exact_mondo_target_count": str(len(exact_mondo)),
                "exact_mondo_ids": " | ".join(sorted(exact_mondo)),
                "exact_mondo_mapping_paths": " | ".join(
                    sorted(
                        path
                        for mondo_id in exact_mondo
                        for path in exact_evidence[mondo_id]
                    )
                ),
                "broader_or_related_mondo_target_count": str(len(broader_only)),
                "broader_or_related_mondo_ids": " | ".join(sorted(broader_only)),
                "broader_or_related_mondo_mapping_paths": " | ".join(
                    sorted(
                        path
                        for mondo_id in broader_only
                        for path in expanded_evidence[mondo_id]
                    )
                ),
            }
        )

    total = len(output_rows)
    active = sum(row["active_in_umls_snomedct_us"] == "yes" for row in output_rows)
    maps_meddra = sum(row["maps_to_meddra"] == "yes" for row in output_rows)
    maps_mondo = sum(row["maps_to_mondo"] == "yes" for row in output_rows)
    exact_mondo = sum(row["maps_to_mondo_exact"] == "yes" for row in output_rows)
    broader_mondo = sum(
        row["maps_to_mondo_broader_only"] == "yes" for row in output_rows
    )
    both = sum(
        row["maps_to_meddra"] == "yes" and row["maps_to_mondo"] == "yes"
        for row in output_rows
    )
    meddra_only = sum(
        row["maps_to_meddra"] == "yes" and row["maps_to_mondo"] == "no"
        for row in output_rows
    )
    mondo_only = sum(
        row["maps_to_meddra"] == "no" and row["maps_to_mondo"] == "yes"
        for row in output_rows
    )
    neither = total - both - meddra_only - mondo_only
    metrics = [
        ("cprd_snomed_codes_total", total),
        ("cprd_snomed_codes_active_in_umls", active),
        ("cprd_snomed_codes_map_to_meddra", maps_meddra),
        ("cprd_snomed_codes_map_to_mondo", maps_mondo),
        ("cprd_snomed_codes_map_to_mondo_exact", exact_mondo),
        ("cprd_snomed_codes_map_to_mondo_broader_only", broader_mondo),
        ("cprd_snomed_codes_map_to_both_meddra_and_mondo", both),
        ("cprd_snomed_codes_map_to_meddra_only", meddra_only),
        ("cprd_snomed_codes_map_to_mondo_only", mondo_only),
        ("cprd_snomed_codes_map_to_neither", neither),
    ]

    Path(args.output_csv).parent.mkdir(parents=True, exist_ok=True)
    with Path(args.output_csv).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(output_rows[0]))
        writer.writeheader()
        writer.writerows(output_rows)
    with Path(args.counts_csv).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["metric", "value"])
        writer.writerows(metrics)
    print(f"Wrote {args.output_csv}: {total} CPRD SNOMED codes")
    print(f"Wrote {args.counts_csv}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cprd", type=Path, default=REPO_ROOT / "AdverseEvents_v2.txt"
    )
    parser.add_argument(
        "--mrconso-cache", type=Path, default=REPO_ROOT / "outputs/cache/mrconso_cache.pkl.gz"
    )
    parser.add_argument(
        "--medgen-id-mappings", type=Path, default=Path(DEFAULT_MEDGEN_ID_MAPPINGS)
    )
    parser.add_argument(
        "--mondo-mappings-dir", type=Path, default=REPO_ROOT / "outputs/cache/mondo_mappings"
    )
    parser.add_argument("--mondo-obo", type=Path, default=REPO_ROOT / "outputs/cache/mondo.obo")
    parser.add_argument(
        "--meddra-map", type=Path, default=REPO_ROOT / "data/reference/mappings/MedDRA - SNOMED Map.csv"
    )
    parser.add_argument(
        "--snomed-map", type=Path, default=REPO_ROOT / "data/reference/mappings/SNOMED - MedDRA Map.csv"
    )
    parser.add_argument(
        "--ohdsi-concept", type=Path, default=REPO_ROOT / "data/reference/ohdsi/CONCEPT.csv"
    )
    parser.add_argument(
        "--ohdsi-relationship", type=Path, default=REPO_ROOT / "data/reference/ohdsi/CONCEPT_RELATIONSHIP.csv"
    )
    parser.add_argument(
        "--ohdsi-cache", type=Path, default=REPO_ROOT / "outputs/cache/ohdsi_meddra_snomed_map.pkl.gz"
    )
    parser.add_argument(
        "--output-csv", type=Path, default=REPO_ROOT / "outputs/reports/cprd_snomed_mapping_coverage.csv"
    )
    parser.add_argument(
        "--counts-csv", type=Path, default=REPO_ROOT / "outputs/reports/cprd_snomed_mapping_coverage_counts.csv"
    )
    parser.add_argument(
        "--mapping-exclusions",
        type=Path,
        default=Path(DEFAULT_MONDO_SNOMED_EXCLUSIONS),
        help="Reviewed MONDO/SNOMED pairs that must not enter load-ready exports.",
    )
    return parser.parse_args()


def main() -> None:
    write_coverage(parse_args())


if __name__ == "__main__":
    main()
