#!/usr/bin/env python3
"""Export CPRD-v2-only SNOMED CT-to-MONDO mappings.

Direct CPRD SNOMED-to-MONDO mappings are preferred.  Only a CPRD SNOMED code
without any direct MONDO mapping may use one active SNOMED CT ``is-a`` parent.
Direct exact assertions are labeled ``exact map``; broader/related, indirect,
and parent-derived relationships are labeled ``approximate map``.
"""

from __future__ import annotations

import argparse
import csv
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
from _paths import default_snomed_snapshot_root
from build_faers_cprd_cell_kg_snomed_parent_report import build_mapping_rows
from evaluate_faers_cprd_mondo_parent import load_mondo_hierarchy


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_XLSX = REPO_ROOT / "outputs/reports/cprd_v2_snomed_to_mondo.xlsx"
DEFAULT_HTML = REPO_ROOT / "outputs/reports/cprd_v2_snomed_to_mondo.html"

OUTPUT_FIELDS = [
    "subject_id",
    "subject_name",
    "relationship_label",
    "object_id",
    "object_name",
    "direction",
    "mapping_scope",
    "mapping_basis",
    "cprd_snomed_code",
    "cprd_snomed_name",
    "hierarchy_child_snomed_code",
    "hierarchy_child_snomed_name",
    "snomed_parent_code",
    "snomed_parent_name",
    "mapping_predicates",
    "evidence_sources",
    "mapping_path",
    "active_in_umls_snomedct_us",
]


def clean(value) -> str:
    return str(value or "").strip()


def split_values(value) -> set[str]:
    return {part.strip() for part in clean(value).split("|") if part.strip()}


def pct(numerator: int, denominator: int) -> str:
    return f"{100 * numerator / denominator:.1f}%" if denominator else "0.0%"


def numeric_key(value: str):
    value = clean(value)
    return (0, int(value)) if value.isdigit() else (1, value)


def load_cprd_coverage(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        rows = {
            clean(row.get("cprd_snomed_code")): row
            for row in csv.DictReader(handle)
            if clean(row.get("cprd_snomed_code"))
        }
    if not rows:
        raise ValueError(f"No CPRD SNOMED CT codes found in {path}")
    return rows


def choose_path(value, target: str) -> str:
    paths = split_values(value)
    matching = [path for path in paths if path.endswith(target)]
    candidates = matching or list(paths)
    return min(candidates, key=lambda path: (path.count(" -> "), len(path), path)) if candidates else ""


def build_direct_pairs(cprd, mondo_labels, exclusions):
    pairs = []
    for code in sorted(cprd, key=numeric_key):
        row = cprd[code]
        if clean(row.get("active_in_umls_snomedct_us")) != "yes":
            continue
        exact = split_values(row.get("exact_mondo_ids"))
        approximate = split_values(row.get("broader_or_related_mondo_ids"))
        for mondo_id in sorted(exact | approximate):
            if is_excluded_mondo_snomed_pair(exclusions, mondo_id, code):
                continue
            is_exact = mondo_id in exact
            path_column = (
                "exact_mondo_mapping_paths"
                if is_exact
                else "broader_or_related_mondo_mapping_paths"
            )
            mapping_path = choose_path(row.get(path_column), mondo_id)
            if not mapping_path:
                raise ValueError(f"Missing CPRD mapping path: SCTID:{code} / {mondo_id}")
            pairs.append(
                {
                    "snomed_code": code,
                    "snomed_name": clean(row.get("cprd_snomed_name")),
                    "mondo_id": mondo_id,
                    "mondo_name": mondo_labels.get(mondo_id, ""),
                    "relationship_label": "exact map" if is_exact else "approximate map",
                    "mapping_scope": "direct",
                    "mapping_basis": "direct CPRD SNOMED-to-MONDO bridge",
                    "hierarchy_child_snomed_code": "",
                    "hierarchy_child_snomed_name": "",
                    "snomed_parent_code": "",
                    "snomed_parent_name": "",
                    "mapping_predicates": "exact" if is_exact else "broader_or_related",
                    "evidence_sources": "CPRD SNOMED mapping coverage",
                    "mapping_path": mapping_path,
                    "active_in_umls_snomedct_us": "yes",
                }
            )
    return pairs


def load_parent_targets(path: Path, cprd_codes, directly_mapped_codes, exclusions):
    targets: dict[str, set[str]] = defaultdict(set)
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            code = clean(row.get("snomed_code"))
            mondo_id = clean(row.get("mapped_mondo_id"))
            if (
                code not in cprd_codes
                or code in directly_mapped_codes
                or clean(row.get("source_set")) not in {"CPRD", "Both"}
                or clean(row.get("mapped_mondo_origin")) != "snomed_parent"
                or not mondo_id
                or is_excluded_mondo_snomed_pair(exclusions, mondo_id, code)
            ):
                continue
            targets[code].add(mondo_id)
    return targets


def cprd_union_for_parent_reconstruction(cprd):
    return {
        code: {
            "name": clean(row.get("cprd_snomed_name")),
            "source_set": "CPRD",
            "MONDO": split_values(row.get("mondo_ids")),
            "HPO": set(),
        }
        for code, row in cprd.items()
    }


def build_parent_pairs(details, cprd, direct_codes, mondo_labels, exclusions):
    pairs = []
    seen = set()
    for detail in details:
        code = clean(detail.get("_source_snomed_code"))
        mondo_id = clean(detail.get("cell_kg_mondo_id"))
        if code in direct_codes:
            raise ValueError(f"Parent fallback reached directly mapped CPRD code: {code}")
        if code not in cprd or is_excluded_mondo_snomed_pair(exclusions, mondo_id, code):
            continue
        if clean(cprd[code].get("active_in_umls_snomedct_us")) != "yes":
            raise ValueError(f"Parent fallback reached inactive CPRD code: {code}")
        key = (code, mondo_id)
        if key in seen:
            continue
        seen.add(key)
        hierarchy_child = clean(detail.get("child_snomed_code"))
        parent_code = clean(detail.get("parent_snomed_code"))
        path = [f"SCTID:{code}"]
        if hierarchy_child and hierarchy_child != code:
            path.append(f"SCTID:{hierarchy_child} (same-CUI equivalent)")
        path.append(f"SCTID:{parent_code} (one is-a parent)")
        path.append(mondo_id)
        pairs.append(
            {
                "snomed_code": code,
                "snomed_name": clean(cprd[code].get("cprd_snomed_name")),
                "mondo_id": mondo_id,
                "mondo_name": clean(detail.get("mondo_string")) or mondo_labels.get(mondo_id, ""),
                "relationship_label": "approximate map",
                "mapping_scope": "one_hop_snomed_parent",
                "mapping_basis": "one-hop SNOMED CT parent fallback",
                "hierarchy_child_snomed_code": hierarchy_child,
                "hierarchy_child_snomed_name": clean(detail.get("child_snomed_string")),
                "snomed_parent_code": parent_code,
                "snomed_parent_name": clean(detail.get("parent_snomed_string")),
                "mapping_predicates": "SNOMED CT is-a (one hop)",
                "evidence_sources": "active SNOMED CT RF2 parent + MONDO/MedGen graph",
                "mapping_path": " -> ".join(path),
                "active_in_umls_snomedct_us": "yes",
            }
        )
    return sorted(pairs, key=lambda row: (numeric_key(row["snomed_code"]), row["mondo_id"]))


def orient_pair(pair):
    snomed_id = f"SCTID:{pair['snomed_code']}"
    return {
        "subject_id": snomed_id,
        "subject_name": pair["snomed_name"],
        "relationship_label": pair["relationship_label"],
        "object_id": pair["mondo_id"],
        "object_name": pair["mondo_name"],
        "direction": "SNOMED CT to MONDO",
        "mapping_scope": pair["mapping_scope"],
        "mapping_basis": pair["mapping_basis"],
        "cprd_snomed_code": pair["snomed_code"],
        "cprd_snomed_name": pair["snomed_name"],
        "hierarchy_child_snomed_code": pair["hierarchy_child_snomed_code"],
        "hierarchy_child_snomed_name": pair["hierarchy_child_snomed_name"],
        "snomed_parent_code": pair["snomed_parent_code"],
        "snomed_parent_name": pair["snomed_parent_name"],
        "mapping_predicates": pair["mapping_predicates"],
        "evidence_sources": pair["evidence_sources"],
        "mapping_path": pair["mapping_path"],
        "active_in_umls_snomedct_us": pair["active_in_umls_snomedct_us"],
    }


def build_metrics(cprd, pairs):
    direct = [row for row in pairs if row["mapping_scope"] == "direct"]
    parent = [row for row in pairs if row["mapping_scope"] == "one_hop_snomed_parent"]
    direct_codes = {row["snomed_code"] for row in direct}
    expanded_codes = {row["snomed_code"] for row in pairs}
    exact_codes = {
        row["snomed_code"] for row in direct if row["relationship_label"] == "exact map"
    }
    total = len(cprd)
    return {
        "cprd_codes": total,
        "active_codes": sum(
            clean(row.get("active_in_umls_snomedct_us")) == "yes"
            for row in cprd.values()
        ),
        "direct_codes": len(direct_codes),
        "direct_percent": pct(len(direct_codes), total),
        "direct_exact_codes": len(exact_codes),
        "direct_approximate_only_codes": len(direct_codes - exact_codes),
        "parent_added_codes": len(expanded_codes - direct_codes),
        "expanded_codes": len(expanded_codes),
        "expanded_percent": pct(len(expanded_codes), total),
        "unique_mondo_ids": len({row["mondo_id"] for row in pairs}),
        "relationship_rows": len(pairs),
        "exact_rows": sum(row["relationship_label"] == "exact map" for row in pairs),
        "approximate_rows": sum(
            row["relationship_label"] == "approximate map" for row in pairs
        ),
        "parent_rows": len(parent),
    }


def write_workbook(path: Path, forward, unmapped, metrics):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.stem}.tmp.xlsx")
    workbook = xlsxwriter.Workbook(
        temporary, {"strings_to_formulas": False, "strings_to_urls": False}
    )
    header = workbook.add_format(
        {"bold": True, "font_color": "#FFFFFF", "bg_color": "#173F5F", "border": 1, "text_wrap": True}
    )
    text = workbook.add_format({"text_wrap": True, "valign": "top"})
    code = workbook.add_format({"num_format": "@", "text_wrap": True, "valign": "top"})
    exact = workbook.add_format({"font_color": "#237A57", "bold": True})
    approximate = workbook.add_format({"font_color": "#946200", "bold": True})

    code_fields = {
        "subject_id", "object_id", "cprd_snomed_code",
        "hierarchy_child_snomed_code", "snomed_parent_code",
    }
    for sheet_name, rows in (("SNOMED to MONDO", forward),):
        sheet = workbook.add_worksheet(sheet_name)
        for column, field in enumerate(OUTPUT_FIELDS):
            sheet.write(0, column, field, header)
        for row_index, row in enumerate(rows, start=1):
            for column, field in enumerate(OUTPUT_FIELDS):
                value = clean(row.get(field))
                cell_format = code if field in code_fields else text
                if field == "relationship_label":
                    cell_format = exact if value == "exact map" else approximate
                sheet.write_string(row_index, column, value, cell_format)
        sheet.freeze_panes(1, 0)
        sheet.autofilter(0, 0, len(rows), len(OUTPUT_FIELDS) - 1)
        widths = [22, 38, 18, 22, 38, 22, 24, 34, 20, 38, 22, 38, 22, 38, 34, 52, 100, 18]
        for column, width in enumerate(widths):
            sheet.set_column(column, column, width)

    missing = workbook.add_worksheet("Unmapped CPRD")
    missing_fields = ["cprd_snomed_code", "cprd_snomed_name", "active_in_umls_snomedct_us"]
    for column, field in enumerate(missing_fields):
        missing.write(0, column, field, header)
    for row_index, row in enumerate(unmapped, start=1):
        for column, field in enumerate(missing_fields):
            missing.write_string(row_index, column, clean(row.get(field)), code if column == 0 else text)
    missing.freeze_panes(1, 0)
    missing.autofilter(0, 0, len(unmapped), len(missing_fields) - 1)
    missing.set_column(0, 0, 22)
    missing.set_column(1, 1, 46)
    missing.set_column(2, 2, 24)

    coverage = workbook.add_worksheet("Coverage")
    coverage.write(0, 0, "Metric", header)
    coverage.write(0, 1, "Value", header)
    coverage_rows = [
        ("Generated", date.today().isoformat()),
        ("CPRD v2 SNOMED CT codes", metrics["cprd_codes"]),
        ("Active in UMLS SNOMEDCT_US", metrics["active_codes"]),
        ("Directly mapped CPRD codes", f'{metrics["direct_codes"]}/{metrics["cprd_codes"]} ({metrics["direct_percent"]})'),
        ("Direct exact-mapped CPRD codes", metrics["direct_exact_codes"]),
        ("Direct approximate-only CPRD codes", metrics["direct_approximate_only_codes"]),
        ("Codes added by one SNOMED parent", metrics["parent_added_codes"]),
        ("Mapped after one SNOMED parent", f'{metrics["expanded_codes"]}/{metrics["cprd_codes"]} ({metrics["expanded_percent"]})'),
        ("Unique MONDO IDs", metrics["unique_mondo_ids"]),
        ("SNOMED-to-MONDO relationship rows", metrics["relationship_rows"]),
        ("Exact relationship rows", metrics["exact_rows"]),
        ("Approximate relationship rows", metrics["approximate_rows"]),
    ]
    for row_index, (label, value) in enumerate(coverage_rows, start=1):
        coverage.write_string(row_index, 0, str(label), text)
        coverage.write_string(row_index, 1, str(value), text)
    coverage.set_column(0, 0, 42)
    coverage.set_column(1, 1, 28)

    workbook.close()
    temporary.replace(path)


def html_mapping_table(rows, table_id: str):
    body = []
    for row in rows:
        relationship_class = "exact" if row["relationship_label"] == "exact map" else "approximate"
        body.append(
            "<tr>"
            f'<td><code>{escape(row["subject_id"])}</code><br>{escape(row["subject_name"])}</td>'
            f'<td class="{relationship_class}">{escape(row["relationship_label"])}</td>'
            f'<td><code>{escape(row["object_id"])}</code><br>{escape(row["object_name"])}</td>'
            f'<td>{escape(row["mapping_scope"])}</td>'
            f'<td>{escape(row["snomed_parent_code"])}</td>'
            f'<td>{escape(row["snomed_parent_name"])}</td>'
            f'<td>{escape(row["mapping_path"])}</td>'
            "</tr>"
        )
    return f"""<div class="filter"><input data-table="{table_id}" type="search" placeholder="Filter codes, names, or paths…"><span data-count="{table_id}">{len(rows):,} rows</span></div>
<div class="table-wrap"><table id="{table_id}"><thead><tr><th>Subject</th><th>Relationship</th><th>Object</th><th>Scope</th><th>SNOMED parent</th><th>Parent name</th><th>Mapping path</th></tr></thead><tbody>{''.join(body)}</tbody></table></div>"""


def write_html(path: Path, forward, unmapped, metrics):
    unmapped_rows = "".join(
        f'<tr><td><code>{escape(row["cprd_snomed_code"])}</code></td><td>{escape(row["cprd_snomed_name"])}</td><td>{escape(row["active_in_umls_snomedct_us"])}</td></tr>'
        for row in unmapped
    )
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CPRD v2 SNOMED CT to MONDO mappings</title>
<style>
:root{{--ink:#132331;--muted:#5d6a76;--navy:#173f5f;--line:#d9e1e7;--wash:#f4f7f9;--green:#237a57;--amber:#946200}}*{{box-sizing:border-box}}
body{{margin:0;background:var(--wash);color:var(--ink);font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}}header,main{{width:min(1500px,calc(100% - 32px));margin:auto}}header{{padding:42px 0 24px}}h1{{margin:0;font-size:clamp(28px,4vw,44px)}}.subtitle{{color:var(--muted)}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:14px;margin-bottom:22px}}.card,section{{background:#fff;border:1px solid var(--line);border-radius:12px;box-shadow:0 4px 14px rgba(19,35,49,.05)}}.card{{padding:18px}}.value{{font-size:30px;font-weight:800;color:var(--navy)}}.label{{color:var(--muted)}}section{{margin-bottom:22px;overflow:hidden}}section h2{{margin:0;padding:18px 20px 5px}}section>p{{padding:0 20px 12px;color:var(--muted)}}.filter{{display:flex;align-items:center;gap:12px;padding:0 20px 16px}}input{{width:min(520px,100%);padding:9px 11px;border:1px solid #aebbc5;border-radius:7px;font:inherit}}.table-wrap{{overflow:auto;max-height:68vh;border-top:1px solid var(--line)}}table{{width:100%;border-collapse:collapse}}th,td{{padding:9px 11px;border-bottom:1px solid #e7ecef;text-align:left;vertical-align:top}}thead th{{position:sticky;top:0;background:var(--navy);color:#fff;white-space:nowrap}}tbody tr:nth-child(even){{background:#f8fafb}}td{{min-width:130px;overflow-wrap:anywhere}}td.exact{{color:var(--green);font-weight:750}}td.approximate{{color:var(--amber);font-weight:750}}code{{font-size:12px}}.methods th{{width:220px;color:var(--navy);background:#f4f7f9}}footer{{padding:0 0 34px;color:var(--muted)}}
</style></head><body><header><h1>CPRD v2 SNOMED CT → MONDO mappings</h1><p class="subtitle">CPRD AdverseEvents_v2 only · generated {date.today().isoformat()} · exact and approximate relationships with one-hop SNOMED-parent fallback</p></header><main>
<div class="cards"><div class="card"><div class="value">{metrics['cprd_codes']:,}</div><div class="label">CPRD v2 SNOMED codes</div></div><div class="card"><div class="value">{metrics['direct_codes']:,} ({metrics['direct_percent']})</div><div class="label">directly mapped</div></div><div class="card"><div class="value">+{metrics['parent_added_codes']:,}</div><div class="label">added by one SNOMED parent</div></div><div class="card"><div class="value">{metrics['expanded_codes']:,} ({metrics['expanded_percent']})</div><div class="label">mapped after parent fallback</div></div><div class="card"><div class="value">{metrics['exact_rows']:,} / {metrics['approximate_rows']:,}</div><div class="label">exact / approximate rows</div></div></div>
<section><h2>CPRD SNOMED CT → MONDO</h2><p>Direct mapping first; an unmapped CPRD code may use one active immediate SNOMED CT parent.</p>{html_mapping_table(forward, 'forward')}</section>
<section><h2>Unmapped CPRD codes</h2><p>{len(unmapped):,} CPRD codes remain without a direct or one-parent MONDO relationship.</p><div class="table-wrap"><table><thead><tr><th>CPRD SNOMED code</th><th>Name</th><th>Active in UMLS</th></tr></thead><tbody>{unmapped_rows}</tbody></table></div></section>
<footer>Generated by export_cprd_v2_snomed_to_mondo.py.</footer></main>
<script>document.querySelectorAll('input[data-table]').forEach(input=>{{const id=input.dataset.table,rows=[...document.querySelectorAll(`#${{id}} tbody tr`)],counter=document.querySelector(`[data-count="${{id}}"]`);input.addEventListener('input',()=>{{const q=input.value.trim().toLowerCase();let n=0;rows.forEach(row=>{{const show=!q||row.textContent.toLowerCase().includes(q);row.hidden=!show;if(show)n++;}});counter.textContent=n.toLocaleString()+' rows';}});}});</script></body></html>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(document, encoding="utf-8")
    temporary.replace(path)


def export(args):
    required = [
        args.cprd_coverage,
        args.parent_review,
        args.mrconso_cache,
        args.snomed_snapshot_root,
        args.medgen,
        args.mondo_mappings_dir,
        args.mondo_obo,
        args.hpo_obo,
        args.mapping_exclusions,
    ]
    missing = [str(path) for path in required if not Path(path).exists()]
    if missing:
        raise FileNotFoundError("Missing CPRD mapping inputs: " + ", ".join(missing))

    cprd = load_cprd_coverage(args.cprd_coverage)
    mondo_labels, _parents, _depths = load_mondo_hierarchy(args.mondo_obo)
    exclusions = load_mondo_snomed_exclusions(args.mapping_exclusions)
    direct = build_direct_pairs(cprd, mondo_labels, exclusions)
    direct_codes = {row["snomed_code"] for row in direct}
    parent_targets = load_parent_targets(
        args.parent_review, set(cprd), direct_codes, exclusions
    )
    details, _relationship_path = build_mapping_rows(
        args,
        cprd_union_for_parent_reconstruction(cprd),
        parent_targets,
        mondo_labels,
    )
    parent = build_parent_pairs(
        details, cprd, direct_codes, mondo_labels, exclusions
    )
    pairs = sorted(
        direct + parent,
        key=lambda row: (numeric_key(row["snomed_code"]), row["mondo_id"], row["mapping_scope"]),
    )
    forward = [orient_pair(pair) for pair in pairs]
    mapped_codes = {row["snomed_code"] for row in pairs}
    unmapped = [
        {
            "cprd_snomed_code": code,
            "cprd_snomed_name": clean(cprd[code].get("cprd_snomed_name")),
            "active_in_umls_snomedct_us": clean(cprd[code].get("active_in_umls_snomedct_us")),
        }
        for code in sorted(set(cprd) - mapped_codes, key=numeric_key)
    ]
    metrics = build_metrics(cprd, pairs)
    if metrics["parent_added_codes"] != len(parent_targets):
        raise ValueError(
            "Not every CPRD parent-fallback source was reconstructed: "
            f'{metrics["parent_added_codes"]} vs {len(parent_targets)}'
        )
    write_workbook(args.output_xlsx, forward, unmapped, metrics)
    write_html(args.output_html, forward, unmapped, metrics)
    return forward, unmapped, metrics


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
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
    parser.add_argument("--mondo-obo", type=Path, default=REPO_ROOT / "outputs/cache/mondo.obo")
    parser.add_argument("--hpo-obo", type=Path, default=REPO_ROOT / "outputs/cache/hp.obo")
    parser.add_argument(
        "--mapping-exclusions",
        type=Path,
        default=Path(DEFAULT_MONDO_SNOMED_EXCLUSIONS),
    )
    parser.add_argument("--output-xlsx", type=Path, default=DEFAULT_XLSX)
    parser.add_argument("--output-html", type=Path, default=DEFAULT_HTML)
    return parser.parse_args()


def main():
    args = parse_args()
    forward, unmapped, metrics = export(args)
    print(f"Wrote {args.output_xlsx}: {len(forward)} SNOMED-to-MONDO rows")
    print(f"Wrote {args.output_html}")
    print(
        f'CPRD direct: {metrics["direct_codes"]}/{metrics["cprd_codes"]} '
        f'({metrics["direct_percent"]}); with one SNOMED parent: '
        f'{metrics["expanded_codes"]}/{metrics["cprd_codes"]} '
        f'({metrics["expanded_percent"]}); unmapped: {len(unmapped)}'
    )


if __name__ == "__main__":
    main()
