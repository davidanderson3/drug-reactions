#!/usr/bin/env python3
"""Build a deduplicated review list of SNOMED parent routes in the min-5 graph."""

from __future__ import annotations

import argparse
import csv
import html
import re
from collections import defaultdict
from pathlib import Path

from _paths import default_snomed_snapshot_root
from suggest_unmapped_snomed import (
    SNOMED_IS_A_TYPE_ID,
    discover_rf2_relationship_file,
)


SNOMED_PARENT_EDGE = "SNOMED:is-a-parent(1-hop)"
SNOMED_FSN_TYPE_ID = "900000000000003001"


def split_targets(value: str) -> set[str]:
    return {item.strip() for item in (value or "").split("|") if item.strip()}


def split_snomed_fsn(fsn: str) -> tuple[str, str]:
    match = re.match(r"^(.*) \(([^()]*)\)$", fsn.strip())
    if not match:
        return fsn.strip(), ""
    return match.group(1), match.group(2)


def discover_description_file(snapshot_root: Path) -> Path:
    # Keep the glob literal simple enough to work across International and US
    # RF2 package naming conventions.
    matches = sorted(snapshot_root.rglob("sct2_Description*Snapshot*.txt"))
    if not matches:
        raise FileNotFoundError(
            f"No SNOMED RF2 Snapshot description file found under {snapshot_root}"
        )
    return matches[0]


def load_active_fsns(description_file: Path, codes: set[str]) -> dict[str, str]:
    fsns: dict[str, str] = {}
    with description_file.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE):
            code = (row.get("conceptId") or "").strip()
            if (
                code in codes
                and row.get("active") == "1"
                and row.get("typeId") == SNOMED_FSN_TYPE_ID
            ):
                fsns[code] = (row.get("term") or "").strip()
    return fsns


def load_novel_targets(summary_csv: Path) -> dict[str, dict[str, set[str]]]:
    result: dict[str, dict[str, set[str]]] = {}
    with summary_csv.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if row.get("source_vocab") != "MedDRA":
                continue
            result[(row.get("source_code") or "").strip()] = {
                "MONDO": split_targets(row.get("snomed_parent_novel_mondo_targets", "")),
                "HPO": split_targets(row.get("snomed_parent_novel_hpo_targets", "")),
            }
    return result


def mapping_route(nodes: list[str], edges: list[str], parent_index: int) -> str:
    if parent_index == 1 and edges:
        if "strong-alternative-MedDRA-SNOMED" in edges[0]:
            return "strong_alternative_snomed"
        if "accepted-MedDRA-SNOMED" in edges[0]:
            return "accepted_snomed"
    return "indirect_graph_route"


def preferred_mapping_route(routes: set[str]) -> str:
    for route in (
        "accepted_snomed",
        "strong_alternative_snomed",
        "indirect_graph_route",
    ):
        if route in routes:
            return route
    return ""


def build_parent_review(
    paths_csv: Path,
    summary_csv: Path,
    description_file: Path,
    output_csv: Path,
) -> int:
    novel_by_source = load_novel_targets(summary_csv)
    review_rows: dict[tuple[str, str, str], dict[str, object]] = {}
    snomed_codes: set[str] = set()

    with paths_csv.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if row.get("source_vocab") != "MedDRA":
                continue
            nodes = (row.get("node_path") or "").split(" -> ")
            edges = (row.get("edge_path") or "").split(" | ")
            if len(nodes) != len(edges) + 1:
                continue
            for index, edge in enumerate(edges):
                if SNOMED_PARENT_EDGE not in edge:
                    continue
                child_node, parent_node = nodes[index], nodes[index + 1]
                if not child_node.startswith("SCTID:") or not parent_node.startswith("SCTID:"):
                    continue
                child_code = child_node.split(":", 1)[1]
                parent_code = parent_node.split(":", 1)[1]
                source_code = (row.get("source_code") or "").strip()
                key = (source_code, child_code, parent_code)
                record = review_rows.setdefault(
                    key,
                    {
                        "source_meddra_code": source_code,
                        "source_meddra_name": (row.get("source_name") or "").strip(),
                        "child_snomed_code": child_code,
                        "parent_snomed_code": parent_code,
                        "mapping_routes": set(),
                        "targets": defaultdict(dict),
                        "novel_targets": defaultdict(dict),
                        "example_node_path": row.get("node_path") or "",
                    },
                )
                record["mapping_routes"].add(mapping_route(nodes, edges, index))
                target_vocab = (row.get("target_vocab") or "").strip()
                target_id = (row.get("target_id") or "").strip()
                target_name = (row.get("target_name") or "").strip()
                if target_vocab in {"MONDO", "HPO"} and target_id:
                    record["targets"][target_vocab][target_id] = target_name
                    if target_id in novel_by_source.get(source_code, {}).get(target_vocab, set()):
                        record["novel_targets"][target_vocab][target_id] = target_name
                if len(nodes) < len(str(record["example_node_path"]).split(" -> ")):
                    record["example_node_path"] = row.get("node_path") or ""
                snomed_codes.update((child_code, parent_code))

    fsns = load_active_fsns(description_file, snomed_codes)

    def format_targets(values: dict[str, str]) -> str:
        return " | ".join(
            f"{target_id} {values[target_id]}".strip() for target_id in sorted(values)
        )

    fieldnames = [
        "source_meddra_code",
        "source_meddra_name",
        "snomed_mapping_route",
        "child_snomed_code",
        "child_snomed_term",
        "child_snomed_semantic_tag",
        "parent_snomed_code",
        "parent_snomed_term",
        "parent_snomed_semantic_tag",
        "same_snomed_semantic_tag",
        "mondo_targets_via_parent",
        "hpo_targets_via_parent",
        "novel_mondo_targets_added",
        "novel_hpo_targets_added",
        "example_node_path",
        "review_decision",
        "review_notes",
    ]
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for key in sorted(
            review_rows,
            key=lambda item: (
                review_rows[item]["source_meddra_name"].casefold(),
                item[0],
                item[1],
                item[2],
            ),
        ):
            record = review_rows[key]
            child_term, child_tag = split_snomed_fsn(fsns.get(key[1], ""))
            parent_term, parent_tag = split_snomed_fsn(fsns.get(key[2], ""))
            writer.writerow(
                {
                    "source_meddra_code": record["source_meddra_code"],
                    "source_meddra_name": record["source_meddra_name"],
                    "snomed_mapping_route": preferred_mapping_route(
                        record["mapping_routes"]
                    ),
                    "child_snomed_code": key[1],
                    "child_snomed_term": child_term,
                    "child_snomed_semantic_tag": child_tag,
                    "parent_snomed_code": key[2],
                    "parent_snomed_term": parent_term,
                    "parent_snomed_semantic_tag": parent_tag,
                    "same_snomed_semantic_tag": (
                        "yes" if child_tag and child_tag == parent_tag else "no"
                    ),
                    "mondo_targets_via_parent": format_targets(record["targets"]["MONDO"]),
                    "hpo_targets_via_parent": format_targets(record["targets"]["HPO"]),
                    "novel_mondo_targets_added": format_targets(
                        record["novel_targets"]["MONDO"]
                    ),
                    "novel_hpo_targets_added": format_targets(
                        record["novel_targets"]["HPO"]
                    ),
                    "example_node_path": record["example_node_path"],
                    "review_decision": "",
                    "review_notes": "",
                }
            )
    return len(review_rows)


def target_names(value: str) -> list[str]:
    names = []
    for item in split_targets(value):
        name = re.sub(r"^(?:MONDO:\d+|HP:\d+)\s*", "", item).strip()
        if name:
            names.append(name)
    return sorted(set(names), key=str.casefold)


def write_parent_review_html(review_csv: Path, output_html: Path) -> int:
    with review_csv.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))

    headings = [
        "Original MedDRA string",
        "Mapped SNOMED string",
        "Parent SNOMED string",
        "MONDO string",
    ]
    rendered_rows = []
    for row in rows:
        values = [
            row.get("source_meddra_name", ""),
            row.get("child_snomed_term", ""),
            row.get("parent_snomed_term", ""),
            "\n".join(target_names(row.get("mondo_targets_via_parent", ""))),
        ]
        rendered_rows.append(
            "<tr>"
            + "".join(
                f"<td>{'<br>'.join(html.escape(part) for part in value.splitlines())}</td>"
                for value in values
            )
            + "</tr>"
        )

    output_html.parent.mkdir(parents=True, exist_ok=True)
    output_html.write_text(
        "<!doctype html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        "<title>FAERS min5 SNOMED Parent Mappings</title>\n"
        "<style>"
        "body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;margin:24px;color:#202124}"
        "h1{font-size:22px;margin:0 0 16px}"
        "table{border-collapse:collapse;width:100%;font-size:13px}"
        "th,td{border:1px solid #dadce0;padding:7px 9px;text-align:left;vertical-align:top}"
        "th{background:#f1f3f4;position:sticky;top:0}"
        "tbody tr:nth-child(even){background:#fafafa}"
        "</style>\n</head>\n<body>\n"
        "<h1>SNOMED Parent Mappings</h1>\n<table>\n<thead><tr>"
        + "".join(f"<th>{html.escape(heading)}</th>" for heading in headings)
        + "</tr></thead>\n<tbody>\n"
        + "\n".join(rendered_rows)
        + "\n</tbody>\n</table>\n</body>\n</html>\n",
        encoding="utf-8",
    )
    return len(rows)


def load_snomed_without_pre_parent_mondo(summary_csv: Path) -> set[str]:
    """Return selected SNOMED sources lacking MONDO before parent expansion."""
    codes = set()
    with summary_csv.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if row.get("source_vocab") != "SCTID":
                continue
            if (
                row.get("maps_to_mondo") == "no"
                or row.get("snomed_parent_newly_covers_mondo") == "yes"
            ):
                code = (row.get("source_code") or "").strip()
                if code:
                    codes.add(code)
    return codes


def load_meddra_names_by_snomed(
    mapped_csv: Path, snomed_codes: set[str]
) -> dict[str, set[str]]:
    names: dict[str, set[str]] = defaultdict(set)
    with mapped_csv.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            meddra_name = (row.get("effect_name") or "").strip()
            if not meddra_name:
                continue
            for code in re.split(r",|;|\|", row.get("preferred_mapping_codes") or ""):
                code = code.strip()
                if code in snomed_codes:
                    names[code].add(meddra_name)
    return names


def load_snomed_name_hints(
    mapped_csv: Path, snomed_codes: set[str]
) -> dict[str, str]:
    names: dict[str, str] = {}
    with mapped_csv.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            codes = [
                code.strip()
                for code in re.split(r",|;|\|", row.get("preferred_mapping_codes") or "")
                if code.strip()
            ]
            terms = [
                term.strip()
                for term in re.split(r",|;|\|", row.get("preferred_mapping_strings") or "")
                if term.strip()
            ]
            for index, code in enumerate(codes):
                if code in snomed_codes and index < len(terms):
                    names.setdefault(code, split_snomed_fsn(terms[index])[0])
    return names


def load_active_direct_parents(
    relationship_file: Path, snomed_codes: set[str]
) -> dict[str, set[str]]:
    parents: dict[str, set[str]] = defaultdict(set)
    with relationship_file.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE):
            child = (row.get("sourceId") or "").strip()
            if (
                child in snomed_codes
                and row.get("active") == "1"
                and row.get("typeId") == SNOMED_IS_A_TYPE_ID
            ):
                parent = (row.get("destinationId") or "").strip()
                if parent:
                    parents[child].add(parent)
    return parents


def load_direct_parent_targets(
    paths_csv: Path, snomed_codes: set[str]
) -> dict[tuple[str, str], dict[str, dict[str, str]]]:
    targets: dict[tuple[str, str], dict[str, dict[str, str]]] = defaultdict(
        lambda: defaultdict(dict)
    )
    with paths_csv.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            child = (row.get("source_code") or "").strip()
            if row.get("source_vocab") != "SCTID" or child not in snomed_codes:
                continue
            nodes = (row.get("node_path") or "").split(" -> ")
            edges = (row.get("edge_path") or "").split(" | ")
            if (
                len(nodes) < 2
                or not edges
                or nodes[0] != f"SCTID:{child}"
                or not nodes[1].startswith("SCTID:")
                or SNOMED_PARENT_EDGE not in edges[0]
            ):
                continue
            vocab = (row.get("target_vocab") or "").strip()
            target_id = (row.get("target_id") or "").strip()
            target_name = (row.get("target_name") or "").strip()
            if vocab in {"MONDO", "HPO"} and target_id and target_name:
                parent = nodes[1].split(":", 1)[1]
                targets[(child, parent)][vocab][target_id] = target_name
    return targets


def write_unmapped_snomed_parent_html(
    paths_csv: Path,
    summary_csv: Path,
    mapped_csv: Path,
    relationship_file: Path,
    description_file: Path,
    output_html: Path,
) -> tuple[int, int, int]:
    """Render every direct parent of every SNOMED lacking pre-parent MONDO."""
    snomed_codes = load_snomed_without_pre_parent_mondo(summary_csv)
    meddra_names = load_meddra_names_by_snomed(mapped_csv, snomed_codes)
    snomed_name_hints = load_snomed_name_hints(mapped_csv, snomed_codes)
    parents = load_active_direct_parents(relationship_file, snomed_codes)
    targets = load_direct_parent_targets(paths_csv, snomed_codes)
    label_codes = set(snomed_codes)
    for values in parents.values():
        label_codes.update(values)
    fsns = load_active_fsns(description_file, label_codes)

    rows: list[list[str]] = []
    codes_without_parents = 0
    for child in sorted(
        snomed_codes,
        key=lambda code: (split_snomed_fsn(fsns.get(code, code))[0].casefold(), code),
    ):
        child_term = split_snomed_fsn(fsns.get(child, ""))[0]
        if not child_term:
            child_term = snomed_name_hints.get(child, "")
        source_names = sorted(meddra_names.get(child) or {""}, key=str.casefold)
        parent_codes = sorted(
            parents.get(child, set()),
            key=lambda code: (split_snomed_fsn(fsns.get(code, code))[0].casefold(), code),
        )
        if not parent_codes:
            codes_without_parents += 1
            parent_codes = [""]
        for parent in parent_codes:
            parent_term = split_snomed_fsn(fsns.get(parent, ""))[0] if parent else ""
            route_targets = targets.get((child, parent), {})
            mondo_names = sorted(
                set(route_targets.get("MONDO", {}).values()), key=str.casefold
            )
            for source_name in source_names:
                rows.append(
                    [
                        source_name,
                        child_term,
                        parent_term,
                        "\n".join(mondo_names),
                    ]
                )

    headings = [
        "Original MedDRA string",
        "Mapped SNOMED string",
        "Parent SNOMED string",
        "MONDO string",
    ]
    rendered_rows = [
        "<tr>"
        + "".join(
            f"<td>{'<br>'.join(html.escape(part) for part in value.splitlines())}</td>"
            for value in row
        )
        + "</tr>"
        for row in rows
    ]
    parent_count = sum(len(value) for value in parents.values())
    parent_edges_with_mondo = sum(
        1
        for child, parent_codes in parents.items()
        for parent in parent_codes
        if targets.get((child, parent), {}).get("MONDO")
    )
    codes_gaining_mondo = sum(
        1
        for child in snomed_codes
        if any(
            targets.get((child, parent), {}).get("MONDO")
            for parent in parents.get(child, set())
        )
    )
    codes_still_without_mondo = len(snomed_codes) - codes_gaining_mondo

    def pct(value: int, denominator: int) -> str:
        return f"{value / denominator * 100:.1f}%" if denominator else "0.0%"

    stats = [
        ("SNOMED codes reviewed", f"{len(snomed_codes):,}"),
        ("Active direct parents checked", f"{parent_count:,}"),
        (
            "Codes gaining MONDO through a listed direct parent",
            f"{codes_gaining_mondo:,} ({pct(codes_gaining_mondo, len(snomed_codes))})",
        ),
        (
            "Codes without MONDO through a listed direct parent",
            f"{codes_still_without_mondo:,} ({pct(codes_still_without_mondo, len(snomed_codes))})",
        ),
        (
            "Parent relationships yielding MONDO",
            f"{parent_edges_with_mondo:,} ({pct(parent_edges_with_mondo, parent_count)})",
        ),
        ("Codes without an active direct parent", f"{codes_without_parents:,}"),
    ]
    rendered_stats = "".join(
        "<div class='stat'><span>"
        + html.escape(label)
        + "</span><strong>"
        + html.escape(value)
        + "</strong></div>"
        for label, value in stats
    )
    output_html.parent.mkdir(parents=True, exist_ok=True)
    output_html.write_text(
        "<!doctype html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        "<title>FAERS min5 SNOMED Parent Mappings for Codes Without MONDO</title>\n"
        "<style>"
        "body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;margin:24px;color:#202124}"
        "h1{font-size:22px;margin:0 0 16px}"
        ".stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px;margin:0 0 20px}"
        ".stat{border:1px solid #dadce0;border-radius:6px;padding:10px 12px;background:#fff}"
        ".stat span{display:block;color:#5f6368;font-size:12px;line-height:1.3}"
        ".stat strong{display:block;font-size:20px;margin-top:4px}"
        "table{border-collapse:collapse;width:100%;font-size:13px}"
        "th,td{border:1px solid #dadce0;padding:7px 9px;text-align:left;vertical-align:top}"
        "th{background:#f1f3f4;position:sticky;top:0}"
        "tbody tr:nth-child(even){background:#fafafa}"
        "</style>\n</head>\n<body>\n"
        "<h1>SNOMED Parent Mappings for Codes Without MONDO</h1>\n"
        + f"<div class='stats'>{rendered_stats}</div>\n"
        + "<table>\n<thead><tr>"
        + "".join(f"<th>{html.escape(heading)}</th>" for heading in headings)
        + "</tr></thead>\n<tbody>\n"
        + "\n".join(rendered_rows)
        + "\n</tbody>\n</table>\n</body>\n</html>\n",
        encoding="utf-8",
    )
    return (
        len(snomed_codes),
        parent_count,
        codes_without_parents,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paths-csv", type=Path, required=True)
    parser.add_argument("--summary-csv", type=Path, required=True)
    parser.add_argument("--mapped-csv", type=Path)
    parser.add_argument("--snomed-snapshot-root", type=Path, default=Path(default_snomed_snapshot_root()))
    parser.add_argument("--snomed-descriptions", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--html-output",
        type=Path,
        help="Optional five-column HTML rendering of the parent mappings.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    description_file = args.snomed_descriptions or discover_description_file(
        args.snomed_snapshot_root
    )
    count = build_parent_review(
        args.paths_csv,
        args.summary_csv,
        description_file,
        args.output,
    )
    print(f"Wrote {args.output} ({count:,} parent mappings)")
    if args.html_output:
        if not args.mapped_csv:
            raise ValueError("--mapped-csv is required with --html-output")
        relationship_file = Path(
            discover_rf2_relationship_file(str(args.snomed_snapshot_root))
        )
        html_counts = write_unmapped_snomed_parent_html(
            args.paths_csv,
            args.summary_csv,
            args.mapped_csv,
            relationship_file,
            description_file,
            args.html_output,
        )
        print(
            f"Wrote {args.html_output} ({html_counts[0]:,} SNOMED codes; "
            f"{html_counts[1]:,} direct parents; "
            f"{html_counts[2]:,} codes without active parents)"
        )


if __name__ == "__main__":
    main()
