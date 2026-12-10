#!/usr/bin/env python3
"""Export the compact SNOMED CT, MONDO, HPO mapping workbook."""

from __future__ import annotations

import argparse
import html
from collections import defaultdict
from pathlib import Path

from _paths import repo_path


DEFAULT_INPUT = repo_path(
    "outputs", "reports", "clinical_findings_snomed_hpo_mondo.xlsx"
)
DEFAULT_OUTPUT = repo_path(
    "outputs", "reports", "clinical_findings_snomed_mondo_hpo_simple.xlsx"
)
DEFAULT_HTML = repo_path(
    "outputs", "reports", "clinical_findings_snomed_mondo_hpo_simple.html"
)

OUTPUT_HEADERS = [
    "SNOMED code",
    "SNOMED name",
    "Found in UMLS",
    "MONDO code",
    "MONDO name",
    "HPO code",
    "HPO name",
]


def clean(value) -> str:
    return " ".join(str(value or "").strip().split())


def split_ids(value) -> set[str]:
    return {part.strip() for part in clean(value).split(" | ") if part.strip()}


def header_index(worksheet) -> dict[str, int]:
    headers = [cell.value for cell in next(worksheet.iter_rows(min_row=1, max_row=1))]
    return {clean(value): index for index, value in enumerate(headers)}


def require_headers(index, required, sheet_name):
    missing = [header for header in required if header not in index]
    if missing:
        raise ValueError(f"Missing columns in {sheet_name}: {', '.join(missing)}")


def read_compact_rows(path: Path):
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("openpyxl is required to read the mapping workbook") from exc

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        if "Mappings" not in workbook.sheetnames or "Evidence" not in workbook.sheetnames:
            raise ValueError(f"Expected Mappings and Evidence sheets in {path}")

        evidence_sheet = workbook["Evidence"]
        evidence_index = header_index(evidence_sheet)
        require_headers(
            evidence_index,
            [
                "SNOMED CT code",
                "Target vocabulary",
                "Target ID",
                "Target name",
                "Selected for mapping",
            ],
            "Evidence",
        )
        targets = defaultdict(lambda: defaultdict(dict))
        for values in evidence_sheet.iter_rows(min_row=2, values_only=True):
            if clean(values[evidence_index["Selected for mapping"]]) != "Yes":
                continue
            code = clean(values[evidence_index["SNOMED CT code"]])
            vocabulary = clean(values[evidence_index["Target vocabulary"]])
            target_id = clean(values[evidence_index["Target ID"]])
            target_name = clean(values[evidence_index["Target name"]])
            if not code or vocabulary not in {"MONDO", "HPO"} or not target_id:
                continue
            existing = targets[code][vocabulary].get(target_id)
            if existing and target_name and existing != target_name:
                raise ValueError(
                    f"Conflicting {vocabulary} names for {code} -> {target_id}: "
                    f"{existing!r} versus {target_name!r}"
                )
            targets[code][vocabulary][target_id] = existing or target_name or target_id

        mapping_sheet = workbook["Mappings"]
        mapping_index = header_index(mapping_sheet)
        require_headers(
            mapping_index,
            [
                "SNOMED CT code",
                "Input SNOMED name",
                "UMLS SNOMEDCT_US status",
                "MONDO IDs",
                "HPO IDs",
            ],
            "Mappings",
        )

        rows = []
        seen_codes = set()
        for values in mapping_sheet.iter_rows(min_row=2, values_only=True):
            code = clean(values[mapping_index["SNOMED CT code"]])
            if not code:
                continue
            if code in seen_codes:
                raise ValueError(f"Duplicate SNOMED CT code in Mappings: {code}")
            seen_codes.add(code)
            status = clean(values[mapping_index["UMLS SNOMEDCT_US status"]])
            mondo = targets[code]["MONDO"]
            hpo = targets[code]["HPO"]

            expected_mondo = split_ids(values[mapping_index["MONDO IDs"]])
            expected_hpo = split_ids(values[mapping_index["HPO IDs"]])
            if set(mondo) != expected_mondo:
                raise ValueError(f"MONDO evidence mismatch for SNOMED CT {code}")
            if set(hpo) != expected_hpo:
                raise ValueError(f"HPO evidence mismatch for SNOMED CT {code}")

            mondo_ids = sorted(mondo)
            hpo_ids = sorted(hpo)
            rows.append(
                [
                    code,
                    clean(values[mapping_index["Input SNOMED name"]]),
                    (
                        "No"
                        if status == "not found"
                        else "Yes — suppressed only"
                        if status == "suppressed only"
                        else "Yes — unsuppressed"
                    ),
                    " | ".join(mondo_ids),
                    " | ".join(mondo[target_id] for target_id in mondo_ids),
                    " | ".join(hpo_ids),
                    " | ".join(hpo[target_id] for target_id in hpo_ids),
                ]
            )
    finally:
        workbook.close()

    if not rows:
        raise ValueError(f"No mapping rows found in {path}")
    return rows


def write_compact_workbook(path: Path, rows):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("openpyxl is required to write the compact workbook") from exc

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Mappings"
    worksheet.append(OUTPUT_HEADERS)
    for row in rows:
        worksheet.append(row)

    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(color="FFFFFF", bold=True)
    for cell in worksheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="top")

    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = f"A1:G{worksheet.max_row}"
    widths = {"A": 22, "B": 48, "C": 18, "D": 32, "E": 60, "F": 32, "G": 60}
    for column, width in widths.items():
        worksheet.column_dimensions[column].width = width
    for row in worksheet.iter_rows(min_row=2):
        row[0].number_format = "@"
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        row[2].fill = {
            "Yes — unsuppressed": PatternFill("solid", fgColor="E7F4EC"),
            "Yes — suppressed only": PatternFill("solid", fgColor="FFF4D8"),
            "No": PatternFill("solid", fgColor="FAEAEA"),
        }.get(row[2].value, PatternFill(fill_type=None))

    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)


def target_links(codes_value: str, names_value: str) -> str:
    codes = [part.strip() for part in clean(codes_value).split(" | ") if part.strip()]
    names = [part.strip() for part in clean(names_value).split(" | ") if part.strip()]
    rendered = []
    for index, code in enumerate(codes):
        name = names[index] if index < len(names) else ""
        url = f"https://purl.obolibrary.org/obo/{code.replace(':', '_')}"
        label = f"{code}: {name}".rstrip(": ")
        rendered.append(
            f'<a href="{html.escape(url)}" target="_blank" rel="noopener">'
            f"{html.escape(label)}</a>"
        )
    return "<br>".join(rendered) or '<span class="muted">—</span>'


def write_compact_html(path: Path, rows):
    total = len(rows)
    found = sum(row[2] != "No" for row in rows)
    suppressed = sum(row[2] == "Yes — suppressed only" for row in rows)
    mondo = sum(bool(row[3]) for row in rows)
    hpo = sum(bool(row[5]) for row in rows)
    both = sum(bool(row[3]) and bool(row[5]) for row in rows)
    cards = "".join(
        f'<div class="card"><span>{html.escape(label)}</span><strong>{value:,}</strong>'
        f'<small>{value / total * 100:.1f}% of all SNOMED codes</small></div>'
        for label, value in (
            ("SNOMED codes", total),
            ("Found in UMLS", found),
            ("Suppressed-only in UMLS", suppressed),
            ("Maps to MONDO", mondo),
            ("Maps to HPO", hpo),
            ("Maps to both", both),
        )
    )

    body_rows = []
    for snomed_code, snomed_name, found_umls, mondo_code, mondo_name, hpo_code, hpo_name in rows:
        search = " ".join(
            (
                snomed_code,
                snomed_name,
                mondo_code,
                mondo_name,
                hpo_code,
                hpo_name,
            )
        ).casefold()
        snomed_url = f"http://snomed.info/id/{snomed_code}"
        umls_class = {
            "Yes — unsuppressed": "umls-unsuppressed",
            "Yes — suppressed only": "umls-suppressed",
            "No": "umls-no",
        }.get(found_umls, "")
        body_rows.append(
            f'<tr data-umls="{html.escape(found_umls)}" '
            f'data-mondo="{"Yes" if mondo_code else "No"}" '
            f'data-hpo="{"Yes" if hpo_code else "No"}" '
            f'data-search="{html.escape(search)}">'
            f'<td><a href="{html.escape(snomed_url)}" target="_blank" rel="noopener">{html.escape(snomed_code)}</a></td>'
            f"<td>{html.escape(snomed_name)}</td>"
            f'<td><span class="pill {umls_class}">{html.escape(found_umls)}</span></td>'
            f"<td>{target_links(mondo_code, mondo_name)}</td>"
            f"<td>{target_links(hpo_code, hpo_name)}</td>"
            "</tr>"
        )

    document = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SNOMED CT to MONDO and HPO</title>
<style>
:root{{--ink:#17202a;--muted:#5f6b76;--blue:#164e72;--blue2:#0f6b8f;--line:#d8e0e7;--paper:#fff;--wash:#f4f7f9;--green:#1d6b45;--red:#9b2c2c}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--wash);color:var(--ink);font:14px/1.45 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
header{{background:linear-gradient(125deg,var(--blue),var(--blue2));color:#fff;padding:30px max(20px,calc((100vw - 1400px)/2))}}h1{{margin:0 0 8px;font-size:29px}}header p{{margin:4px 0;color:#e6f2f7}}
main{{max-width:1400px;margin:auto;padding:22px}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:12px;margin-bottom:18px}}
.card,.note{{background:#fff;border:1px solid var(--line);border-radius:9px;padding:14px}}.card span,.card small{{display:block;color:var(--muted)}}.card strong{{display:block;font-size:25px;color:var(--blue)}}
.controls{{position:sticky;top:0;z-index:4;display:flex;gap:9px;flex-wrap:wrap;background:rgba(244,247,249,.96);padding:12px 0}}input,select{{border:1px solid #aebdca;border-radius:7px;padding:9px 11px;background:#fff;min-width:170px}}input{{flex:1;min-width:280px}}
.table-wrap{{overflow:auto;border:1px solid var(--line);border-radius:9px;background:#fff;max-height:76vh}}table{{border-collapse:collapse;width:100%}}th,td{{border-bottom:1px solid var(--line);padding:9px 10px;text-align:left;vertical-align:top}}thead th{{position:sticky;top:0;background:#eaf1f5;color:#123d55;z-index:2;white-space:nowrap}}tbody tr:hover{{background:#f7fbfd}}td:nth-child(2){{min-width:300px}}td:nth-child(4),td:nth-child(5){{min-width:310px}}
a{{color:#075d88;text-decoration:none}}a:hover{{text-decoration:underline}}.muted{{color:var(--muted)}}.pill{{display:inline-block;border-radius:999px;padding:2px 9px;font-size:12px;font-weight:700}}.umls-unsuppressed{{color:var(--green);background:#e7f4ec}}.umls-suppressed{{color:#8a5a00;background:#fff4d8}}.umls-no{{color:var(--red);background:#faeaea}}.hidden{{display:none}}
</style>
</head>
<body>
<header><h1>SNOMED CT → MONDO and HPO</h1></header>
<main>
<section class="cards">{cards}</section>
<p class="note"><strong>Percentage denominator:</strong> all {total:,} input SNOMED codes. UMLS status distinguishes unsuppressed SNOMEDCT_US atoms, suppressed-only atoms, and codes not found in SNOMEDCT_US. Direct evidence is preferred; exact active-ontology label or EXACT-synonym fallback may be used for absent or suppressed codes. See <code>clinical_findings_snomed_hpo_mondo.html</code> for detailed evidence and review flags.</p>
<div class="controls">
<input id="search" type="search" placeholder="Search SNOMED, MONDO, HPO, or names">
<select id="umls"><option value="">All UMLS statuses</option><option>Yes — unsuppressed</option><option>Yes — suppressed only</option><option>No</option></select>
<select id="mondo"><option value="">All MONDO statuses</option><option>Yes</option><option>No</option></select>
<select id="hpo"><option value="">All HPO statuses</option><option>Yes</option><option>No</option></select>
<span id="visible" class="note" style="padding:8px 12px">{total:,} rows</span>
</div>
<div class="table-wrap"><table><thead><tr><th>SNOMED code</th><th>SNOMED name</th><th>Found in UMLS</th><th>MONDO code and name</th><th>HPO code and name</th></tr></thead><tbody id="rows">{''.join(body_rows)}</tbody></table></div>
</main>
<script>
const q=document.getElementById('search'),u=document.getElementById('umls'),m=document.getElementById('mondo'),h=document.getElementById('hpo'),rows=[...document.querySelectorAll('#rows tr')],visible=document.getElementById('visible');
function apply(){{const text=q.value.trim().toLowerCase();let count=0;for(const row of rows){{const show=(!text||row.dataset.search.includes(text))&&(!u.value||row.dataset.umls===u.value)&&(!m.value||row.dataset.mondo===m.value)&&(!h.value||row.dataset.hpo===h.value);row.classList.toggle('hidden',!show);if(show)count++;}}visible.textContent=count.toLocaleString()+' rows';}}
for(const control of [q,u,m,h]){{control.addEventListener('input',apply);control.addEventListener('change',apply);}}
</script>
</body></html>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(document, encoding="utf-8")


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path(DEFAULT_INPUT))
    parser.add_argument("--output", type=Path, default=Path(DEFAULT_OUTPUT))
    parser.add_argument("--output-html", type=Path, default=Path(DEFAULT_HTML))
    return parser.parse_args()


def main():
    args = parse_args()
    if not args.input.exists():
        raise FileNotFoundError(f"Missing mapping workbook: {args.input}")
    rows = read_compact_rows(args.input)
    write_compact_workbook(args.output, rows)
    write_compact_html(args.output_html, rows)
    found = sum(row[2] != "No" for row in rows)
    print(
        f"Wrote {args.output} and {args.output_html} with {len(rows):,} rows; "
        f"{found:,} found in UMLS"
    )


if __name__ == "__main__":
    main()
