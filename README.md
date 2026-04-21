# GLP-1 Evidence Pipelines

This repo is now surfaced around the two workflows that matter most here:

- [`pipelines/glp1_onsides`](/Users/andersondm2/faers/pipelines/glp1_onsides): GLP-1 OnSIDES label-evidence pipeline
- [`pipelines/glp1_offsides`](/Users/andersondm2/faers/pipelines/glp1_offsides): GLP-1 OFFSIDES reporting-signal pipeline
- [`pipelines/glp1_faers`](/Users/andersondm2/faers/pipelines/glp1_faers): canonical GLP-1 FAERS mapping/report pipeline

Everything else is still available, but older outputs have been moved under [`outputs/archive`](/Users/andersondm2/faers/outputs/archive) so the active pipeline files stay front-and-center.

## Start Here

If you want the current GLP-1 OnSIDES workflow:

- use [`pipelines/glp1_onsides/README.md`](/Users/andersondm2/faers/pipelines/glp1_onsides/README.md)
- main runner: [`scripts/build_fresh_onsides_glp1_report.py`](/Users/andersondm2/faers/scripts/build_fresh_onsides_glp1_report.py)
- third-party QA: [`scripts/build_openfda_label_qa.py`](/Users/andersondm2/faers/scripts/build_openfda_label_qa.py)
- key report: [`outputs/reports/dailymed_GLP-1_reactions.html`](/Users/andersondm2/faers/outputs/reports/dailymed_GLP-1_reactions.html)

If you want the current GLP-1 OFFSIDES workflow:

- use [`pipelines/glp1_offsides/README.md`](/Users/andersondm2/faers/pipelines/glp1_offsides/README.md)
- main runner: [`scripts/build_fresh_offsides_glp1_report.py`](/Users/andersondm2/faers/scripts/build_fresh_offsides_glp1_report.py)
- key report: [`outputs/reports/offsides.html`](/Users/andersondm2/faers/outputs/reports/offsides.html)

## Active Files

The repo surface now keeps these active artifacts in place:

- [`outputs/reports/dailymed_GLP-1_reactions.html`](/Users/andersondm2/faers/outputs/reports/dailymed_GLP-1_reactions.html)
- [`outputs/reports/dailymed_openfda_label_qa.html`](/Users/andersondm2/faers/outputs/reports/dailymed_openfda_label_qa.html)
- [`outputs/reports/offsides.html`](/Users/andersondm2/faers/outputs/reports/offsides.html)
- [`outputs/reports/glp1_target_nsides.html`](/Users/andersondm2/faers/outputs/reports/glp1_target_nsides.html)
- [`outputs/reports/glp1_target_faers.html`](/Users/andersondm2/faers/outputs/reports/glp1_target_faers.html)
- [`outputs/tables/onsides_drug_effect_pairs.csv`](/Users/andersondm2/faers/outputs/tables/onsides_drug_effect_pairs.csv)
- [`outputs/tables/onsides_drug_effect_pairs_snomed.csv`](/Users/andersondm2/faers/outputs/tables/onsides_drug_effect_pairs_snomed.csv)
- [`outputs/tables/offsides_drug_effect_pairs.csv`](/Users/andersondm2/faers/outputs/tables/offsides_drug_effect_pairs.csv)
- [`outputs/tables/offsides_drug_effect_pairs_snomed.csv`](/Users/andersondm2/faers/outputs/tables/offsides_drug_effect_pairs_snomed.csv)
- [`outputs/tables/glp1_target_nsides.csv`](/Users/andersondm2/faers/outputs/tables/glp1_target_nsides.csv)
- [`outputs/tables/glp1_target_faers.csv`](/Users/andersondm2/faers/outputs/tables/glp1_target_faers.csv)
- [`data/reference/glp1_target_drugs.csv`](/Users/andersondm2/faers/data/reference/glp1_target_drugs.csv)

## Pipeline Layout

Pipeline-first navigation lives under:

- [`pipelines/README.md`](/Users/andersondm2/faers/pipelines/README.md)
- [`pipelines/glp1_onsides`](/Users/andersondm2/faers/pipelines/glp1_onsides)
- [`pipelines/glp1_offsides`](/Users/andersondm2/faers/pipelines/glp1_offsides)
- [`pipelines/glp1_faers`](/Users/andersondm2/faers/pipelines/glp1_faers)

Each pipeline folder groups:

- `inputs/`: reference inputs
- `scripts/`: entry points and core build steps
- `outputs/`: current artifacts for inspection

## Canonical GLP-1 FAERS Commands

Use the checked-in `Makefile` targets for the canonical GLP-1 FAERS report path:

- `make glp1-map-full`
- `make glp1-report`
- `make glp1-validate`
- `make glp1-refresh`

These targets rebuild to temporary files first, validate row counts and required sections, then promote the outputs into place.

## Notes

- The current GLP-1 drug reference is [`glp1_target_drugs.csv`](/Users/andersondm2/faers/data/reference/glp1_target_drugs.csv).
- The fresh OnSIDES GLP-1 path is wired through the local [`onsides/`](/Users/andersondm2/faers/onsides) US DailyMed rerun workflow.
- The openFDA cross-check script builds section-presence QA artifacts under [`outputs/reviews/dailymed_openfda_label_qa.csv`](/Users/andersondm2/faers/outputs/reviews/dailymed_openfda_label_qa.csv) and [`outputs/reports/dailymed_openfda_label_qa.html`](/Users/andersondm2/faers/outputs/reports/dailymed_openfda_label_qa.html).
- Older mixed workflow outputs were intentionally moved to [`outputs/archive`](/Users/andersondm2/faers/outputs/archive) to reduce clutter.
