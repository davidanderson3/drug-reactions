# GLP-1 Report Pipelines

This repo is surfaced around the two workflows that matter here:

- [`pipelines/glp1_faers`](/Users/andersondm2/faers/pipelines/glp1_faers): GLP-1 FAERS compare pipeline
- [`pipelines/glp1_dailymed`](/Users/andersondm2/faers/pipelines/glp1_dailymed): GLP-1 DailyMed label-concepts pipeline

Other historical or supporting workflows still exist in the repo, but these two pipelines own the report outputs most likely to be inspected.

## Start Here

If you want the FAERS compare workflow:

- use [`pipelines/glp1_faers/README.md`](/Users/andersondm2/faers/pipelines/glp1_faers/README.md)
- main build target: [`Makefile`](/Users/andersondm2/faers/Makefile:21)
- key report: [`outputs/reports/faers_glp1_report.html`](/Users/andersondm2/faers/outputs/reports/faers_glp1_report.html)

If you want the DailyMed label workflow:

- use [`pipelines/glp1_dailymed/README.md`](/Users/andersondm2/faers/pipelines/glp1_dailymed/README.md)
- main runner: [`scripts/build_dailymed_label_concepts_cache.py`](/Users/andersondm2/faers/scripts/build_dailymed_label_concepts_cache.py)
- key report: [`outputs/reports/drug_label_glp-1_reactions_indications.html`](/Users/andersondm2/faers/outputs/reports/drug_label_glp-1_reactions_indications.html)

## Active Files

The repo surface now keeps these report artifacts front-and-center:

- [`outputs/reports/faers_glp1_report.html`](/Users/andersondm2/faers/outputs/reports/faers_glp1_report.html)
- [`outputs/reports/faers_glp1_report_mdr_parent.html`](/Users/andersondm2/faers/outputs/reports/faers_glp1_report_mdr_parent.html)
- [`outputs/reports/faers_glp1_2018q1_2026q1_report_min5_path_provenance_report.html`](/Users/andersondm2/faers/outputs/reports/faers_glp1_2018q1_2026q1_report_min5_path_provenance_report.html)
- [`outputs/reports/drug_label_glp-1_reactions_indications.html`](/Users/andersondm2/faers/outputs/reports/drug_label_glp-1_reactions_indications.html)
- [`outputs/reviews/drug_label_glp-1_reactions_indications.csv`](/Users/andersondm2/faers/outputs/reviews/drug_label_glp-1_reactions_indications.csv)
- [`outputs/tables/faers_glp1_report_mapped.csv`](/Users/andersondm2/faers/outputs/tables/faers_glp1_report_mapped.csv)
- [`outputs/tables/faers_glp1_report_mapped_derivative.csv`](/Users/andersondm2/faers/outputs/tables/faers_glp1_report_mapped_derivative.csv)
- [`outputs/reports/faers_glp1_2018q1_2026q1_report_min5_path_provenance_paths.csv`](/Users/andersondm2/faers/outputs/reports/faers_glp1_2018q1_2026q1_report_min5_path_provenance_paths.csv)
- [`data/reference/glp1_target_drugs.csv`](/Users/andersondm2/faers/data/reference/glp1_target_drugs.csv)

## Pipeline Layout

Pipeline-first navigation lives under:

- [`pipelines/README.md`](/Users/andersondm2/faers/pipelines/README.md)
- [`pipelines/glp1_faers`](/Users/andersondm2/faers/pipelines/glp1_faers)
- [`pipelines/glp1_dailymed`](/Users/andersondm2/faers/pipelines/glp1_dailymed)

Each pipeline folder groups:

- `inputs/`: reference inputs
- `scripts/`: entry points and core build steps
- `outputs/`: current artifacts for inspection

## Notes

- The current GLP-1 drug reference is [`glp1_target_drugs.csv`](/Users/andersondm2/faers/data/reference/glp1_target_drugs.csv).
- The FAERS compare report is intended to summarize FAERS-derived reactions.
- The DailyMed report is intended to summarize label-derived indications and adverse reactions.
- Older or supporting workflows have been moved under [`pipelines/archive`](/Users/andersondm2/faers/pipelines/archive).
