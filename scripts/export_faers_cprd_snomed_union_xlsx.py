#!/usr/bin/env python3
"""Export the current min-5 FAERS + CPRD SNOMED-to-MONDO/HPO union.

The workbook has one row per unique SNOMED CT code.  FAERS mappings are
collected from the path-provenance inventory before one-hop SNOMED parent
expansion.  CPRD MONDO mappings come from the current CPRD coverage export;
CPRD HPO mappings come from the UMLS-derived clinical-findings workbook.
"""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from datetime import date
from pathlib import Path

from _mapping_exclusions import (
    DEFAULT_MONDO_SNOMED_EXCLUSIONS,
    is_excluded_mondo_snomed_pair,
    load_mondo_snomed_exclusions,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FAERS_SUMMARY = REPO_ROOT / (
    "outputs/reports/"
    "faers_glp1_2018q1_2026q1_report_min5_path_provenance_summary.csv"
)
DEFAULT_FAERS_PATHS = REPO_ROOT / (
    "outputs/reports/"
    "faers_glp1_2018q1_2026q1_report_min5_path_provenance_paths.csv"
)
DEFAULT_CPRD_COVERAGE = (
    REPO_ROOT / "outputs/reports/cprd_snomed_mapping_coverage.csv"
)
DEFAULT_CPRD_HPO_WORKBOOK = (
    REPO_ROOT / "outputs/reports/clinical_findings_snomed_hpo_mondo.xlsx"
)
DEFAULT_CPRD_SOURCE = REPO_ROOT / "AdverseEvents_v2.txt"
DEFAULT_MONDO_OBO = REPO_ROOT / "outputs/cache/mondo.obo"
DEFAULT_HPO_OBO = REPO_ROOT / "outputs/cache/hp.obo"
DEFAULT_OUTPUT = (
    REPO_ROOT / "outputs/reports/faers_cprd_v2_snomed_union_min5_mondo_hpo.xlsx"
)


def clean(value) -> str:
    return str(value or "").strip()


def split_ids(value) -> set[str]:
    return {part.strip() for part in clean(value).split("|") if part.strip()}


def load_obo_labels(path: Path) -> dict[str, str]:
    labels = {}
    current_id = ""
    current_name = ""
    obsolete = False
    for raw_line in path.read_text(encoding="utf-8").splitlines() + [""]:
        line = raw_line.strip()
        if line == "[Term]":
            current_id = ""
            current_name = ""
            obsolete = False
        elif not line:
            if current_id and current_name and not obsolete:
                labels[current_id] = current_name
            current_id = ""
            current_name = ""
            obsolete = False
        elif line.startswith("id: "):
            current_id = line[4:].strip()
        elif line.startswith("name: "):
            current_name = line[6:].strip()
        elif line == "is_obsolete: true":
            obsolete = True
    return labels


def load_faers_codes(path: Path) -> dict[str, str]:
    result = {}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if clean(row.get("source_vocab")) != "SCTID":
                continue
            code = clean(row.get("source_code"))
            if code:
                result[code] = clean(row.get("source_name"))
    if not result:
        raise ValueError(f"No SCTID rows found in FAERS summary: {path}")
    return result


def load_faers_targets(path: Path, exclusions=None):
    exclusions = set(exclusions or ())
    targets = {"MONDO": defaultdict(set), "HPO": defaultdict(set)}
    labels = {}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if clean(row.get("source_vocab")) != "SCTID":
                continue
            # Keep the same pre-parent scope used by the headline coverage
            # percentages.  A target with both direct and parent routes is kept.
            if "snomed_is_a_1" in clean(row.get("mapping_scope")):
                continue
            vocabulary = clean(row.get("target_vocab"))
            if vocabulary not in targets:
                continue
            code = clean(row.get("source_code"))
            target_id = clean(row.get("target_id"))
            if not code or not target_id:
                continue
            if vocabulary == "MONDO" and is_excluded_mondo_snomed_pair(
                exclusions, target_id, code
            ):
                continue
            targets[vocabulary][code].add(target_id)
            target_name = clean(row.get("target_name"))
            if target_name:
                labels.setdefault(target_id, target_name)
    return targets, labels


def load_cprd_coverage(path: Path, exclusions=None):
    exclusions = set(exclusions or ())
    names = {}
    mondo_targets = defaultdict(set)
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            code = clean(row.get("cprd_snomed_code"))
            if not code:
                continue
            names[code] = clean(row.get("cprd_snomed_name"))
            mondo_targets[code].update(
                target
                for target in split_ids(row.get("mondo_ids"))
                if not is_excluded_mondo_snomed_pair(exclusions, target, code)
            )
    if not names:
        raise ValueError(f"No CPRD SNOMED rows found in coverage CSV: {path}")
    return names, mondo_targets


def load_cprd_hpo_targets(path: Path, cprd_codes: set[str]):
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - environment dependency
        raise RuntimeError("openpyxl is required to read the CPRD HPO workbook") from exc

    workbook = load_workbook(path, read_only=True, data_only=True)
    if "Mappings" not in workbook.sheetnames:
        raise ValueError(f"Missing Mappings sheet in {path}")
    rows = workbook["Mappings"].iter_rows(values_only=True)
    headers = [clean(value) for value in next(rows)]
    columns = {name: index for index, name in enumerate(headers)}
    required = {"SNOMED CT code", "HPO IDs"}
    missing = required - set(columns)
    if missing:
        raise ValueError(f"Missing columns in {path}: {', '.join(sorted(missing))}")

    found = set()
    targets = defaultdict(set)
    for row in rows:
        code = clean(row[columns["SNOMED CT code"]])
        if code not in cprd_codes:
            continue
        found.add(code)
        targets[code].update(split_ids(row[columns["HPO IDs"]]))
    workbook.close()
    missing_codes = cprd_codes - found
    if missing_codes:
        preview = ", ".join(sorted(missing_codes)[:10])
        raise ValueError(
            f"CPRD HPO workbook is missing {len(missing_codes)} V2 codes: {preview}"
        )
    return targets


def target_text(target_ids: set[str], labels: dict[str, str]) -> str:
    values = []
    for target_id in sorted(target_ids):
        label = clean(labels.get(target_id))
        values.append(f"{target_id}: {label}" if label else target_id)
    return " | ".join(values)


def pct(count: int, denominator: int) -> str:
    return f"{100 * count / denominator:.1f}%" if denominator else "0.0%"


def build_records(args):
    required = [
        args.faers_summary,
        args.faers_paths,
        args.cprd_coverage,
        args.cprd_hpo_workbook,
        args.cprd_source,
        args.mondo_obo,
        args.hpo_obo,
        args.mapping_exclusions,
    ]
    missing = [str(path) for path in required if not Path(path).exists()]
    if missing:
        raise FileNotFoundError("Missing union-workbook inputs: " + ", ".join(missing))

    exclusions = load_mondo_snomed_exclusions(args.mapping_exclusions)
    faers_names = load_faers_codes(Path(args.faers_summary))
    faers_targets, path_labels = load_faers_targets(
        Path(args.faers_paths), exclusions=exclusions
    )
    cprd_names, cprd_mondo = load_cprd_coverage(
        Path(args.cprd_coverage), exclusions=exclusions
    )
    cprd_codes = set(cprd_names)
    cprd_hpo = load_cprd_hpo_targets(Path(args.cprd_hpo_workbook), cprd_codes)

    # The coverage CSV must be a complete, deduplicated rendering of V2.
    from build_cprd_snomed_mapping_coverage import parse_cprd_snomed

    source_cprd = parse_cprd_snomed(Path(args.cprd_source))
    if set(source_cprd) != cprd_codes:
        missing_from_coverage = set(source_cprd) - cprd_codes
        extra_in_coverage = cprd_codes - set(source_cprd)
        raise ValueError(
            "CPRD coverage/source mismatch: "
            f"{len(missing_from_coverage)} missing and {len(extra_in_coverage)} extra"
        )

    labels = {}
    labels.update(load_obo_labels(Path(args.mondo_obo)))
    labels.update(load_obo_labels(Path(args.hpo_obo)))
    labels.update(path_labels)

    faers_codes = set(faers_names)
    union_codes = faers_codes | cprd_codes
    records = []
    evidence = []
    source_targets = {
        "FAERS": {
            "MONDO": faers_targets["MONDO"],
            "HPO": faers_targets["HPO"],
        },
        "CPRD": {"MONDO": cprd_mondo, "HPO": cprd_hpo},
    }

    for code in sorted(union_codes, key=lambda value: (int(value), value)):
        in_faers = code in faers_codes
        in_cprd = code in cprd_codes
        source_set = "Both" if in_faers and in_cprd else ("FAERS" if in_faers else "CPRD")
        names = []
        for name in (faers_names.get(code), cprd_names.get(code), source_cprd.get(code)):
            if clean(name) and clean(name) not in names:
                names.append(clean(name))

        mondo = set(faers_targets["MONDO"].get(code, ()))
        mondo.update(cprd_mondo.get(code, ()))
        hpo = set(faers_targets["HPO"].get(code, ()))
        hpo.update(cprd_hpo.get(code, ()))
        status = (
            "Both"
            if mondo and hpo
            else "MONDO only"
            if mondo
            else "HPO only"
            if hpo
            else "Neither"
        )
        records.append(
            {
                "SNOMED CT code": code,
                "SNOMED CT names": " | ".join(names),
                "Source set": source_set,
                "MONDO IDs": " | ".join(sorted(mondo)),
                "MONDO concepts": target_text(mondo, labels),
                "HPO IDs": " | ".join(sorted(hpo)),
                "HPO concepts": target_text(hpo, labels),
                "Mapping status": status,
            }
        )

        for vocabulary, target_ids in (("MONDO", mondo), ("HPO", hpo)):
            for target_id in sorted(target_ids):
                datasets = []
                for dataset in ("FAERS", "CPRD"):
                    if target_id in source_targets[dataset][vocabulary].get(code, ()):
                        datasets.append(dataset)
                evidence.append(
                    {
                        "SNOMED CT code": code,
                        "Source set": source_set,
                        "Target vocabulary": vocabulary,
                        "Target ID": target_id,
                        "Target name": labels.get(target_id, ""),
                        "Mapping dataset": " | ".join(datasets),
                    }
                )

    metrics = [
        ("Total unique SNOMED CT codes", len(union_codes), len(union_codes)),
        ("FAERS only", len(faers_codes - cprd_codes), len(union_codes)),
        ("CPRD only", len(cprd_codes - faers_codes), len(union_codes)),
        ("Both sources", len(faers_codes & cprd_codes), len(union_codes)),
        (
            "FAERS maps to MONDO",
            sum(bool(faers_targets["MONDO"].get(code)) for code in faers_codes),
            len(faers_codes),
        ),
        (
            "FAERS maps to HPO",
            sum(bool(faers_targets["HPO"].get(code)) for code in faers_codes),
            len(faers_codes),
        ),
        (
            "CPRD maps to MONDO",
            sum(bool(cprd_mondo.get(code)) for code in cprd_codes),
            len(cprd_codes),
        ),
        (
            "CPRD maps to HPO",
            sum(bool(cprd_hpo.get(code)) for code in cprd_codes),
            len(cprd_codes),
        ),
        (
            "Union maps to MONDO",
            sum(record["MONDO IDs"] != "" for record in records),
            len(union_codes),
        ),
        (
            "Union maps to HPO",
            sum(record["HPO IDs"] != "" for record in records),
            len(union_codes),
        ),
        (
            "Union maps to both MONDO and HPO",
            sum(record["Mapping status"] == "Both" for record in records),
            len(union_codes),
        ),
    ]
    return records, evidence, metrics


def write_workbook(args, records, evidence, metrics):
    try:
        import xlsxwriter
    except ImportError as exc:  # pragma: no cover - environment dependency
        raise RuntimeError("XlsxWriter is required to write the union workbook") from exc

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.stem}.tmp.xlsx")
    workbook = xlsxwriter.Workbook(
        temporary,
        {
            "strings_to_formulas": False,
            "strings_to_urls": False,
        },
    )
    header_format = workbook.add_format(
        {
            "bold": True,
            "font_color": "#FFFFFF",
            "bg_color": "#1F4E78",
            "text_wrap": True,
            "valign": "top",
            "border": 1,
        }
    )
    text_format = workbook.add_format({"text_wrap": True, "valign": "top"})
    code_format = workbook.add_format(
        {"num_format": "@", "text_wrap": True, "valign": "top"}
    )
    title_format = workbook.add_format(
        {"bold": True, "font_size": 16, "font_color": "#FFFFFF", "bg_color": "#1F4E78"}
    )

    def write_tabular_sheet(name, rows, widths, text_columns=()):
        worksheet = workbook.add_worksheet(name)
        headers = list(rows[0])
        for column_index, header in enumerate(headers):
            worksheet.write(0, column_index, header, header_format)
        for row_index, record in enumerate(rows, start=1):
            for column_index, column in enumerate(headers):
                cell_format = code_format if column in text_columns else text_format
                worksheet.write_string(row_index, column_index, clean(record[column]), cell_format)
        worksheet.freeze_panes(1, 0)
        worksheet.autofilter(0, 0, len(rows), len(headers) - 1)
        for column_index, width in enumerate(widths):
            worksheet.set_column(column_index, column_index, width)
        return worksheet

    mapping_headers = list(records[0])
    assert mapping_headers == [
        "SNOMED CT code", "SNOMED CT names", "Source set", "MONDO IDs",
        "MONDO concepts", "HPO IDs", "HPO concepts", "Mapping status",
    ]
    write_tabular_sheet(
        "SNOMED mappings",
        records,
        [18, 42, 13, 35, 60, 35, 60, 16],
        text_columns={"SNOMED CT code"},
    )

    summary = workbook.add_worksheet("Summary")
    summary.merge_range(0, 0, 0, 2, "FAERS + CPRD V2 SNOMED union", title_format)
    summary.merge_range(
        1, 0, 1, 2,
        "One row per unique SNOMED CT code in the min-5 FAERS set or AdverseEvents_v2.txt.",
        text_format,
    )
    summary.write(2, 0, "Mapping scope", text_format)
    summary.write(2, 1, "Before one-hop SNOMED parent expansion", text_format)
    summary.write(3, 0, "Generated", text_format)
    summary.write(3, 1, date.today().isoformat(), text_format)
    for column_index, header in enumerate(("Metric", "Count", "Percent")):
        summary.write(5, column_index, header, header_format)
    for row_index, (metric, count, denominator) in enumerate(metrics, start=6):
        summary.write(row_index, 0, metric, text_format)
        summary.write_number(row_index, 1, count)
        summary.write(row_index, 2, pct(count, denominator), text_format)
    summary.set_column(0, 0, 72)
    summary.set_column(1, 1, 18)
    summary.set_column(2, 2, 14)
    summary.freeze_panes(6, 0)

    evidence_headers = list(evidence[0])
    assert evidence_headers == [
        "SNOMED CT code", "Source set", "Target vocabulary", "Target ID",
        "Target name", "Mapping dataset",
    ]
    write_tabular_sheet(
        "Mapping evidence",
        evidence,
        [18, 13, 20, 20, 52, 20],
        text_columns={"SNOMED CT code"},
    )

    method_rows = [
        {"Item": "CPRD source", "Value": str(Path(args.cprd_source))},
        {"Item": "FAERS cohort", "Value": "Min-5 adverse-event set (1,813 unique SNOMED CT codes)"},
        {"Item": "FAERS source summary", "Value": str(Path(args.faers_summary))},
        {"Item": "FAERS mapping paths", "Value": str(Path(args.faers_paths))},
        {"Item": "CPRD MONDO mappings", "Value": str(Path(args.cprd_coverage))},
        {"Item": "CPRD HPO mappings", "Value": str(Path(args.cprd_hpo_workbook))},
        {"Item": "MONDO labels", "Value": str(Path(args.mondo_obo))},
        {"Item": "HPO labels", "Value": str(Path(args.hpo_obo))},
        {"Item": "Mapping scope", "Value":
            "FAERS routes containing one-hop SNOMED parent traversal are excluded; "
            "CPRD MONDO includes the current exact and broader/related coverage export.",
        },
        {"Item": "Blank target cells", "Value":
            "No mapping was found under the stated pre-parent mapping policy."},
    ]
    write_tabular_sheet("Methods & provenance", method_rows, [28, 120])

    workbook.close()
    temporary.replace(output)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--faers-summary", type=Path, default=DEFAULT_FAERS_SUMMARY)
    parser.add_argument("--faers-paths", type=Path, default=DEFAULT_FAERS_PATHS)
    parser.add_argument("--cprd-coverage", type=Path, default=DEFAULT_CPRD_COVERAGE)
    parser.add_argument(
        "--cprd-hpo-workbook", type=Path, default=DEFAULT_CPRD_HPO_WORKBOOK
    )
    parser.add_argument("--cprd-source", type=Path, default=DEFAULT_CPRD_SOURCE)
    parser.add_argument("--mondo-obo", type=Path, default=DEFAULT_MONDO_OBO)
    parser.add_argument("--hpo-obo", type=Path, default=DEFAULT_HPO_OBO)
    parser.add_argument(
        "--mapping-exclusions",
        type=Path,
        default=Path(DEFAULT_MONDO_SNOMED_EXCLUSIONS),
        help="Reviewed MONDO/SNOMED pairs excluded from the union workbook.",
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    records, evidence, metrics = build_records(args)
    write_workbook(args, records, evidence, metrics)
    metric_lookup = {metric: count for metric, count, _denominator in metrics}
    print(f"Wrote {args.output}: {len(records):,} unique SNOMED CT codes")
    print(
        "Coverage: "
        f"MONDO {metric_lookup['Union maps to MONDO']:,}/{len(records):,}; "
        f"HPO {metric_lookup['Union maps to HPO']:,}/{len(records):,}"
    )


if __name__ == "__main__":
    main()
