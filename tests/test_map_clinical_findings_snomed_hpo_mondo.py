import csv
import sys
import zipfile
from pathlib import Path

from openpyxl import Workbook, load_workbook


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from _mondo_xref_mapping import load_mondo_exact_mapping_index  # noqa: E402
from export_clinical_findings_simple_mapping_xlsx import (  # noqa: E402
    read_compact_rows,
    write_compact_html,
    write_compact_workbook,
)
from map_clinical_findings_snomed_hpo_mondo import (  # noqa: E402
    build_mapping_records,
    build_snomed_atom_rows,
    parse_obo,
    read_input_workbook,
    scan_mrconso,
    write_html,
    write_workbook,
)


def mrconso_line(
    cui,
    sab,
    code,
    term,
    *,
    scui="",
    sdui="",
    tty="PT",
    ispref="Y",
    suppress="N",
):
    row = [""] * 18
    row[0] = cui
    row[1] = "ENG"
    row[6] = ispref
    row[9] = scui
    row[10] = sdui
    row[11] = sab
    row[12] = tty
    row[13] = code
    row[14] = term
    row[16] = suppress
    return "|".join(row) + "|\n"


def write_sssom(path, rows):
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        handle.write("# test metadata\n")
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "subject_id",
                "subject_label",
                "predicate_id",
                "object_id",
                "object_label",
                "mapping_justification",
            ],
            delimiter="\t",
        )
        writer.writeheader()
        writer.writerows(rows)


def test_end_to_end_exact_and_umls_bridge_mapping(tmp_path):
    input_xlsx = tmp_path / "Clinical_Findings-SNOMED_CT.xlsx"
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["Clinical Findings"])
    worksheet.append(["SNOMED-CT 123: Example finding"])
    worksheet.append(["SNOMED-CT 999: Old finding"])
    worksheet.append(["SNOMED-CT 777: Name-only condition"])
    workbook.save(input_xlsx)

    mondo_obo = tmp_path / "mondo.obo"
    mondo_obo.write_text(
        "[Term]\n"
        "id: MONDO:0000001\n"
        "name: direct disease\n\n"
        "[Term]\n"
        "id: MONDO:0000002\n"
        "name: bridge disease\n\n"
        "[Term]\n"
        "id: MONDO:0000003\n"
        "name: Name-only condition\n",
        encoding="utf-8",
    )
    hpo_obo = tmp_path / "hp.obo"
    hpo_obo.write_text(
        "[Term]\n"
        "id: HP:0000001\n"
        "name: Example phenotype\n"
        "xref: SNOMEDCT_US:123\n\n"
        "[Term]\n"
        "id: HP:0000002\n"
        "name: Current phenotype\n"
        "alt_id: HP:0099999\n\n"
        "[Term]\n"
        "id: HP:0000003\n"
        "name: Different preferred phenotype name\n"
        'synonym: "Name-only condition" EXACT []\n\n'
        "[Term]\n"
        "id: HP:0000004\n"
        "name: Legacy phenotype\n"
        'synonym: "Old finding" EXACT []\n',
        encoding="utf-8",
    )
    hpo_data = parse_obo(hpo_obo, "HPO")
    mondo_data = parse_obo(mondo_obo, "MONDO")

    mappings_dir = tmp_path / "mondo_mappings"
    mappings_dir.mkdir()
    sssom = mappings_dir / "mondo_exactmatch_test.sssom.tsv"
    write_sssom(
        sssom,
        [
            {
                "subject_id": "MONDO:0000001",
                "subject_label": "direct disease",
                "predicate_id": "skos:exactMatch",
                "object_id": "SCTID:123",
                "object_label": "Example finding",
                "mapping_justification": "semapv:ManualMappingCuration",
            },
            {
                "subject_id": "MONDO:0000002",
                "subject_label": "bridge disease",
                "predicate_id": "skos:exactMatch",
                "object_id": "mesh:D012345",
                "object_label": "Bridge concept",
                "mapping_justification": "semapv:LexicalMatching",
            },
            {
                "subject_id": "MONDO:0000002",
                "subject_label": "bridge disease",
                "predicate_id": "skos:closeMatch",
                "object_id": "SCTID:123",
                "object_label": "Example finding",
                "mapping_justification": "semapv:ManualMappingCuration",
            },
            {
                "subject_id": "MONDO:0000001",
                "subject_label": "direct disease",
                "predicate_id": "skos:exactMatch",
                "object_id": "SCTID:999",
                "object_label": "Old finding",
                "mapping_justification": "semapv:ManualMappingCuration",
            },
        ],
    )
    mondo_index = load_mondo_exact_mapping_index(
        [sssom],
        active_mondo_ids=mondo_data["active_ids"],
    )

    mrconso = tmp_path / "MRCONSO.RRF"
    mrconso.write_text(
        mrconso_line("C0000001", "SNOMEDCT_US", "123", "Example finding", scui="123")
        + mrconso_line("C0000001", "MSH", "D012345", "Bridge concept")
        + mrconso_line("C0000001", "HPO", "HP:0099999", "Old phenotype identifier")
        + mrconso_line(
            "C0000002",
            "SNOMEDCT_US",
            "999",
            "Old finding",
            scui="999",
            suppress="O",
        ),
        encoding="latin-1",
    )

    inputs = read_input_workbook(input_xlsx)
    umls = scan_mrconso(
        mrconso,
        {"123", "999", "777"},
        set(mondo_index["object_to_mondo"]),
        hpo_data["active_ids"],
        hpo_data["alt_to_primary"],
        progress_every=0,
    )
    mappings, evidence = build_mapping_records(
        inputs,
        umls,
        mondo_index,
        mondo_data,
        hpo_data,
    )

    current = mappings[0]
    assert current["umls_snomed_status"] == "unsuppressed"
    assert current["mondo_ids"] == "MONDO:0000001"
    assert current["mondo_additional_evidence_ids"] == "MONDO:0000002"
    assert current["hpo_ids"] == "HP:0000001"
    assert current["hpo_additional_evidence_ids"] == "HP:0000002"
    assert current["mapping_status"] == "Both"
    assert current["mondo_methods"] == "direct_snomed_exact"
    assert any(
        row["mapping_method"] == "shared_umls_xref_exact"
        and row["selected_for_mapping"] == "No"
        for row in evidence
    )
    assert current["hpo_methods"] == "direct_snomed_xref"
    assert any(
        row["mapping_method"] == "shared_umls_cui"
        and row["selected_for_mapping"] == "No"
        for row in evidence
    )
    assert "MONDO:0000002" not in {
        row["target_id"]
        for row in evidence
        if row["mapping_method"] == "direct_snomed_exact"
    }

    old = mappings[1]
    assert old["umls_snomed_status"] == "suppressed only"
    assert old["mapping_status"] == "Both"
    assert old["mondo_ids"] == "MONDO:0000001"
    assert old["hpo_ids"] == "HP:0000004"
    assert old["hpo_best_evidence_tier"] == "lexical_exact"
    assert old["review_flags"] == (
        "name_based_fallback_mapping | snomed_suppressed_only_in_umls_release"
    )

    fallback = mappings[2]
    assert fallback["umls_snomed_status"] == "not found"
    assert fallback["mapping_status"] == "Both"
    assert fallback["mondo_ids"] == "MONDO:0000003"
    assert fallback["hpo_ids"] == "HP:0000003"
    assert fallback["mondo_best_evidence_tier"] == "lexical_exact"
    assert fallback["hpo_best_evidence_tier"] == "lexical_exact"
    assert fallback["review_flags"] == "name_based_fallback_mapping | snomed_not_in_umls_release"

    metadata = {
        "Generated UTC": "2026-07-16T00:00:00+00:00",
        "Input workbook": str(input_xlsx),
        "UMLS release": "test",
    }
    output_xlsx = tmp_path / "report.xlsx"
    output_html = tmp_path / "report.html"
    snomed_atoms = build_snomed_atom_rows(inputs, umls)
    write_workbook(output_xlsx, mappings, evidence, metadata, snomed_atoms)
    write_html(output_html, mappings, evidence, metadata, snomed_atoms)

    written = load_workbook(output_xlsx, read_only=True, data_only=True)
    assert written.sheetnames == [
        "Summary",
        "Mappings",
        "Evidence",
        "SNOMED UMLS atoms",
        "Methods & provenance",
    ]
    assert written["Mappings"].max_row == 4
    assert written["SNOMED UMLS atoms"].max_row == 3
    written.close()
    with zipfile.ZipFile(output_xlsx) as archive:
        worksheet_xml = [
            archive.read(f"xl/worksheets/sheet{index}.xml").decode("utf-8")
            for index in range(1, 5)
        ]
        table_xml = [
            archive.read(f"xl/tables/table{index}.xml").decode("utf-8")
            for index in range(1, 5)
        ]
    assert all("<autoFilter" not in value for value in worksheet_xml)
    assert all("<autoFilter" in value for value in table_xml)
    html_text = output_html.read_text(encoding="utf-8")
    assert "Clinical Findings: SNOMED CT" in html_text
    assert "MONDO:0000002" in html_text
    assert "HP:0000002" in html_text

    compact_rows = read_compact_rows(output_xlsx)
    assert compact_rows == [
        [
            "123",
            "Example finding",
            "Yes — unsuppressed",
            "MONDO:0000001",
            "direct disease",
            "HP:0000001",
            "Example phenotype",
        ],
        [
            "999",
            "Old finding",
            "Yes — suppressed only",
            "MONDO:0000001",
            "direct disease",
            "HP:0000004",
            "Legacy phenotype",
        ],
        [
            "777",
            "Name-only condition",
            "No",
            "MONDO:0000003",
            "Name-only condition",
            "HP:0000003",
            "Different preferred phenotype name",
        ],
    ]
    compact_xlsx = tmp_path / "compact.xlsx"
    write_compact_workbook(compact_xlsx, compact_rows)
    compact_workbook = load_workbook(compact_xlsx, read_only=True, data_only=True)
    assert compact_workbook.sheetnames == ["Mappings"]
    assert compact_workbook["Mappings"].max_row == 4
    assert compact_workbook["Mappings"]["A2"].value == "123"
    compact_workbook.close()
    compact_html = tmp_path / "compact.html"
    write_compact_html(compact_html, compact_rows)
    compact_html_text = compact_html.read_text(encoding="utf-8")
    assert compact_html_text.count("data-umls=") == 3
    assert "SNOMED CT → MONDO and HPO" in compact_html_text
    assert "Compact selected mappings with UMLS presence status." not in compact_html_text
    assert "100.0% of all SNOMED codes" in compact_html_text
    assert "66.7% of all SNOMED codes" in compact_html_text
    assert "33.3% of all SNOMED codes" in compact_html_text
    assert "Yes — suppressed only" in compact_html_text
    assert "Percentage denominator:</strong> all 3 input SNOMED codes" in compact_html_text
