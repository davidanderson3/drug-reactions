#!/usr/bin/env python3

import argparse
import csv
import html
from pathlib import Path

DEFAULT_TITLE = "FAERS GLP-1 MedDRA Unmatched With Suggestions"
GLP1_UNMATCHED_TOP5_CSV_NAMES = {
    "glp1_target_faers_csv_compare_unmatched_top5.csv",
    "faers_glp1_report_unmatched_top5.csv",
    "faers_glp1_meddra_unmatched_with_suggestions.csv",
}
GLP1_UNMATCHED_SUGGESTIONS_HTML = "faers_glp1_meddra_unmatched_with_suggestions.html"


def default_output_path(in_path):
    if in_path.name in GLP1_UNMATCHED_TOP5_CSV_NAMES:
        return in_path.with_name(GLP1_UNMATCHED_SUGGESTIONS_HTML)
    return in_path.with_suffix(".html")


def parse_args():
    parser = argparse.ArgumentParser(
        description="Render unmatched SNOMED candidate suggestions CSV as an HTML report."
    )
    parser.add_argument("--in", dest="in_path", required=True, help="Input CSV path.")
    parser.add_argument(
        "--out",
        dest="out_path",
        help=(
            "Output HTML path. Defaults to a sibling HTML file; for the GLP-1 unmatched CSV "
            f"it defaults to {GLP1_UNMATCHED_SUGGESTIONS_HTML}."
        ),
    )
    parser.add_argument(
        "--title",
        default=DEFAULT_TITLE,
        help="HTML report title.",
    )
    return parser.parse_args()


def escape(value):
    return html.escape(str(value or ""), quote=True)


def snomed_umls_url(code):
    normalized = (str(code or "")).strip()
    if not normalized:
        return ""
    return f"https://uts.nlm.nih.gov/uts/umls/vocabulary/SNOMEDCT_US/{escape(normalized)}"


def candidate_rows(row):
    rows = []
    for index in range(1, 6):
        code = (row.get(f"candidate_{index}_code") or "").strip()
        name = (row.get(f"candidate_{index}_name") or "").strip()
        if not code and not name:
            continue
        rows.append((index, code, name))
    return rows


def render_candidate_table(row):
    rows = candidate_rows(row)
    if not rows:
        return "<div class=\"empty\">No candidates</div>"
    items = []
    for _, code, name in rows:
        url = snomed_umls_url(code)
        if url:
            label = f"<a href=\"{url}\">{escape(name)}</a> (<code>{escape(code)}</code>)"
        else:
            label = escape(name)
        items.append(f"<div class=\"candidate-name\">{label}</div>")
    return "\n".join(items)


def main():
    args = parse_args()
    in_path = Path(args.in_path)
    out_path = Path(args.out_path) if args.out_path else default_output_path(in_path)

    with in_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)

    page = [
        "<!DOCTYPE html>",
        "<html lang=\"en\">",
        "<head>",
        "<meta charset=\"utf-8\">",
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
        f"<title>{escape(args.title)}</title>",
        "<style>",
        "body { font-family: Georgia, 'Times New Roman', serif; margin: 28px auto; max-width: 1600px; padding: 0 18px 40px; color: #1f1f1f; background: linear-gradient(180deg, #f7f4ec 0%, #ffffff 220px); }",
        "h1 { font-family: 'Avenir Next Condensed', 'Arial Narrow', sans-serif; letter-spacing: 0.02em; margin-bottom: 0.2rem; }",
        ".summary { color: #5a554c; margin: 0 0 1rem; }",
        ".report-table { width: 100%; border-collapse: collapse; background: rgba(255, 255, 255, 0.95); font-size: 0.95rem; }",
        ".report-table th, .report-table td { text-align: left; vertical-align: top; padding: 0.65rem 0.75rem; border-bottom: 1px solid #ddd4c0; }",
        ".report-table thead th { background: #ece2cf; position: sticky; top: 0; z-index: 1; }",
        ".report-table th + th, .report-table td + td { border-left: 1px solid rgba(221, 212, 192, 0.7); }",
        ".effect-cell { min-width: 240px; }",
        ".reason-cell { min-width: 190px; }",
        ".candidate-cell { min-width: 380px; }",
        ".meddra-id { display: block; color: #6e685f; font-size: 0.85rem; margin-top: 0.15rem; }",
        ".candidate-name + .candidate-name { margin-top: 0.35rem; padding-top: 0.35rem; border-top: 1px solid #e8dfcc; }",
        ".empty { color: #857d72; font-style: italic; }",
        "</style>",
        "</head>",
        "<body>",
        f"<h1>{escape(args.title)}</h1>",
        f"<p class=\"summary\"><strong>Total unmatched:</strong> {len(rows)}</p>",
        "<table class=\"report-table\">",
        "<thead><tr><th>Effect</th><th>Likely reason no match</th><th>Top SNOMED candidates</th></tr></thead>",
        "<tbody>",
    ]

    for row in rows:
        effect_name = row.get("effect_name", "")
        effect_id = row.get("effect_meddra_id", "")
        page.append(
            "<tr>"
            f"<td class=\"effect-cell\">{escape(effect_name)}"
            f"<span class=\"meddra-id\">MedDRA: <code>{escape(effect_id)}</code></span></td>"
            f"<td class=\"reason-cell\">{escape(row.get('likely_reason_no_match', ''))}</td>"
            f"<td class=\"candidate-cell\">{render_candidate_table(row)}</td>"
            "</tr>"
        )

    page.extend(["</tbody>", "</table>", "</body>", "</html>"])

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(page), encoding="utf-8")
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
