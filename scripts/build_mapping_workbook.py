#!/usr/bin/env python3
import argparse
import csv
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from _paths import repo_path


HEADER_MAP = {
    "type": "type",
    "term": "term",
    "meddra_codes": "meddra_codes",
    "string_codes": "snomed_string_match",
    "cui_codes": "snomed_umls_synonymy_match",
    "meddra_map_codes": "meddra_snomed_mapping_match",
    "snomed_map_codes": "snomed_meddra_mapping_match",
    "ohdsi_codes": "ohdsi_mapping_match",
    "preferred_mapping_codes": "preferred_mapping",
    "any_codes": "all_matches",
}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Build the MedDRA-SNOMED mapping workbook from a TSV."
    )
    parser.add_argument(
        "--in",
        dest="in_path",
        default=repo_path("outputs", "tables", "snomed_combined_codes_spaced.tsv"),
        help="Input TSV path",
    )
    parser.add_argument(
        "--out",
        dest="out_path",
        default=repo_path("outputs", "workbooks", "faers-meddra-snomed-mapping.xlsx"),
        help="Output XLSX path",
    )
    parser.add_argument(
        "--sheet-name",
        default="mapping",
        help="Worksheet name",
    )
    parser.add_argument(
        "--delimiter",
        default="\\t",
        help="Input delimiter. Use ',' for CSV or '\\t' for TSV.",
    )
    return parser.parse_args()


def excel_col_name(index):
    result = []
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        result.append(chr(ord("A") + remainder))
    return "".join(reversed(result))


def xml_text(value):
    text = value if value is not None else ""
    text = str(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return escape(text)


def read_rows(path, delimiter="\t"):
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f, delimiter=delimiter)
        rows = list(reader)
    if not rows:
        raise SystemExit(f"Input TSV is empty: {path}")

    header = rows[0]
    mapped_header = [HEADER_MAP.get(name, name) for name in header]
    data_rows = [mapped_header]
    width = len(mapped_header)
    for row in rows[1:]:
        padded = list(row[:width]) + [""] * max(0, width - len(row))
        data_rows.append(padded[:width])
    return data_rows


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
            parts.append(
                f'<c r="{ref}" t="inlineStr"><is><t>{xml_text(value)}</t></is></c>'
            )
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


def build_workbook_xml(sheet_name):
    return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="{xml_text(sheet_name)}" sheetId="1" r:id="rId1"/>
  </sheets>
</workbook>'''.encode("utf-8")


def write_xlsx(path, sheet_name, rows):
    content_types = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
  <Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>'''
    root_rels = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>'''
    workbook_rels = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>'''
    core_xml = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:creator>Codex</dc:creator>
  <cp:lastModifiedBy>Codex</cp:lastModifiedBy>
</cp:coreProperties>'''
    app_xml = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
  <Application>Codex</Application>
  <TitlesOfParts>
    <vt:vector size="1" baseType="lpstr">
      <vt:lpstr>{xml_text(sheet_name)}</vt:lpstr>
    </vt:vector>
  </TitlesOfParts>
</Properties>'''.encode("utf-8")

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", build_workbook_xml(sheet_name))
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        zf.writestr("xl/worksheets/sheet1.xml", build_sheet_xml(rows))
        zf.writestr("xl/styles.xml", build_styles_xml())
        zf.writestr("docProps/core.xml", core_xml)
        zf.writestr("docProps/app.xml", app_xml)


def main():
    args = parse_args()
    delimiter = args.delimiter.encode("utf-8").decode("unicode_escape")
    rows = read_rows(args.in_path, delimiter=delimiter)
    out_path = Path(args.out_path)
    write_xlsx(out_path, args.sheet_name, rows)
    print(f"Wrote {out_path} with {len(rows) - 1} data rows.")


if __name__ == "__main__":
    main()
