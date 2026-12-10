#!/usr/bin/env python3
"""Build a min-5 GLP-1 path provenance report with exact path counts.

The report is code-level and answers two questions exactly:

* how many selected MedDRA codes reach MONDO and/or HPO
* how many selected preferred SNOMED codes reach MONDO and/or HPO

The row-level CSV includes every simple path between a selected source code and
reachable MONDO/HPO targets after pruning the graph to nodes that can appear on
at least one source-to-target route. MONDO mapping predicates are retained and
each path is labeled exact or broader/related; aggregate exact-only coverage is
reported separately from expanded coverage.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import html
import pickle
import re
from collections import defaultdict, deque
from dataclasses import dataclass, field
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
    mondo_external_id_variants,
)
from _paths import default_mrconso_path, default_snomed_snapshot_root
from build_faers_snomed_candidates_by_source_csv import load_mondo_mapping_index
from suggest_unmapped_snomed import SNOMED_IS_A_TYPE_ID, discover_rf2_relationship_file


REPO_ROOT = Path(__file__).resolve().parents[1]
TTY_PRIORITY = {"PT": 0, "FN": 1, "SY": 2, "LLT": 3}
ALLOWED_NODE_PREFIXES = {
    "MedDRA",
    "SCTID",
    "UMLS",
    "MEDGEN",
    "MONDO",
    "HP",
    "mesh",
    "GARD",
    "DOID",
    "EFO",
    "ICD10CM",
    "ICD10WHO",
    "NCIT",
    "OMIM",
    "OMIMPS",
    "Orphanet",
}
DEFAULT_NCBI_KG_MONDO = REPO_ROOT / "NCBI_KG_MONDO.csv"
DEFAULT_CELL_KG_MONDO = REPO_ROOT / "CELL_KG_MONDO.csv"
NON_MEDGEN_SNOMED_EVIDENCE_COLUMNS = (
    "string_codes",
    "cui_codes",
    "meddra_map_codes",
    "snomed_map_codes",
    "ohdsi_codes",
    "umls_api_codes",
)
ACCEPTED_MAPPING_DECISIONS = {
    "accepted_automatic",
    "accepted_automatic_with_warnings",
    "accepted_manual_review",
}
STRONG_ALTERNATIVE_METHOD_COLUMNS = {
    "string": ("string_codes", "string_strings"),
    "cui": ("cui_codes", "cui_strings"),
    "meddra_map": ("meddra_map_codes", "meddra_map_strings"),
    "snomed_map": ("snomed_map_codes", "snomed_map_strings"),
    "medgen": ("medgen_codes", "medgen_strings"),
    "mondo": ("mondo_codes", "mondo_strings"),
}
NON_EQUIVALENT_REVIEW_RELATIONS = {"broader", "narrower", "related"}
# These upper-level SNOMED CT concepts are useful ontology anchors but are too
# generic to be useful fallback mappings for an adverse-event code.  Parent
# traversal stops before them rather than claiming that every finding maps to
# "Clinical finding" or every disorder maps to "Disease".
GENERIC_SNOMED_PARENT_CODES = {
    "138875005",  # SNOMED CT Concept
    "404684003",  # Clinical finding
    "64572001",   # Disease
    "123037004",  # Body structure
    "71388002",   # Procedure
    "272379006",  # Event
    "243796009",  # Situation with explicit context
    "363787002",  # Observable entity
}
# Ontology roots are not reportable disease/phenotype mappings even when a
# source vocabulary happens to xref them directly.
GENERIC_ONTOLOGY_TARGET_NODES = {
    "MONDO:0000001",  # disease or disorder
    "HP:0000001",     # All
    "HP:0000118",     # Phenotypic abnormality
}
# HPO's Stercoral ulcer term xrefs the generic SNOMED/UMLS concept
# "Ulceration of colon".  That source is broader than the HPO target, so
# reverse traversal would incorrectly specialize ulcerative colitis.
CURATED_UNSAFE_HPO_XREF_PAIRS = {
    ("SCTID:46040000", "HP:0012425"),
    ("UMLS:C0267491", "HP:0012425"),
}


def repo_path(*parts: str) -> Path:
    return REPO_ROOT.joinpath(*parts)


def rel(path: Path) -> str:
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def clean(value) -> str:
    return (value or "").strip()


def split_codes(value: str | None) -> list[str]:
    if not value:
        return []
    normalized = value.replace("|", ",").replace(";", ",")
    return [part.strip() for part in normalized.split(",") if part.strip()]


def format_int(value) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "0"


def format_pct(value: float | None) -> str:
    if value is None:
        return "0%"
    return f"{value * 100:.1f}%"


def html_table(headers, rows) -> str:
    out = ["<table>", "<thead><tr>"]
    for header in headers:
        out.append(f"<th>{html.escape(str(header))}</th>")
    out.append("</tr></thead><tbody>")
    for row in rows:
        out.append("<tr>")
        for cell in row:
            out.append(f"<td>{cell}</td>")
        out.append("</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def pairwise(values):
    for index in range(len(values) - 1):
        yield values[index], values[index + 1]


def edge_key(left: str, right: str) -> tuple[str, str]:
    return (left, right) if left <= right else (right, left)


def node_prefix(node: str) -> str:
    if ":" not in node:
        return ""
    return node.split(":", 1)[0]


def normalize_xref(prefix: str, code: str) -> str | None:
    prefix = clean(prefix)
    code = clean(code)
    if not prefix or not code:
        return None
    if prefix in {"HP", "HPO"}:
        return code if code.startswith("HP:") else f"HP:{code}"
    if prefix in {"MDR", "MEDDRA"}:
        return code if code.startswith("MedDRA:") else f"MedDRA:{code}"
    if prefix in {"SNOMEDCT", "SNOMEDCT_US", "SCTID"}:
        return code if code.startswith("SCTID:") else f"SCTID:{code}"
    if prefix == "MONDO":
        return code if code.startswith("MONDO:") else f"MONDO:{code}"
    if prefix == "UMLS":
        return code if code.startswith("UMLS:") else f"UMLS:{code}"
    return f"{prefix}:{code}"


def target_name(node: str, labels: dict[str, str]) -> str:
    return labels.get(node, node)


def source_display_name(code: str, vocab: str, meddra_names: dict[str, str], snomed_names: dict[str, str]) -> str:
    if vocab == "MedDRA":
        return meddra_names.get(code) or code
    if vocab == "SCTID":
        return snomed_names.get(code) or code
    return code


def load_selected_sources(mapped_csv: Path) -> tuple[set[str], set[str], dict[str, str], dict[str, str]]:
    selected_meddra: set[str] = set()
    selected_snomed: set[str] = set()
    meddra_names: dict[str, str] = {}
    snomed_names: dict[str, str] = {}

    with mapped_csv.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            meddra_code = clean(row.get("effect_meddra_id"))
            if meddra_code:
                selected_meddra.add(meddra_code)
                name = clean(row.get("effect_name"))
                if name and meddra_code not in meddra_names:
                    meddra_names[meddra_code] = name
            preferred_codes = split_codes(row.get("preferred_mapping_codes"))
            preferred_strings = split_codes(row.get("preferred_mapping_strings"))
            for index, code in enumerate(preferred_codes):
                selected_snomed.add(code)
                if code not in snomed_names:
                    if index < len(preferred_strings) and preferred_strings[index]:
                        snomed_names[code] = preferred_strings[index]
                    elif clean(row.get("preferred_mapping_strings")):
                        snomed_names[code] = clean(row.get("preferred_mapping_strings"))

    return selected_meddra, selected_snomed, meddra_names, snomed_names


def load_non_medgen_snomed_evidence(mapped_csv: Path) -> dict[str, set[str]]:
    evidence_by_meddra: dict[str, set[str]] = defaultdict(set)
    with mapped_csv.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            meddra_code = clean(row.get("effect_meddra_id"))
            if not meddra_code:
                continue
            evidence = evidence_by_meddra[meddra_code]
            for column in NON_MEDGEN_SNOMED_EVIDENCE_COLUMNS:
                evidence.update(split_codes(row.get(column)))
            mondo_codes = set(split_codes(row.get("mondo_codes")))
            medgen_mondo_codes = set(
                split_codes(row.get("medgen_mondo_additional_snomed_codes"))
            )
            evidence.update(mondo_codes - medgen_mondo_codes)
    return evidence_by_meddra


def load_kg_mondo_ids(path: Path) -> dict[str, str]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"KG MONDO file has no header: {path}")
        id_field = next(
            (
                field
                for field in reader.fieldnames
                if clean(field).lower().replace("_", " ") in {"mondo id", "term"}
            ),
            None,
        )
        if not id_field:
            raise ValueError(f"KG MONDO file has no MONDO identifier column: {path}")
        label_field = next(
            (field for field in reader.fieldnames if clean(field).lower() in {"label", "name"}),
            None,
        )
        result = {}
        for row in reader:
            mondo_id = clean(row.get(id_field))
            if not mondo_id:
                continue
            if not mondo_id.startswith("MONDO:"):
                mondo_id = f"MONDO:{mondo_id}"
            result.setdefault(mondo_id, clean(row.get(label_field)) if label_field else "")
        return result


def load_active_obo_ids(path: Path, prefix: str) -> set[str]:
    active_ids: set[str] = set()
    current: dict[str, object] | None = None

    def add_term(term) -> None:
        if not term or term.get("obsolete"):
            return
        identifier = clean(term.get("id"))
        if identifier.startswith(prefix):
            active_ids.add(identifier)

    with path.open(encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.rstrip("\n")
            if line == "[Term]":
                add_term(current)
                current = {}
                continue
            if line.startswith("["):
                add_term(current)
                current = None
                continue
            if current is None:
                continue
            if line.startswith("id: "):
                current["id"] = line.split("id: ", 1)[1].strip()
            elif line.startswith("is_obsolete: true"):
                current["obsolete"] = True
    add_term(current)
    return active_ids


def build_kg_mondo_coverage(
    kg_sources: dict[str, dict[str, str]],
    full_meddra_sources_by_target: dict[str, set[str]],
    baseline_meddra_sources_by_target: dict[str, set[str]],
    exact_full_meddra_sources_by_target: dict[str, set[str]] | None = None,
    exact_baseline_meddra_sources_by_target: dict[str, set[str]] | None = None,
):
    exact_full_meddra_sources_by_target = (
        full_meddra_sources_by_target
        if exact_full_meddra_sources_by_target is None
        else exact_full_meddra_sources_by_target
    )
    exact_baseline_meddra_sources_by_target = (
        baseline_meddra_sources_by_target
        if exact_baseline_meddra_sources_by_target is None
        else exact_baseline_meddra_sources_by_target
    )
    rows = []
    metrics = []
    for kg_name, mondo_ids in kg_sources.items():
        mapped = set(mondo_ids) & set(full_meddra_sources_by_target)
        baseline_mapped = set(mondo_ids) & set(baseline_meddra_sources_by_target)
        novel = mapped - baseline_mapped
        exact_mapped = set(mondo_ids) & set(exact_full_meddra_sources_by_target)
        exact_baseline_mapped = set(mondo_ids) & set(exact_baseline_meddra_sources_by_target)
        exact_novel = exact_mapped - exact_baseline_mapped
        total = len(mondo_ids)
        prefix = kg_name.lower()
        metrics.extend(
            [
                (f"{prefix}_mondo_ids_total", total),
                (f"{prefix}_mapped_from_min5_meddra", len(mapped)),
                (f"{prefix}_coverage_pct", format_pct(len(mapped) / total if total else None)),
                (f"{prefix}_mapped_without_medgen", len(baseline_mapped)),
                (f"{prefix}_newly_mapped_via_medgen", len(novel)),
                (
                    f"{prefix}_incremental_medgen_pct",
                    format_pct(len(novel) / total if total else None),
                ),
                (f"{prefix}_mondo_ids_mapped_exact", len(exact_mapped)),
                (
                    f"{prefix}_exact_coverage_pct",
                    format_pct(len(exact_mapped) / total if total else None),
                ),
                (f"{prefix}_mondo_ids_mapped_broader_only", len(mapped - exact_mapped)),
                (f"{prefix}_new_exact_routes_via_medgen", len(exact_novel)),
            ]
        )
        for mondo_id, label in sorted(mondo_ids.items()):
            full_sources = full_meddra_sources_by_target.get(mondo_id, set())
            baseline_sources = baseline_meddra_sources_by_target.get(mondo_id, set())
            exact_sources = exact_full_meddra_sources_by_target.get(mondo_id, set())
            exact_baseline_sources = exact_baseline_meddra_sources_by_target.get(mondo_id, set())
            rows.append(
                {
                    "kg_source": kg_name,
                    "mondo_id": mondo_id,
                    "mondo_label": label,
                    "maps_from_min5_meddra": "yes" if full_sources else "no",
                    "maps_from_min5_meddra_exact": "yes" if exact_sources else "no",
                    "maps_from_min5_meddra_broader_only": (
                        "yes" if full_sources and not exact_sources else "no"
                    ),
                    "maps_without_medgen": "yes" if baseline_sources else "no",
                    "maps_without_medgen_exact": "yes" if exact_baseline_sources else "no",
                    "new_via_medgen": "yes" if full_sources and not baseline_sources else "no",
                    "new_exact_route_via_medgen": (
                        "yes" if exact_sources and not exact_baseline_sources else "no"
                    ),
                    "min5_meddra_source_count": str(len(full_sources)),
                    "min5_meddra_codes": " | ".join(sorted(full_sources)),
                }
            )
    return metrics, rows


@dataclass
class EdgeBundle:
    kinds: set[str] = field(default_factory=set)
    source_files: set[str] = field(default_factory=set)
    predicates: set[str] = field(default_factory=set)
    source_sabs: set[str] = field(default_factory=set)
    source_match_fields: set[str] = field(default_factory=set)
    ttys: set[str] = field(default_factory=set)
    xrefs: set[str] = field(default_factory=set)
    count: int = 0

    def merge(self, other: "EdgeBundle") -> None:
        self.kinds.update(other.kinds)
        self.source_files.update(other.source_files)
        self.predicates.update(other.predicates)
        self.source_sabs.update(other.source_sabs)
        self.source_match_fields.update(other.source_match_fields)
        self.ttys.update(other.ttys)
        self.xrefs.update(other.xrefs)
        self.count += other.count


def add_edge(
    adjacency: dict[str, set[str]],
    bundles: dict[tuple[str, str], EdgeBundle],
    left: str,
    right: str,
    bundle: EdgeBundle,
) -> None:
    adjacency[left].add(right)
    adjacency[right].add(left)
    key = edge_key(left, right)
    current = bundles.get(key)
    if current is None:
        bundles[key] = bundle
    else:
        current.merge(bundle)


def add_directed_edge(
    adjacency: dict[str, set[str]],
    bundles: dict[tuple[str, str], EdgeBundle],
    source: str,
    target: str,
    bundle: EdgeBundle,
) -> None:
    """Add a traversable source-to-target edge without its reverse."""
    adjacency[source].add(target)
    adjacency.setdefault(target, set())
    key = (source, target)
    current = bundles.get(key)
    if current is None:
        bundles[key] = bundle
    else:
        current.merge(bundle)


def edge_bundle(
    bundles: dict[tuple[str, str], EdgeBundle], left: str, right: str
) -> EdgeBundle | None:
    """Return directed provenance first, then symmetric-edge provenance."""
    return bundles.get((left, right)) or bundles.get(edge_key(left, right))


def build_mrconso_graph(cache_path: Path):
    adjacency: dict[str, set[str]] = defaultdict(set)
    bundles: dict[tuple[str, str], EdgeBundle] = {}

    with gzip.open(cache_path, "rb") as handle:
        index = pickle.load(handle)

    def add_cache_edges(entries_by_cui, prefix: str, sab: str):
        for cui, entries in entries_by_cui.items():
            cui_node = f"UMLS:{cui}"
            for entry in entries:
                code = clean(entry.get("code"))
                if not code:
                    continue
                code_node = f"{prefix}:{code}"
                add_edge(
                    adjacency,
                    bundles,
                    code_node,
                    cui_node,
                    EdgeBundle(
                        kinds={"mrconso"},
                        source_sabs={sab},
                        ttys={clean(entry.get("tty"))},
                        count=1,
                    ),
                )

    add_cache_edges(index.get("mdr_by_cui", {}), "MedDRA", "MDR")
    add_cache_edges(index.get("snomed_by_cui", {}), "SCTID", "SNOMEDCT_US")
    return adjacency, bundles


def build_mrconso_bridge_graph(
    mrconso_path: Path,
    target_cuis: set[str],
    allowed_external_nodes: set[str],
):
    """Add same-CUI identifiers from all MONDO-supported MRCONSO vocabularies."""
    adjacency: dict[str, set[str]] = defaultdict(set)
    bundles: dict[tuple[str, str], EdgeBundle] = {}
    node_labels: dict[str, str] = {}
    if not target_cuis or not allowed_external_nodes:
        return adjacency, bundles, node_labels

    with mrconso_path.open(
        "r", encoding="latin-1", errors="replace", newline=""
    ) as handle:
        for line in handle:
            row = line.rstrip("\n").split("|")
            if len(row) < 17:
                continue
            cui = clean(row[0])
            if cui not in target_cuis:
                continue
            suppress = clean(row[16])
            if suppress and suppress != "N":
                continue
            sab = clean(row[11])
            label = clean(row[14])
            for external_id in mondo_external_id_variants(
                sab, (row[9], row[10], row[13])
            ):
                if external_id not in allowed_external_nodes:
                    continue
                add_edge(
                    adjacency,
                    bundles,
                    f"UMLS:{cui}",
                    external_id,
                    EdgeBundle(
                        kinds={"mrconso_bridge"},
                        source_files={mrconso_path.name},
                        source_sabs={sab},
                        ttys={clean(row[12])},
                        count=1,
                    ),
                )
                if label:
                    node_labels.setdefault(external_id, label)
    return adjacency, bundles, node_labels


def build_accepted_meddra_snomed_graph(
    mapped_csv: Path,
    active_snomed_nodes: set[str],
    exact_only: bool = False,
):
    """Build directed edges for accepted canonical MedDRA-to-SNOMED mappings."""
    adjacency: dict[str, set[str]] = defaultdict(set)
    bundles: dict[tuple[str, str], EdgeBundle] = {}
    node_labels: dict[str, str] = {}
    with mapped_csv.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            decision = clean(row.get("mapping_decision")).lower()
            if decision not in ACCEPTED_MAPPING_DECISIONS:
                continue
            meddra_code = clean(row.get("effect_meddra_id"))
            if not meddra_code:
                continue
            relation = clean(row.get("mapping_review_equivalency")).lower()
            if relation == "narrower":
                # The requested fallback may generalize, but must not silently
                # specialize a MedDRA source through a narrower target.
                continue
            is_exact = relation not in NON_EQUIVALENT_REVIEW_RELATIONS
            if exact_only and not is_exact:
                continue
            predicate = "row:exact" if is_exact else f"row:{relation}"
            codes = split_codes(row.get("preferred_mapping_codes"))
            labels = split_codes(row.get("preferred_mapping_strings"))
            for index, snomed_code in enumerate(codes):
                snomed_node = f"SCTID:{snomed_code}"
                if snomed_node not in active_snomed_nodes:
                    continue
                label = labels[index] if index < len(labels) else ""
                add_directed_edge(
                    adjacency,
                    bundles,
                    f"MedDRA:{meddra_code}",
                    snomed_node,
                    EdgeBundle(
                        kinds={"accepted_mapping"},
                        source_files={mapped_csv.name},
                        predicates={predicate},
                        source_match_fields={
                            decision,
                            clean(row.get("meddra_snomed_mapping_confidence_basis")),
                        },
                        count=1,
                    ),
                )
                if label:
                    node_labels.setdefault(snomed_node, label)
    return adjacency, bundles, node_labels


def _mapping_label_key(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", clean(value).casefold()))


def build_strong_alternative_meddra_snomed_graph(
    mapped_csv: Path,
    active_snomed_nodes: set[str],
):
    """Retain only exceptionally well-corroborated exact alternatives.

    An alternative must be active, have the same normalized preferred label as
    the MedDRA term, occur in both directions of the UMLS MedDRA/SNOMED maps,
    share the UMLS CUI and string evidence, and also be supported by MedGen or
    an exact MONDO route.  Manual-review rows and warning-bearing automatic
    rows are intentionally not expanded.
    """
    candidates: dict[tuple[str, str], dict[str, object]] = {}
    with mapped_csv.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if clean(row.get("mapping_decision")).lower() != "accepted_automatic":
                continue
            relation = clean(row.get("mapping_review_equivalency")).lower()
            if relation in NON_EQUIVALENT_REVIEW_RELATIONS:
                continue
            meddra_code = clean(row.get("effect_meddra_id"))
            meddra_name = clean(row.get("effect_name"))
            if not meddra_code or not meddra_name:
                continue
            preferred = set(split_codes(row.get("preferred_mapping_codes")))
            if not preferred:
                continue

            evidence_by_code: dict[str, set[str]] = defaultdict(set)
            labels_by_code: dict[str, set[str]] = defaultdict(set)
            for method, (code_column, name_column) in (
                STRONG_ALTERNATIVE_METHOD_COLUMNS.items()
            ):
                codes = split_codes(row.get(code_column))
                names = split_codes(row.get(name_column))
                for index, code in enumerate(codes):
                    evidence_by_code[code].add(method)
                    if index < len(names):
                        labels_by_code[code].add(names[index])

            required = {"string", "cui", "meddra_map", "snomed_map"}
            for snomed_code, evidence in evidence_by_code.items():
                snomed_node = f"SCTID:{snomed_code}"
                if snomed_code in preferred or snomed_node not in active_snomed_nodes:
                    continue
                if not required.issubset(evidence) or not evidence & {
                    "medgen",
                    "mondo",
                }:
                    continue
                exact_labels = {
                    label
                    for label in labels_by_code[snomed_code]
                    if _mapping_label_key(label) == _mapping_label_key(meddra_name)
                }
                if not exact_labels:
                    continue
                key = (meddra_code, snomed_code)
                record = candidates.setdefault(
                    key,
                    {
                        "meddra_code": meddra_code,
                        "meddra_name": meddra_name,
                        "snomed_code": snomed_code,
                        "snomed_name": sorted(exact_labels)[0],
                        "preferred_codes": set(),
                        "evidence": set(),
                    },
                )
                record["preferred_codes"].update(preferred)
                record["evidence"].update(evidence)

    adjacency: dict[str, set[str]] = defaultdict(set)
    bundles: dict[tuple[str, str], EdgeBundle] = {}
    node_labels: dict[str, str] = {}
    records = []
    for record in candidates.values():
        source = f"MedDRA:{record['meddra_code']}"
        target = f"SCTID:{record['snomed_code']}"
        add_directed_edge(
            adjacency,
            bundles,
            source,
            target,
            EdgeBundle(
                kinds={"accepted_mapping", "strong_alternative_mapping"},
                source_files={mapped_csv.name},
                predicates={"row:exact"},
                source_match_fields=set(record["evidence"])
                | {"active_umls_snomedct_us", "exact_label_match"},
                count=1,
            ),
        )
        node_labels[target] = str(record["snomed_name"])
        records.append(
            {
                **record,
                "preferred_codes": sorted(record["preferred_codes"]),
                "evidence": sorted(record["evidence"]),
            }
        )
    records.sort(key=lambda row: (row["meddra_code"], row["snomed_code"]))
    return adjacency, bundles, node_labels, records


def build_one_hop_snomed_parent_graph(
    snapshot_root: Path,
    child_nodes: set[str],
    active_snomed_nodes: set[str],
):
    """Add directed active SNOMED child-to-parent edges for selected children."""
    relationship_path = Path(discover_rf2_relationship_file(str(snapshot_root)))
    child_codes = {
        node.split(":", 1)[1]
        for node in child_nodes
        if node.startswith("SCTID:")
    }
    adjacency: dict[str, set[str]] = defaultdict(set)
    bundles: dict[tuple[str, str], EdgeBundle] = {}
    with relationship_path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            if row.get("active") != "1" or row.get("typeId") != SNOMED_IS_A_TYPE_ID:
                continue
            child_code = clean(row.get("sourceId"))
            if child_code not in child_codes:
                continue
            parent_code = clean(row.get("destinationId"))
            if parent_code in GENERIC_SNOMED_PARENT_CODES:
                continue
            parent_node = f"SCTID:{parent_code}"
            if parent_node not in active_snomed_nodes:
                continue
            add_directed_edge(
                adjacency,
                bundles,
                f"SCTID:{child_code}",
                parent_node,
                EdgeBundle(
                    kinds={"snomed_parent"},
                    source_files={relationship_path.name},
                    predicates={"rdfs:subClassOf"},
                    source_sabs={"SNOMEDCT_US"},
                    count=1,
                ),
            )
    return adjacency, bundles, {}, relationship_path


def build_medgen_graph(
    medgen_path: Path,
    target_cuis: set[str],
    active_snomed_nodes: set[str] | None = None,
    active_mondo_ids: set[str] | None = None,
    active_hpo_ids: set[str] | None = None,
):
    adjacency: dict[str, set[str]] = defaultdict(set)
    bundles: dict[tuple[str, str], EdgeBundle] = {}
    node_labels: dict[str, str] = {}
    medgen_index = load_medgen_cui_index(medgen_path, target_cuis=target_cuis)
    source_file = medgen_path.name

    def add_medgen_edge(cui: str, node: str, source: str, label: str) -> None:
        add_edge(
            adjacency,
            bundles,
            f"UMLS:{cui}",
            node,
            EdgeBundle(
                kinds={"medgen_mapping"},
                source_files={source_file},
                source_sabs={source},
                count=1,
            ),
        )
        if label:
            node_labels.setdefault(node, label)

    for cui, record in medgen_index.items():
        preferred_name = sorted(record.get("pref_names", ()) or ("",))[0]
        node_labels.setdefault(f"UMLS:{cui}", preferred_name or cui)
        for external_id in record.get("external_ids", ()):
            prefix = external_id.split(":", 1)[0]
            if prefix == "SCTID" and (
                active_snomed_nodes is not None
                and external_id not in active_snomed_nodes
            ):
                continue
            if prefix == "HP" and (
                active_hpo_ids is not None and external_id not in active_hpo_ids
            ):
                continue
            if prefix == "MONDO" and (
                active_mondo_ids is not None and external_id not in active_mondo_ids
            ):
                continue
            source = {
                "SCTID": "SNOMEDCT_US",
                "HP": "HPO",
                "MEDGEN": "MedGen",
            }.get(prefix, prefix)
            add_medgen_edge(cui, external_id, source, preferred_name)

    return adjacency, bundles, node_labels, medgen_index


def build_mondo_graph(mapping_dir: Path, mondo_obo: Path, exact_only: bool = False):
    active_mondo_ids = load_active_mondo_ids(mondo_obo) if mondo_obo.exists() else set()
    loader = load_mondo_exact_mapping_index if exact_only else load_mondo_mapping_index
    records = loader(sorted(mapping_dir.glob("*.sssom.tsv")), active_mondo_ids=active_mondo_ids)

    adjacency: dict[str, set[str]] = defaultdict(set)
    bundles: dict[tuple[str, str], EdgeBundle] = {}
    node_labels: dict[str, str] = {}

    for external_id, mappings in records["object_to_mondo"].items():
        if node_prefix(external_id) not in ALLOWED_NODE_PREFIXES:
            continue
        for mapping in mappings:
            mondo_id = clean(mapping.get("mondo_id"))
            if not mondo_id:
                continue
            node_labels.setdefault(mondo_id, clean(mapping.get("mondo_name")) or mondo_id)
            node_labels.setdefault(external_id, clean(mapping.get("object_label")) or external_id)
            add_edge(
                adjacency,
                bundles,
                mondo_id,
                external_id,
                EdgeBundle(
                    kinds={"mondo_mapping"},
                    source_files={clean(mapping.get("source_file"))},
                    predicates={clean(mapping.get("predicate"))},
                    count=1,
                ),
            )

    return adjacency, bundles, node_labels, records


def build_hpo_graph(
    hpo_obo: Path, allowed_nodes: set[str], exact_only: bool = False
):
    """Build HPO xref edges without allowing reused xrefs to fan out.

    HPO xrefs are untyped, and a few generic external identifiers are repeated
    on a broad HPO term and many of its descendants.  When a reused xref has a
    single broadest HPO target according to ``is_a``, retain only that target
    as an explicitly broader/related resolution.  Reused xrefs with multiple
    incomparable broadest targets are omitted.  Exact-only traversal keeps
    only xrefs that occur on one active HPO term.
    """
    adjacency: dict[str, set[str]] = defaultdict(set)
    bundles: dict[tuple[str, str], EdgeBundle] = {}
    node_labels: dict[str, str] = {}

    if not hpo_obo.exists():
        raise FileNotFoundError(f"Missing HPO OBO file: {hpo_obo}")

    terms: dict[str, dict[str, object]] = {}
    current: dict[str, object] | None = None

    def collect_term(term):
        if not term or term.get("obsolete"):
            return
        hp_id = clean(term.get("id"))
        if not hp_id.startswith("HP:"):
            return
        terms[hp_id] = term
        node_labels.setdefault(hp_id, clean(term.get("name")) or hp_id)

    with hpo_obo.open(encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.rstrip("\n")
            if line == "[Term]":
                collect_term(current)
                current = {"xrefs": [], "parents": []}
                continue
            if line.startswith("["):
                collect_term(current)
                current = None
                continue
            if current is None:
                continue
            if line.startswith("id: "):
                current["id"] = line.split("id: ", 1)[1].strip()
            elif line.startswith("name: "):
                current["name"] = line.split("name: ", 1)[1].strip()
            elif line.startswith("is_obsolete: true"):
                current["obsolete"] = True
            elif line.startswith("xref: "):
                current["xrefs"].append(line.split("xref: ", 1)[1].strip())
            elif line.startswith("is_a: "):
                current["parents"].append(
                    line.split("is_a: ", 1)[1].split()[0].strip()
                )
    collect_term(current)

    xref_targets: dict[str, set[str]] = defaultdict(set)
    xref_tokens: dict[str, set[str]] = defaultdict(set)
    for hp_id, term in terms.items():
        for xref in term.get("xrefs", []):
            token = clean(xref).split()[0] if clean(xref) else ""
            if ":" not in token:
                continue
            prefix, code = token.split(":", 1)
            normalized = normalize_xref(prefix, code)
            if not normalized or node_prefix(normalized) not in ALLOWED_NODE_PREFIXES:
                continue
            xref_targets[normalized].add(hp_id)
            xref_tokens[normalized].add(token)

    parents_by_id = {
        hp_id: {
            parent
            for parent in term.get("parents", [])
            if parent in terms
        }
        for hp_id, term in terms.items()
    }

    def has_candidate_ancestor(hp_id: str, candidates: set[str]) -> bool:
        pending = list(parents_by_id.get(hp_id, ()))
        seen = set()
        while pending:
            parent = pending.pop()
            if parent in seen:
                continue
            if parent in candidates:
                return True
            seen.add(parent)
            pending.extend(parents_by_id.get(parent, ()))
        return False

    for normalized, candidates in xref_targets.items():
        if normalized not in allowed_nodes:
            continue
        reused = len(candidates) > 1
        if reused:
            broadest = {
                hp_id
                for hp_id in candidates
                if not has_candidate_ancestor(hp_id, candidates - {hp_id})
            }
            selected = broadest if not exact_only and len(broadest) == 1 else set()
            predicate = "hpo:reusedXrefResolvedToBroadest"
        else:
            selected = candidates
            predicate = "hpo:uniqueXref"

        selected = {
            hp_id
            for hp_id in selected
            if (normalized, hp_id) not in CURATED_UNSAFE_HPO_XREF_PAIRS
        }

        rejected = candidates - selected
        for hp_id in rejected:
            key = edge_key(hp_id, normalized)
            marker = EdgeBundle(
                kinds={"hpo_xref_ambiguous"},
                predicates={"hpo:unsafeXrefRejected"},
                xrefs=xref_tokens[normalized],
                count=0,
            )
            if key in bundles:
                bundles[key].merge(marker)
            else:
                bundles[key] = marker

        if selected:
            node_labels.setdefault(normalized, normalized)
        for hp_id in selected:
            add_edge(
                adjacency,
                bundles,
                hp_id,
                normalized,
                EdgeBundle(
                    kinds={"hpo_xref"},
                    predicates={predicate},
                    xrefs=xref_tokens[normalized],
                    count=1,
                ),
            )
    return adjacency, bundles, node_labels


def prune_rejected_hpo_edges(
    adjacency: dict[str, set[str]],
    bundles: dict[tuple[str, str], EdgeBundle],
) -> None:
    """Remove edges whose reused HPO xref has no defensible direction."""
    for (left, right), bundle in bundles.items():
        if "hpo:unsafeXrefRejected" not in bundle.predicates:
            continue
        adjacency.get(left, set()).discard(right)
        adjacency.get(right, set()).discard(left)


def merge_graph(
    adjacency: dict[str, set[str]],
    bundles: dict[tuple[str, str], EdgeBundle],
    node_labels: dict[str, str],
    other_adj: dict[str, set[str]],
    other_bundles: dict[tuple[str, str], EdgeBundle],
    other_labels: dict[str, str],
) -> None:
    for node, neighbors in other_adj.items():
        adjacency[node].update(neighbors)
    for key, bundle in other_bundles.items():
        current = bundles.get(key)
        if current is None:
            bundles[key] = bundle
        else:
            current.merge(bundle)
    for node, label in other_labels.items():
        node_labels.setdefault(node, label)


def clone_graph(adjacency, bundles):
    cloned_adjacency = defaultdict(
        set,
        {
            node: set(neighbors)
            for node, neighbors in adjacency.items()
        },
    )
    cloned_bundles = {
        key: EdgeBundle(
            kinds=set(bundle.kinds),
            source_files=set(bundle.source_files),
            predicates=set(bundle.predicates),
            source_sabs=set(bundle.source_sabs),
            source_match_fields=set(bundle.source_match_fields),
            ttys=set(bundle.ttys),
            xrefs=set(bundle.xrefs),
            count=bundle.count,
        )
        for key, bundle in bundles.items()
    }
    return cloned_adjacency, cloned_bundles


def remove_directed_edges(
    adjacency: dict[str, set[str]],
    edge_keys,
) -> None:
    for source, target in edge_keys:
        adjacency.get(source, set()).discard(target)


def path_mapping_scope(path: list[str], bundles: dict[tuple[str, str], EdgeBundle]) -> str:
    non_exact_predicates = set()
    for left, right in pairwise(path):
        bundle = edge_bundle(bundles, left, right)
        if not bundle:
            continue
        if "snomed_parent" in bundle.kinds:
            non_exact_predicates.add("snomed_is_a_1")
        if "accepted_mapping" in bundle.kinds:
            predicates = {clean(value) for value in bundle.predicates if clean(value)}
            non_exact_predicates.update(
                value for value in predicates if value != "row:exact"
            )
        if "mondo_mapping" in bundle.kinds:
            predicates = {clean(value) for value in bundle.predicates if clean(value)}
            if not predicates & {"skos:exactMatch", "exactMatch"}:
                non_exact_predicates.update(predicates or {"unspecified"})
        if (
            "hpo_xref" in bundle.kinds
            and "hpo:reusedXrefResolvedToBroadest" in bundle.predicates
        ):
            non_exact_predicates.add("hpo_reused_xref_broadest")
    if path and path[0].startswith("SCTID:") and path[-1].startswith("MONDO:"):
        internal_nodes = path[1:-1]
        if any(
            not (node.startswith("UMLS:") or node.startswith("SCTID:"))
            for node in internal_nodes
        ):
            non_exact_predicates.add("indirect_external_bridge")
        if internal_nodes and internal_nodes[0].startswith("UMLS:"):
            first_bundle = edge_bundle(bundles, path[0], internal_nodes[0])
            if first_bundle is None or "FN" not in first_bundle.ttys:
                non_exact_predicates.add("snomed_synonym_cui")
    if not non_exact_predicates:
        return "exact"
    return f"broader_or_related:{','.join(sorted(non_exact_predicates))}"


def _parent_terminal_edge_is_safe(
    target: str, bundle: EdgeBundle | None
) -> bool:
    """Validate the final mapping edge of a SNOMED-parent fallback route.

    A parent fallback is deliberately higher precision than ordinary graph
    traversal.  MONDO's SSSOM subject is the MONDO term, so narrowMatch is the
    predicate whose reverse traversal generalizes an external source into a
    broader MONDO target.  broadMatch would specialize the source and
    relatedMatch has no hierarchical direction.
    """
    if bundle is None:
        return False
    if target.startswith("MONDO:"):
        predicates = {clean(value) for value in bundle.predicates if clean(value)}
        return (
            "mondo_mapping" in bundle.kinds
            and bool(
                predicates
                & {
                    "skos:exactMatch",
                    "exactMatch",
                    "skos:narrowMatch",
                    "narrowMatch",
                }
            )
        )
    if target.startswith("HP:"):
        return (
            "hpo:reusedXrefResolvedToBroadest" not in bundle.predicates
            and "hpo:unsafeXrefRejected" not in bundle.predicates
            and bool(bundle.kinds & {"hpo_xref", "medgen_mapping"})
        )
    return False


def _next_mapping_state(
    node: str,
    neighbor: str,
    terminal_nodes: set[str],
    bundle: EdgeBundle | None,
    umls_count: int,
    parent_count: int,
    parent_stage: int,
) -> tuple[int, int, int] | None:
    """Return traversal counters, or reject an unsafe graph transition.

    ``parent_stage`` is 0 before a parent edge, 1 while positioned on the
    one-hop parent, and 2 after the optional parent-to-CUI bridge.  Once a
    parent has been used, only ``parent -> target`` or
    ``parent -> one UMLS CUI -> target`` is permitted.  This prevents generic
    parents from fanning through NCIt, ICD, MeSH, or alternate SNOMED codes.
    """
    next_umls_count = umls_count + int(neighbor.startswith("UMLS:"))
    if next_umls_count > 1:
        return None

    is_parent_edge = bundle is not None and "snomed_parent" in bundle.kinds
    next_parent_count = parent_count + int(is_parent_edge)
    if next_parent_count > 1:
        return None

    next_parent_stage = parent_stage
    if is_parent_edge:
        next_parent_stage = 1
    elif parent_stage == 1:
        if neighbor in terminal_nodes:
            # Direct HPO xrefs are untyped.  Require a corroborating same-CUI
            # route for parent-derived HPO coverage.
            if neighbor.startswith("HP:") or not _parent_terminal_edge_is_safe(
                neighbor, bundle
            ):
                return None
        elif neighbor.startswith("UMLS:"):
            # A SNOMED code may have synonym rows assigned to secondary UMLS
            # CUIs.  Parent fallback uses only the CUI containing its active
            # fully specified name, avoiding synonym-CUI specializations.
            if (
                bundle is None
                or "mrconso" not in bundle.kinds
                or "FN" not in bundle.ttys
            ):
                return None
            next_parent_stage = 2
        else:
            return None
    elif parent_stage == 2:
        if neighbor not in terminal_nodes or not _parent_terminal_edge_is_safe(
            neighbor, bundle
        ):
            return None

    return next_umls_count, next_parent_count, next_parent_stage


def mapping_reachable(
    source: str,
    adjacency: dict[str, set[str]],
    terminal_nodes: set[str],
    bundles: dict[tuple[str, str], EdgeBundle] | None = None,
) -> set[str]:
    """Return nodes reachable through a concept-safe mapping route.

    MONDO and HPO nodes are mapping targets, not intermediate equivalence
    bridges.  A route may also contain at most one UMLS CUI: traversing from one
    CUI through a shared external identifier into another CUI conflates an
    association (for example, a variant observed in two diseases) with concept
    identity. Directed SNOMED hierarchy traversal is capped at one parent edge.
    """
    if source not in adjacency:
        return set()
    initial_umls_count = 1 if source.startswith("UMLS:") else 0
    reachable = set()
    seen = {(source, initial_umls_count, 0, 0)}
    queue = deque([(source, initial_umls_count, 0, 0)])
    while queue:
        node, umls_count, parent_count, parent_stage = queue.popleft()
        reachable.add(node)
        if node != source and node in terminal_nodes:
            continue
        for neighbor in adjacency.get(node, ()):
            bundle = edge_bundle(bundles, node, neighbor) if bundles is not None else None
            counters = _next_mapping_state(
                node,
                neighbor,
                terminal_nodes,
                bundle,
                umls_count,
                parent_count,
                parent_stage,
            )
            if counters is None:
                continue
            next_umls_count, next_parent_count, next_parent_stage = counters
            state = (
                neighbor,
                next_umls_count,
                next_parent_count,
                next_parent_stage,
            )
            if state not in seen:
                seen.add(state)
                queue.append(state)
    return reachable


def shortest_mapping_path(
    source: str,
    target: str,
    adjacency: dict[str, set[str]],
    terminal_nodes: set[str],
    bundles: dict[tuple[str, str], EdgeBundle] | None = None,
) -> list[str]:
    if source == target:
        return [source]
    initial_state = (source, 1 if source.startswith("UMLS:") else 0, 0, 0)
    parents = {initial_state: None}
    queue = deque([initial_state])
    while queue:
        state = queue.popleft()
        node, umls_count, parent_count, parent_stage = state
        if node != source and node in terminal_nodes:
            continue
        for neighbor in sorted(adjacency.get(node, ())):
            bundle = edge_bundle(bundles, node, neighbor) if bundles is not None else None
            counters = _next_mapping_state(
                node,
                neighbor,
                terminal_nodes,
                bundle,
                umls_count,
                parent_count,
                parent_stage,
            )
            if counters is None:
                continue
            next_umls_count, next_parent_count, next_parent_stage = counters
            next_state = (
                neighbor,
                next_umls_count,
                next_parent_count,
                next_parent_stage,
            )
            if next_state in parents:
                continue
            parents[next_state] = state
            if neighbor == target:
                states = [next_state]
                while parents[states[-1]] is not None:
                    states.append(parents[states[-1]])
                return [item[0] for item in reversed(states)]
            queue.append(next_state)
    return []


def ordered_adjacency(adjacency: dict[str, set[str]]) -> dict[str, tuple[str, ...]]:
    return {node: tuple(sorted(neighbors)) for node, neighbors in adjacency.items()}


def target_vocab_for_node(node: str) -> str:
    if node.startswith("MONDO:"):
        return "MONDO"
    if node.startswith("HP:"):
        return "HPO"
    return ""


def enumerate_mapping_paths(
    source: str,
    adjacency: dict[str, tuple[str, ...]],
    target_nodes: set[str],
    bundles: dict[tuple[str, str], EdgeBundle] | None = None,
) -> list[list[str]]:
    """Enumerate paths without crossing targets, multiple CUIs, or two parents."""
    paths: list[list[str]] = []
    path = [source]
    visited = {source}

    def dfs(
        node: str, umls_count: int, parent_count: int, parent_stage: int
    ) -> None:
        if node != source and node in target_nodes:
            paths.append(list(path))
            return
        for neighbor in adjacency.get(node, ()):
            if neighbor in visited:
                continue
            bundle = edge_bundle(bundles, node, neighbor) if bundles is not None else None
            counters = _next_mapping_state(
                node,
                neighbor,
                target_nodes,
                bundle,
                umls_count,
                parent_count,
                parent_stage,
            )
            if counters is None:
                continue
            next_umls_count, next_parent_count, next_parent_stage = counters
            visited.add(neighbor)
            path.append(neighbor)
            dfs(
                neighbor,
                next_umls_count,
                next_parent_count,
                next_parent_stage,
            )
            path.pop()
            visited.remove(neighbor)

    dfs(source, 1 if source.startswith("UMLS:") else 0, 0, 0)
    return paths


def build_path_description(path: list[str], bundles: dict[tuple[str, str], EdgeBundle]) -> tuple[str, str]:
    node_parts = [path[0]]
    edge_parts = []
    for left, right in pairwise(path):
        bundle = edge_bundle(bundles, left, right)
        label = short_edge_label(bundle)
        node_parts.append(f"--{label}-->")
        node_parts.append(right)
        edge_parts.append(long_edge_label(bundle))
    return " ".join(node_parts), " | ".join(edge_parts)


def short_edge_label(bundle: EdgeBundle | None) -> str:
    if bundle is None:
        return "edge"
    parts = []
    if "mrconso" in bundle.kinds:
        if bundle.source_sabs:
            parts.append(f"MRCONSO:{','.join(sorted(bundle.source_sabs))}")
        else:
            parts.append("MRCONSO")
    if "mrconso_bridge" in bundle.kinds:
        if bundle.source_sabs:
            parts.append(f"MRCONSO-bridge:{','.join(sorted(bundle.source_sabs))}")
        else:
            parts.append("MRCONSO-bridge")
    if "accepted_mapping" in bundle.kinds:
        predicates = ",".join(sorted(bundle.predicates)) or "row:accepted"
        mapping_kind = (
            "strong-alternative-MedDRA-SNOMED"
            if "strong_alternative_mapping" in bundle.kinds
            else "accepted-MedDRA-SNOMED"
        )
        parts.append(f"{mapping_kind}:{predicates}")
    if "snomed_parent" in bundle.kinds:
        parts.append("SNOMED:is-a-parent(1-hop)")
    if "mondo_mapping" in bundle.kinds:
        if bundle.predicates:
            parts.append(f"MONDO:{','.join(sorted(bundle.predicates))}")
        else:
            parts.append("MONDO")
    if "medgen_mapping" in bundle.kinds:
        if bundle.source_sabs:
            parts.append(f"MedGen:{','.join(sorted(bundle.source_sabs))}")
        else:
            parts.append("MedGen")
    if "hpo_xref" in bundle.kinds:
        if "hpo:reusedXrefResolvedToBroadest" in bundle.predicates:
            parts.append("HPO:xref(resolved-to-broadest)")
        else:
            parts.append("HPO:xref")
    return " + ".join(parts) if parts else "edge"


def long_edge_label(bundle: EdgeBundle | None) -> str:
    if bundle is None:
        return "edge"
    parts = [short_edge_label(bundle)]
    if bundle.source_files:
        parts.append(f"files={','.join(sorted(bundle.source_files))}")
    if bundle.ttys:
        parts.append(f"ttys={','.join(sorted(bundle.ttys))}")
    if bundle.xrefs:
        parts.append(f"xrefs={','.join(sorted(bundle.xrefs))}")
    if bundle.source_match_fields:
        parts.append(
            "mapping_evidence=" + ",".join(sorted(bundle.source_match_fields))
        )
    parts.append(f"count={bundle.count}")
    return "; ".join(parts)


def build_metrics(summary_rows, selected_meddra: set[str], selected_snomed: set[str]):
    def aggregate(rows, vocab):
        filtered = [row for row in rows if row["source_vocab"] == vocab]
        total = len(filtered)
        mondo = sum(1 for row in filtered if row["maps_to_mondo"] == "yes")
        hpo = sum(1 for row in filtered if row["maps_to_hpo"] == "yes")
        both = sum(1 for row in filtered if row["maps_to_both"] == "yes")
        exact_mondo = sum(1 for row in filtered if row["maps_to_mondo_exact"] == "yes")
        exact_hpo = sum(1 for row in filtered if row["maps_to_hpo_exact"] == "yes")
        mondo_only = mondo - both
        hpo_only = hpo - both
        neither = total - len(
            {
                row["source_code"]
                for row in filtered
                if row["maps_to_mondo"] == "yes" or row["maps_to_hpo"] == "yes"
            }
        )
        return {
            "total": total,
            "mondo": mondo,
            "hpo": hpo,
            "both": both,
            "mondo_only": mondo_only,
            "hpo_only": hpo_only,
            "neither": neither,
            "exact_mondo": exact_mondo,
            "exact_hpo": exact_hpo,
            "broader_only_mondo": mondo - exact_mondo,
            "broader_only_hpo": hpo - exact_hpo,
        }

    med = aggregate(summary_rows, "MedDRA")
    sno = aggregate(summary_rows, "SCTID")

    return [
        ("selected_meddra_codes", len(selected_meddra)),
        ("selected_snomed_codes", len(selected_snomed)),
        ("meddra_maps_to_mondo", med["mondo"]),
        ("meddra_maps_to_hpo", med["hpo"]),
        ("meddra_maps_to_both", med["both"]),
        ("meddra_mondo_only", med["mondo_only"]),
        ("meddra_hpo_only", med["hpo_only"]),
        ("meddra_maps_to_neither", med["neither"]),
        ("meddra_maps_to_mondo_exact", med["exact_mondo"]),
        ("meddra_maps_to_hpo_exact", med["exact_hpo"]),
        ("meddra_maps_to_mondo_broader_only", med["broader_only_mondo"]),
        ("meddra_maps_to_hpo_broader_only", med["broader_only_hpo"]),
        (
            "meddra_with_direct_active_snomed_evidence_in_medgen",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
                and int(row["medgen_direct_snomed_target_count"])
            ),
        ),
        (
            "direct_meddra_snomed_evidence_pairs_in_medgen",
            sum(
                int(row["medgen_direct_snomed_target_count"])
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
            ),
        ),
        (
            "meddra_with_additional_direct_snomed_evidence_via_medgen",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
                and int(row["medgen_additional_direct_snomed_target_count"])
            ),
        ),
        (
            "additional_direct_meddra_snomed_evidence_pairs_via_medgen",
            sum(
                int(row["medgen_additional_direct_snomed_target_count"])
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
            ),
        ),
        (
            "meddra_with_additional_active_snomed_via_medgen",
            sum(1 for row in summary_rows if row["source_vocab"] == "MedDRA" and row["medgen_adds_snomed"] == "yes"),
        ),
        (
            "meddra_newly_maps_to_active_snomed_via_medgen",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
                and row["medgen_newly_covers_snomed"] == "yes"
            ),
        ),
        (
            "meddra_novel_active_snomed_target_pairs_via_medgen",
            sum(
                int(row["medgen_novel_snomed_target_count"])
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
            ),
        ),
        (
            "meddra_newly_maps_to_mondo_via_medgen",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
                and row["medgen_newly_covers_mondo"] == "yes"
            ),
        ),
        (
            "meddra_with_additional_mondo_targets_via_medgen",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
                and row["medgen_adds_mondo"] == "yes"
            ),
        ),
        (
            "meddra_novel_mondo_target_pairs_via_medgen",
            sum(
                int(row["medgen_novel_mondo_target_count"])
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
            ),
        ),
        (
            "meddra_newly_maps_to_hpo_via_medgen",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
                and row["medgen_newly_covers_hpo"] == "yes"
            ),
        ),
        (
            "meddra_with_additional_hpo_targets_via_medgen",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
                and row["medgen_adds_hpo"] == "yes"
            ),
        ),
        (
            "meddra_novel_hpo_target_pairs_via_medgen",
            sum(
                int(row["medgen_novel_hpo_target_count"])
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
            ),
        ),
        (
            "meddra_with_new_exact_snomed_routes_via_medgen",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
                and int(row["medgen_novel_exact_snomed_target_count"])
            ),
        ),
        (
            "meddra_new_exact_snomed_target_pairs_via_medgen",
            sum(
                int(row["medgen_novel_exact_snomed_target_count"])
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
            ),
        ),
        (
            "meddra_with_new_exact_mondo_routes_via_medgen",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
                and int(row["medgen_novel_exact_mondo_target_count"])
            ),
        ),
        (
            "meddra_new_exact_mondo_target_pairs_via_medgen",
            sum(
                int(row["medgen_novel_exact_mondo_target_count"])
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
            ),
        ),
        (
            "meddra_with_new_exact_hpo_routes_via_medgen",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
                and int(row["medgen_novel_exact_hpo_target_count"])
            ),
        ),
        (
            "meddra_new_exact_hpo_target_pairs_via_medgen",
            sum(
                int(row["medgen_novel_exact_hpo_target_count"])
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
            ),
        ),
        (
            "meddra_newly_maps_to_mondo_via_one_hop_snomed_parent",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
                and row["snomed_parent_newly_covers_mondo"] == "yes"
            ),
        ),
        (
            "meddra_with_additional_mondo_targets_via_one_hop_snomed_parent",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
                and row["snomed_parent_adds_mondo"] == "yes"
            ),
        ),
        (
            "meddra_novel_mondo_target_pairs_via_one_hop_snomed_parent",
            sum(
                int(row["snomed_parent_novel_mondo_target_count"])
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
            ),
        ),
        (
            "meddra_newly_maps_to_hpo_via_one_hop_snomed_parent",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
                and row["snomed_parent_newly_covers_hpo"] == "yes"
            ),
        ),
        (
            "meddra_with_additional_hpo_targets_via_one_hop_snomed_parent",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
                and row["snomed_parent_adds_hpo"] == "yes"
            ),
        ),
        (
            "meddra_novel_hpo_target_pairs_via_one_hop_snomed_parent",
            sum(
                int(row["snomed_parent_novel_hpo_target_count"])
                for row in summary_rows
                if row["source_vocab"] == "MedDRA"
            ),
        ),
        ("snomed_maps_to_mondo", sno["mondo"]),
        ("snomed_maps_to_hpo", sno["hpo"]),
        ("snomed_maps_to_both", sno["both"]),
        ("snomed_mondo_only", sno["mondo_only"]),
        ("snomed_hpo_only", sno["hpo_only"]),
        ("snomed_maps_to_neither", sno["neither"]),
        ("snomed_maps_to_mondo_exact", sno["exact_mondo"]),
        ("snomed_maps_to_hpo_exact", sno["exact_hpo"]),
        ("snomed_maps_to_mondo_broader_only", sno["broader_only_mondo"]),
        ("snomed_maps_to_hpo_broader_only", sno["broader_only_hpo"]),
        (
            "snomed_newly_maps_to_mondo_via_medgen",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "SCTID"
                and row["medgen_newly_covers_mondo"] == "yes"
            ),
        ),
        (
            "snomed_newly_maps_to_hpo_via_medgen",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "SCTID"
                and row["medgen_newly_covers_hpo"] == "yes"
            ),
        ),
        (
            "snomed_newly_maps_to_mondo_via_one_hop_parent",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "SCTID"
                and row["snomed_parent_newly_covers_mondo"] == "yes"
            ),
        ),
        (
            "snomed_newly_maps_to_hpo_via_one_hop_parent",
            sum(
                1
                for row in summary_rows
                if row["source_vocab"] == "SCTID"
                and row["snomed_parent_newly_covers_hpo"] == "yes"
            ),
        ),
    ]


def summarize_for_html(summary_rows: list[dict[str, str]], vocab: str) -> list[dict[str, str]]:
    rows = [row for row in summary_rows if row["source_vocab"] == vocab and int(row["path_count"]) > 0]
    rows.sort(key=lambda row: (-int(row["path_count"]), row["source_code"]))
    return rows


def load_path_previews(paths_csv: Path, max_preview: int):
    previews: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    with paths_csv.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            key = (row["source_vocab"], row["source_code"])
            if len(previews[key]) < max_preview:
                previews[key].append(row)
    return previews


def write_html_report(
    html_report: Path,
    metrics,
    summary_rows: list[dict[str, str]],
    summary_csv: Path,
    paths_csv: Path,
    counts_csv: Path,
    medgen_delta_csv: Path,
    kg_coverage_csv: Path,
    alternative_snomed_csv: Path,
    mapped_csv: Path,
    max_preview: int,
    selected_meddra: set[str],
    selected_snomed: set[str],
) -> None:
    previews = load_path_previews(paths_csv, max_preview)

    def metric_value(name: str) -> str:
        for metric_name, value in metrics:
            if metric_name == name:
                return str(value)
        return "0"

    def pct(numerator: int, denominator: int) -> str:
        return format_pct(numerator / denominator if denominator else None)

    med = [row for row in summary_rows if row["source_vocab"] == "MedDRA"]
    sno = [row for row in summary_rows if row["source_vocab"] == "SCTID"]

    med_mondo = sum(1 for row in med if row["maps_to_mondo"] == "yes")
    med_hpo = sum(1 for row in med if row["maps_to_hpo"] == "yes")
    med_both = sum(1 for row in med if row["maps_to_both"] == "yes")
    med_exact_mondo = sum(1 for row in med if row["maps_to_mondo_exact"] == "yes")
    med_exact_hpo = sum(1 for row in med if row["maps_to_hpo_exact"] == "yes")
    sno_mondo = sum(1 for row in sno if row["maps_to_mondo"] == "yes")
    sno_hpo = sum(1 for row in sno if row["maps_to_hpo"] == "yes")
    sno_both = sum(1 for row in sno if row["maps_to_both"] == "yes")
    sno_exact_mondo = sum(1 for row in sno if row["maps_to_mondo_exact"] == "yes")
    sno_exact_hpo = sum(1 for row in sno if row["maps_to_hpo_exact"] == "yes")

    med_summary_table = html_table(
        ["MedDRA summary", "Codes", "Share of total"],
        [
            ("Total unique codes", len(selected_meddra), "100%"),
            ("Maps to MONDO", med_mondo, pct(med_mondo, len(selected_meddra))),
            (
                "Maps to MONDO by an exact-only route",
                med_exact_mondo,
                pct(med_exact_mondo, len(selected_meddra)),
            ),
            (
                "Maps to MONDO only through broader/related mappings",
                med_mondo - med_exact_mondo,
                pct(med_mondo - med_exact_mondo, len(selected_meddra)),
            ),
            ("Maps to HPO", med_hpo, pct(med_hpo, len(selected_meddra))),
            (
                "Maps to HPO by an exact-only route",
                med_exact_hpo,
                pct(med_exact_hpo, len(selected_meddra)),
            ),
            (
                "Maps to HPO only through broader/related mappings",
                med_hpo - med_exact_hpo,
                pct(med_hpo - med_exact_hpo, len(selected_meddra)),
            ),
            ("Maps to both MONDO and HPO", med_both, pct(med_both, len(selected_meddra))),
            ("MONDO only", med_mondo - med_both, pct(med_mondo - med_both, len(selected_meddra))),
            ("HPO only", med_hpo - med_both, pct(med_hpo - med_both, len(selected_meddra))),
            (
                "Maps to neither MONDO nor HPO",
                len(selected_meddra)
                - len({row["source_code"] for row in med if row["maps_to_mondo"] == "yes" or row["maps_to_hpo"] == "yes"}),
                pct(
                    len(selected_meddra)
                    - len({row["source_code"] for row in med if row["maps_to_mondo"] == "yes" or row["maps_to_hpo"] == "yes"}),
                    len(selected_meddra),
                ),
            ),
        ],
    )

    sno_summary_table = html_table(
        ["SNOMED summary", "Codes", "Share of total"],
        [
            ("Total unique codes", len(selected_snomed), "100%"),
            ("Maps to MONDO", sno_mondo, pct(sno_mondo, len(selected_snomed))),
            (
                "Maps to MONDO by an exact-only route",
                sno_exact_mondo,
                pct(sno_exact_mondo, len(selected_snomed)),
            ),
            (
                "Maps to MONDO only through broader/related mappings",
                sno_mondo - sno_exact_mondo,
                pct(sno_mondo - sno_exact_mondo, len(selected_snomed)),
            ),
            ("Maps to HPO", sno_hpo, pct(sno_hpo, len(selected_snomed))),
            (
                "Maps to HPO by an exact-only route",
                sno_exact_hpo,
                pct(sno_exact_hpo, len(selected_snomed)),
            ),
            (
                "Maps to HPO only through broader/related mappings",
                sno_hpo - sno_exact_hpo,
                pct(sno_hpo - sno_exact_hpo, len(selected_snomed)),
            ),
            ("Maps to both MONDO and HPO", sno_both, pct(sno_both, len(selected_snomed))),
            ("MONDO only", sno_mondo - sno_both, pct(sno_mondo - sno_both, len(selected_snomed))),
            ("HPO only", sno_hpo - sno_both, pct(sno_hpo - sno_both, len(selected_snomed))),
            (
                "Maps to neither MONDO nor HPO",
                len(selected_snomed)
                - len({row["source_code"] for row in sno if row["maps_to_mondo"] == "yes" or row["maps_to_hpo"] == "yes"}),
                pct(
                    len(selected_snomed)
                    - len({row["source_code"] for row in sno if row["maps_to_mondo"] == "yes" or row["maps_to_hpo"] == "yes"}),
                    len(selected_snomed),
                ),
            ),
        ],
    )

    med_overlap = (
        f"{med_both} MedDRA codes are in both MONDO and HPO; that is "
        f"{pct(med_both, med_mondo)} of MONDO-linked MedDRA codes and {pct(med_both, med_hpo)} of HPO-linked MedDRA codes."
        if med_mondo and med_hpo
        else "No MedDRA overlap available."
    )
    sno_overlap = (
        f"{sno_both} SNOMED codes are in both MONDO and HPO; that is "
        f"{pct(sno_both, sno_mondo)} of MONDO-linked SNOMED codes and {pct(sno_both, sno_hpo)} of HPO-linked SNOMED codes."
        if sno_mondo and sno_hpo
        else "No SNOMED overlap available."
    )

    path_counts_rows = [
        ["MedDRA -> MONDO", sum(int(row["mondo_path_count"]) for row in med), "full path inventory"],
        ["MedDRA -> HPO", sum(int(row["hpo_path_count"]) for row in med), "full path inventory"],
        ["SNOMED -> MONDO", sum(int(row["mondo_path_count"]) for row in sno), "full path inventory"],
        ["SNOMED -> HPO", sum(int(row["hpo_path_count"]) for row in sno), "full path inventory"],
    ]

    source_preview_rows = []
    for row in (med[:40] + sno[:40]):
        source_preview_rows.append(
            [
                html.escape(row["source_vocab"]),
                html.escape(row["source_code"]),
                html.escape(row["source_name"]),
                html.escape(row["path_count"]),
                html.escape(row["mondo_path_count"]),
                html.escape(row["hpo_path_count"]),
                html.escape(row["mondo_target_count"]),
                html.escape(row["hpo_target_count"]),
                html.escape(row["mondo_min_hops"]),
                html.escape(row["hpo_min_hops"]),
            ]
        )

    def render_preview_section(vocab: str, title: str) -> str:
        rows = summarize_for_html(summary_rows, vocab)
        if not rows:
            return f"<p><em>No {html.escape(title)} paths found.</em></p>"
        blocks = []
        for row in rows:
            key = (row["source_vocab"], row["source_code"])
            preview_rows = previews.get(key, [])
            blocks.append(
                "<details>"
                f"<summary><code>{html.escape(row['source_code'])}</code> "
                f"{html.escape(row['source_name'])} | {row['path_count']} paths | "
                f"{row['mondo_path_count']} MONDO | {row['hpo_path_count']} HPO</summary>"
                "<div class='code-block'>"
                "<p>"
                f"<strong>Source:</strong> {html.escape(row['source_vocab'])} <code>{html.escape(row['source_code'])}</code><br>"
                f"<strong>Name:</strong> {html.escape(row['source_name'])}<br>"
                f"<strong>Path count:</strong> {html.escape(row['path_count'])}<br>"
                f"<strong>MONDO paths:</strong> {html.escape(row['mondo_path_count'])}<br>"
                f"<strong>HPO paths:</strong> {html.escape(row['hpo_path_count'])}<br>"
                f"<strong>Shortest MONDO path:</strong> {html.escape(row['mondo_min_hops'] or '')}<br>"
                f"<strong>Shortest HPO path:</strong> {html.escape(row['hpo_min_hops'] or '')}"
                "</p>"
                + (
                    html_table(
                        ["source_vocab", "source_code", "source_name", "target_vocab", "target_id", "target_name", "mapping_scope", "path_length", "node_path", "edge_path"],
                        [
                            [
                                html.escape(p["source_vocab"]),
                                html.escape(p["source_code"]),
                                html.escape(p["source_name"]),
                                html.escape(p["target_vocab"]),
                                f"<code>{html.escape(p['target_id'])}</code>",
                                html.escape(p["target_name"]),
                                html.escape(p["mapping_scope"]),
                                html.escape(p["path_length"]),
                                html.escape(p["node_path"]),
                                html.escape(p["edge_path"]),
                            ]
                            for p in preview_rows
                        ],
                    )
                    if preview_rows
                    else "<p><em>No path rows available.</em></p>"
                )
                + (
                    f"<p class='note'>Preview truncated to the first {max_preview} paths. "
                    "See the paths CSV for the full path inventory.</p>"
                    if int(row["path_count"]) > max_preview
                    else ""
                )
                + "</div></details>"
            )
        return "\n".join(blocks)

    css = """
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 24px; color: #202124; }
    h1 { font-size: 24px; margin-bottom: 4px; }
    h2 { font-size: 18px; margin-top: 28px; }
    p { max-width: 1100px; line-height: 1.45; }
    code { background: #f1f3f4; padding: 2px 4px; border-radius: 4px; }
    table { border-collapse: collapse; width: 100%; margin: 12px 0 24px; font-size: 13px; }
    th, td { border: 1px solid #dadce0; padding: 6px 8px; text-align: left; vertical-align: top; }
    th { background: #f8f9fa; position: sticky; top: 0; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; max-width: 1200px; }
    .metric { border: 1px solid #dadce0; border-radius: 6px; padding: 10px 12px; background: #fff; }
    .metric strong { display: block; font-size: 22px; margin-top: 4px; }
    .note { color: #5f6368; }
    details { border: 1px solid #dadce0; border-radius: 6px; padding: 8px 10px; margin: 12px 0; background: #fff; }
    details summary { cursor: pointer; font-weight: 600; line-height: 1.5; }
    .code-block { margin-top: 10px; }
    .code-block p { margin-top: 0; }
    """

    metric_cards = []
    for key, value in metrics:
        metric_cards.append(
            f"<div class='metric'><span>{html.escape(key.replace('_', ' '))}</span><strong>{html.escape(str(value))}</strong></div>"
        )

    content = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>GLP-1 min5 Path Provenance Report</title>
  <style>{css}</style>
</head>
<body>
  <h1>GLP-1 min5 Path Provenance Report</h1>
  <p class="note">
    Counts are code-level reachability counts on the pruned graph built from accepted MedDRA-to-SNOMED mappings,
    rigorously corroborated exact SNOMED alternatives, same-CUI MRCONSO identifiers, NCBI MedGen, MONDO, HPO,
    and at most one directed active SNOMED RF2 parent.
    Generic SNOMED and ontology roots are excluded. Broader/related predicates and SNOMED parent routes are
    retained but labeled; parent routes cannot fan out through additional external identifiers, synonym-only CUIs,
    or directionally unsafe HPO/MONDO xrefs. Exact-only coverage is reported separately and excludes parent traversal.
    The paths below enumerate every simple path from a selected source to a MONDO or HPO target in that graph.
  </p>
  <p>
    Source CSV: <code>{html.escape(rel(mapped_csv))}</code><br>
    Path inventory CSV: <code>{html.escape(rel(paths_csv))}</code><br>
    Source summary CSV: <code>{html.escape(rel(summary_csv))}</code><br>
    Counts CSV: <code>{html.escape(rel(counts_csv))}</code>
    <br>MedGen delta CSV: <code>{html.escape(rel(medgen_delta_csv))}</code>
    <br>KG MONDO coverage CSV: <code>{html.escape(rel(kg_coverage_csv))}</code>
    <br>Strong alternative SNOMED evaluation CSV: <code>{html.escape(rel(alternative_snomed_csv))}</code>
  </p>
  <div class="grid">{''.join(metric_cards)}</div>
  <h2>Coverage Summary</h2>
  <p class="note">{html.escape(med_overlap)} {html.escape(sno_overlap)}</p>
  {med_summary_table}
  {sno_summary_table}
  <h2>Path Totals</h2>
  {html_table(["Path class", "Total paths", "Note"], path_counts_rows)}
  <h2>Source Inventory</h2>
  <p class="note">The table below shows the first 80 source codes by path count. Use the CSV for the full source inventory.</p>
  {html_table(["Source vocab", "Source code", "Source name", "Path count", "MONDO paths", "HPO paths", "MONDO targets", "HPO targets", "Shortest MONDO hops", "Shortest HPO hops"], source_preview_rows)}
  <h2>MedDRA Sources</h2>
  {render_preview_section("MedDRA", "MedDRA")}
  <h2>SNOMED Sources</h2>
  {render_preview_section("SCTID", "SNOMED")}
</body>
</html>
"""
    html_report.write_text(content, encoding="utf-8")


def write_reports(
    mapped_csv: Path,
    mrconso_cache: Path,
    mrconso: Path,
    snomed_snapshot_root: Path,
    medgen_id_mappings: Path,
    mondo_mappings_dir: Path,
    mondo_obo: Path,
    hpo_obo: Path,
    ncbi_kg_mondo: Path,
    cell_kg_mondo: Path,
    output_prefix: Path,
    max_preview: int,
    mapping_exclusions: Path = Path(DEFAULT_MONDO_SNOMED_EXCLUSIONS),
) -> None:
    selected_meddra, selected_snomed, meddra_name_hints, snomed_name_hints = load_selected_sources(mapped_csv)
    non_medgen_snomed_evidence = load_non_medgen_snomed_evidence(mapped_csv)
    if not selected_meddra:
        raise RuntimeError(f"No MedDRA source codes were found in {mapped_csv}")
    if not selected_snomed:
        raise RuntimeError(f"No preferred SNOMED codes were found in {mapped_csv}")
    if not mrconso_cache.exists():
        raise FileNotFoundError(f"Missing MRCONSO cache: {mrconso_cache}")
    if not mrconso.exists():
        raise FileNotFoundError(f"Missing UMLS MRCONSO.RRF: {mrconso}")
    if not snomed_snapshot_root.exists():
        raise FileNotFoundError(
            f"Missing SNOMED RF2 Snapshot root: {snomed_snapshot_root}"
        )
    if not medgen_id_mappings.exists():
        raise FileNotFoundError(f"Missing NCBI MedGen identifier mappings: {medgen_id_mappings}")
    if not mondo_mappings_dir.exists():
        raise FileNotFoundError(f"Missing MONDO mappings directory: {mondo_mappings_dir}")
    if not ncbi_kg_mondo.exists():
        raise FileNotFoundError(f"Missing NCBI_KG MONDO file: {ncbi_kg_mondo}")
    if not cell_kg_mondo.exists():
        raise FileNotFoundError(f"Missing CELL_KG MONDO file: {cell_kg_mondo}")
    exclusions = load_mondo_snomed_exclusions(mapping_exclusions)

    source_nodes = {f"MedDRA:{code}" for code in selected_meddra} | {f"SCTID:{code}" for code in selected_snomed}
    base_adjacency, base_bundles = build_mrconso_graph(mrconso_cache)
    umls_active_snomed_nodes = {
        node for node in base_adjacency if node.startswith("SCTID:")
    }
    row_adj, row_bundles, row_labels = build_accepted_meddra_snomed_graph(
        mapped_csv,
        umls_active_snomed_nodes,
    )
    exact_row_adj, exact_row_bundles, exact_row_labels = (
        build_accepted_meddra_snomed_graph(
            mapped_csv,
            umls_active_snomed_nodes,
            exact_only=True,
        )
    )
    (
        alternative_row_adj,
        alternative_row_bundles,
        alternative_row_labels,
        alternative_records,
    ) = build_strong_alternative_meddra_snomed_graph(
        mapped_csv,
        umls_active_snomed_nodes,
    )
    preferred_snomed_nodes = {
        node for node in source_nodes if node.startswith("SCTID:")
    }
    alternative_snomed_nodes = {
        node
        for neighbors in alternative_row_adj.values()
        for node in neighbors
        if node.startswith("SCTID:")
    }
    (
        preferred_parent_adj,
        preferred_parent_bundles,
        preferred_parent_labels,
        relationship_path,
    ) = build_one_hop_snomed_parent_graph(
        snomed_snapshot_root,
        preferred_snomed_nodes,
        umls_active_snomed_nodes,
    )
    (
        alternative_parent_adj,
        alternative_parent_bundles,
        alternative_parent_labels,
        _alternative_relationship_path,
    ) = build_one_hop_snomed_parent_graph(
        snomed_snapshot_root,
        alternative_snomed_nodes - preferred_snomed_nodes,
        umls_active_snomed_nodes,
    )
    snomed_parent_adj, snomed_parent_bundles = clone_graph(
        preferred_parent_adj, preferred_parent_bundles
    )
    snomed_parent_labels = dict(preferred_parent_labels)
    merge_graph(
        snomed_parent_adj,
        snomed_parent_bundles,
        snomed_parent_labels,
        alternative_parent_adj,
        alternative_parent_bundles,
        alternative_parent_labels,
    )
    snomed_parent_nodes = {
        node
        for neighbors in snomed_parent_adj.values()
        for node in neighbors
        if node.startswith("SCTID:")
    }
    target_cuis = {
        neighbor.split(":", 1)[1]
        for source in source_nodes | alternative_snomed_nodes | snomed_parent_nodes
        for neighbor in base_adjacency.get(source, ())
        if neighbor.startswith("UMLS:")
    }
    active_mondo_ids = load_active_mondo_ids(mondo_obo)
    active_hpo_ids = load_active_obo_ids(hpo_obo, "HP:")
    mondo_adj, mondo_bundles, mondo_labels, mondo_records = build_mondo_graph(
        mondo_mappings_dir,
        mondo_obo,
    )
    exact_mondo_adj, exact_mondo_bundles, exact_mondo_labels, _ = build_mondo_graph(
        mondo_mappings_dir,
        mondo_obo,
        exact_only=True,
    )
    allowed_bridge_nodes = (
        set(mondo_records["object_to_mondo"])
        | active_mondo_ids
        | active_hpo_ids
    )
    mrconso_bridge_adj, mrconso_bridge_bundles, mrconso_bridge_labels = (
        build_mrconso_bridge_graph(
            mrconso,
            target_cuis,
            allowed_bridge_nodes,
        )
    )
    medgen_adj, medgen_bundles, medgen_labels, medgen_index = build_medgen_graph(
        medgen_id_mappings,
        target_cuis,
        active_snomed_nodes=umls_active_snomed_nodes,
        active_mondo_ids=active_mondo_ids,
        active_hpo_ids=active_hpo_ids,
    )

    adjacency, bundles = clone_graph(base_adjacency, base_bundles)
    merge_graph(
        adjacency,
        bundles,
        {},
        mrconso_bridge_adj,
        mrconso_bridge_bundles,
        mrconso_bridge_labels,
    )
    merge_graph(adjacency, bundles, {}, mondo_adj, mondo_bundles, mondo_labels)
    allowed_nodes = (
        set(adjacency)
        | set(mondo_labels)
        | set(medgen_adj)
        | set(medgen_labels)
        | set(row_adj)
        | set(snomed_parent_adj)
    )
    hpo_adj, hpo_bundles, hpo_labels = build_hpo_graph(hpo_obo, allowed_nodes)
    merge_graph(adjacency, bundles, {}, hpo_adj, hpo_bundles, hpo_labels)
    prune_rejected_hpo_edges(adjacency, bundles)
    merge_graph(adjacency, bundles, {}, row_adj, row_bundles, row_labels)
    merge_graph(
        adjacency,
        bundles,
        {},
        alternative_row_adj,
        alternative_row_bundles,
        alternative_row_labels,
    )
    baseline_adjacency, baseline_bundles = clone_graph(adjacency, bundles)
    merge_graph(
        baseline_adjacency,
        baseline_bundles,
        {},
        snomed_parent_adj,
        snomed_parent_bundles,
        snomed_parent_labels,
    )
    merge_graph(adjacency, bundles, {}, medgen_adj, medgen_bundles, medgen_labels)
    prune_rejected_hpo_edges(adjacency, bundles)
    no_parent_adjacency, no_parent_bundles = clone_graph(adjacency, bundles)
    merge_graph(
        adjacency,
        bundles,
        {},
        snomed_parent_adj,
        snomed_parent_bundles,
        snomed_parent_labels,
    )

    exact_adjacency, exact_bundles = clone_graph(base_adjacency, base_bundles)
    merge_graph(
        exact_adjacency,
        exact_bundles,
        {},
        mrconso_bridge_adj,
        mrconso_bridge_bundles,
        mrconso_bridge_labels,
    )
    merge_graph(
        exact_adjacency,
        exact_bundles,
        {},
        exact_mondo_adj,
        exact_mondo_bundles,
        exact_mondo_labels,
    )
    exact_allowed_nodes = (
        set(exact_adjacency)
        | set(exact_mondo_labels)
        | set(medgen_adj)
        | set(medgen_labels)
    )
    exact_hpo_adj, exact_hpo_bundles, exact_hpo_labels = build_hpo_graph(
        hpo_obo,
        exact_allowed_nodes,
        exact_only=True,
    )
    merge_graph(
        exact_adjacency,
        exact_bundles,
        {},
        exact_hpo_adj,
        exact_hpo_bundles,
        exact_hpo_labels,
    )
    prune_rejected_hpo_edges(exact_adjacency, exact_bundles)
    merge_graph(
        exact_adjacency,
        exact_bundles,
        {},
        exact_row_adj,
        exact_row_bundles,
        exact_row_labels,
    )
    merge_graph(
        exact_adjacency,
        exact_bundles,
        {},
        alternative_row_adj,
        alternative_row_bundles,
        alternative_row_labels,
    )
    exact_baseline_adjacency, exact_baseline_bundles = clone_graph(
        exact_adjacency, exact_bundles
    )
    merge_graph(
        exact_adjacency,
        exact_bundles,
        {},
        medgen_adj,
        medgen_bundles,
        medgen_labels,
    )
    prune_rejected_hpo_edges(exact_adjacency, exact_bundles)

    mondo_nodes = {
        node
        for node in adjacency
        if node.startswith("MONDO:") and node not in GENERIC_ONTOLOGY_TARGET_NODES
    }
    hpo_nodes = {
        node
        for node in adjacency
        if node.startswith("HP:") and node not in GENERIC_ONTOLOGY_TARGET_NODES
    }
    target_nodes = mondo_nodes | hpo_nodes

    without_alternative_adjacency, without_alternative_bundles = clone_graph(
        adjacency, bundles
    )
    remove_directed_edges(
        without_alternative_adjacency,
        set(alternative_row_bundles) | set(alternative_parent_bundles),
    )
    without_alternative_parent_adjacency, without_alternative_parent_bundles = (
        clone_graph(adjacency, bundles)
    )
    remove_directed_edges(
        without_alternative_parent_adjacency,
        alternative_parent_bundles,
    )
    exact_without_alternative_adjacency, exact_without_alternative_bundles = (
        clone_graph(exact_adjacency, exact_bundles)
    )
    remove_directed_edges(
        exact_without_alternative_adjacency,
        alternative_row_bundles,
    )

    full_reachable_by_source = {
        source: mapping_reachable(source, adjacency, target_nodes, bundles)
        for source in source_nodes
    }
    baseline_reachable_by_source = {
        source: mapping_reachable(
            source, baseline_adjacency, target_nodes, baseline_bundles
        )
        for source in source_nodes
    }
    no_parent_reachable_by_source = {
        source: mapping_reachable(
            source, no_parent_adjacency, target_nodes, no_parent_bundles
        )
        for source in source_nodes
    }
    exact_full_reachable_by_source = {
        source: mapping_reachable(
            source, exact_adjacency, target_nodes, exact_bundles
        )
        for source in source_nodes
    }
    exact_baseline_reachable_by_source = {
        source: mapping_reachable(
            source,
            exact_baseline_adjacency,
            target_nodes,
            exact_baseline_bundles,
        )
        for source in source_nodes
    }
    without_alternative_reachable_by_source = {
        source: mapping_reachable(
            source,
            without_alternative_adjacency,
            target_nodes,
            without_alternative_bundles,
        )
        for source in source_nodes
    }
    without_alternative_parent_reachable_by_source = {
        source: mapping_reachable(
            source,
            without_alternative_parent_adjacency,
            target_nodes,
            without_alternative_parent_bundles,
        )
        for source in source_nodes
    }
    exact_without_alternative_reachable_by_source = {
        source: mapping_reachable(
            source,
            exact_without_alternative_adjacency,
            target_nodes,
            exact_without_alternative_bundles,
        )
        for source in source_nodes
    }

    def filter_reviewed_exclusions(source, reachable):
        if not source.startswith("SCTID:"):
            return reachable
        snomed_code = source.split(":", 1)[1]
        return {
            node
            for node in reachable
            if not (
                node.startswith("MONDO:")
                and is_excluded_mondo_snomed_pair(exclusions, node, snomed_code)
            )
        }

    for reachable_by_source in (
        full_reachable_by_source,
        baseline_reachable_by_source,
        no_parent_reachable_by_source,
        exact_full_reachable_by_source,
        exact_baseline_reachable_by_source,
        without_alternative_reachable_by_source,
        without_alternative_parent_reachable_by_source,
        exact_without_alternative_reachable_by_source,
    ):
        for source, reachable in reachable_by_source.items():
            reachable_by_source[source] = filter_reviewed_exclusions(
                source, reachable
            )

    relevant_nodes = set(source_nodes)
    for reachable in full_reachable_by_source.values():
        relevant_nodes.update(reachable)

    pruned_adj: dict[str, set[str]] = {
        node: {neighbor for neighbor in neighbors if neighbor in relevant_nodes}
        for node, neighbors in adjacency.items()
        if node in relevant_nodes
    }
    ordered_adj = ordered_adjacency(pruned_adj)

    source_summary: dict[str, dict[str, object]] = defaultdict(
        lambda: {
            "source_vocab": "",
            "source_code": "",
            "source_name": "",
            "maps_to_mondo": "no",
            "maps_to_hpo": "no",
            "maps_to_both": "no",
            "path_count": 0,
            "mondo_path_count": 0,
            "hpo_path_count": 0,
            "mondo_targets": set(),
            "hpo_targets": set(),
            "medgen_novel_mondo_targets": set(),
            "medgen_novel_hpo_targets": set(),
            "baseline_mondo_targets": set(),
            "baseline_hpo_targets": set(),
            "baseline_snomed_targets": set(),
            "medgen_novel_snomed_targets": set(),
            "medgen_direct_snomed_targets": set(),
            "medgen_additional_direct_snomed_targets": set(),
            "exact_mondo_targets": set(),
            "exact_hpo_targets": set(),
            "medgen_novel_exact_mondo_targets": set(),
            "medgen_novel_exact_hpo_targets": set(),
            "medgen_novel_exact_snomed_targets": set(),
            "snomed_parent_novel_mondo_targets": set(),
            "snomed_parent_novel_hpo_targets": set(),
            "no_parent_mondo_targets": set(),
            "no_parent_hpo_targets": set(),
            "mondo_min_hops": None,
            "hpo_min_hops": None,
        }
    )

    paths_csv = output_prefix.with_name(output_prefix.name + "_paths.csv")
    summary_csv = output_prefix.with_name(output_prefix.name + "_summary.csv")
    counts_csv = output_prefix.with_name(output_prefix.name + "_counts.csv")
    medgen_delta_csv = output_prefix.with_name(output_prefix.name + "_medgen_delta.csv")
    kg_coverage_csv = output_prefix.with_name(output_prefix.name + "_kg_mondo_coverage.csv")
    alternative_snomed_csv = output_prefix.with_name(
        output_prefix.name + "_strong_alternative_snomed.csv"
    )
    html_report = output_prefix.with_name(output_prefix.name + "_report.html")

    paths_csv.parent.mkdir(parents=True, exist_ok=True)
    with paths_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "source_vocab",
                "source_code",
                "source_name",
                "target_vocab",
                "target_id",
                "target_name",
                "mapping_scope",
                "path_index",
                "path_length",
                "node_path",
                "edge_path",
                "edge_provenance",
                "path_description",
            ],
        )
        writer.writeheader()

        path_index = 0
        target_vocab_order = {"MONDO": 0, "HPO": 1}
        for source in sorted(source_nodes):
            vocab, code = source.split(":", 1)
            summary = source_summary[source]
            summary["source_vocab"] = vocab
            summary["source_code"] = code
            summary["source_name"] = source_display_name(code, vocab, meddra_name_hints, snomed_name_hints)

            if vocab == "MedDRA":
                direct_medgen_snomed_targets = {
                    f"SCTID:{snomed_code}"
                    for cui_node in base_adjacency.get(source, ())
                    if cui_node.startswith("UMLS:")
                    for snomed_code in medgen_index.get(
                        cui_node.split(":", 1)[1], {}
                    ).get("snomed_codes", ())
                    if f"SCTID:{snomed_code}" in umls_active_snomed_nodes
                }
                summary["medgen_direct_snomed_targets"] = direct_medgen_snomed_targets
                summary["medgen_additional_direct_snomed_targets"] = {
                    node
                    for node in direct_medgen_snomed_targets
                    if node.split(":", 1)[1] not in non_medgen_snomed_evidence.get(code, set())
                }

            full_reachable = full_reachable_by_source[source]
            baseline_reachable = baseline_reachable_by_source[source]
            no_parent_reachable = no_parent_reachable_by_source[source]
            exact_full_reachable = exact_full_reachable_by_source[source]
            exact_baseline_reachable = exact_baseline_reachable_by_source[source]
            summary["exact_mondo_targets"] = {
                node for node in exact_full_reachable if node.startswith("MONDO:")
            }
            summary["exact_hpo_targets"] = {
                node for node in exact_full_reachable if node.startswith("HP:")
            }
            summary["medgen_novel_mondo_targets"] = {
                node for node in full_reachable - baseline_reachable if node.startswith("MONDO:")
            }
            summary["medgen_novel_hpo_targets"] = {
                node for node in full_reachable - baseline_reachable if node.startswith("HP:")
            }
            summary["medgen_novel_snomed_targets"] = (
                full_reachable - baseline_reachable
            ) & umls_active_snomed_nodes
            summary["medgen_novel_exact_mondo_targets"] = {
                node
                for node in exact_full_reachable - exact_baseline_reachable
                if node.startswith("MONDO:")
            }
            summary["medgen_novel_exact_hpo_targets"] = {
                node
                for node in exact_full_reachable - exact_baseline_reachable
                if node.startswith("HP:")
            }
            summary["baseline_mondo_targets"] = {
                node for node in baseline_reachable if node.startswith("MONDO:")
            }
            summary["baseline_hpo_targets"] = {
                node for node in baseline_reachable if node.startswith("HP:")
            }
            summary["baseline_snomed_targets"] = (
                baseline_reachable & umls_active_snomed_nodes
            )
            summary["medgen_novel_exact_snomed_targets"] = (
                exact_full_reachable - exact_baseline_reachable
            ) & umls_active_snomed_nodes
            summary["snomed_parent_novel_mondo_targets"] = {
                node
                for node in full_reachable - no_parent_reachable
                if node.startswith("MONDO:")
            }
            summary["snomed_parent_novel_hpo_targets"] = {
                node
                for node in full_reachable - no_parent_reachable
                if node.startswith("HP:")
            }
            summary["no_parent_mondo_targets"] = {
                node for node in no_parent_reachable if node.startswith("MONDO:")
            }
            summary["no_parent_hpo_targets"] = {
                node for node in no_parent_reachable if node.startswith("HP:")
            }

            if source not in relevant_nodes:
                continue

            path_rows: list[dict[str, object]] = []

            def record_path(path: list[str]) -> None:
                target = path[-1]
                target_vocab = target_vocab_for_node(target)
                if target_vocab not in {"MONDO", "HPO"}:
                    return
                if (
                    vocab == "SCTID"
                    and target_vocab == "MONDO"
                    and is_excluded_mondo_snomed_pair(exclusions, target, code)
                ):
                    return
                path_description, edge_path = build_path_description(path, bundles)
                path_rows.append(
                    {
                        "source_vocab": vocab,
                        "source_code": code,
                        "source_name": summary["source_name"],
                        "target_vocab": target_vocab,
                        "target_id": target,
                        "target_name": (
                            mondo_labels.get(target, medgen_labels.get(target, target))
                            if target_vocab == "MONDO"
                            else hpo_labels.get(target, medgen_labels.get(target, target))
                        ),
                        "mapping_scope": path_mapping_scope(path, bundles),
                        "path_length": len(path) - 1,
                        "node_path": " -> ".join(path),
                        "edge_path": edge_path,
                        "edge_provenance": edge_path,
                        "path_description": path_description,
                    }
                )
                summary["path_count"] = int(summary["path_count"]) + 1
                if target_vocab == "MONDO":
                    summary["maps_to_mondo"] = "yes"
                    summary["mondo_path_count"] = int(summary["mondo_path_count"]) + 1
                    summary["mondo_targets"].add(target)
                    hops = len(path) - 1
                    if summary["mondo_min_hops"] is None or hops < summary["mondo_min_hops"]:
                        summary["mondo_min_hops"] = hops
                else:
                    summary["maps_to_hpo"] = "yes"
                    summary["hpo_path_count"] = int(summary["hpo_path_count"]) + 1
                    summary["hpo_targets"].add(target)
                    hops = len(path) - 1
                    if summary["hpo_min_hops"] is None or hops < summary["hpo_min_hops"]:
                        summary["hpo_min_hops"] = hops

            for path in enumerate_mapping_paths(
                source, ordered_adj, target_nodes, bundles
            ):
                record_path(path)

            path_rows.sort(
                key=lambda row: (
                    int(row["path_length"]),
                    target_vocab_order.get(str(row["target_vocab"]), 99),
                    str(row["target_id"]),
                    str(row["node_path"]),
                )
            )
            for row in path_rows:
                path_index += 1
                writer.writerow(
                    {
                        "path_index": path_index,
                        "source_vocab": row["source_vocab"],
                        "source_code": row["source_code"],
                        "source_name": row["source_name"],
                        "target_vocab": row["target_vocab"],
                        "target_id": row["target_id"],
                        "target_name": row["target_name"],
                        "mapping_scope": row["mapping_scope"],
                        "path_length": row["path_length"],
                        "node_path": row["node_path"],
                        "edge_path": row["edge_path"],
                        "edge_provenance": row["edge_provenance"],
                        "path_description": row["path_description"],
                    }
                )

            if summary["mondo_targets"] and summary["hpo_targets"]:
                summary["maps_to_both"] = "yes"

    summary_rows = []
    for source in sorted(source_nodes):
        summary = source_summary[source]
        summary_rows.append(
            {
                "source_vocab": summary["source_vocab"],
                "source_code": summary["source_code"],
                "source_name": summary["source_name"],
                "path_count": str(summary["path_count"]),
                "mondo_path_count": str(summary["mondo_path_count"]),
                "hpo_path_count": str(summary["hpo_path_count"]),
                "maps_to_mondo": summary["maps_to_mondo"],
                "maps_to_hpo": summary["maps_to_hpo"],
                "maps_to_both": summary["maps_to_both"],
                "mondo_target_count": str(len(summary["mondo_targets"])),
                "hpo_target_count": str(len(summary["hpo_targets"])),
                "exact_mondo_target_count": str(len(summary["exact_mondo_targets"])),
                "exact_hpo_target_count": str(len(summary["exact_hpo_targets"])),
                "broader_or_related_mondo_target_count": str(
                    len(summary["mondo_targets"] - summary["exact_mondo_targets"])
                ),
                "broader_or_related_mondo_targets": " | ".join(
                    sorted(summary["mondo_targets"] - summary["exact_mondo_targets"])
                ),
                "broader_or_related_hpo_target_count": str(
                    len(summary["hpo_targets"] - summary["exact_hpo_targets"])
                ),
                "broader_or_related_hpo_targets": " | ".join(
                    sorted(summary["hpo_targets"] - summary["exact_hpo_targets"])
                ),
                "maps_to_mondo_exact": "yes" if summary["exact_mondo_targets"] else "no",
                "maps_to_hpo_exact": "yes" if summary["exact_hpo_targets"] else "no",
                "maps_to_mondo_broader_only": (
                    "yes" if summary["mondo_targets"] and not summary["exact_mondo_targets"] else "no"
                ),
                "maps_to_hpo_broader_only": (
                    "yes" if summary["hpo_targets"] and not summary["exact_hpo_targets"] else "no"
                ),
                "medgen_adds_mondo": "yes" if summary["medgen_novel_mondo_targets"] else "no",
                "medgen_newly_covers_mondo": (
                    "yes"
                    if summary["medgen_novel_mondo_targets"]
                    and not summary["baseline_mondo_targets"]
                    else "no"
                ),
                "medgen_novel_mondo_target_count": str(len(summary["medgen_novel_mondo_targets"])),
                "medgen_novel_mondo_targets": " | ".join(sorted(summary["medgen_novel_mondo_targets"])),
                "medgen_adds_hpo": "yes" if summary["medgen_novel_hpo_targets"] else "no",
                "medgen_newly_covers_hpo": (
                    "yes"
                    if summary["medgen_novel_hpo_targets"]
                    and not summary["baseline_hpo_targets"]
                    else "no"
                ),
                "medgen_novel_hpo_target_count": str(len(summary["medgen_novel_hpo_targets"])),
                "medgen_novel_hpo_targets": " | ".join(sorted(summary["medgen_novel_hpo_targets"])),
                "medgen_adds_snomed": "yes" if summary["medgen_novel_snomed_targets"] else "no",
                "medgen_newly_covers_snomed": (
                    "yes"
                    if summary["medgen_novel_snomed_targets"]
                    and not summary["baseline_snomed_targets"]
                    else "no"
                ),
                "medgen_direct_snomed_target_count": str(
                    len(summary["medgen_direct_snomed_targets"])
                ),
                "medgen_direct_snomed_targets": " | ".join(
                    sorted(
                        (
                            node.split(":", 1)[1]
                            for node in summary["medgen_direct_snomed_targets"]
                        ),
                        key=lambda value: (len(value), value),
                    )
                ),
                "medgen_additional_direct_snomed_target_count": str(
                    len(summary["medgen_additional_direct_snomed_targets"])
                ),
                "medgen_additional_direct_snomed_targets": " | ".join(
                    sorted(
                        (
                            node.split(":", 1)[1]
                            for node in summary["medgen_additional_direct_snomed_targets"]
                        ),
                        key=lambda value: (len(value), value),
                    )
                ),
                "medgen_novel_snomed_target_count": str(len(summary["medgen_novel_snomed_targets"])),
                "medgen_novel_snomed_targets": " | ".join(
                    sorted(
                        (node.split(":", 1)[1] for node in summary["medgen_novel_snomed_targets"]),
                        key=lambda code: (len(code), code),
                    )
                ),
                "medgen_novel_exact_mondo_target_count": str(
                    len(summary["medgen_novel_exact_mondo_targets"])
                ),
                "medgen_novel_exact_mondo_targets": " | ".join(
                    sorted(summary["medgen_novel_exact_mondo_targets"])
                ),
                "medgen_novel_exact_hpo_target_count": str(
                    len(summary["medgen_novel_exact_hpo_targets"])
                ),
                "medgen_novel_exact_hpo_targets": " | ".join(
                    sorted(summary["medgen_novel_exact_hpo_targets"])
                ),
                "medgen_novel_exact_snomed_target_count": str(
                    len(summary["medgen_novel_exact_snomed_targets"])
                ),
                "medgen_novel_exact_snomed_targets": " | ".join(
                    sorted(
                        (
                            node.split(":", 1)[1]
                            for node in summary["medgen_novel_exact_snomed_targets"]
                        ),
                        key=lambda code: (len(code), code),
                    )
                ),
                "snomed_parent_adds_mondo": (
                    "yes" if summary["snomed_parent_novel_mondo_targets"] else "no"
                ),
                "snomed_parent_newly_covers_mondo": (
                    "yes"
                    if summary["snomed_parent_novel_mondo_targets"]
                    and not summary["no_parent_mondo_targets"]
                    else "no"
                ),
                "snomed_parent_novel_mondo_target_count": str(
                    len(summary["snomed_parent_novel_mondo_targets"])
                ),
                "snomed_parent_novel_mondo_targets": " | ".join(
                    sorted(summary["snomed_parent_novel_mondo_targets"])
                ),
                "snomed_parent_adds_hpo": (
                    "yes" if summary["snomed_parent_novel_hpo_targets"] else "no"
                ),
                "snomed_parent_newly_covers_hpo": (
                    "yes"
                    if summary["snomed_parent_novel_hpo_targets"]
                    and not summary["no_parent_hpo_targets"]
                    else "no"
                ),
                "snomed_parent_novel_hpo_target_count": str(
                    len(summary["snomed_parent_novel_hpo_targets"])
                ),
                "snomed_parent_novel_hpo_targets": " | ".join(
                    sorted(summary["snomed_parent_novel_hpo_targets"])
                ),
                "mondo_min_hops": "" if summary["mondo_min_hops"] is None else str(summary["mondo_min_hops"]),
                "hpo_min_hops": "" if summary["hpo_min_hops"] is None else str(summary["hpo_min_hops"]),
            }
        )

    summary_rows.sort(
        key=lambda row: (
            row["source_vocab"],
            -(int(row["path_count"]) if row["path_count"] else 0),
            row["source_code"],
        )
    )
    with summary_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "source_vocab",
                "source_code",
                "source_name",
                "path_count",
                "mondo_path_count",
                "hpo_path_count",
                "maps_to_mondo",
                "maps_to_hpo",
                "maps_to_both",
                "mondo_target_count",
                "hpo_target_count",
                "exact_mondo_target_count",
                "exact_hpo_target_count",
                "broader_or_related_mondo_target_count",
                "broader_or_related_mondo_targets",
                "broader_or_related_hpo_target_count",
                "broader_or_related_hpo_targets",
                "maps_to_mondo_exact",
                "maps_to_hpo_exact",
                "maps_to_mondo_broader_only",
                "maps_to_hpo_broader_only",
                "medgen_adds_mondo",
                "medgen_newly_covers_mondo",
                "medgen_novel_mondo_target_count",
                "medgen_novel_mondo_targets",
                "medgen_adds_hpo",
                "medgen_newly_covers_hpo",
                "medgen_novel_hpo_target_count",
                "medgen_novel_hpo_targets",
                "medgen_adds_snomed",
                "medgen_newly_covers_snomed",
                "medgen_direct_snomed_target_count",
                "medgen_direct_snomed_targets",
                "medgen_additional_direct_snomed_target_count",
                "medgen_additional_direct_snomed_targets",
                "medgen_novel_snomed_target_count",
                "medgen_novel_snomed_targets",
                "medgen_novel_exact_mondo_target_count",
                "medgen_novel_exact_mondo_targets",
                "medgen_novel_exact_hpo_target_count",
                "medgen_novel_exact_hpo_targets",
                "medgen_novel_exact_snomed_target_count",
                "medgen_novel_exact_snomed_targets",
                "snomed_parent_adds_mondo",
                "snomed_parent_newly_covers_mondo",
                "snomed_parent_novel_mondo_target_count",
                "snomed_parent_novel_mondo_targets",
                "snomed_parent_adds_hpo",
                "snomed_parent_newly_covers_hpo",
                "snomed_parent_novel_hpo_target_count",
                "snomed_parent_novel_hpo_targets",
                "mondo_min_hops",
                "hpo_min_hops",
            ],
        )
        writer.writeheader()
        writer.writerows(summary_rows)

    with medgen_delta_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "source_meddra_code",
                "source_meddra_name",
                "target_vocab",
                "target_id",
                "target_name",
                "mapping_scope",
                "additional_direct_mapper_evidence",
                "new_expanded_coverage",
                "new_exact_route",
                "path_length",
                "node_path",
                "edge_provenance",
            ],
        )
        writer.writeheader()
        for source in sorted(node for node in source_nodes if node.startswith("MedDRA:")):
            source_code = source.split(":", 1)[1]
            summary = source_summary[source]
            target_groups = [
                (
                    "SNOMEDCT_US",
                    summary["medgen_novel_snomed_targets"],
                    summary["medgen_novel_exact_snomed_targets"],
                    summary["medgen_additional_direct_snomed_targets"],
                ),
                (
                    "MONDO",
                    summary["medgen_novel_mondo_targets"],
                    summary["medgen_novel_exact_mondo_targets"],
                    set(),
                ),
                (
                    "HPO",
                    summary["medgen_novel_hpo_targets"],
                    summary["medgen_novel_exact_hpo_targets"],
                    set(),
                ),
            ]
            for target_vocab, expanded_targets, exact_targets, direct_targets in target_groups:
                for target in sorted(
                    set(expanded_targets) | set(exact_targets) | set(direct_targets)
                ):
                    use_exact_path = target in exact_targets
                    path_graph = exact_adjacency if use_exact_path else adjacency
                    path_bundles = exact_bundles if use_exact_path else bundles
                    path = shortest_mapping_path(
                        source,
                        target,
                        path_graph,
                        target_nodes,
                        path_bundles,
                    )
                    _description, edge_path = build_path_description(path, path_bundles)
                    if target_vocab == "MONDO":
                        label = mondo_labels.get(
                            target, medgen_labels.get(target, target)
                        )
                    elif target_vocab == "HPO":
                        label = hpo_labels.get(target, medgen_labels.get(target, target))
                    else:
                        label = medgen_labels.get(target, snomed_name_hints.get(target.split(":", 1)[1], target))
                    writer.writerow(
                        {
                            "source_meddra_code": source_code,
                            "source_meddra_name": meddra_name_hints.get(source_code, source_code),
                            "target_vocab": target_vocab,
                            "target_id": target,
                            "target_name": label,
                            "mapping_scope": path_mapping_scope(path, path_bundles),
                            "additional_direct_mapper_evidence": (
                                "yes" if target in direct_targets else "no"
                            ),
                            "new_expanded_coverage": (
                                "yes" if target in expanded_targets else "no"
                            ),
                            "new_exact_route": "yes" if target in exact_targets else "no",
                            "path_length": str(max(len(path) - 1, 0)),
                            "node_path": " -> ".join(path),
                            "edge_provenance": edge_path,
                        }
                    )

    with alternative_snomed_csv.open("w", newline="", encoding="utf-8") as handle:
        fieldnames = [
            "source_meddra_code",
            "source_meddra_name",
            "preferred_snomed_codes",
            "alternative_snomed_code",
            "alternative_snomed_name",
            "evidence_sources",
            "active_umls_snomedct_us",
            "exact_label_match",
            "one_hop_parent_codes",
            "novel_mondo_targets_from_alternative_and_parent",
            "novel_hpo_targets_from_alternative_and_parent",
            "novel_mondo_targets_from_alternative_parent",
            "novel_hpo_targets_from_alternative_parent",
            "novel_exact_mondo_targets_from_alternative",
            "novel_exact_hpo_targets_from_alternative",
        ]
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for record in alternative_records:
            source = f"MedDRA:{record['meddra_code']}"
            alternative_node = f"SCTID:{record['snomed_code']}"
            full = full_reachable_by_source[source]
            without_alternative = without_alternative_reachable_by_source[source]
            without_alternative_parent = (
                without_alternative_parent_reachable_by_source[source]
            )
            exact_full = exact_full_reachable_by_source[source]
            exact_without_alternative = (
                exact_without_alternative_reachable_by_source[source]
            )

            def novel(prefix: str, baseline: set[str]) -> str:
                return " | ".join(
                    sorted(
                        node
                        for node in full - baseline
                        if node.startswith(prefix)
                    )
                )

            writer.writerow(
                {
                    "source_meddra_code": record["meddra_code"],
                    "source_meddra_name": record["meddra_name"],
                    "preferred_snomed_codes": " | ".join(record["preferred_codes"]),
                    "alternative_snomed_code": record["snomed_code"],
                    "alternative_snomed_name": record["snomed_name"],
                    "evidence_sources": " | ".join(record["evidence"]),
                    "active_umls_snomedct_us": "yes",
                    "exact_label_match": "yes",
                    "one_hop_parent_codes": " | ".join(
                        sorted(
                            node.split(":", 1)[1]
                            for node in alternative_parent_adj.get(
                                alternative_node, set()
                            )
                        )
                    ),
                    "novel_mondo_targets_from_alternative_and_parent": novel(
                        "MONDO:", without_alternative
                    ),
                    "novel_hpo_targets_from_alternative_and_parent": novel(
                        "HP:", without_alternative
                    ),
                    "novel_mondo_targets_from_alternative_parent": novel(
                        "MONDO:", without_alternative_parent
                    ),
                    "novel_hpo_targets_from_alternative_parent": novel(
                        "HP:", without_alternative_parent
                    ),
                    "novel_exact_mondo_targets_from_alternative": " | ".join(
                        sorted(
                            node
                            for node in exact_full - exact_without_alternative
                            if node.startswith("MONDO:")
                        )
                    ),
                    "novel_exact_hpo_targets_from_alternative": " | ".join(
                        sorted(
                            node
                            for node in exact_full - exact_without_alternative
                            if node.startswith("HP:")
                        )
                    ),
                }
            )

    metrics = build_metrics(summary_rows, selected_meddra, selected_snomed)
    meddra_source_nodes = sorted(
        node for node in source_nodes if node.startswith("MedDRA:")
    )
    metrics.extend(
        [
            ("strong_alternative_snomed_mappings_retained", len(alternative_records)),
            (
                "meddra_codes_with_strong_alternative_snomed_mappings",
                len({record["meddra_code"] for record in alternative_records}),
            ),
        ]
    )

    def add_alternative_delta_metrics(label: str, comparator) -> None:
        for vocab, prefix in (("mondo", "MONDO:"), ("hpo", "HP:")):
            gaining = 0
            newly_covered = 0
            pairs = 0
            for source in meddra_source_nodes:
                full_targets = {
                    node
                    for node in full_reachable_by_source[source]
                    if node.startswith(prefix)
                }
                baseline_targets = {
                    node for node in comparator[source] if node.startswith(prefix)
                }
                delta = full_targets - baseline_targets
                if delta:
                    gaining += 1
                    pairs += len(delta)
                    if not baseline_targets:
                        newly_covered += 1
            metrics.extend(
                [
                    (
                        f"meddra_with_additional_{vocab}_targets_via_{label}",
                        gaining,
                    ),
                    (f"meddra_newly_maps_to_{vocab}_via_{label}", newly_covered),
                    (f"meddra_novel_{vocab}_target_pairs_via_{label}", pairs),
                ]
            )

    add_alternative_delta_metrics(
        "strong_alternative_snomed",
        without_alternative_reachable_by_source,
    )
    add_alternative_delta_metrics(
        "strong_alternative_snomed_parent",
        without_alternative_parent_reachable_by_source,
    )
    full_meddra_sources_by_target: dict[str, set[str]] = defaultdict(set)
    baseline_meddra_sources_by_target: dict[str, set[str]] = defaultdict(set)
    exact_full_meddra_sources_by_target: dict[str, set[str]] = defaultdict(set)
    exact_baseline_meddra_sources_by_target: dict[str, set[str]] = defaultdict(set)
    for source in sorted(node for node in source_nodes if node.startswith("MedDRA:")):
        source_code = source.split(":", 1)[1]
        for target in full_reachable_by_source[source]:
            if target.startswith("MONDO:"):
                full_meddra_sources_by_target[target].add(source_code)
        for target in baseline_reachable_by_source[source]:
            if target.startswith("MONDO:"):
                baseline_meddra_sources_by_target[target].add(source_code)
        for target in exact_full_reachable_by_source[source]:
            if target.startswith("MONDO:"):
                exact_full_meddra_sources_by_target[target].add(source_code)
        for target in exact_baseline_reachable_by_source[source]:
            if target.startswith("MONDO:"):
                exact_baseline_meddra_sources_by_target[target].add(source_code)

    kg_sources = {
        "NCBI_KG": load_kg_mondo_ids(ncbi_kg_mondo),
        "CELL_KG": load_kg_mondo_ids(cell_kg_mondo),
    }
    kg_metrics, kg_rows = build_kg_mondo_coverage(
        kg_sources,
        full_meddra_sources_by_target,
        baseline_meddra_sources_by_target,
        exact_full_meddra_sources_by_target,
        exact_baseline_meddra_sources_by_target,
    )
    metrics.extend(kg_metrics)
    mapped_mondo_ids = set(full_meddra_sources_by_target)
    ncbi_kg_ids = set(kg_sources["NCBI_KG"])
    cell_kg_ids = set(kg_sources["CELL_KG"])
    metrics.extend(
        [
            ("min5_meddra_mapped_mondo_ids_total", len(mapped_mondo_ids)),
            ("min5_meddra_mapped_mondo_ids_in_cell_kg", len(mapped_mondo_ids & cell_kg_ids)),
            ("min5_meddra_mapped_mondo_ids_in_ncbi_kg", len(mapped_mondo_ids & ncbi_kg_ids)),
            ("min5_meddra_mapped_mondo_ids_in_both_kgs", len(mapped_mondo_ids & cell_kg_ids & ncbi_kg_ids)),
            ("min5_meddra_mapped_mondo_ids_in_cell_kg_only", len((mapped_mondo_ids & cell_kg_ids) - ncbi_kg_ids)),
            ("min5_meddra_mapped_mondo_ids_in_ncbi_kg_only", len((mapped_mondo_ids & ncbi_kg_ids) - cell_kg_ids)),
            ("min5_meddra_mapped_mondo_ids_in_either_kg", len(mapped_mondo_ids & (cell_kg_ids | ncbi_kg_ids))),
            ("min5_meddra_mapped_mondo_ids_in_neither_kg", len(mapped_mondo_ids - (cell_kg_ids | ncbi_kg_ids))),
        ]
    )
    with kg_coverage_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "kg_source",
                "mondo_id",
                "mondo_label",
                "maps_from_min5_meddra",
                "maps_from_min5_meddra_exact",
                "maps_from_min5_meddra_broader_only",
                "maps_without_medgen",
                "maps_without_medgen_exact",
                "new_via_medgen",
                "new_exact_route_via_medgen",
                "min5_meddra_source_count",
                "min5_meddra_codes",
            ],
        )
        writer.writeheader()
        writer.writerows(kg_rows)

    with counts_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["metric", "value"])
        for key, value in metrics:
            writer.writerow([key, value])

    write_html_report(
        html_report,
        metrics,
        summary_rows,
        summary_csv,
        paths_csv,
        counts_csv,
        medgen_delta_csv,
        kg_coverage_csv,
        alternative_snomed_csv,
        mapped_csv,
        max_preview,
        selected_meddra,
        selected_snomed,
    )
    print(f"Wrote {html_report}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mapped-csv",
        type=Path,
        default=repo_path("outputs", "tables", "faers_glp1_2018q1_2026q1_report_min5_mapped.csv"),
        help="Min-5 mapped CSV used to define the selected MedDRA and SNOMED source sets.",
    )
    parser.add_argument(
        "--mrconso-cache",
        type=Path,
        default=repo_path("outputs", "cache", "mrconso_cache.pkl.gz"),
        help="Cached MRCONSO pickle with MedDRA and SNOMED CUI edges.",
    )
    parser.add_argument(
        "--mrconso",
        type=Path,
        default=Path(default_mrconso_path()),
        help=(
            "UMLS MRCONSO.RRF used to add same-CUI identifiers from all "
            "MONDO-supported vocabularies."
        ),
    )
    parser.add_argument(
        "--snomed-snapshot-root",
        type=Path,
        default=Path(default_snomed_snapshot_root()),
        help="SNOMED CT RF2 Snapshot root used for directed one-hop parent edges.",
    )
    parser.add_argument(
        "--medgen-id-mappings",
        type=Path,
        default=Path(DEFAULT_MEDGEN_ID_MAPPINGS),
        help=(
            "NCBI MedGenIDMappings.txt.gz used for exact CUI-to-source identifier "
            "edges, including SNOMED, HPO, MONDO, MeSH, OMIM, Orphanet, and GARD."
        ),
    )
    parser.add_argument(
        "--mondo-mappings-dir",
        type=Path,
        default=repo_path("outputs", "cache", "mondo_mappings"),
        help="Directory containing MONDO SSSOM mapping TSV files.",
    )
    parser.add_argument(
        "--mondo-obo",
        type=Path,
        default=repo_path("outputs", "cache", "mondo.obo"),
        help="MONDO OBO file used to filter active MONDO IDs.",
    )
    parser.add_argument(
        "--hpo-obo",
        type=Path,
        default=repo_path("outputs", "cache", "hp.obo"),
        help="HPO OBO file used to collect HPO xrefs.",
    )
    parser.add_argument(
        "--ncbi-kg-mondo",
        type=Path,
        default=DEFAULT_NCBI_KG_MONDO,
        help="NCBI_KG MONDO identifier inventory used as a coverage denominator.",
    )
    parser.add_argument(
        "--cell-kg-mondo",
        type=Path,
        default=DEFAULT_CELL_KG_MONDO,
        help="CELL_KG MONDO identifier inventory used as a coverage denominator.",
    )
    parser.add_argument(
        "--output-prefix",
        type=Path,
        default=repo_path("outputs", "reports", "faers_glp1_2018q1_2026q1_report_min5_path_provenance"),
        help="Output prefix without extension.",
    )
    parser.add_argument(
        "--mapping-exclusions",
        type=Path,
        default=Path(DEFAULT_MONDO_SNOMED_EXCLUSIONS),
        help="Reviewed MONDO/SNOMED pairs that must not enter report mappings.",
    )
    parser.add_argument(
        "--max-preview",
        type=int,
        default=5,
        help="Maximum number of path rows to preview per source code in the HTML report.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    write_reports(
        args.mapped_csv,
        args.mrconso_cache,
        args.mrconso,
        args.snomed_snapshot_root,
        args.medgen_id_mappings,
        args.mondo_mappings_dir,
        args.mondo_obo,
        args.hpo_obo,
        args.ncbi_kg_mondo,
        args.cell_kg_mondo,
        args.output_prefix,
        args.max_preview,
        args.mapping_exclusions,
    )


if __name__ == "__main__":
    main()
