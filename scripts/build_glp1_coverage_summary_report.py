#!/usr/bin/env python3
"""Build the compact min5 MONDO/HPO and knowledge-graph coverage report."""

import argparse
import csv
import html
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


def load_metrics(path: Path) -> dict[str, str]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != ["metric", "value"]:
            raise ValueError(f"Unexpected counts columns in {path}: {reader.fieldnames}")
        return {row["metric"]: row["value"] for row in reader}


def html_table(headers, rows) -> str:
    output = ["<table><thead><tr>"]
    output.extend(f"<th>{html.escape(str(header))}</th>" for header in headers)
    output.append("</tr></thead><tbody>")
    for row in rows:
        output.append("<tr>")
        output.extend(f"<td>{html.escape(str(value))}</td>" for value in row)
        output.append("</tr>")
    output.append("</tbody></table>")
    return "".join(output)


def write_report(
    output: Path,
    metrics: dict[str, str],
    cprd_metrics: dict[str, str],
    cprd_source_name: str = "AdverseEvents_v2.txt",
) -> None:
    def number(name: str) -> int:
        if name not in metrics:
            raise ValueError(f"Missing required coverage metric: {name}")
        return int(metrics[name])

    def pct(numerator: int, denominator: int) -> str:
        return f"{numerator / denominator * 100:.1f}%" if denominator else "0%"

    med_total = number("selected_meddra_codes")
    med_mondo = number("meddra_maps_to_mondo")
    med_hpo = number("meddra_maps_to_hpo")
    sno_total = number("selected_snomed_codes")
    sno_mondo = number("snomed_maps_to_mondo")
    sno_hpo = number("snomed_maps_to_hpo")

    med_rows = [
        ("Total unique codes", med_total, "100%"),
        ("Maps to MONDO", med_mondo, pct(med_mondo, med_total)),
        ("Maps to MONDO by an exact-only route", number("meddra_maps_to_mondo_exact"), pct(number("meddra_maps_to_mondo_exact"), med_total)),
        ("Maps to MONDO only through broader/related mappings", number("meddra_maps_to_mondo_broader_only"), pct(number("meddra_maps_to_mondo_broader_only"), med_total)),
        ("Maps to HPO", med_hpo, pct(med_hpo, med_total)),
        ("Maps to HPO by an exact-only route", number("meddra_maps_to_hpo_exact"), pct(number("meddra_maps_to_hpo_exact"), med_total)),
        ("Maps to HPO only through broader/related mappings", number("meddra_maps_to_hpo_broader_only"), pct(number("meddra_maps_to_hpo_broader_only"), med_total)),
    ]
    sno_rows = [
        ("Total unique codes", sno_total, "100%"),
        ("Maps to MONDO", sno_mondo, pct(sno_mondo, sno_total)),
        ("Maps to MONDO by an exact-only route", number("snomed_maps_to_mondo_exact"), pct(number("snomed_maps_to_mondo_exact"), sno_total)),
        ("Maps to MONDO only through broader/related mappings", number("snomed_maps_to_mondo_broader_only"), pct(number("snomed_maps_to_mondo_broader_only"), sno_total)),
        ("Maps to HPO", sno_hpo, pct(sno_hpo, sno_total)),
        ("Maps to HPO by an exact-only route", number("snomed_maps_to_hpo_exact"), pct(number("snomed_maps_to_hpo_exact"), sno_total)),
        ("Maps to HPO only through broader/related mappings", number("snomed_maps_to_hpo_broader_only"), pct(number("snomed_maps_to_hpo_broader_only"), sno_total)),
    ]

    medgen_rows = []
    for label, prefix, final_coverage in (
        ("Active SNOMED CT", "snomed", None),
        ("MONDO", "mondo", med_mondo),
        ("HPO", "hpo", med_hpo),
    ):
        if prefix == "snomed":
            gaining_targets = number("meddra_with_additional_active_snomed_via_medgen")
            newly_covered = number("meddra_newly_maps_to_active_snomed_via_medgen")
            novel_pairs = number("meddra_novel_active_snomed_target_pairs_via_medgen")
            exact_pairs = number("meddra_new_exact_snomed_target_pairs_via_medgen")
        else:
            gaining_targets = number(
                f"meddra_with_additional_{prefix}_targets_via_medgen"
            )
            newly_covered = number(f"meddra_newly_maps_to_{prefix}_via_medgen")
            novel_pairs = number(f"meddra_novel_{prefix}_target_pairs_via_medgen")
            exact_pairs = number(f"meddra_new_exact_{prefix}_target_pairs_via_medgen")
        broader_pairs = novel_pairs - exact_pairs
        share = pct(newly_covered, med_total)
        final_share = pct(newly_covered, final_coverage) if final_coverage is not None else "n/a"
        medgen_rows.append(
            (
                label,
                gaining_targets,
                newly_covered,
                share,
                novel_pairs,
                exact_pairs,
                broader_pairs,
                final_share,
            )
        )

    medgen_note = (
        "MedGen addition is measured by comparing the final mapping graph with the same graph after removing "
        "all MedGen edges. Newly covered codes had no route to that vocabulary without MedGen; novel target "
        "pairs count new code-to-target combinations."
    )

    parent_rows = []
    for label, prefix, final_coverage in (
        ("MONDO", "mondo", med_mondo),
        ("HPO", "hpo", med_hpo),
    ):
        gaining_targets = number(
            f"meddra_with_additional_{prefix}_targets_via_one_hop_snomed_parent"
        )
        newly_covered = number(
            f"meddra_newly_maps_to_{prefix}_via_one_hop_snomed_parent"
        )
        novel_pairs = number(
            f"meddra_novel_{prefix}_target_pairs_via_one_hop_snomed_parent"
        )
        parent_rows.append(
            (
                label,
                gaining_targets,
                newly_covered,
                pct(newly_covered, med_total),
                novel_pairs,
                pct(newly_covered, final_coverage),
            )
        )
    parent_note = (
        "One-hop parent addition starts from an accepted active SNOMED CT mapping and follows exactly one "
        "directed RF2 is-a relationship to an active parent. These routes are broader, never exact; traversal "
        "cannot continue to a second SNOMED parent. Generic ontology roots such as Clinical finding and Disease "
        "are excluded. After the parent, traversal may terminate at a directionally safe MONDO mapping or use "
        "the parent's fully specified-name CUI to terminate at MONDO/HPO; external-code fanout, synonym-only "
        "CUIs, and unsafe HPO xrefs are rejected."
    )

    alternative_section = ""
    if "strong_alternative_snomed_mappings_retained" in metrics:
        retained = number("strong_alternative_snomed_mappings_retained")
        retained_meddra = number(
            "meddra_codes_with_strong_alternative_snomed_mappings"
        )
        alternative_rows = []
        for label, prefix in (("MONDO", "mondo"), ("HPO", "hpo")):
            gaining = number(
                f"meddra_with_additional_{prefix}_targets_via_strong_alternative_snomed"
            )
            newly_covered = number(
                f"meddra_newly_maps_to_{prefix}_via_strong_alternative_snomed"
            )
            novel_pairs = number(
                f"meddra_novel_{prefix}_target_pairs_via_strong_alternative_snomed"
            )
            parent_pairs = number(
                f"meddra_novel_{prefix}_target_pairs_via_strong_alternative_snomed_parent"
            )
            alternative_rows.append(
                (
                    label,
                    gaining,
                    newly_covered,
                    pct(newly_covered, med_total),
                    novel_pairs,
                    parent_pairs,
                )
            )
        alternative_note = (
            f"{retained} alternative active SNOMED CT mappings across {retained_meddra} MedDRA codes passed "
            "all high-confidence gates: exact label agreement, same-CUI and string evidence, both UMLS "
            "MedDRA-to-SNOMED and SNOMED-to-MedDRA maps, plus MedGen or exact MONDO support. Manual and "
            "warning-bearing mappings are not expanded. Their one-hop parents use the same strict safety rules."
        )
        alternative_section = (
            "<h2>Coverage from Strong Alternative SNOMED Mappings</h2>"
            f"<p>{html.escape(alternative_note)}</p>"
            + html_table(
                [
                    "Target vocabulary",
                    "MedDRA codes gaining target(s)",
                    "Newly covered MedDRA codes",
                    "Share of all MedDRA codes",
                    "Novel target pairs",
                    "Novel pairs attributable to alternative parents",
                ],
                alternative_rows,
            )
        )

    mapped_mondo_total = number("min5_meddra_mapped_mondo_ids_total")
    in_cell = number("min5_meddra_mapped_mondo_ids_in_cell_kg")
    in_ncbi = number("min5_meddra_mapped_mondo_ids_in_ncbi_kg")
    kg_summary = (
        f"Of the {mapped_mondo_total} distinct MONDO IDs mapped from original "
        f"min5 MedDRA codes, {in_cell} ({pct(in_cell, mapped_mondo_total)}) are "
        f"included in CELL_KG and {in_ncbi} ({pct(in_ncbi, mapped_mondo_total)}) "
        "are included in NCBI_KG."
    )
    kg_rows = [
        ("Total distinct mapped MONDO IDs", mapped_mondo_total, "100%"),
        ("Included in CELL_KG", in_cell, pct(in_cell, mapped_mondo_total)),
        ("Included in NCBI_KG", in_ncbi, pct(in_ncbi, mapped_mondo_total)),
    ]

    def cprd_number(name: str) -> int:
        if name not in cprd_metrics:
            raise ValueError(f"Missing required CPRD coverage metric: {name}")
        return int(cprd_metrics[name])

    cprd_total = cprd_number("cprd_snomed_codes_total")
    cprd_meddra = cprd_number("cprd_snomed_codes_map_to_meddra")
    cprd_mondo = cprd_number("cprd_snomed_codes_map_to_mondo")
    cprd_summary = (
        f"{cprd_source_name} contains {cprd_total} distinct SNOMED CT codes. "
        f"{cprd_meddra} ({pct(cprd_meddra, cprd_total)}) map to MedDRA, "
        f"and {cprd_mondo} ({pct(cprd_mondo, cprd_total)}) map to MONDO."
    )
    cprd_rows = [
        ("Total unique CPRD SNOMED codes", cprd_total, "100%"),
        ("Active in UMLS SNOMEDCT_US", cprd_number("cprd_snomed_codes_active_in_umls"), pct(cprd_number("cprd_snomed_codes_active_in_umls"), cprd_total)),
        ("Maps to MedDRA", cprd_meddra, pct(cprd_meddra, cprd_total)),
        ("Maps to MONDO", cprd_mondo, pct(cprd_mondo, cprd_total)),
        ("Maps to MONDO by an exact-only route", cprd_number("cprd_snomed_codes_map_to_mondo_exact"), pct(cprd_number("cprd_snomed_codes_map_to_mondo_exact"), cprd_total)),
        ("Maps to MONDO only through broader/related mappings", cprd_number("cprd_snomed_codes_map_to_mondo_broader_only"), pct(cprd_number("cprd_snomed_codes_map_to_mondo_broader_only"), cprd_total)),
    ]

    css = """
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 24px; color: #202124; }
    h1 { font-size: 24px; margin-bottom: 12px; }
    h2 { font-size: 18px; margin-top: 28px; }
    p { max-width: 1100px; line-height: 1.5; }
    table { border-collapse: collapse; width: 100%; max-width: 1100px; margin: 12px 0 24px; font-size: 13px; }
    th, td { border: 1px solid #dadce0; padding: 7px 9px; text-align: left; vertical-align: top; }
    th { background: #f8f9fa; }
    """
    content = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Coverage Summary</title>
  <style>{css}</style>
</head>
<body>
  <h1>Coverage Summary</h1>
  <p>Expanded coverage includes exact routes plus clearly labeled broader or related routes. Exact-only coverage excludes SNOMED parent traversal and non-exact mapping predicates.</p>
  {html_table(["MedDRA summary", "Codes", "Share of total"], med_rows)}
  {html_table(["SNOMED summary", "Codes", "Share of total"], sno_rows)}
  <h2>Broader Coverage Added by One-Hop SNOMED Parents</h2>
  <p>{html.escape(parent_note)}</p>
  {html_table(["Target vocabulary", "MedDRA codes gaining target(s)", "Newly covered MedDRA codes", "Share of all MedDRA codes", "Novel target pairs", "Share of final vocabulary coverage"], parent_rows)}
  {alternative_section}
  <h2>Coverage Added by MedGen</h2>
  <p>{html.escape(medgen_note)}</p>
  {html_table(["Target vocabulary", "MedDRA codes gaining target(s)", "Newly covered MedDRA codes", "Share of all MedDRA codes", "Novel target pairs", "Exact novel pairs", "Broader/related-only novel pairs", "Share of final vocabulary coverage"], medgen_rows)}
  <h2>Knowledge Graph MONDO Inclusion</h2>
  <p>{html.escape(kg_summary)}</p>
  {html_table(["Mapped MONDO inclusion", "Codes", "Share of mapped MONDO IDs"], kg_rows)}
  <h2>CPRD SNOMED Mapping Coverage</h2>
  <p>{html.escape(cprd_summary)}</p>
  {html_table(["CPRD summary", "Codes", "Share of CPRD SNOMED codes"], cprd_rows)}
</body>
</html>
"""
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(content, encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--counts-csv",
        type=Path,
        default=REPO_ROOT / "outputs/reports/faers_glp1_2018q1_2026q1_report_min5_path_provenance_counts.csv",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "outputs/reports/faers_glp1_2018q1_2026q1_report_min5_coverage_summary.html",
    )
    parser.add_argument(
        "--cprd-counts-csv",
        type=Path,
        default=REPO_ROOT / "outputs/reports/cprd_snomed_mapping_coverage_counts.csv",
    )
    parser.add_argument(
        "--cprd-source",
        type=Path,
        default=REPO_ROOT / "AdverseEvents_v2.txt",
        help="Source path shown in the CPRD coverage summary.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    write_report(
        args.output,
        load_metrics(args.counts_csv),
        load_metrics(args.cprd_counts_csv),
        args.cprd_source.name,
    )
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
