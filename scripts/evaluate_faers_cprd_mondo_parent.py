#!/usr/bin/env python3
"""Evaluate one-hop MONDO-parent overlap for the FAERS/CPRD SNOMED union.

This is an audit artifact, not an exact mapping source.  It compares a safe
single-broadening policy with deliberately looser stacked and reverse-parent
experiments so their coverage cannot be conflated.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import pickle
from collections import defaultdict, deque
from pathlib import Path

from openpyxl import load_workbook

from _mapping_exclusions import (
    DEFAULT_MONDO_SNOMED_EXCLUSIONS,
    is_excluded_mondo_snomed_pair,
    load_mondo_snomed_exclusions,
)
from build_glp1_path_provenance_report import (
    GENERIC_ONTOLOGY_TARGET_NODES,
    build_hpo_graph,
    build_medgen_graph,
    build_mondo_graph,
    build_mrconso_bridge_graph,
    build_mrconso_graph,
    build_one_hop_snomed_parent_graph,
    clone_graph,
    load_active_obo_ids,
    load_kg_mondo_ids,
    mapping_reachable,
    merge_graph,
    prune_rejected_hpo_edges,
)
from _medgen_mapping import load_medgen_cui_index
from _mondo_xref_mapping import (
    load_active_mondo_ids,
    load_mondo_exact_mapping_index,
)
from _paths import default_mrconso_path, default_snomed_snapshot_root


REPO_ROOT = Path(__file__).resolve().parents[1]


def clean(value) -> str:
    return str(value or "").strip()


def split_ids(value) -> set[str]:
    return {part.strip() for part in clean(value).split("|") if part.strip()}


def load_union_workbook(path: Path):
    workbook = load_workbook(path, read_only=True, data_only=True)
    if "SNOMED mappings" not in workbook.sheetnames:
        raise ValueError(f"Missing SNOMED mappings sheet: {path}")
    rows = workbook["SNOMED mappings"].iter_rows(values_only=True)
    headers = [clean(value) for value in next(rows)]
    columns = {header: index for index, header in enumerate(headers)}
    required = {
        "SNOMED CT code",
        "SNOMED CT names",
        "Source set",
        "MONDO IDs",
        "HPO IDs",
    }
    missing = required - set(columns)
    if missing:
        raise ValueError(f"Missing union columns: {', '.join(sorted(missing))}")
    records = {}
    for row in rows:
        code = clean(row[columns["SNOMED CT code"]])
        if not code:
            continue
        records[code] = {
            "name": clean(row[columns["SNOMED CT names"]]),
            "source_set": clean(row[columns["Source set"]]),
            "MONDO": split_ids(row[columns["MONDO IDs"]]),
            "HPO": split_ids(row[columns["HPO IDs"]]),
        }
    workbook.close()
    if not records:
        raise ValueError(f"No SNOMED mappings found: {path}")
    return records


def load_exact_pre_parent_targets(
    faers_paths: Path, cprd_coverage: Path, union_codes: set[str]
) -> dict[str, set[str]]:
    result: dict[str, set[str]] = defaultdict(set)
    with faers_paths.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            code = clean(row.get("source_code"))
            if (
                clean(row.get("source_vocab")) == "SCTID"
                and code in union_codes
                and clean(row.get("target_vocab")) == "MONDO"
                and clean(row.get("mapping_scope")) == "exact"
            ):
                result[code].add(clean(row.get("target_id")))
    with cprd_coverage.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            code = clean(row.get("cprd_snomed_code"))
            if code in union_codes:
                result[code].update(split_ids(row.get("exact_mondo_ids")))
    return result


def load_strict_exact_pre_parent_targets(args, union_codes: set[str]):
    """Load exact targets suitable for one additional hierarchy step.

    This deliberately excludes exact graph routes that fan out through OMIM,
    ICD, MeSH, NCIt, alternative SNOMED identifiers, or other external codes.
    Accepted starts are a direct exact SCTID mapping or an exact MONDO/MedGen
    target on the CUI containing the active SNOMED fully specified name.
    """
    with gzip.open(args.mrconso_cache, "rb") as handle:
        index = pickle.load(handle)
    source_cuis: dict[str, set[str]] = defaultdict(set)
    active_snomed_codes = set()
    for cui, entries in index.get("snomed_by_cui", {}).items():
        for entry in entries:
            code = clean(entry.get("code"))
            if not code:
                continue
            active_snomed_codes.add(code)
            if code in union_codes and clean(entry.get("tty")) == "FN":
                source_cuis[code].add(cui)

    active_mondo = load_active_mondo_ids(args.mondo_obo)
    exact_index = load_mondo_exact_mapping_index(
        sorted(args.mondo_mappings_dir.glob("*.sssom.tsv")),
        active_mondo_ids=active_mondo,
        active_snomed_codes=active_snomed_codes,
    )
    target_cuis = {cui for values in source_cuis.values() for cui in values}
    medgen = load_medgen_cui_index(args.medgen, target_cuis=target_cuis)
    result: dict[str, set[str]] = defaultdict(set)
    evidence: dict[tuple[str, str], set[str]] = defaultdict(set)
    exclusions = load_mondo_snomed_exclusions(args.mapping_exclusions)
    for code in union_codes:
        for mapping in exact_index["object_to_mondo"].get(f"SCTID:{code}", ()):
            target = clean(mapping.get("mondo_id"))
            if target and not is_excluded_mondo_snomed_pair(
                exclusions, target, code
            ):
                result[code].add(target)
                evidence[(code, target)].add("direct exact SCTID mapping")
        for cui in source_cuis.get(code, ()):
            for mapping in exact_index["object_to_mondo"].get(f"UMLS:{cui}", ()):
                target = clean(mapping.get("mondo_id"))
                if target and not is_excluded_mondo_snomed_pair(
                    exclusions, target, code
                ):
                    result[code].add(target)
                    evidence[(code, target)].add("canonical FN CUI exact mapping")
            for target in medgen.get(cui, {}).get("mondo_ids", set()):
                if target in active_mondo and not is_excluded_mondo_snomed_pair(
                    exclusions, target, code
                ):
                    result[code].add(target)
                    evidence[(code, target)].add("canonical FN CUI MedGen same-CUI")
    return result, evidence


def load_mondo_hierarchy(path: Path):
    labels: dict[str, str] = {}
    parents: dict[str, set[str]] = defaultdict(set)
    all_parents: dict[str, set[str]] = defaultdict(set)
    current = None

    def finish(term) -> None:
        if not term or term.get("obsolete"):
            return
        mondo_id = clean(term.get("id"))
        if not mondo_id.startswith("MONDO:"):
            return
        labels[mondo_id] = clean(term.get("name"))
        term_parents = {
            parent
            for parent in term.get("parents", set())
            if parent.startswith("MONDO:")
        }
        all_parents[mondo_id].update(term_parents)
        parents[mondo_id].update(
            term_parents - GENERIC_ONTOLOGY_TARGET_NODES
        )

    with path.open(encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.rstrip("\n")
            if line == "[Term]":
                finish(current)
                current = {"parents": set()}
            elif line.startswith("["):
                finish(current)
                current = None
            elif current is not None:
                if line.startswith("id: "):
                    current["id"] = line[4:].strip()
                elif line.startswith("name: "):
                    current["name"] = line[6:].strip()
                elif line.startswith("is_a: "):
                    current["parents"].add(line[6:].split()[0].strip())
                elif line == "is_obsolete: true":
                    current["obsolete"] = True
    finish(current)

    children: dict[str, set[str]] = defaultdict(set)
    for child, parent_ids in all_parents.items():
        for parent in parent_ids:
            children[parent].add(child)
    depths = {"MONDO:0000001": 0}
    pending = deque(["MONDO:0000001"])
    while pending:
        parent = pending.popleft()
        for child in children.get(parent, ()):
            depth = depths[parent] + 1
            if child not in depths or depth < depths[child]:
                depths[child] = depth
                pending.append(child)
    return labels, parents, depths


def build_snomed_parent_targets(args, source_codes: set[str]):
    base_adj, base_bundles = build_mrconso_graph(args.mrconso_cache)
    active_snomed_nodes = {
        node for node in base_adj if node.startswith("SCTID:")
    }
    source_nodes = {f"SCTID:{code}" for code in source_codes}
    parent_adj, parent_bundles, parent_labels, relationship_path = (
        build_one_hop_snomed_parent_graph(
            args.snomed_snapshot_root,
            source_nodes,
            active_snomed_nodes,
        )
    )
    parent_nodes = {
        node
        for neighbors in parent_adj.values()
        for node in neighbors
        if node.startswith("SCTID:")
    }
    target_cuis = {
        neighbor.split(":", 1)[1]
        for source in source_nodes | parent_nodes
        for neighbor in base_adj.get(source, ())
        if neighbor.startswith("UMLS:")
    }

    active_mondo = load_active_mondo_ids(args.mondo_obo)
    active_hpo = load_active_obo_ids(args.hpo_obo, "HP:")
    mondo_adj, mondo_bundles, mondo_labels, mondo_records = build_mondo_graph(
        args.mondo_mappings_dir, args.mondo_obo
    )
    allowed_bridge_nodes = (
        set(mondo_records["object_to_mondo"]) | active_mondo | active_hpo
    )
    bridge_adj, bridge_bundles, bridge_labels = build_mrconso_bridge_graph(
        args.mrconso, target_cuis, allowed_bridge_nodes
    )
    medgen_adj, medgen_bundles, medgen_labels, _ = build_medgen_graph(
        args.medgen,
        target_cuis,
        active_snomed_nodes=active_snomed_nodes,
        active_mondo_ids=active_mondo,
        active_hpo_ids=active_hpo,
    )

    adjacency, bundles = clone_graph(base_adj, base_bundles)
    for other_adj, other_bundles, other_labels in (
        (bridge_adj, bridge_bundles, bridge_labels),
        (mondo_adj, mondo_bundles, mondo_labels),
        (medgen_adj, medgen_bundles, medgen_labels),
    ):
        merge_graph(
            adjacency,
            bundles,
            {},
            other_adj,
            other_bundles,
            other_labels,
        )
    allowed_nodes = (
        set(adjacency)
        | set(mondo_labels)
        | set(medgen_adj)
        | set(medgen_labels)
        | set(parent_adj)
    )
    hpo_adj, hpo_bundles, hpo_labels = build_hpo_graph(
        args.hpo_obo, allowed_nodes
    )
    merge_graph(
        adjacency,
        bundles,
        {},
        hpo_adj,
        hpo_bundles,
        hpo_labels,
    )
    prune_rejected_hpo_edges(adjacency, bundles)

    expanded_adj, expanded_bundles = clone_graph(adjacency, bundles)
    merge_graph(
        expanded_adj,
        expanded_bundles,
        {},
        parent_adj,
        parent_bundles,
        parent_labels,
    )
    target_nodes = {
        node
        for node in expanded_adj
        if (
            node.startswith("MONDO:") or node.startswith("HP:")
        )
        and node not in GENERIC_ONTOLOGY_TARGET_NODES
    }

    result = {}
    for code in source_codes:
        source = f"SCTID:{code}"
        baseline = mapping_reachable(
            source, adjacency, target_nodes, bundles
        )
        expanded = mapping_reachable(
            source, expanded_adj, target_nodes, expanded_bundles
        )
        delta = expanded - baseline
        result[code] = {
            "MONDO": {node for node in delta if node.startswith("MONDO:")},
            "HPO": {node for node in delta if node.startswith("HP:")},
        }
    return result, relationship_path


def pct(numerator: int, denominator: int) -> str:
    return f"{100 * numerator / denominator:.1f}%" if denominator else "0.0%"


def target_set(mapping, vocabulary: str) -> set[str]:
    return {
        target
        for values in mapping.values()
        for target in values[vocabulary]
    }


def source_hits(mapping, kg_ids: set[str]) -> set[str]:
    return {
        code
        for code, values in mapping.items()
        if values["MONDO"] & kg_ids
    }


def evaluate(args):
    required = [
        args.union_workbook,
        args.faers_paths,
        args.cprd_coverage,
        args.mrconso_cache,
        args.mrconso,
        args.snomed_snapshot_root,
        args.medgen,
        args.mondo_mappings_dir,
        args.mondo_obo,
        args.hpo_obo,
        args.cell_kg_mondo,
        args.ncbi_kg_mondo,
        args.mapping_exclusions,
    ]
    missing = [str(path) for path in required if not Path(path).exists()]
    if missing:
        raise FileNotFoundError("Missing parent-evaluation inputs: " + ", ".join(missing))

    union = load_union_workbook(args.union_workbook)
    codes = set(union)
    graph_exact = load_exact_pre_parent_targets(
        args.faers_paths, args.cprd_coverage, codes
    )
    strict_exact, strict_evidence = load_strict_exact_pre_parent_targets(args, codes)
    parent_delta, relationship_path = build_snomed_parent_targets(args, codes)
    labels, mondo_parents, mondo_depths = load_mondo_hierarchy(args.mondo_obo)

    baseline = {
        code: {"MONDO": set(values["MONDO"]), "HPO": set(values["HPO"])}
        for code, values in union.items()
    }
    with_snomed_parent = {
        code: {
            "MONDO": baseline[code]["MONDO"] | parent_delta[code]["MONDO"],
            "HPO": baseline[code]["HPO"] | parent_delta[code]["HPO"],
        }
        for code in codes
    }
    # Recommended experiment: exactly one hierarchy expansion.  MONDO-parent
    # traversal starts only from a target with an exact pre-parent route.
    safe_mondo_parent_targets = {
        code: {
            parent
            for target in strict_exact.get(code, set())
            for parent in mondo_parents.get(target, set())
        }
        for code in codes
    }
    either_single_parent = {
        code: {
            "MONDO": (
                with_snomed_parent[code]["MONDO"]
                | safe_mondo_parent_targets[code]
            ),
            "HPO": set(with_snomed_parent[code]["HPO"]),
        }
        for code in codes
    }
    # Sensitivity analysis only: this permits a MONDO parent after an already
    # broader/related target or after a SNOMED parent.
    stacked = {
        code: {
            "MONDO": (
                with_snomed_parent[code]["MONDO"]
                | {
                    parent
                    for target in with_snomed_parent[code]["MONDO"]
                    for parent in mondo_parents.get(target, set())
                }
            ),
            "HPO": set(with_snomed_parent[code]["HPO"]),
        }
        for code in codes
    }

    scopes = {
        "pre_parent": baseline,
        "one_hop_snomed_parent": with_snomed_parent,
        "either_one_safe_hierarchy_parent": either_single_parent,
        "stacked_snomed_then_mondo_parent_experiment": stacked,
    }
    kg_sources = {
        "CELL_KG": set(load_kg_mondo_ids(args.cell_kg_mondo)),
        "NCBI_KG": set(load_kg_mondo_ids(args.ncbi_kg_mondo)),
    }
    metrics = []
    total = len(codes)
    for scope, mapping in scopes.items():
        for vocabulary in ("MONDO", "HPO"):
            covered = sum(bool(values[vocabulary]) for values in mapping.values())
            metrics.append(
                {
                    "metric_group": "union_coverage",
                    "kg_source": "",
                    "scope": scope,
                    "metric": f"SNOMED codes mapping to {vocabulary}",
                    "count": covered,
                    "denominator": total,
                    "percent": pct(covered, total),
                }
            )
        for kg_name, kg_ids in kg_sources.items():
            source_count = len(source_hits(mapping, kg_ids))
            target_count = len(target_set(mapping, "MONDO") & kg_ids)
            metrics.extend(
                [
                    {
                        "metric_group": "snomed_to_kg",
                        "kg_source": kg_name,
                        "scope": scope,
                        "metric": "SNOMED codes mapping to a KG MONDO ID",
                        "count": source_count,
                        "denominator": total,
                        "percent": pct(source_count, total),
                    },
                    {
                        "metric_group": "kg_to_snomed",
                        "kg_source": kg_name,
                        "scope": scope,
                        "metric": "KG MONDO IDs reached from a SNOMED code",
                        "count": target_count,
                        "denominator": len(kg_ids),
                        "percent": pct(target_count, len(kg_ids)),
                    },
                ]
            )

    mapped_after_snomed_parent = target_set(with_snomed_parent, "MONDO")
    for kg_name, kg_ids in kg_sources.items():
        direct = mapped_after_snomed_parent & kg_ids
        reverse_parent = {
            mondo_id
            for mondo_id in kg_ids
            if mondo_parents.get(mondo_id, set()) & mapped_after_snomed_parent
        }
        reached = direct | reverse_parent
        metrics.append(
            {
                "metric_group": "reverse_kg_child_parent_sensitivity_only",
                "kg_source": kg_name,
                "scope": "kg_id_to_its_parent_to_snomed",
                "metric": "KG MONDO IDs related through their broader parent",
                "count": len(reached),
                "denominator": len(kg_ids),
                "percent": pct(len(reached), len(kg_ids)),
            }
        )

    review_rows = []
    existing_source_hits = {
        kg_name: source_hits(with_snomed_parent, kg_ids)
        for kg_name, kg_ids in kg_sources.items()
    }
    existing_target_hits = {
        kg_name: target_set(with_snomed_parent, "MONDO") & kg_ids
        for kg_name, kg_ids in kg_sources.items()
    }
    for code in sorted(codes, key=lambda value: (int(value), value)):
        origins = (
            ("strict_exact_pre_parent", strict_exact.get(code, set())),
            (
                "other_graph_exact_pre_parent",
                graph_exact.get(code, set()) - strict_exact.get(code, set()),
            ),
            (
                "non_exact_pre_parent",
                baseline[code]["MONDO"] - graph_exact.get(code, set()),
            ),
            ("snomed_parent", parent_delta[code]["MONDO"]),
        )
        for origin, targets in origins:
            for target in sorted(targets):
                for parent in sorted(mondo_parents.get(target, set())):
                    review_rows.append(
                        {
                            "snomed_code": code,
                            "snomed_name": union[code]["name"],
                            "source_set": union[code]["source_set"],
                            "mapped_mondo_id": target,
                            "mapped_mondo_name": labels.get(target, ""),
                            "mapped_mondo_origin": origin,
                            "strict_start_evidence": " | ".join(
                                sorted(strict_evidence.get((code, target), set()))
                            ),
                            "parent_mondo_id": parent,
                            "parent_mondo_name": labels.get(parent, ""),
                            "parent_depth_from_mondo_root": mondo_depths.get(parent, ""),
                            "in_cell_kg": "yes" if parent in kg_sources["CELL_KG"] else "no",
                            "in_ncbi_kg": "yes" if parent in kg_sources["NCBI_KG"] else "no",
                            "new_cell_kg_source_hit": (
                                "yes"
                                if parent in kg_sources["CELL_KG"]
                                and code not in existing_source_hits["CELL_KG"]
                                else "no"
                            ),
                            "new_ncbi_kg_source_hit": (
                                "yes"
                                if parent in kg_sources["NCBI_KG"]
                                and code not in existing_source_hits["NCBI_KG"]
                                else "no"
                            ),
                            "new_cell_kg_id_hit": (
                                "yes"
                                if parent in kg_sources["CELL_KG"]
                                and parent not in existing_target_hits["CELL_KG"]
                                else "no"
                            ),
                            "new_ncbi_kg_id_hit": (
                                "yes"
                                if parent in kg_sources["NCBI_KG"]
                                and parent not in existing_target_hits["NCBI_KG"]
                                else "no"
                            ),
                            "recommended_single_broader_step": (
                                "yes"
                                if origin == "strict_exact_pre_parent"
                                else "no"
                            ),
                        }
                    )

    args.output_counts.parent.mkdir(parents=True, exist_ok=True)
    with args.output_counts.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(metrics[0]))
        writer.writeheader()
        writer.writerows(metrics)
    with args.output_review.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(review_rows[0]))
        writer.writeheader()
        writer.writerows(review_rows)
    return metrics, review_rows, relationship_path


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
        "--mrconso-cache",
        type=Path,
        default=REPO_ROOT / "outputs/cache/mrconso_cache.pkl.gz",
    )
    parser.add_argument("--mrconso", type=Path, default=Path(default_mrconso_path()))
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
        "--mondo-obo",
        type=Path,
        default=REPO_ROOT / "outputs/cache/mondo.obo",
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
        help="Reviewed MONDO/SNOMED pairs excluded before hierarchy expansion.",
    )
    parser.add_argument(
        "--output-counts",
        type=Path,
        default=REPO_ROOT / "outputs/reports/faers_cprd_v2_parent_coverage_counts.csv",
    )
    parser.add_argument(
        "--output-review",
        type=Path,
        default=REPO_ROOT / "outputs/reports/faers_cprd_v2_mondo_parent_review.csv",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    metrics, review_rows, relationship_path = evaluate(args)
    print(f"Wrote {args.output_counts}")
    print(f"Wrote {args.output_review}: {len(review_rows):,} MONDO parent rows")
    print(f"SNOMED hierarchy source: {relationship_path}")
    for row in metrics:
        if row["metric_group"] in {"snomed_to_kg", "kg_to_snomed"}:
            print(
                f"{row['kg_source']} {row['scope']} {row['metric']}: "
                f"{row['count']}/{row['denominator']} ({row['percent']})"
            )


if __name__ == "__main__":
    main()
