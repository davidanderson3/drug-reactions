#!/usr/bin/env python3
"""Export load-ready REAL-KG/other-KG MONDO-to-SNOMED mapping files.

The exports retain only mapped pairs.  Their ``mapping_basis`` is ``exact``
only when a route has an exact pre-parent mapping.  Broader/related routes and
every route that uses one hierarchy edge have an ``approximate`` mapping basis.

Six direction-specific CSV/XLSX/HTML bundles are written:

* REAL-KG SNOMED CT -> Cell KG MONDO
* REAL-KG SNOMED CT -> NCBI KG MONDO
* Cell KG MONDO -> REAL-KG SNOMED CT
* NCBI KG MONDO -> REAL-KG SNOMED CT
* Cell KG MONDO -> entire SNOMED CT
* NCBI KG MONDO -> entire SNOMED CT

The first three use the FAERS/CPRD union and optionally one active, directed
SNOMED CT parent.  The last two use the full MONDO/SNOMED bridge and, only for
a KG MONDO concept without a direct bridge, can use an exact bridge on its
immediate MONDO parent as an approximate fallback.  Hierarchy routes are
never promoted to exact mappings and are never stacked.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import pickle
from collections import defaultdict
from datetime import date
from html import escape
from pathlib import Path

import xlsxwriter

from _mapping_exclusions import (
    DEFAULT_MONDO_SNOMED_EXCLUSIONS,
    is_excluded_mondo_snomed_pair,
    load_mondo_snomed_exclusions,
)
from build_faers_cprd_cell_kg_snomed_parent_report import build_mapping_rows
from build_glp1_path_provenance_report import load_kg_mondo_ids
from evaluate_faers_cprd_mondo_parent import (
    load_exact_pre_parent_targets,
    load_mondo_hierarchy,
    load_union_workbook,
)
from _paths import default_snomed_snapshot_root


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = REPO_ROOT / "outputs/reports/cross_kg_mapping_files"

EXPORT_SPECS = (
    {
        "key": "real_kg_snomed_to_cell_kg_mondo",
        "title": "REAL-KG SNOMED CT to Cell KG MONDO",
        "kg_source": "CELL_KG",
        "dataset": "real_kg",
        "direction": "snomed_to_mondo",
        "denominator_kind": "snomed",
        "direct_scope": "pre_parent",
        "expanded_scope": "one_hop_snomed_parent",
    },
    {
        "key": "real_kg_snomed_to_ncbi_kg_mondo",
        "title": "REAL-KG SNOMED CT to NCBI KG MONDO",
        "kg_source": "NCBI_KG",
        "dataset": "real_kg",
        "direction": "snomed_to_mondo",
        "denominator_kind": "snomed",
        "direct_scope": "pre_parent",
        "expanded_scope": "one_hop_snomed_parent",
    },
    {
        "key": "cell_kg_mondo_to_real_kg_snomed",
        "title": "Cell KG MONDO to REAL-KG SNOMED CT",
        "kg_source": "CELL_KG",
        "dataset": "real_kg",
        "direction": "mondo_to_snomed",
        "denominator_kind": "mondo",
        "direct_scope": "pre_parent",
        "expanded_scope": "one_hop_snomed_parent",
    },
    {
        "key": "ncbi_kg_mondo_to_real_kg_snomed",
        "title": "NCBI KG MONDO to REAL-KG SNOMED CT",
        "kg_source": "NCBI_KG",
        "dataset": "real_kg",
        "direction": "mondo_to_snomed",
        "denominator_kind": "mondo",
        "direct_scope": "pre_parent",
        "expanded_scope": "one_hop_snomed_parent",
    },
    {
        "key": "cell_kg_mondo_to_entire_snomed_ct",
        "title": "Cell KG MONDO to entire SNOMED CT",
        "kg_source": "CELL_KG",
        "dataset": "entire_snomed",
        "direction": "mondo_to_snomed",
        "denominator_kind": "mondo",
        "direct_scope": "direct_bridge",
        "expanded_scope": "one_hop_mondo_parent",
    },
    {
        "key": "ncbi_kg_mondo_to_entire_snomed_ct",
        "title": "NCBI KG MONDO to entire SNOMED CT",
        "kg_source": "NCBI_KG",
        "dataset": "entire_snomed",
        "direction": "mondo_to_snomed",
        "denominator_kind": "mondo",
        "direct_scope": "direct_bridge",
        "expanded_scope": "one_hop_mondo_parent",
    },
)

OUTPUT_FIELDS = [
    "subject_id",
    "subject_name",
    "object_id",
    "object_name",
    "kg_source",
    "mapping_basis",
    "real_kg_source_set",
    "real_kg_snomed_code",
    "hierarchy_child_snomed_code",
    "hierarchy_child_snomed_name",
    "snomed_parent_code",
    "snomed_parent_name",
    "mapped_mondo_parent_id",
    "mapped_mondo_parent_name",
    "mapping_path",
    "snomed_suppress_flags",
]


def clean(value) -> str:
    return str(value or "").strip()


def split_ids(value) -> set[str]:
    return {part.strip() for part in clean(value).split("|") if part.strip()}


def join(values) -> str:
    return " | ".join(sorted({clean(value) for value in values if clean(value)}))


def numeric_key(value: str):
    value = clean(value)
    return (0, int(value)) if value.isdigit() else (1, value)


def pct(numerator: int, denominator: int) -> str:
    return f"{100 * numerator / denominator:.1f}%" if denominator else "0.0%"


def load_active_snomed_codes(cache_path: Path) -> set[str]:
    with gzip.open(cache_path, "rb") as handle:
        index = pickle.load(handle)
    result = {
        clean(entry.get("code"))
        for entries in index.get("snomed_by_cui", {}).values()
        for entry in entries
        if clean(entry.get("code"))
    }
    if not result:
        raise ValueError(f"No active SNOMEDCT_US codes found in {cache_path}")
    return result


def load_parent_delta_targets(path: Path) -> dict[str, set[str]]:
    targets: dict[str, set[str]] = defaultdict(set)
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if clean(row.get("mapped_mondo_origin")) != "snomed_parent":
                continue
            code = clean(row.get("snomed_code"))
            target = clean(row.get("mapped_mondo_id"))
            if code and target:
                targets[code].add(target)
    return targets


def load_expected_real_kg_counts(path: Path) -> dict[tuple[str, str, str], int]:
    result = {}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            group = clean(row.get("metric_group"))
            kg_source = clean(row.get("kg_source"))
            scope = clean(row.get("scope"))
            if group in {"snomed_to_kg", "kg_to_snomed"} and kg_source:
                result[(group, kg_source, scope)] = int(clean(row.get("count")) or 0)
    return result


def load_pre_parent_evidence(faers_paths: Path, cprd_coverage: Path):
    evidence: dict[tuple[str, str], dict[str, set[str] | str]] = defaultdict(
        lambda: {
            "sources": set(),
            "scopes": set(),
            "predicates": set(),
            "paths": set(),
        }
    )
    with faers_paths.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if clean(row.get("source_vocab")) != "SCTID":
                continue
            if clean(row.get("target_vocab")) != "MONDO":
                continue
            code = clean(row.get("source_code"))
            target = clean(row.get("target_id"))
            if not code or not target:
                continue
            entry = evidence[(code, target)]
            entry["sources"].add("FAERS path provenance")
            scope = clean(row.get("mapping_scope"))
            if scope:
                entry["scopes"].add(scope)
                entry["predicates"].add(scope)
            node_path = clean(row.get("node_path"))
            if node_path:
                entry["paths"].add(node_path)

    with cprd_coverage.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            code = clean(row.get("cprd_snomed_code"))
            exact = split_ids(row.get("exact_mondo_ids"))
            broader = split_ids(row.get("broader_or_related_mondo_ids"))
            for target in exact | broader:
                entry = evidence[(code, target)]
                entry["sources"].add("CPRD SNOMED mapping coverage")
                scope = "exact" if target in exact else "broader_or_related"
                entry["scopes"].add(scope)
                entry["predicates"].add(scope)
                path_column = (
                    "exact_mondo_mapping_paths"
                    if target in exact
                    else "broader_or_related_mondo_mapping_paths"
                )
                for path in split_ids(row.get(path_column)):
                    if path.endswith(target):
                        entry["paths"].add(path)
    return evidence


def select_path(paths: set[str]) -> str:
    if not paths:
        return ""
    return min(paths, key=lambda value: (value.count(" -> "), len(value), value))


def build_real_kg_pairs(args, kg_sources, mondo_labels):
    union = load_union_workbook(args.union_workbook)
    union_codes = set(union)
    active_snomed_codes = load_active_snomed_codes(args.mrconso_cache)
    exact_targets = load_exact_pre_parent_targets(
        args.faers_paths, args.cprd_coverage, union_codes
    )
    evidence = load_pre_parent_evidence(args.faers_paths, args.cprd_coverage)
    exclusions = load_mondo_snomed_exclusions(args.mapping_exclusions)

    pairs = {}
    for code in sorted(union, key=numeric_key):
        if code not in active_snomed_codes:
            continue
        for mondo_id in sorted(union[code]["MONDO"]):
            if is_excluded_mondo_snomed_pair(exclusions, mondo_id, code):
                continue
            item = evidence.get((code, mondo_id), {})
            is_exact = mondo_id in exact_targets.get(code, set())
            pairs[(code, mondo_id)] = {
                "snomed_code": code,
                "snomed_name": union[code]["name"],
                "mondo_id": mondo_id,
                "mondo_name": mondo_labels.get(mondo_id, ""),
                "mapping_basis": "exact" if is_exact else "approximate",
                "coverage_scope": "pre_parent",
                "real_kg_source_set": union[code]["source_set"],
                "hierarchy_child_snomed_code": "",
                "hierarchy_child_snomed_name": "",
                "snomed_parent_code": "",
                "snomed_parent_name": "",
                "mapped_mondo_parent_id": "",
                "mapped_mondo_parent_name": "",
                "mapping_predicates": join(item.get("predicates", set())),
                "evidence_sources": join(item.get("sources", set())),
                "mapping_path": select_path(item.get("paths", set())),
                "snomed_suppress_flags": "N",
            }

    kg_union = set().union(*(set(values) for values in kg_sources.values()))
    parent_targets = {
        code: targets & kg_union
        for code, targets in load_parent_delta_targets(args.parent_review).items()
        if targets & kg_union
    }
    parent_details, _relationship_path = build_mapping_rows(
        args, union, parent_targets, mondo_labels
    )
    for detail in parent_details:
        code = clean(detail.get("_source_snomed_code"))
        if code not in active_snomed_codes:
            continue
        mondo_id = clean(detail.get("cell_kg_mondo_id"))
        # A saved graph experiment can expose the same pair through both a
        # pre-parent and a parent-containing path.  Keep the stronger direct
        # relationship and use hierarchy expansion only for genuinely new
        # pairs.
        if (code, mondo_id) in pairs:
            continue
        hierarchy_child = clean(detail.get("child_snomed_code"))
        snomed_parent = clean(detail.get("parent_snomed_code"))
        if is_excluded_mondo_snomed_pair(exclusions, mondo_id, code):
            continue
        path_nodes = [f"SCTID:{code}"]
        if hierarchy_child and hierarchy_child != code:
            path_nodes.append(f"SCTID:{hierarchy_child} (same-CUI equivalent)")
        if snomed_parent:
            path_nodes.append(f"SCTID:{snomed_parent} (one is-a parent)")
        path_nodes.append(mondo_id)
        pairs[(code, mondo_id)] = {
            "snomed_code": code,
            "snomed_name": union[code]["name"],
            "mondo_id": mondo_id,
            "mondo_name": clean(detail.get("mondo_string")) or mondo_labels.get(mondo_id, ""),
            "mapping_basis": "approximate",
            "coverage_scope": "one_hop_snomed_parent",
            "real_kg_source_set": union[code]["source_set"],
            "hierarchy_child_snomed_code": hierarchy_child,
            "hierarchy_child_snomed_name": clean(detail.get("child_snomed_string")),
            "snomed_parent_code": snomed_parent,
            "snomed_parent_name": clean(detail.get("parent_snomed_string")),
            "mapped_mondo_parent_id": "",
            "mapped_mondo_parent_name": "",
            "mapping_predicates": "SNOMED CT is-a (one hop)",
            "evidence_sources": "active SNOMED CT RF2 parent + MONDO/MedGen graph",
            "mapping_path": " -> ".join(path_nodes),
            "snomed_suppress_flags": "N",
        }
    return list(pairs.values()), len(union)


def _new_bridge_aggregate(row):
    return {
        "snomed_code": clean(row.get("snomed_code")),
        "snomed_suppress_flags": set(),
        "mondo_id": clean(row.get("mondo_id")),
        "mondo_names": set(),
        "predicates": set(),
        "path_kinds": set(),
        "mapping_files": set(),
        "paths": [],
    }


def collapse_bridge_paths(
    rows,
    allowed_mondo_ids: set[str] | None = None,
    exclusions: set[tuple[str, str]] | None = None,
    require_active_snomed: bool = True,
):
    """Collapse path-level bridge evidence to one row per MONDO/SNOMED pair."""
    exclusions = set(exclusions or ())
    aggregate = {}
    snomed_names_by_code: dict[str, set[str]] = defaultdict(set)
    snomed_pt_names_by_code: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        mondo_id = clean(row.get("mondo_id"))
        snomed_code = clean(row.get("snomed_code"))
        if not mondo_id or not snomed_code:
            continue
        suppress_flags = split_ids(
            clean(row.get("snomed_suppress_flags")).replace(" | ", "|")
        )
        if require_active_snomed and "N" not in suppress_flags:
            continue
        snomed_name = clean(row.get("snomed_preferred_name"))
        if snomed_name:
            snomed_names_by_code[snomed_code].add(snomed_name)
            if "PT" in split_ids(row.get("snomed_ttys")):
                snomed_pt_names_by_code[snomed_code].add(snomed_name)
        if allowed_mondo_ids is not None and mondo_id not in allowed_mondo_ids:
            continue
        if is_excluded_mondo_snomed_pair(exclusions, mondo_id, snomed_code):
            continue
        key = (mondo_id, snomed_code)
        entry = aggregate.setdefault(key, _new_bridge_aggregate(row))
        entry["snomed_suppress_flags"].update(
            split_ids(clean(row.get("snomed_suppress_flags")).replace(" | ", "|"))
        )
        entry["mondo_names"].add(clean(row.get("mondo_name")))
        entry["predicates"].add(clean(row.get("predicate_label")))
        entry["path_kinds"].add(clean(row.get("path_kind")))
        entry["mapping_files"].add(clean(row.get("mapping_file")))
        entry["paths"].append(
            {
                "exact": clean(row.get("predicate_label")) == "exactMatch",
                "direct": clean(row.get("path_kind")) == "direct_mondo_snomed",
                "description": clean(row.get("path_description")),
            }
        )

    result = {}
    for key, entry in aggregate.items():
        # A SNOMED code can appear under multiple UMLS CUIs. Some of those
        # rows expose only a synonym, so joining every per-CUI "best" name
        # produces misleading multi-name labels. Prefer the code-level PT and
        # use one deterministic fallback only when UMLS has no active PT.
        snomed_code = entry["snomed_code"]
        pt_names = snomed_pt_names_by_code[snomed_code]
        if len(pt_names) > 1:
            raise ValueError(
                f"Multiple active SNOMED PT names for SCTID:{snomed_code}: "
                f"{join(pt_names)}"
            )
        name_candidates = pt_names or snomed_names_by_code[snomed_code]
        # Only a direct MONDO-to-SCTID exact assertion is loadable as exact.
        # An exact predicate elsewhere in a UMLS/source-xref route does not
        # establish endpoint equivalence.
        exact = any(path["exact"] and path["direct"] for path in entry["paths"])
        candidates = sorted(
            entry["paths"],
            key=lambda path: (
                0 if path["exact"] else 1,
                0 if path["direct"] else 1,
                len(path["description"]),
                path["description"],
            ),
        )
        result[key] = {
            "snomed_code": entry["snomed_code"],
            "snomed_name": min(name_candidates) if name_candidates else "",
            "mondo_id": entry["mondo_id"],
            "mondo_name": join(entry["mondo_names"]),
            "mapping_basis": "exact" if exact else "approximate",
            "coverage_scope": "direct_bridge",
            "real_kg_source_set": "",
            "hierarchy_child_snomed_code": "",
            "hierarchy_child_snomed_name": "",
            "snomed_parent_code": "",
            "snomed_parent_name": "",
            "mapped_mondo_parent_id": "",
            "mapped_mondo_parent_name": "",
            "mapping_predicates": join(entry["predicates"]),
            "evidence_sources": join(entry["path_kinds"] | entry["mapping_files"]),
            "mapping_path": candidates[0]["description"] if candidates else "",
            "snomed_suppress_flags": join(entry["snomed_suppress_flags"]),
        }
    return result


def add_one_hop_mondo_parent_pairs(
    direct_pairs,
    kg_ids,
    mondo_parents,
    mondo_labels,
    seed_pairs=None,
):
    """Use an exact immediate-parent bridge for otherwise unmapped KG IDs."""
    result = dict(direct_pairs)
    fallback_evidence: dict[tuple[str, str], list[dict]] = defaultdict(list)
    seed_pairs = direct_pairs if seed_pairs is None else seed_pairs
    exact_by_mondo: dict[str, list[dict]] = defaultdict(list)
    for (mapped_mondo, _snomed_code), row in seed_pairs.items():
        if row["mapping_basis"] != "exact":
            continue
        exact_by_mondo[mapped_mondo].append(row)

    directly_mapped_kg_ids = {mondo_id for mondo_id, _code in direct_pairs}
    for child_mondo in sorted(kg_ids - directly_mapped_kg_ids):
        for parent_mondo in mondo_parents.get(child_mondo, set()):
            for row in exact_by_mondo.get(parent_mondo, []):
                fallback_evidence[(child_mondo, row["snomed_code"])].append(row)

    for (child_mondo, snomed_code), parent_rows in fallback_evidence.items():
        parent_ids = {row["mondo_id"] for row in parent_rows}
        parent_names = {row["mondo_name"] for row in parent_rows}
        exemplar = sorted(
            parent_rows,
            key=lambda row: (row["mondo_id"], row["mapping_path"]),
        )[0]
        result[(child_mondo, snomed_code)] = {
            "snomed_code": snomed_code,
            "snomed_name": exemplar["snomed_name"],
            "mondo_id": child_mondo,
            "mondo_name": mondo_labels.get(child_mondo, ""),
            "mapping_basis": "approximate",
            "coverage_scope": "one_hop_mondo_parent",
            "real_kg_source_set": "",
            "hierarchy_child_snomed_code": "",
            "hierarchy_child_snomed_name": "",
            "snomed_parent_code": "",
            "snomed_parent_name": "",
            "mapped_mondo_parent_id": join(parent_ids),
            "mapped_mondo_parent_name": join(parent_names),
            "mapping_predicates": "MONDO is-a (one hop) | exactMatch",
            "evidence_sources": "MONDO hierarchy + exact parent MONDO-SNOMED bridge",
            "mapping_path": (
                f"{child_mondo} -> {join(parent_ids)} (one is-a parent) "
                f"-> SCTID:{snomed_code}"
            ),
            "snomed_suppress_flags": exemplar["snomed_suppress_flags"],
        }
    return result


def build_entire_snomed_pairs(args, kg_sources, mondo_parents, mondo_labels):
    exclusions = load_mondo_snomed_exclusions(args.mapping_exclusions)
    with args.bridge_paths.open(newline="", encoding="utf-8-sig") as handle:
        collapsed = collapse_bridge_paths(
            csv.DictReader(handle), exclusions=exclusions
        )
    result = {}
    for kg_name, kg_labels in kg_sources.items():
        direct = {
            key: row for key, row in collapsed.items() if key[0] in kg_labels
        }
        expanded = add_one_hop_mondo_parent_pairs(
            direct,
            set(kg_labels),
            mondo_parents,
            mondo_labels,
            seed_pairs=collapsed,
        )
        result[kg_name] = list(expanded.values())
    return result


def orient_pair(row, direction: str, kg_source: str) -> dict[str, str]:
    snomed_id = f"SCTID:{row['snomed_code']}"
    if direction == "snomed_to_mondo":
        subject_id, subject_name = snomed_id, row["snomed_name"]
        object_id, object_name = row["mondo_id"], row["mondo_name"]
    else:
        subject_id, subject_name = row["mondo_id"], row["mondo_name"]
        object_id, object_name = snomed_id, row["snomed_name"]
    return {
        "subject_id": subject_id,
        "subject_name": subject_name,
        "object_id": object_id,
        "object_name": object_name,
        "kg_source": kg_source,
        "mapping_basis": row["mapping_basis"],
        # Retained internally for directional coverage selection and sorting;
        # it is intentionally omitted from OUTPUT_FIELDS.
        "coverage_scope": row["coverage_scope"],
        "real_kg_source_set": row["real_kg_source_set"],
        "real_kg_snomed_code": (
            row["snomed_code"] if row["real_kg_source_set"] else ""
        ),
        "hierarchy_child_snomed_code": row["hierarchy_child_snomed_code"],
        "hierarchy_child_snomed_name": row["hierarchy_child_snomed_name"],
        "snomed_parent_code": row["snomed_parent_code"],
        "snomed_parent_name": row["snomed_parent_name"],
        "mapped_mondo_parent_id": row["mapped_mondo_parent_id"],
        "mapped_mondo_parent_name": row["mapped_mondo_parent_name"],
        "mapping_path": row["mapping_path"],
        "snomed_suppress_flags": row["snomed_suppress_flags"],
    }


def select_coverage_pairs(rows, spec, kg_ids):
    """Keep direct pairs plus hierarchy rows that add denominator coverage.

    This mirrors the earlier Cell KG parent-delta report: a hierarchy row is
    load-relevant here only when it makes a previously unmapped denominator
    identifier mappable.  Additional approximate targets for an identifier
    already covered directly are excluded.
    """
    selected = [row for row in rows if row["mondo_id"] in kg_ids]
    direct = [
        row for row in selected if row["coverage_scope"] == spec["direct_scope"]
    ]
    direct_ids = covered_ids(direct, spec["denominator_kind"])
    hierarchy = [
        row
        for row in selected
        if row["coverage_scope"] != spec["direct_scope"]
        and (
            row["snomed_code"]
            if spec["denominator_kind"] == "snomed"
            else row["mondo_id"]
        )
        not in direct_ids
    ]
    return direct + hierarchy


def filter_and_orient(rows, spec, kg_ids):
    selected = select_coverage_pairs(rows, spec, kg_ids)
    oriented = [
        orient_pair(row, spec["direction"], spec["kg_source"])
        for row in selected
    ]
    return sorted(
        oriented,
        key=lambda row: (
            row["subject_id"],
            row["object_id"],
            row["coverage_scope"],
        ),
    )


def covered_ids(rows, denominator_kind: str, direct_scope: str | None = None):
    selected = rows
    if direct_scope is not None:
        selected = [row for row in rows if row["coverage_scope"] == direct_scope]
    if denominator_kind == "snomed":
        return {row["snomed_code"] for row in selected}
    return {row["mondo_id"] for row in selected}


def coverage_rows(spec, pairs, denominator):
    direct_ids = covered_ids(
        pairs, spec["denominator_kind"], spec["direct_scope"]
    )
    expanded_ids = covered_ids(pairs, spec["denominator_kind"])
    direct_pairs = [
        row for row in pairs if row["coverage_scope"] == spec["direct_scope"]
    ]
    return [
        {
            "file_key": spec["key"],
            "title": spec["title"],
            "kg_source": spec["kg_source"],
            "scope": spec["direct_scope"],
            "mapped_ids": str(len(direct_ids)),
            "denominator": str(denominator),
            "percent": pct(len(direct_ids), denominator),
            "relationship_rows": str(len(direct_pairs)),
            "exact_map_rows": str(
                sum(row["mapping_basis"] == "exact" for row in direct_pairs)
            ),
            "approximate_map_rows": str(
                sum(row["mapping_basis"] == "approximate" for row in direct_pairs)
            ),
        },
        {
            "file_key": spec["key"],
            "title": spec["title"],
            "kg_source": spec["kg_source"],
            "scope": spec["expanded_scope"],
            "mapped_ids": str(len(expanded_ids)),
            "denominator": str(denominator),
            "percent": pct(len(expanded_ids), denominator),
            "relationship_rows": str(len(pairs)),
            "exact_map_rows": str(
                sum(row["mapping_basis"] == "exact" for row in pairs)
            ),
            "approximate_map_rows": str(
                sum(row["mapping_basis"] == "approximate" for row in pairs)
            ),
        },
    ]


def validate_load_ready_pairs(rows, exclusions, label: str) -> None:
    for row in rows:
        mondo_id = clean(row.get("mondo_id"))
        snomed_code = clean(row.get("snomed_code"))
        if is_excluded_mondo_snomed_pair(exclusions, mondo_id, snomed_code):
            raise ValueError(
                f"Reviewed exclusion reached {label}: {mondo_id} / SCTID:{snomed_code}"
            )
        suppress_flags = split_ids(
            clean(row.get("snomed_suppress_flags")).replace(" | ", "|")
        )
        if "N" not in suppress_flags:
            raise ValueError(
                f"Inactive or unverified SNOMED code reached {label}: SCTID:{snomed_code}"
            )
        if not clean(row.get("mapping_path")):
            raise ValueError(
                f"Mapping without provenance path reached {label}: "
                f"{mondo_id} / SCTID:{snomed_code}"
            )


def write_csv(path: Path, rows, fields) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    with temporary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def coverage_definition(spec) -> str:
    kg_name = {"CELL_KG": "Cell KG", "NCBI_KG": "NCBI KG"}.get(
        spec["kg_source"], spec["kg_source"]
    )
    if spec["dataset"] == "entire_snomed":
        return (
            f"The denominator is every MONDO ID in {kg_name}. An ID is "
            "covered when it maps to any eligible active SNOMED CT code in the "
            "full MONDO/UMLS-to-SNOMED mapping resources; coverage is not limited "
            "to SNOMED codes present in REAL-KG."
        )
    if spec["denominator_kind"] == "snomed":
        return (
            "The denominator is the distinct FAERS/CPRD SNOMED CT union in REAL-KG. "
            f"Coverage asks how many of those SNOMED codes map to a {kg_name} "
            "MONDO ID."
        )
    return (
        f"The denominator is every MONDO ID in {kg_name}. Coverage asks "
        "how many are reached from a FAERS/CPRD SNOMED CT code in REAL-KG."
    )


def mapping_method_rows(spec):
    if spec["dataset"] == "entire_snomed":
        exact_text = (
            "A direct active MONDO-to-SCTID exact assertion. Indirect UMLS/source-xref "
            "bridges and hierarchy traversal are never exact."
        )
        approximate_text = (
            "An indirect UMLS/source-xref route, a broader/related assertion, or a "
            "route using one MONDO hierarchy edge."
        )
        expansion_rows = [
            (
                "MONDO parent fallback",
                "Checked only when a KG MONDO identifier has no direct SNOMED CT "
                "mapping. Its immediate MONDO parent must have a direct active exact "
                "SNOMED CT assertion; the fallback row for the original identifier is "
                "approximate. This step does not traverse the SNOMED CT hierarchy.",
            )
        ]
    else:
        exact_text = (
            "A pre-parent MONDO/SNOMED pair with at least one exact route in the "
            "validated REAL-KG path-provenance inputs. The displayed path is "
            "representative; aggregated evidence may also contain broader or "
            "indirect routes."
        )
        approximate_text = (
            "A pre-parent pair without an exact route, or any pair added by the "
            "one-hop SNOMED parent expansion."
        )
        expansion_rows = [
            (
                "SNOMED parent expansion",
                "Applied to previously uncovered REAL-KG SNOMED CT codes. One active, "
                "directed RF2 is-a parent is checked; the resulting pair is "
                "approximate. Cell KG and NCBI KG contribute MONDO IDs, not SNOMED "
                "parent relationships.",
            )
        ]
    return [
        ("Coverage denominator", coverage_definition(spec)),
        ("Exact map", exact_text),
        ("Approximate map", approximate_text),
        *expansion_rows,
        (
            "Parent policy",
            "At most one directed hierarchy edge is used. SNOMED and MONDO parent "
            "expansions are never stacked.",
        ),
        (
            "Hierarchy row policy",
            "Parent-derived rows are retained only when they make a previously "
            "unmapped denominator identifier mappable.",
        ),
        (
            "Rows retained",
            "Mapped pairs only. Unmapped denominator IDs are intentionally "
            "excluded from Mappings.",
        ),
    ]


def write_workbook(path: Path, rows, coverage, spec) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.stem}.tmp.xlsx")
    workbook = xlsxwriter.Workbook(
        temporary,
        {"strings_to_formulas": False, "strings_to_urls": False},
    )
    header = workbook.add_format(
        {
            "bold": True,
            "font_color": "#FFFFFF",
            "bg_color": "#173F5F",
            "text_wrap": True,
            "valign": "top",
            "border": 1,
        }
    )
    text = workbook.add_format({"text_wrap": True, "valign": "top"})
    code = workbook.add_format(
        {"num_format": "@", "text_wrap": True, "valign": "top"}
    )
    title = workbook.add_format(
        {"bold": True, "font_size": 16, "font_color": "#FFFFFF", "bg_color": "#173F5F"}
    )
    percent = workbook.add_format({"num_format": "0.0%", "valign": "top"})
    integer = workbook.add_format({"num_format": "0", "valign": "top"})

    sheet = workbook.add_worksheet("Mappings")
    for column, field in enumerate(OUTPUT_FIELDS):
        sheet.write(0, column, field, header)
    code_fields = {
        "subject_id",
        "object_id",
        "real_kg_snomed_code",
        "hierarchy_child_snomed_code",
        "snomed_parent_code",
        "mapped_mondo_parent_id",
    }
    for row_index, row in enumerate(rows, start=1):
        for column, field in enumerate(OUTPUT_FIELDS):
            sheet.write_string(
                row_index,
                column,
                clean(row.get(field)),
                code if field in code_fields else text,
            )
    sheet.freeze_panes(1, 0)
    sheet.autofilter(0, 0, len(rows), len(OUTPUT_FIELDS) - 1)
    widths = [22, 38, 22, 38, 14, 27, 15, 20, 20, 38, 20, 38, 28, 38, 35, 100]
    for column, width in enumerate(widths):
        sheet.set_column(column, column, width)

    summary = workbook.add_worksheet("Coverage")
    summary.merge_range(0, 0, 0, 8, spec["title"], title)
    summary.write(1, 0, "Generated", text)
    summary.write(1, 1, date.today().isoformat(), text)
    coverage_fields = list(coverage[0])
    for column, field in enumerate(coverage_fields):
        summary.write(3, column, field, header)
    for row_index, row in enumerate(coverage, start=4):
        for column, field in enumerate(coverage_fields):
            if field == "percent":
                summary.write_number(
                    row_index,
                    column,
                    float(clean(row[field]).removesuffix("%")) / 100,
                    percent,
                )
            elif field in {
                "mapped_ids",
                "denominator",
                "relationship_rows",
                "exact_map_rows",
                "approximate_map_rows",
            }:
                summary.write_number(row_index, column, int(row[field]), integer)
            else:
                summary.write_string(row_index, column, clean(row[field]), text)
    summary.freeze_panes(4, 0)
    summary.set_column(0, 0, 42)
    summary.set_column(1, 1, 54)
    summary.set_column(2, len(coverage_fields) - 1, 20)

    methods = workbook.add_worksheet("Methods & provenance")
    method_rows = mapping_method_rows(spec)
    methods.write(0, 0, "Item", header)
    methods.write(0, 1, "Value", header)
    for row_index, (label, value) in enumerate(method_rows, start=1):
        methods.write_string(row_index, 0, label, text)
        methods.write_string(row_index, 1, value, text)
    methods.set_column(0, 0, 28)
    methods.set_column(1, 1, 120)
    methods.freeze_panes(1, 0)

    workbook.close()
    temporary.replace(path)


def readable_scope(scope: str, spec=None) -> str:
    if scope == "one_hop_snomed_parent" and spec:
        if spec["direction"] == "mondo_to_snomed":
            return "After one-hop SNOMED parent on REAL-KG side"
        return "After one-hop SNOMED parent"
    labels = {
        "pre_parent": "Direct (pre-parent)",
        "one_hop_snomed_parent": "After one-hop SNOMED parent",
        "direct_bridge": "Direct (no MONDO parent)",
        "one_hop_mondo_parent": "After one-hop MONDO parent",
    }
    return labels.get(clean(scope), clean(scope).replace("_", " ").title())


def write_html(path: Path, rows, coverage, spec) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    cards = []
    for metric in coverage:
        cards.append(
            "".join(
                [
                    '<article class="metric">',
                    f"<h2>{escape(readable_scope(metric['scope'], spec))}</h2>",
                    f'<p class="rate">{escape(metric["percent"])}</p>',
                    "<dl>",
                    f'<div><dt>Mapped IDs</dt><dd>{escape(metric["mapped_ids"])} / {escape(metric["denominator"])}</dd></div>',
                    f'<div><dt>Relationship rows</dt><dd>{escape(metric["relationship_rows"])}</dd></div>',
                    f'<div><dt>Exact map rows</dt><dd>{escape(metric["exact_map_rows"])}</dd></div>',
                    f'<div><dt>Approximate map rows</dt><dd>{escape(metric["approximate_map_rows"])}</dd></div>',
                    "</dl></article>",
                ]
            )
        )

    method_html = "".join(
        f"<tr><th>{escape(label)}</th><td>{escape(value)}</td></tr>"
        for label, value in mapping_method_rows(spec)
    )
    headers = "".join(
        f"<th scope=\"col\">{escape(field.replace('_', ' '))}</th>"
        for field in OUTPUT_FIELDS
    )
    body_rows = []
    for row in rows:
        cells = []
        for field in OUTPUT_FIELDS:
            value = clean(row.get(field))
            class_name = ""
            if field == "mapping_basis":
                class_name = (
                    ' class="exact"' if value == "exact" else ' class="approx"'
                )
            cells.append(f"<td{class_name}>{escape(value)}</td>")
        body_rows.append("<tr>" + "".join(cells) + "</tr>")

    document = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(spec['title'])}</title>
<style>
:root {{ --ink:#12212e; --muted:#5c6b78; --navy:#173f5f; --blue:#20639b; --green:#27855f; --amber:#9a6500; --line:#d9e1e7; --paper:#fff; --wash:#f4f7f9; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; color:var(--ink); background:var(--wash); font:14px/1.45 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
header, main {{ width:min(1500px,calc(100% - 32px)); margin:auto; }}
header {{ padding:42px 0 24px; }}
.eyebrow {{ margin:0 0 7px; color:var(--blue); font-weight:750; letter-spacing:.08em; text-transform:uppercase; }}
h1 {{ margin:0; font-size:clamp(26px,4vw,44px); line-height:1.08; }}
.subtitle {{ color:var(--muted); margin:12px 0 18px; }}
.downloads {{ display:flex; flex-wrap:wrap; gap:9px; }}
.downloads a {{ color:#fff; background:var(--navy); padding:8px 12px; border-radius:7px; text-decoration:none; font-weight:650; }}
.metrics {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(260px,1fr)); gap:16px; margin-bottom:22px; }}
.metric, section {{ background:var(--paper); border:1px solid var(--line); border-radius:12px; box-shadow:0 4px 14px rgba(18,33,46,.05); }}
.metric {{ padding:20px; }}
.metric h2 {{ margin:0; font-size:17px; }}
.rate {{ margin:7px 0 13px; color:var(--navy); font-size:36px; font-weight:800; }}
dl {{ margin:0; }} dl div {{ display:flex; justify-content:space-between; gap:16px; padding:5px 0; border-top:1px solid #edf1f4; }}
dt {{ color:var(--muted); }} dd {{ margin:0; font-weight:700; text-align:right; }}
section {{ margin:0 0 22px; overflow:hidden; }}
section h2 {{ margin:0; padding:18px 20px 4px; font-size:20px; }}
.section-note {{ margin:0; padding:0 20px 16px; color:var(--muted); }}
.table-wrap {{ overflow:auto; max-height:72vh; border-top:1px solid var(--line); }}
table {{ width:100%; border-collapse:collapse; background:#fff; }}
th,td {{ padding:9px 11px; border-bottom:1px solid #e7ecef; text-align:left; vertical-align:top; }}
thead th {{ position:sticky; top:0; z-index:1; color:#fff; background:var(--navy); white-space:nowrap; text-transform:capitalize; }}
tbody tr:nth-child(even) {{ background:#f8fafb; }}
td {{ min-width:145px; overflow-wrap:anywhere; }}
td.exact,td.approx {{ min-width:122px; font-weight:750; }} td.exact {{ color:var(--green); }} td.approx {{ color:var(--amber); }}
.methods th {{ width:230px; color:var(--navy); background:#f4f7f9; }}
.filter-row {{ display:flex; align-items:center; gap:12px; padding:0 20px 18px; }}
input {{ width:min(520px,100%); border:1px solid #aebbc5; border-radius:8px; padding:10px 12px; font:inherit; }}
#visible-count {{ color:var(--muted); white-space:nowrap; }}
footer {{ padding:4px 0 34px; color:var(--muted); }}
@media (max-width:600px) {{ header,main {{ width:min(100% - 20px,1500px); }} .filter-row {{ align-items:flex-start; flex-direction:column; }} }}
</style>
</head>
<body>
<header>
  <p class="eyebrow">Cross-KG mapping export</p>
  <h1>{escape(spec['title'])}</h1>
  <p class="subtitle">Generated {date.today().isoformat()} · {len(rows):,} validated mapped relationship rows · mapped pairs only</p>
  <nav class="downloads"><a href="{escape(path.stem)}.xlsx">Download XLSX</a><a href="{escape(path.stem)}.csv">Download CSV</a><a href="mapping_coverage_summary.html">All coverage stats</a></nav>
</header>
<main>
  <div class="metrics">{''.join(cards)}</div>
  <section>
    <h2>Mappings</h2>
    <p class="section-note">{escape(coverage_definition(spec))}</p>
    <div class="filter-row"><input id="mapping-filter" type="search" placeholder="Filter any mapping field…"><span id="visible-count">{len(rows):,} rows</span></div>
    <div class="table-wrap"><table id="mappings"><thead><tr>{headers}</tr></thead><tbody>{''.join(body_rows)}</tbody></table></div>
  </section>
  <section>
    <h2>Methods &amp; provenance</h2>
    <div class="table-wrap"><table class="methods"><tbody>{method_html}</tbody></table></div>
  </section>
  <footer>Generated by export_cross_kg_mondo_snomed_mappings.py.</footer>
</main>
<script>
const filter = document.getElementById('mapping-filter');
const tableRows = Array.from(document.querySelectorAll('#mappings tbody tr'));
const count = document.getElementById('visible-count');
filter.addEventListener('input', () => {{
  const query = filter.value.trim().toLowerCase();
  let visible = 0;
  tableRows.forEach((row) => {{
    const show = !query || row.textContent.toLowerCase().includes(query);
    row.hidden = !show;
    if (show) visible += 1;
  }});
  count.textContent = visible.toLocaleString() + ' rows';
}});
</script>
</body>
</html>
"""
    temporary.write_text(document, encoding="utf-8")
    temporary.replace(path)


def write_summary_html(path: Path, coverage) -> None:
    by_key = defaultdict(list)
    for row in coverage:
        by_key[row["file_key"]].append(row)
    cards = []
    for spec in EXPORT_SPECS:
        metrics = by_key[spec["key"]]
        metric_rows = "".join(
            "<tr>"
            f"<th>{escape(readable_scope(metric['scope'], spec))}</th>"
            f"<td>{escape(metric['mapped_ids'])} / {escape(metric['denominator'])}</td>"
            f"<td><strong>{escape(metric['percent'])}</strong></td>"
            f"<td>{escape(metric['relationship_rows'])}</td>"
            f"<td>{escape(metric['exact_map_rows'])}</td>"
            f"<td>{escape(metric['approximate_map_rows'])}</td>"
            "</tr>"
            for metric in metrics
        )
        key = escape(spec["key"])
        cards.append(
            f"""<section><h2>{escape(spec['title'])}</h2>
<nav><a href="{key}.html">HTML report</a><a href="{key}.xlsx">XLSX</a><a href="{key}.csv">CSV</a></nav>
<div class="table-wrap"><table><thead><tr><th>Scope</th><th>Mapped IDs</th><th>Coverage</th><th>Rows</th><th>Exact</th><th>Approximate</th></tr></thead><tbody>{metric_rows}</tbody></table></div></section>"""
        )
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cross-KG MONDO/SNOMED mapping coverage</title>
<style>
:root {{ --ink:#12212e; --muted:#5c6b78; --navy:#173f5f; --line:#d9e1e7; --wash:#f4f7f9; }}
* {{ box-sizing:border-box; }} body {{ margin:0; color:var(--ink); background:var(--wash); font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif; }}
header,main {{ width:min(1120px,calc(100% - 32px)); margin:auto; }} header {{ padding:42px 0 22px; }}
.eyebrow {{ color:#20639b; font-weight:750; letter-spacing:.08em; text-transform:uppercase; }} h1 {{ margin:5px 0 8px; font-size:clamp(28px,4vw,44px); }}
p {{ color:var(--muted); }} section {{ margin:0 0 18px; padding:20px; background:#fff; border:1px solid var(--line); border-radius:12px; box-shadow:0 4px 14px rgba(18,33,46,.05); }}
h2 {{ margin:0 0 10px; font-size:20px; }} nav {{ display:flex; flex-wrap:wrap; gap:8px; margin-bottom:15px; }} a {{ color:#fff; background:var(--navy); border-radius:7px; padding:7px 11px; text-decoration:none; font-weight:650; }}
.table-wrap {{ overflow:auto; }} table {{ width:100%; border-collapse:collapse; }} th,td {{ padding:9px 11px; border-bottom:1px solid #e7ecef; text-align:left; white-space:nowrap; }} thead th {{ color:#fff; background:var(--navy); }} tbody th {{ white-space:normal; }}
footer {{ padding:3px 0 34px; color:var(--muted); }}
</style></head><body><header><p class="eyebrow">Validated mapping deliverables</p><h1>Cross-KG MONDO/SNOMED coverage</h1><p>Generated {date.today().isoformat()}. REAL-KG reports use the FAERS/CPRD SNOMED CT subset. Entire-SNOMED reports count a KG MONDO ID when it maps to any eligible active SNOMED CT code in the full mapping resources. SNOMED-parent expansion is applied on the REAL-KG side; MONDO-parent expansion is used only for the entire-SNOMED reports.</p><nav><a href="mapping_coverage_summary.csv">Download summary CSV</a></nav></header><main>{''.join(cards)}<footer>Generated by export_cross_kg_mondo_snomed_mappings.py.</footer></main></body></html>"""
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(document, encoding="utf-8")
    temporary.replace(path)


def validate_real_kg_counts(rows_by_kg, expected, real_snomed_total, kg_sources):
    for kg_name, rows in rows_by_kg.items():
        pre_rows = [row for row in rows if row["coverage_scope"] == "pre_parent"]
        checks = {
            ("snomed_to_kg", kg_name, "pre_parent"): len(
                {row["snomed_code"] for row in pre_rows}
            ),
            ("snomed_to_kg", kg_name, "one_hop_snomed_parent"): len(
                {row["snomed_code"] for row in rows}
            ),
            ("kg_to_snomed", kg_name, "pre_parent"): len(
                {row["mondo_id"] for row in pre_rows}
            ),
            ("kg_to_snomed", kg_name, "one_hop_snomed_parent"): len(
                {row["mondo_id"] for row in rows}
            ),
        }
        for key, actual in checks.items():
            wanted = expected.get(key)
            if wanted is None:
                raise ValueError(f"Missing expected coverage metric: {key}")
            if actual != wanted:
                raise ValueError(
                    f"Coverage mismatch for {key}: mapping rows give {actual}, expected {wanted}"
                )
        if not real_snomed_total or not kg_sources[kg_name]:
            raise ValueError(f"Invalid denominator for {kg_name}")


def export(args):
    required = [
        args.union_workbook,
        args.faers_paths,
        args.cprd_coverage,
        args.parent_review,
        args.parent_counts,
        args.bridge_paths,
        args.mrconso_cache,
        args.snomed_snapshot_root,
        args.medgen,
        args.mondo_mappings_dir,
        args.mondo_obo,
        args.hpo_obo,
        args.mapping_exclusions,
        args.cell_kg_mondo,
        args.ncbi_kg_mondo,
    ]
    missing = [str(path) for path in required if not Path(path).exists()]
    if missing:
        raise FileNotFoundError("Missing cross-KG mapping inputs: " + ", ".join(missing))

    kg_sources = {
        "CELL_KG": load_kg_mondo_ids(args.cell_kg_mondo),
        "NCBI_KG": load_kg_mondo_ids(args.ncbi_kg_mondo),
    }
    exclusions = load_mondo_snomed_exclusions(args.mapping_exclusions)
    mondo_labels, mondo_parents, _depths = load_mondo_hierarchy(args.mondo_obo)
    for labels in kg_sources.values():
        for mondo_id, label in labels.items():
            if label:
                mondo_labels.setdefault(mondo_id, label)

    real_pairs, real_snomed_total = build_real_kg_pairs(
        args, kg_sources, mondo_labels
    )
    real_rows_by_kg = {
        kg_name: [row for row in real_pairs if row["mondo_id"] in labels]
        for kg_name, labels in kg_sources.items()
    }
    for kg_name, rows in real_rows_by_kg.items():
        validate_load_ready_pairs(rows, exclusions, f"{kg_name} REAL-KG mappings")
    expected = load_expected_real_kg_counts(args.parent_counts)
    validate_real_kg_counts(
        real_rows_by_kg, expected, real_snomed_total, kg_sources
    )

    entire_rows_by_kg = build_entire_snomed_pairs(
        args, kg_sources, mondo_parents, mondo_labels
    )
    for kg_name, rows in entire_rows_by_kg.items():
        validate_load_ready_pairs(rows, exclusions, f"{kg_name} whole-SNOMED mappings")

    all_coverage = []
    output_paths = []
    for spec in EXPORT_SPECS:
        if spec["dataset"] == "real_kg":
            candidate_pairs = real_rows_by_kg[spec["kg_source"]]
            denominator = (
                real_snomed_total
                if spec["denominator_kind"] == "snomed"
                else len(kg_sources[spec["kg_source"]])
            )
        else:
            candidate_pairs = entire_rows_by_kg[spec["kg_source"]]
            denominator = len(kg_sources[spec["kg_source"]])
        pairs = select_coverage_pairs(
            candidate_pairs,
            spec,
            set(kg_sources[spec["kg_source"]]),
        )
        rows = filter_and_orient(
            pairs, spec, set(kg_sources[spec["kg_source"]])
        )
        coverage = coverage_rows(spec, pairs, denominator)
        all_coverage.extend(coverage)
        csv_path = args.output_dir / f"{spec['key']}.csv"
        xlsx_path = args.output_dir / f"{spec['key']}.xlsx"
        html_path = args.output_dir / f"{spec['key']}.html"
        write_csv(csv_path, rows, OUTPUT_FIELDS)
        write_workbook(xlsx_path, rows, coverage, spec)
        write_html(html_path, rows, coverage, spec)
        output_paths.extend([csv_path, xlsx_path, html_path])

    summary_fields = list(all_coverage[0])
    summary_path = args.output_dir / "mapping_coverage_summary.csv"
    write_csv(summary_path, all_coverage, summary_fields)
    summary_html_path = args.output_dir / "mapping_coverage_summary.html"
    write_summary_html(summary_html_path, all_coverage)
    output_paths.extend([summary_path, summary_html_path])
    return output_paths, all_coverage


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--union-workbook",
        type=Path,
        default=REPO_ROOT / "outputs/reports/faers_cprd_v2_snomed_union_min5_mondo_hpo.xlsx",
    )
    parser.add_argument(
        "--faers-paths",
        type=Path,
        default=REPO_ROOT / "outputs/reports/faers_glp1_2018q1_2026q1_report_min5_path_provenance_paths.csv",
    )
    parser.add_argument(
        "--cprd-coverage",
        type=Path,
        default=REPO_ROOT / "outputs/reports/cprd_snomed_mapping_coverage.csv",
    )
    parser.add_argument(
        "--parent-review",
        type=Path,
        default=REPO_ROOT / "outputs/reports/faers_cprd_v2_mondo_parent_review.csv",
    )
    parser.add_argument(
        "--parent-counts",
        type=Path,
        default=REPO_ROOT / "outputs/reports/faers_cprd_v2_parent_coverage_counts.csv",
    )
    parser.add_argument(
        "--bridge-paths",
        type=Path,
        default=REPO_ROOT / "outputs/reports/mondo_snomed_umls_xref_bridge_paths.csv",
    )
    parser.add_argument(
        "--mrconso-cache",
        type=Path,
        default=REPO_ROOT / "outputs/cache/mrconso_cache.pkl.gz",
    )
    parser.add_argument(
        "--snomed-snapshot-root",
        type=Path,
        default=Path(default_snomed_snapshot_root()),
    )
    parser.add_argument(
        "--medgen",
        type=Path,
        default=REPO_ROOT / "outputs/cache/MedGenIDMappings.txt.gz",
    )
    parser.add_argument(
        "--mondo-mappings-dir",
        type=Path,
        default=REPO_ROOT / "outputs/cache/mondo_mappings",
    )
    parser.add_argument(
        "--mondo-obo", type=Path, default=REPO_ROOT / "outputs/cache/mondo.obo"
    )
    parser.add_argument(
        "--hpo-obo", type=Path, default=REPO_ROOT / "outputs/cache/hp.obo"
    )
    parser.add_argument(
        "--cell-kg-mondo", type=Path, default=REPO_ROOT / "CELL_KG_MONDO.csv"
    )
    parser.add_argument(
        "--ncbi-kg-mondo", type=Path, default=REPO_ROOT / "NCBI_KG_MONDO.csv"
    )
    parser.add_argument(
        "--mapping-exclusions",
        type=Path,
        default=Path(DEFAULT_MONDO_SNOMED_EXCLUSIONS),
        help="Reviewed MONDO/SNOMED pairs that must not enter load-ready exports.",
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    return parser.parse_args()


def main():
    args = parse_args()
    output_paths, coverage = export(args)
    for path in output_paths:
        print(f"Wrote {path}")
    for row in coverage:
        print(
            f"{row['file_key']} {row['scope']}: "
            f"{row['mapped_ids']}/{row['denominator']} ({row['percent']})"
        )


if __name__ == "__main__":
    main()
