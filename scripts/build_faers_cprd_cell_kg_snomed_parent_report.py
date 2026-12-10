#!/usr/bin/env python3
"""Build a review report for Cell KG coverage added by one SNOMED parent.

The report is deliberately limited to source SNOMED CT codes that have no
pre-parent Cell KG MONDO hit but acquire one after the one-hop SNOMED parent
experiment.  Every reported mapping is therefore broader, not exact.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import html
import pickle
from collections import defaultdict
from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from build_glp1_path_provenance_report import (
    GENERIC_ONTOLOGY_TARGET_NODES,
    build_medgen_graph,
    build_mondo_graph,
    build_mrconso_graph,
    build_one_hop_snomed_parent_graph,
    clone_graph,
    edge_bundle,
    load_active_mondo_ids,
    load_active_obo_ids,
    load_kg_mondo_ids,
    merge_graph,
    shortest_mapping_path,
)
from evaluate_faers_cprd_mondo_parent import load_union_workbook
from _paths import default_snomed_snapshot_root


REPO_ROOT = Path(__file__).resolve().parents[1]


def clean(value) -> str:
    return str(value or "").strip()


def load_parent_cell_targets(path: Path, cell_kg_ids: set[str]):
    targets: dict[str, set[str]] = defaultdict(set)
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if clean(row.get("mapped_mondo_origin")) != "snomed_parent":
                continue
            mondo_id = clean(row.get("mapped_mondo_id"))
            if mondo_id in cell_kg_ids:
                targets[clean(row.get("snomed_code"))].add(mondo_id)
    return targets


def load_expected_counts(path: Path) -> dict[tuple[str, str, str], int]:
    result = {}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if clean(row.get("metric_group")) != "snomed_to_kg":
                continue
            if clean(row.get("kg_source")) != "CELL_KG":
                continue
            key = (
                clean(row.get("metric_group")),
                clean(row.get("kg_source")),
                clean(row.get("scope")),
            )
            result[key] = int(clean(row.get("count")) or 0)
    return result


def load_snomed_terms(cache_path: Path) -> dict[str, str]:
    with gzip.open(cache_path, "rb") as handle:
        index = pickle.load(handle)
    candidates: dict[str, list[tuple[int, str]]] = defaultdict(list)
    tty_rank = {"PT": 0, "FN": 1}
    for entries in index.get("snomed_by_cui", {}).values():
        for entry in entries:
            code = clean(entry.get("code"))
            term = clean(entry.get("str"))
            tty = clean(entry.get("tty"))
            if code and term:
                candidates[code].append((tty_rank.get(tty, 2), term))
    return {
        code: sorted(values, key=lambda value: (value[0], value[1].casefold()))[0][1]
        for code, values in candidates.items()
    }


def find_parent_edge(path: list[str], bundles):
    matches = []
    for left, right in zip(path, path[1:]):
        bundle = edge_bundle(bundles, left, right)
        if bundle is not None and "snomed_parent" in bundle.kinds:
            matches.append((left, right))
    if len(matches) != 1:
        raise ValueError(
            f"Expected exactly one SNOMED parent edge, found {len(matches)}: "
            + " -> ".join(path)
        )
    child, parent = matches[0]
    if not child.startswith("SCTID:") or not parent.startswith("SCTID:"):
        raise ValueError(f"Invalid SNOMED parent edge: {child} -> {parent}")
    return child.split(":", 1)[1], parent.split(":", 1)[1]


def build_mapping_rows(args, union, incremental_targets, cell_labels):
    base_adjacency, base_bundles = build_mrconso_graph(args.mrconso_cache)
    active_snomed_nodes = {
        node for node in base_adjacency if node.startswith("SCTID:")
    }
    source_nodes = {f"SCTID:{code}" for code in union}
    parent_adjacency, parent_bundles, _, relationship_path = (
        build_one_hop_snomed_parent_graph(
            args.snomed_snapshot_root,
            source_nodes,
            active_snomed_nodes,
        )
    )
    parent_nodes = {
        node
        for neighbors in parent_adjacency.values()
        for node in neighbors
        if node.startswith("SCTID:")
    }
    target_cuis = {
        neighbor.split(":", 1)[1]
        for source in source_nodes | parent_nodes
        for neighbor in base_adjacency.get(source, ())
        if neighbor.startswith("UMLS:")
    }

    active_mondo = load_active_mondo_ids(args.mondo_obo)
    active_hpo = load_active_obo_ids(args.hpo_obo, "HP:")
    mondo_adjacency, mondo_bundles, mondo_labels, _ = build_mondo_graph(
        args.mondo_mappings_dir, args.mondo_obo
    )
    medgen_adjacency, medgen_bundles, medgen_labels, _ = build_medgen_graph(
        args.medgen,
        target_cuis,
        active_snomed_nodes=active_snomed_nodes,
        active_mondo_ids=active_mondo,
        active_hpo_ids=active_hpo,
    )

    adjacency, bundles = clone_graph(base_adjacency, base_bundles)
    for other_adjacency, other_bundles, other_labels in (
        (mondo_adjacency, mondo_bundles, mondo_labels),
        (medgen_adjacency, medgen_bundles, medgen_labels),
        (parent_adjacency, parent_bundles, {}),
    ):
        merge_graph(
            adjacency,
            bundles,
            {},
            other_adjacency,
            other_bundles,
            other_labels,
        )

    terminal_nodes = (
        set(active_mondo) | set(active_hpo)
    ) - GENERIC_ONTOLOGY_TARGET_NODES
    snomed_terms = load_snomed_terms(args.mrconso_cache)
    rows = []
    missing_pairs = []
    for source_code in sorted(incremental_targets, key=lambda value: (int(value), value)):
        for mondo_id in sorted(incremental_targets[source_code]):
            path = shortest_mapping_path(
                f"SCTID:{source_code}",
                mondo_id,
                adjacency,
                terminal_nodes,
                bundles,
            )
            if not path:
                missing_pairs.append((source_code, mondo_id))
                continue
            hierarchy_child, parent_code = find_parent_edge(path, bundles)
            rows.append(
                {
                    "_source_snomed_code": source_code,
                    "child_snomed_code": hierarchy_child,
                    "child_snomed_string": snomed_terms.get(
                        hierarchy_child, union[source_code]["name"]
                    ),
                    "parent_snomed_code": parent_code,
                    "parent_snomed_string": snomed_terms.get(parent_code, ""),
                    "cell_kg_mondo_id": mondo_id,
                    "mondo_string": cell_labels.get(
                        mondo_id, mondo_labels.get(mondo_id, "")
                    ),
                    "route_to_child": (
                        "source code itself"
                        if source_code == hierarchy_child
                        else "same-CUI equivalent SNOMED code"
                    ),
                }
            )
    if missing_pairs:
        examples = ", ".join(f"{code}->{target}" for code, target in missing_pairs[:10])
        raise ValueError(
            f"Could not reconstruct {len(missing_pairs)} parent-derived pairs: {examples}"
        )
    return rows, relationship_path


def write_workbook(path: Path, rows, summary) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Mappings"
    columns = [
        ("child_snomed_code", "Child SNOMED CT code"),
        ("child_snomed_string", "Child SNOMED CT string"),
        ("parent_snomed_code", "Parent SNOMED CT code"),
        ("parent_snomed_string", "Parent SNOMED CT string"),
        ("cell_kg_mondo_id", "Cell KG MONDO ID"),
        ("mondo_string", "MONDO string"),
        ("route_to_child", "Route to child"),
    ]
    sheet.append([label for _, label in columns])
    for row in rows:
        sheet.append([row[key] for key, _ in columns])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    header_fill = PatternFill("solid", fgColor="173F5F")
    for cell in sheet[1]:
        cell.fill = header_fill
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(vertical="top", wrap_text=True)
    widths = [22, 40, 22, 40, 22, 40, 34]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[chr(64 + index)].width = width
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    coverage = workbook.create_sheet("Coverage")
    coverage.append(["Metric", "Count", "Denominator", "Percent"])
    coverage.append(
        [
            "Direct (pre-parent)",
            summary["pre_count"],
            summary["denominator"],
            summary["pre_count"] / summary["denominator"],
        ]
    )
    coverage.append(
        [
            "After one-hop SNOMED parent",
            summary["post_count"],
            summary["denominator"],
            summary["post_count"] / summary["denominator"],
        ]
    )
    coverage.append(
        ["Newly covered source codes", summary["delta_count"], None, None]
    )
    coverage.freeze_panes = "A2"
    coverage.auto_filter.ref = coverage.dimensions
    for cell in coverage[1]:
        cell.fill = header_fill
        cell.font = Font(color="FFFFFF", bold=True)
    for cell in (coverage["D2"], coverage["D3"]):
        cell.number_format = "0.0%"
    coverage.column_dimensions["A"].width = 38
    coverage.column_dimensions["B"].width = 16
    coverage.column_dimensions["C"].width = 16
    coverage.column_dimensions["D"].width = 16

    methods = workbook.create_sheet("Methods & provenance")
    methods.append(["Item", "Value"])
    methods.append(
        [
            "Coverage denominator",
            "Distinct FAERS/CPRD SNOMED CT codes in the REAL-KG union.",
        ]
    )
    methods.append(
        [
            "Table scope",
            "The Mappings sheet contains only SNOMED codes newly covered by one "
            "SNOMED parent. Direct mappings are summarized on Coverage and are "
            "available in the consolidated cross-KG mapping bundle.",
        ]
    )
    methods.append(
        [
            "Parent policy",
            "One active, directed SNOMED CT RF2 is-a parent is checked for a "
            "previously uncovered REAL-KG SNOMED code. Parent-derived mappings "
            "are approximate.",
        ]
    )
    for cell in methods[1]:
        cell.fill = header_fill
        cell.font = Font(color="FFFFFF", bold=True)
    for row in methods.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    methods.freeze_panes = "A2"
    methods.column_dimensions["A"].width = 28
    methods.column_dimensions["B"].width = 110
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)


def write_html(path: Path, rows, summary) -> None:
    def esc(value) -> str:
        return html.escape(clean(value))

    table_rows = []
    for row in rows:
        search = " ".join(
            clean(value) for key, value in row.items() if not key.startswith("_")
        ).casefold()
        table_rows.append(
            "<tr "
            f'data-search="{esc(search)}">'
            f'<td><code>{esc(row["child_snomed_code"])}</code><br>{esc(row["child_snomed_string"])}</td>'
            f'<td><code>{esc(row["parent_snomed_code"])}</code><br>{esc(row["parent_snomed_string"])}</td>'
            f'<td><code>{esc(row["cell_kg_mondo_id"])}</code><br>{esc(row["mondo_string"])}</td>'
            f'<td>{esc(row["route_to_child"])}</td>'
            "</tr>"
        )
    document = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FAERS / CPRD Cell KG coverage added by one SNOMED parent</title>
<style>
:root{{--ink:#172433;--muted:#5d6976;--line:#d9e1e8;--blue:#173f5f;--teal:#138a8a;--pale:#edf6f7;--warn:#fff4d8}}
*{{box-sizing:border-box}} body{{margin:0;background:#f6f8fa;color:var(--ink);font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
main{{max-width:1680px;margin:auto;padding:28px}} h1{{font-size:28px;margin:0 0 8px}} h2{{margin-top:30px}} p{{max-width:1050px}}
.muted{{color:var(--muted)}} .cards{{display:grid;grid-template-columns:repeat(3,minmax(170px,1fr));gap:12px;margin:22px 0}}
.card{{background:#fff;border:1px solid var(--line);border-radius:10px;padding:16px}} .value{{font-size:27px;font-weight:750;color:var(--blue)}}
.filters{{display:flex;gap:10px;flex-wrap:wrap;margin:18px 0}} input,select{{border:1px solid #aeb9c3;border-radius:6px;padding:9px 11px;background:#fff;min-width:220px}}
.table-wrap{{overflow:auto;background:#fff;border:1px solid var(--line);border-radius:8px}} table{{border-collapse:collapse;width:100%;min-width:1100px}}
th{{position:sticky;top:0;background:var(--blue);color:#fff;text-align:left;padding:10px;z-index:1}} td{{padding:9px 10px;border-top:1px solid var(--line);vertical-align:top}}
tbody tr:nth-child(even){{background:#f8fafb}} code{{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px}} .count{{margin-left:auto;align-self:center;color:var(--muted)}}
@media(max-width:900px){{main{{padding:18px}}.cards{{grid-template-columns:repeat(2,1fr)}}}}
</style>
</head>
<body><main>
<h1>Cell KG coverage added by one SNOMED parent</h1>
<p class="muted">Generated {date.today().isoformat()}. The denominator is the distinct FAERS/CPRD SNOMED CT union in REAL-KG.</p>
<div class="cards">
  <div class="card"><div class="value">{summary['pre_count']:,}</div><div>pre-parent hits<br>{summary['pre_percent']}</div></div>
  <div class="card"><div class="value">{summary['post_count']:,}</div><div>hits with one parent<br>{summary['post_percent']}</div></div>
  <div class="card"><div class="value">+{summary['delta_count']:,}</div><div>newly covered source codes</div></div>
</div>
<h2>Mappings</h2>
<p class="muted">This table contains only SNOMED codes newly covered by the one-hop SNOMED-parent expansion.</p>
<div class="filters">
  <input id="search" type="search" placeholder="Search code or term">
  <span class="count" id="count"></span>
</div>
<div class="table-wrap"><table>
<thead><tr><th>Child SNOMED CT</th><th>Parent SNOMED CT</th><th>Cell KG MONDO</th><th>Route to child</th></tr></thead>
<tbody>{''.join(table_rows)}</tbody>
</table></div>
</main>
<script>
const rows=[...document.querySelectorAll('tbody tr')], search=document.getElementById('search'), count=document.getElementById('count');
function filter(){{const q=search.value.trim().toLowerCase();let shown=0;for(const row of rows){{const ok=!q||row.dataset.search.includes(q);row.hidden=!ok;if(ok)shown++;}}count.textContent=`${{shown.toLocaleString()}} of ${{rows.length.toLocaleString()}} rows`;}}
search.addEventListener('input',filter);filter();
</script></body></html>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(document, encoding="utf-8")


def build_report(args):
    required = [
        args.union_workbook,
        args.parent_review,
        args.counts,
        args.mrconso_cache,
        args.snomed_snapshot_root,
        args.medgen,
        args.mondo_mappings_dir,
        args.mondo_obo,
        args.hpo_obo,
        args.cell_kg_mondo,
    ]
    missing = [str(path) for path in required if not Path(path).exists()]
    if missing:
        raise FileNotFoundError("Missing report inputs: " + ", ".join(missing))

    union = load_union_workbook(args.union_workbook)
    cell_labels = load_kg_mondo_ids(args.cell_kg_mondo)
    cell_ids = set(cell_labels)
    parent_targets = load_parent_cell_targets(args.parent_review, cell_ids)
    baseline_hits = {
        code for code, values in union.items() if values["MONDO"] & cell_ids
    }
    incremental_targets = {
        code: targets
        for code, targets in parent_targets.items()
        if code in union and code not in baseline_hits and targets
    }
    post_hits = baseline_hits | set(incremental_targets)

    expected = load_expected_counts(args.counts)
    expected_pre = expected.get(("snomed_to_kg", "CELL_KG", "pre_parent"))
    expected_post = expected.get(
        ("snomed_to_kg", "CELL_KG", "one_hop_snomed_parent")
    )
    if expected_pre != len(baseline_hits) or expected_post != len(post_hits):
        raise ValueError(
            "Coverage counts do not reproduce the saved metric: "
            f"pre {len(baseline_hits)} vs {expected_pre}; "
            f"post {len(post_hits)} vs {expected_post}"
        )

    rows, relationship_path = build_mapping_rows(
        args, union, incremental_targets, cell_labels
    )
    denominator = len(union)
    summary = {
        "denominator": denominator,
        "pre_count": len(baseline_hits),
        "pre_percent": f"{100 * len(baseline_hits) / denominator:.1f}%",
        "post_count": len(post_hits),
        "post_percent": f"{100 * len(post_hits) / denominator:.1f}%",
        "delta_count": len(incremental_targets),
    }
    if summary["delta_count"] != summary["post_count"] - summary["pre_count"]:
        raise ValueError("Incremental source-code count is inconsistent")
    if {row["_source_snomed_code"] for row in rows} != set(incremental_targets):
        raise ValueError("Not every incremental source code is represented")

    write_html(args.output_html, rows, summary)
    write_workbook(args.output_xlsx, rows, summary)
    return rows, summary


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--union-workbook",
        type=Path,
        default=REPO_ROOT
        / "outputs/reports/faers_cprd_v2_snomed_union_min5_mondo_hpo.xlsx",
    )
    parser.add_argument(
        "--parent-review",
        type=Path,
        default=REPO_ROOT / "outputs/reports/faers_cprd_v2_mondo_parent_review.csv",
    )
    parser.add_argument(
        "--counts",
        type=Path,
        default=REPO_ROOT / "outputs/reports/faers_cprd_v2_parent_coverage_counts.csv",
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
        "--output-html",
        type=Path,
        default=REPO_ROOT
        / "outputs/reports/cross_kg_mapping_files/faers_cprd_v2_cell_kg_snomed_parent_delta.html",
    )
    parser.add_argument(
        "--output-xlsx",
        type=Path,
        default=REPO_ROOT
        / "outputs/reports/cross_kg_mapping_files/faers_cprd_v2_cell_kg_snomed_parent_delta.xlsx",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    rows, summary = build_report(args)
    print(f"Wrote {args.output_html}")
    print(f"Wrote {args.output_xlsx}")
    print(
        f"Cell KG source coverage: {summary['pre_count']}/{summary['denominator']} "
        f"({summary['pre_percent']}) -> {summary['post_count']}/{summary['denominator']} "
        f"({summary['post_percent']}); +{summary['delta_count']} source codes, "
        f"{len(rows)} mapping rows"
    )


if __name__ == "__main__":
    main()
