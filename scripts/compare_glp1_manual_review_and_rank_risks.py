#!/usr/bin/env python3
import argparse
import csv
import re
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from xml.sax.saxutils import escape

from _faers_manual_review import load_manual_review_map_cached
from _paths import repo_path


DEFAULT_REVIEW_XLSX = repo_path(
    "faers_glp1_meddra_snomed_mondo_mapping_samples_removeDups.xlsx"
)
DEFAULT_MAPPED_CSV = repo_path("outputs", "tables", "faers_glp1_2018q1_2026q1_report_mapped.csv")
DEFAULT_OUT_XLSX = repo_path(
    "outputs",
    "reports",
    "faers_glp1_manual_review_alignment_and_risks.xlsx",
)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Compare the manual review workbook to the current mapped output and rank risky successful maps."
    )
    parser.add_argument("--review-xlsx", default=DEFAULT_REVIEW_XLSX)
    parser.add_argument("--mapped-csv", default=DEFAULT_MAPPED_CSV)
    parser.add_argument("--out", default=DEFAULT_OUT_XLSX)
    parser.add_argument("--top-n", type=int, default=150)
    return parser.parse_args()


def normalize_text(value):
    return " ".join(re.sub(r"[^0-9a-zA-Z]+", " ", (value or "").lower()).split())


def split_codes(value):
    return [part.strip() for part in re.split(r"\s*\|\s*|\s*,\s*", (value or "").strip()) if part.strip()]


def split_names(value):
    return [part.strip() for part in re.split(r"\s*\|\s*|\s*,\s*", (value or "").strip()) if part.strip()]


def tokenize(value):
    return [token for token in re.split(r"[^0-9a-zA-Z]+", (value or "").lower()) if token]


def token_set(value):
    return set(tokenize(value))


def overlap_score(a, b):
    sa = token_set(a)
    sb = token_set(b)
    if not sa or not sb:
        return 0
    return len(sa & sb) * 2 + (1 if sa == sb else 0)


def candidate_preserves_effect_sense(effect, candidate_name):
    """Reject lexical lookalikes whose dash qualifier changes the meaning."""
    if " - " not in (candidate_name or ""):
        return True
    base, qualifier = candidate_name.split(" - ", 1)
    if normalize_text(base) != normalize_text(effect):
        return True
    return token_set(qualifier).issubset(token_set(effect))


def parse_xlsx_rows(path):
    ns = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as zf:
        shared_strings = []
        root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
        for si in root.findall("a:si", ns):
            shared_strings.append("".join((t.text or "") for t in si.iterfind(".//a:t", ns)))

        sheet = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        rows = []
        for row in sheet.findall(".//a:row", ns):
            values = []
            for cell in row.findall("a:c", ns):
                cell_type = cell.get("t")
                value = ""
                if cell_type == "s":
                    ref = cell.find("a:v", ns)
                    value = shared_strings[int(ref.text)] if ref is not None and ref.text else ""
                elif cell_type == "inlineStr":
                    value = "".join(t.text or "" for t in cell.iterfind(".//a:t", ns))
                else:
                    ref = cell.find("a:v", ns)
                    value = ref.text if ref is not None and ref.text else ""
                values.append(value)
            rows.append(values)
    if not rows:
        raise SystemExit(f"Review workbook is empty: {path}")
    header = rows[0]
    return [dict(zip(header, row)) for row in rows[1:]]


def load_review_rows(path):
    rows = parse_xlsx_rows(path)
    out = {}
    for row in rows:
        code = (row.get("meddra_code") or "").strip()
        if not code:
            continue
        out[code] = row
    return out


def load_mapped_rows(path):
    with open(path, "r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
    by_code = defaultdict(list)
    for row in rows:
        code = (row.get("effect_meddra_id") or "").strip()
        if code:
            by_code[code].append(row)
    return rows, by_code


def preferred_codes(row):
    return split_codes(row.get("preferred_mapping_codes"))


def is_manual_review_decision(value):
    decision = (value or "").strip()
    return decision == "accepted_manual_review" or decision.startswith("manual_review")


def risk_features(row):
    features = []
    score = 0

    guardrails = (row.get("mapping_guardrail_flags") or "").strip()
    if guardrails:
        score += 4
        features.append(f"guardrails:{guardrails}")

    decision = (row.get("mapping_decision") or "").strip()
    if decision and decision not in {"accepted_automatic", "accepted_manual_review"}:
        score += 2
        features.append(f"decision:{decision}")

    confidence_text = (row.get("meddra_snomed_mapping_confidence_score") or "").strip()
    try:
        confidence = float(confidence_text) if confidence_text else None
    except ValueError:
        confidence = None
    if confidence is not None and confidence < 0.7:
        score += 3
        features.append(f"confidence:{confidence_text}")
    elif confidence is not None and confidence < 0.85:
        score += 1
        features.append(f"confidence:{confidence_text}")

    if len(preferred_codes(row)) > 1:
        score += 3
        features.append("multiple_preferred_codes")

    any_codes = split_codes(row.get("any_codes"))
    if len(any_codes) > len(preferred_codes(row)) and any_codes:
        score += 1
        features.append("expanded_candidate_set")

    automap_issue = (row.get("mapping_review_automap_issue") or "").strip()
    if automap_issue and automap_issue.lower() not in {"", "match"}:
        score += 1
        features.append(f"automap_issue:{automap_issue}")

    snomed_strings = normalize_text(row.get("preferred_mapping_strings"))
    effect_name = normalize_text(row.get("effect_name"))
    if snomed_strings and effect_name and snomed_strings != effect_name:
        score += 1
        features.append("preferred_string_differs_from_effect_name")

    return score, features


def compare_review_and_mapping(review_rows, mapped_by_code, effective_manual_map=None):
    effective_manual_map = effective_manual_map or {}
    matched = 0
    reviewed_codes = sorted(review_rows)
    missing = []
    mismatched = []
    no_map = []
    for code in reviewed_codes:
        review = review_rows[code]
        effective = effective_manual_map.get(code) or {}
        intended_code = (
            effective.get("manual_target_code")
            if effective
            else review.get("SCTID")
        ) or ""
        intended_code = intended_code.strip()
        mapped_rows = mapped_by_code.get(code, [])
        if not mapped_rows:
            missing.append(code)
            continue
        if not intended_code:
            no_map.append(code)
            if all(
                not preferred_codes(row)
                and is_manual_review_decision(row.get("mapping_decision"))
                for row in mapped_rows
            ):
                matched += 1
            else:
                mismatched.append(code)
        elif any(intended_code in preferred_codes(row) for row in mapped_rows):
            matched += 1
        else:
            mismatched.append(code)
    return {
        "total_reviewed": len(reviewed_codes),
        "matched": matched,
        "mismatched": len(mismatched),
        "missing": len(missing),
        "no_map": len(no_map),
        "missing_codes": missing,
        "mismatch_codes": mismatched,
    }


def compare_effective_manual_map(manual_map, mapped_by_code):
    present_codes = sorted(set(manual_map) & set(mapped_by_code))
    mismatches = []
    snomed_codes = 0
    no_map_codes = 0
    for code in present_codes:
        review = manual_map[code]
        target_vocab = (review.get("manual_target_vocab") or "SNOMEDCT").strip() or "SNOMEDCT"
        target_code = (review.get("manual_target_code") or "").strip()
        rows = mapped_by_code[code]
        if target_vocab == "SNOMEDCT" and target_code:
            snomed_codes += 1
            if not all(
                row.get("mapping_decision") == "accepted_manual_review"
                and preferred_codes(row) == [target_code]
                for row in rows
            ):
                mismatches.append(code)
        else:
            no_map_codes += 1
            if not all(
                not preferred_codes(row)
                and is_manual_review_decision(row.get("mapping_decision"))
                for row in rows
            ):
                mismatches.append(code)
    return {
        "present": len(present_codes),
        "with_snomed_code": snomed_codes,
        "no_map_or_wrong_vocab": no_map_codes,
        "mismatched": len(mismatches),
        "mismatch_codes": mismatches,
    }


def rank_suspicious_successes(mapped_by_code, excluded_codes=None):
    excluded_codes = set(excluded_codes or [])
    ranked = []
    for code, rows in mapped_by_code.items():
        # Skip anything already adjudicated by the manual review workflow.
        if code in excluded_codes:
            continue
        if any(is_manual_review_decision(row.get("mapping_decision")) for row in rows):
            continue
        candidate_rows = [row for row in rows if preferred_codes(row)]
        if not candidate_rows:
            continue
        best_row = None
        best_score = None
        best_features = None
        total_case_count = 0
        for row in candidate_rows:
            score, features = risk_features(row)
            case_count_text = row.get("faers_case_count") or row.get("ingredient_adverse_event_case_count") or "0"
            try:
                case_count = int(float(case_count_text))
            except ValueError:
                case_count = 0
            total_case_count = max(total_case_count, case_count)
            candidate = (score, case_count, row.get("effect_name") or "")
            if best_row is None or candidate > (best_score, 0 if best_row is None else 0, ""):
                best_row = row
                best_score = score
                best_features = features
        if best_row is None:
            continue
        ranked.append(
            {
                "effect_meddra_id": code,
                "effect_name": best_row.get("effect_name") or "",
                "preferred_mapping_codes": best_row.get("preferred_mapping_codes") or "",
                "preferred_mapping_strings": best_row.get("preferred_mapping_strings") or "",
                "mapping_decision": best_row.get("mapping_decision") or "",
                "mapping_guardrail_flags": best_row.get("mapping_guardrail_flags") or "",
                "meddra_snomed_mapping_confidence_score": best_row.get("meddra_snomed_mapping_confidence_score") or "",
                "faers_case_count": str(total_case_count),
                "risk_score": str(best_score or 0),
                "risk_signals": " | ".join(best_features or []),
            }
        )
    ranked.sort(
        key=lambda row: (
            -int(row["risk_score"] or 0),
            -(int(row["faers_case_count"] or 0)),
            row["effect_meddra_id"],
        )
    )
    return ranked


MEASUREMENT_HINTS = {
    "increased",
    "decreased",
    "high",
    "low",
    "abnormal",
    "elevated",
    "reduced",
    "raised",
}


ADMIN_HINTS = {
    "error",
    "prescribing",
    "prescribed",
    "dose",
    "dose omission",
    "titration",
    "overdose",
    "underdose",
    "administration",
    "technique",
    "medication",
}


def suggest_better_mapping(row):
    effect = row.get("effect_name") or ""
    current_code = (row.get("preferred_mapping_codes") or "").split(",")[0].strip()
    current_string = (row.get("preferred_mapping_strings") or "").split(",")[0].strip()
    any_codes = split_codes(row.get("any_codes"))
    any_strings = split_names(row.get("any_strings"))

    candidates = []
    for code, name in zip(any_codes, any_strings):
        if not code or not name:
            continue
        if not candidate_preserves_effect_sense(effect, name):
            continue
        score = overlap_score(effect, name)
        if set(tokenize(effect)) & MEASUREMENT_HINTS and set(tokenize(name)) & MEASUREMENT_HINTS:
            score += 2
        if set(tokenize(effect)) & ADMIN_HINTS and set(tokenize(name)) & ADMIN_HINTS:
            score += 2
        if code == current_code:
            score -= 1
        candidates.append((score, code, name))

    if not candidates:
        return "", "", ""

    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
    best_score, best_code, best_name = candidates[0]
    current_score = overlap_score(effect, current_string)
    if set(tokenize(effect)) & MEASUREMENT_HINTS and set(tokenize(current_string)) & MEASUREMENT_HINTS:
        current_score += 2
    if set(tokenize(effect)) & ADMIN_HINTS and set(tokenize(current_string)) & ADMIN_HINTS:
        current_score += 2

    if best_code and best_code != current_code and best_score > current_score:
        return best_code, best_name, "better lexical/semantic fit from existing candidate set"
    return "", "", ""


def excel_col_name(index):
    result = []
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        result.append(chr(ord("A") + remainder))
    return "".join(reversed(result))


def xml_text(value):
    text = value if value is not None else ""
    text = str(text).replace("\r\n", "\n").replace("\r", "\n")
    return escape(text)


def build_sheet_xml(rows):
    width = max(len(row) for row in rows)
    last_col = excel_col_name(width - 1)
    last_row = len(rows)
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
        f'<dimension ref="A1:{last_col}{last_row}"/>',
        "<sheetViews><sheetView workbookViewId=\"0\"/></sheetViews>",
        "<sheetFormatPr defaultRowHeight=\"15\"/>",
        "<sheetData>",
    ]
    for row_idx, row in enumerate(rows, start=1):
        parts.append(f'<row r="{row_idx}">')
        for col_idx, value in enumerate(row, start=1):
            if value == "":
                continue
            ref = f"{excel_col_name(col_idx - 1)}{row_idx}"
            parts.append(f'<c r="{ref}" t="inlineStr"><is><t>{xml_text(value)}</t></is></c>')
        parts.append("</row>")
    parts.extend(["</sheetData>", "</worksheet>"])
    return "".join(parts).encode("utf-8")


def build_styles_xml():
    return b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="1">
    <font>
      <sz val="11"/>
      <name val="Calibri"/>
      <family val="2"/>
    </font>
  </fonts>
  <fills count="1">
    <fill>
      <patternFill patternType="none"/>
    </fill>
  </fills>
  <borders count="1">
    <border>
      <left/>
      <right/>
      <top/>
      <bottom/>
      <diagonal/>
    </border>
  </borders>
  <cellStyleXfs count="1">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>
  </cellStyleXfs>
  <cellXfs count="1">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
  </cellXfs>
  <cellStyles count="1">
    <cellStyle name="Normal" xfId="0" builtinId="0"/>
  </cellStyles>
  <dxfs count="0"/>
  <tableStyles count="0" defaultTableStyle="TableStyleMedium2" defaultPivotStyle="PivotStyleLight16"/>
</styleSheet>'''


def write_xlsx(path, sheets):
    content_types = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
    ]
    root_rels = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>',
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>',
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>',
        '</Relationships>',
    ]
    workbook_sheets = []
    workbook_rels = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
    ]
    for idx, (sheet_name, _) in enumerate(sheets, start=1):
        content_types.append(
            f'<Override PartName="/xl/worksheets/sheet{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        workbook_sheets.append(f'<sheet name="{xml_text(sheet_name)}" sheetId="{idx}" r:id="rId{idx}"/>')
        workbook_rels.append(
            f'<Relationship Id="rId{idx}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{idx}.xml"/>'
        )
    content_types.append('<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>')
    content_types.append('<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>')
    content_types.append('<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>')
    content_types.append('</Types>')
    workbook_rels.append(
        f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    )
    workbook_rels.append('</Relationships>')

    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets>{"".join(workbook_sheets)}</sheets>'
        '</workbook>'
    ).encode("utf-8")
    core_xml = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:creator>Codex</dc:creator>
  <cp:lastModifiedBy>Codex</cp:lastModifiedBy>
</cp:coreProperties>'''
    app_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
        'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
        '<Application>Codex</Application>'
        '<TitlesOfParts><vt:vector size="{0}" baseType="lpstr">{1}</vt:vector></TitlesOfParts>'
        '</Properties>'
    ).format(
        len(sheets),
        "".join(f"<vt:lpstr>{xml_text(name)}</vt:lpstr>" for name, _ in sheets),
    ).encode("utf-8")

    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "".join(content_types).encode("utf-8"))
        zf.writestr("_rels/.rels", "".join(root_rels).encode("utf-8"))
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", "".join(workbook_rels).encode("utf-8"))
        for idx, (_, rows) in enumerate(sheets, start=1):
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", build_sheet_xml(rows))
        zf.writestr("xl/styles.xml", build_styles_xml())
        zf.writestr("docProps/core.xml", core_xml)
        zf.writestr("docProps/app.xml", app_xml)


def main():
    args = parse_args()
    review_rows = load_review_rows(args.review_xlsx)
    mapped_rows, mapped_by_code = load_mapped_rows(args.mapped_csv)
    manual_map = load_manual_review_map_cached()
    comparison = compare_review_and_mapping(review_rows, mapped_by_code, manual_map)
    effective_alignment = compare_effective_manual_map(manual_map, mapped_by_code)
    manual_review_codes = set(manual_map)
    suspicious = rank_suspicious_successes(mapped_by_code, manual_review_codes)[: args.top_n]
    suggestions = []
    for row in suspicious:
        source_row = mapped_by_code[row["effect_meddra_id"]][0]
        code, name, reason = suggest_better_mapping(source_row)
        suggestions.append(
            {
                **row,
                "suggested_snomed_code": code,
                "suggested_snomed_string": name,
                "suggestion_reason": reason,
            }
        )

    suspicious_sheet = [
        [
            "effect_meddra_id",
            "effect_name",
            "preferred_mapping_codes",
            "preferred_mapping_strings",
            "mapping_decision",
            "mapping_guardrail_flags",
            "meddra_snomed_mapping_confidence_score",
            "faers_case_count",
            "risk_score",
            "risk_signals",
            "suggested_snomed_code",
            "suggested_snomed_string",
            "suggestion_reason",
        ]
    ] + [[row[k] for k in [
        "effect_meddra_id",
        "effect_name",
        "preferred_mapping_codes",
        "preferred_mapping_strings",
        "mapping_decision",
        "mapping_guardrail_flags",
        "meddra_snomed_mapping_confidence_score",
        "faers_case_count",
        "risk_score",
        "risk_signals",
        "suggested_snomed_code",
        "suggested_snomed_string",
        "suggestion_reason",
    ]] for row in suggestions]

    write_xlsx(args.out, [("top_150_risks", suspicious_sheet)])

    print(
        f"source_review_sample_total={comparison['total_reviewed']} aligned={comparison['matched']} "
        f"mismatched={comparison['mismatched']} not_in_min5={comparison['missing']}; "
        f"effective_manual_present={effective_alignment['present']} "
        f"effective_manual_not_applied={effective_alignment['mismatched']}"
    )
    print(f"Wrote workbook to {args.out}")


if __name__ == "__main__":
    main()
