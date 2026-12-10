#!/usr/bin/env python3
"""Build a MedDRA bridge provenance report from the MONDO MedDRA bridge CSVs."""

from __future__ import annotations

import argparse
import csv
import html
from collections import defaultdict
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


def repo_path(*parts: str) -> Path:
    return REPO_ROOT.joinpath(*parts)


def rel(path: Path) -> str:
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def format_int(value) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "0"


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


def load_metrics(counts_csv: Path) -> dict[str, str]:
    metrics = {}
    with counts_csv.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        for row in reader:
            if not row:
                break
            if len(row) < 2:
                continue
            if row[0] == "metric":
                continue
            metrics[row[0]] = row[1]
    return metrics


def load_summary(summary_csv: Path):
    rows = []
    with summary_csv.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows.extend(reader)
    return rows


def load_path_preview(paths_csv: Path, max_preview: int):
    path_counts = defaultdict(int)
    previews = defaultdict(list)
    with paths_csv.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            code = (row.get("meddra_code") or "").strip()
            if not code:
                continue
            path_counts[code] += 1
            if len(previews[code]) >= max_preview:
                continue
            previews[code].append(
                {
                    "path_kind": (row.get("path_kind") or "").strip(),
                    "path_description": (row.get("path_description") or "").strip(),
                    "predicate_label": (row.get("predicate_label") or "").strip(),
                    "source_id": (row.get("source_id") or "").strip(),
                    "source_prefix": (row.get("source_prefix") or "").strip(),
                    "source_sabs": (row.get("source_sabs") or "").strip(),
                    "source_match_fields": (row.get("source_match_fields") or "").strip(),
                    "mapping_file": (row.get("mapping_file") or "").strip(),
                    "faers_present": (row.get("faers_present") or "").strip(),
                    "faers_all_sources_rows": (row.get("faers_all_sources_rows") or "").strip(),
                    "faers_source_pair_rows": (row.get("faers_source_pair_rows") or "").strip(),
                    "faers_case_count_sum": (row.get("faers_case_count_sum") or "").strip(),
                }
            )
    return path_counts, previews


def render_metrics(metrics: dict[str, str]) -> str:
    cards = []
    for key in [
        "all_report_meddra_ids",
        "direct_mondo_meddra_ids",
        "indirect_umls_source_bridge_meddra_ids",
        "direct_or_indirect_meddra_ids",
        "faers_unique_meddra_ids",
        "faers_direct_mondo_meddra_ids",
        "faers_indirect_umls_source_bridge_meddra_ids",
        "faers_direct_or_indirect_meddra_ids",
    ]:
        cards.append(
            f"<div class='metric'><span>{html.escape(key.replace('_', ' '))}</span>"
            f"<strong>{html.escape(metrics.get(key, '0'))}</strong></div>"
        )
    return "".join(cards)


def render_preview_table(rows):
    if not rows:
        return "<p><em>No path preview available.</em></p>"
    headers = [
        "path_kind",
        "path_description",
        "predicate",
        "source_id",
        "source_prefix",
        "source_sabs",
        "source_match_fields",
        "mapping_file",
        "faers_present",
        "faers_all_sources_rows",
        "faers_source_pair_rows",
        "faers_case_count_sum",
    ]
    table_rows = []
    for row in rows:
        table_rows.append(
            [
                html.escape(row["path_kind"]),
                html.escape(row["path_description"]),
                html.escape(row["predicate_label"]),
                f"<code>{html.escape(row['source_id'])}</code>",
                html.escape(row["source_prefix"]),
                html.escape(row["source_sabs"]),
                html.escape(row["source_match_fields"]),
                f"<code>{html.escape(row['mapping_file'])}</code>",
                html.escape(row["faers_present"]),
                html.escape(format_int(row["faers_all_sources_rows"])),
                html.escape(format_int(row["faers_source_pair_rows"])),
                html.escape(format_int(row["faers_case_count_sum"])),
            ]
        )
    return html_table(headers, table_rows)


def render_code_section(row: dict[str, str], preview_rows: list[dict[str, str]], total_paths: int, max_preview: int) -> str:
    code = (row.get("meddra_code") or "").strip()
    name = (row.get("meddra_preferred_name") or "").strip()
    path_count = int(row.get("path_count") or 0)
    shown = len(preview_rows)
    truncated = path_count > shown
    summary_bits = [
        f"<code>{html.escape(code)}</code>",
        html.escape(name),
        f"{format_int(path_count)} paths",
        f"{format_int(row.get('direct_path_count') or 0)} direct",
        f"{format_int(row.get('indirect_path_count') or 0)} indirect",
    ]
    if row.get("predicate_combination"):
        summary_bits.append(html.escape(row["predicate_combination"]))
    if row.get("source_prefixes"):
        summary_bits.append(html.escape(row["source_prefixes"]))
    summary = " | ".join(summary_bits)
    body = [
        "<details>",
        f"<summary>{summary}</summary>",
        "<div class='code-block'>",
        "<p>",
        f"<strong>MedDRA code:</strong> <code>{html.escape(code)}</code><br>",
        f"<strong>Preferred name:</strong> {html.escape(name)}<br>",
        f"<strong>Path count:</strong> {format_int(path_count)}<br>",
        f"<strong>Direct paths:</strong> {format_int(row.get('direct_path_count') or 0)}<br>",
        f"<strong>Indirect paths:</strong> {format_int(row.get('indirect_path_count') or 0)}<br>",
        f"<strong>Predicate combination:</strong> {html.escape(row.get('predicate_combination') or '')}<br>",
        f"<strong>MONDO IDs:</strong> {html.escape(row.get('mondo_ids') or '')}<br>",
        f"<strong>MONDO names:</strong> {html.escape(row.get('mondo_names') or '')}<br>",
        f"<strong>Source prefixes:</strong> {html.escape(row.get('source_prefixes') or '')}<br>",
        f"<strong>Source IDs:</strong> {html.escape(row.get('source_ids') or '')}<br>",
        f"<strong>Source SABS:</strong> {html.escape(row.get('source_sabs') or '')}<br>",
        f"<strong>Mapping files:</strong> {html.escape(row.get('mapping_files') or '')}<br>",
        f"<strong>FAERS present:</strong> {html.escape(row.get('faers_present') or '')}<br>",
        f"<strong>FAERS all-source rows:</strong> {html.escape(row.get('faers_all_sources_rows') or '')}<br>",
        f"<strong>FAERS source-pair rows:</strong> {html.escape(row.get('faers_source_pair_rows') or '')}<br>",
        f"<strong>FAERS case count sum:</strong> {html.escape(row.get('faers_case_count_sum') or '')}",
        "</p>",
        f"<p class='note'>Showing {format_int(shown)} of {format_int(total_paths)} path rows. "
        "The full row-level provenance remains in the linked paths CSV.</p>",
        render_preview_table(preview_rows),
    ]
    if truncated:
        body.append(
            f"<p class='note'>Preview truncated to the first {max_preview} path rows. "
            "Use the full paths CSV for the complete row-level provenance.</p>"
        )
    body.extend(["</div>", "</details>"])
    return "\n".join(body)


def write_html_report(
    output: Path,
    summary_rows: list[dict[str, str]],
    path_counts: dict[str, int],
    previews: dict[str, list[dict[str, str]]],
    metrics: dict[str, str],
    summary_csv: Path,
    paths_csv: Path,
    counts_csv: Path,
    max_preview: int,
) -> None:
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
    sections = []
    for row in summary_rows:
        code = (row.get("meddra_code") or "").strip()
        sections.append(
            render_code_section(
                row,
                previews.get(code, []),
                path_counts.get(code, int(row.get("path_count") or 0)),
                max_preview,
            )
        )

    content = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>MONDO MedDRA Provenance Report</title>
  <style>{css}</style>
</head>
<body>
  <h1>MONDO MedDRA Provenance Report</h1>
  <p class="note">Separate provenance view for MedDRA maps and their path evidence. The summary table below is code-level; the row-level path CSV remains the authoritative source for every individual path.</p>
  <p>
    Summary CSV: <code>{html.escape(rel(summary_csv))}</code><br>
    Paths CSV: <code>{html.escape(rel(paths_csv))}</code><br>
    Counts CSV: <code>{html.escape(rel(counts_csv))}</code>
  </p>
  <div class="grid">{render_metrics(metrics)}</div>
  <h2>Per-Code Provenance</h2>
  <p class="note">Each section shows the MedDRA code, aggregate path provenance, and a preview of up to {max_preview} path rows. If a code has more path rows than the preview, the full row-level detail remains in the linked CSV.</p>
  {''.join(sections)}
</body>
</html>
"""
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(content, encoding="utf-8")


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--summary-csv",
        type=Path,
        default=repo_path("outputs", "reports", "mondo_meddra_umls_xref_bridge_meddra_summary.csv"),
    )
    parser.add_argument(
        "--paths-csv",
        type=Path,
        default=repo_path("outputs", "reports", "mondo_meddra_umls_xref_bridge_paths.csv"),
    )
    parser.add_argument(
        "--counts-csv",
        type=Path,
        default=repo_path("outputs", "reports", "mondo_meddra_umls_xref_bridge_counts.csv"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=repo_path("outputs", "reports", "mondo_meddra_umls_xref_bridge_provenance_report.html"),
    )
    parser.add_argument(
        "--max-paths-preview",
        type=int,
        default=5,
        help="Maximum number of path rows to preview per MedDRA code.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    summary_rows = load_summary(args.summary_csv)
    path_counts, previews = load_path_preview(args.paths_csv, args.max_paths_preview)
    metrics = load_metrics(args.counts_csv)
    write_html_report(
        args.output,
        summary_rows,
        path_counts,
        previews,
        metrics,
        args.summary_csv,
        args.paths_csv,
        args.counts_csv,
        args.max_paths_preview,
    )
    print(f"Wrote {args.output}.")


if __name__ == "__main__":
    main()
