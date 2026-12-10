# AGENTS.md

## Repository Scope

This repo is organized around two active GLP-1 report workflows:

- FAERS compare workflow: `pipelines/glp1_faers/`
- DailyMed label-concepts workflow: `pipelines/glp1_dailymed/`

Start with `README.md`, then read the relevant pipeline README before changing commands, reports, or generated artifacts.

## FAERS Workflow

Use `pipelines/glp1_faers/README.md` and `Makefile` as the source of truth for FAERS commands.

Primary mapped-report targets:

- `make glp1-map-full`
- `make glp1-report`
- `make glp1-validate`
- `make glp1-refresh`

Four-ingredient FAERS export targets:

- `make glp1-faers-pairs`
- `make glp1-faers-pair-counts`
- `make glp1-faers-event-report-counts`
- `make glp1-faers-pair-counts-all`

Raw/precompute path targets are slower and should only be used when the task calls for rebuilding from raw FAERS inputs:

- `make glp1-faers-coded-jsonl`
- `make glp1-faers-pairs-precompute`
- `make glp1-faers-pairs-raw`
- `make glp1-faers-map-raw`
- `make glp1-faers-raw-report`

Key FAERS artifacts:

- `outputs/reports/faers_glp1_report.html`
- `outputs/reports/faers_glp1_report_mdr_parent.html`
- `outputs/reports/faers_glp1_2018q1_2026q1_report.html`
- `outputs/tables/faers_glp1_report_mapped.csv`
- `outputs/tables/faers_glp1_report_mapped_derivative.csv`
- `outputs/tables/faers_glp1_ingredient_adverse_event_pairs.tsv`
- `outputs/tables/faers_glp1_ingredient_adverse_event_pair_counts.tsv`
- `outputs/tables/faers_glp1_ingredient_adverse_event_report_counts.tsv`
- `outputs/tables/faers_glp1_ingredient_adverse_event_pair_counts_all_faers_comparator.tsv`
- `data/reference/glp1_target_drugs.csv`
- `data/reference/glp1_faers_target_drugs.csv`
- `pipelines/glp1_faers/validation.json`

FAERS guardrails:

- Do not overwrite `outputs/reports/glp1_target_faers.html` from the archived mapped-TSV pipeline.
- Treat the FAERS compare workflow as separate from the DailyMed label workflow unless the task explicitly asks to compare or combine them.
- Run `make glp1-validate` after changing the mapped FAERS report inputs, mapper behavior, report rendering, or validation thresholds.
- Many FAERS targets depend on local raw data, UMLS/RxNorm paths, or OneDrive source files. If a dependency is missing, report the missing path and the target that required it instead of substituting unrelated data.

## Terminology Authority

- For MedDRA, SNOMED CT, RxNorm, or other UMLS vocabulary questions, validate code identity, vocabulary membership, preferred terms, suppression status, and relationships against the configured UMLS release first. Use `MRCONSO.RRF` for concepts/terms and `MRREL.RRF` for relationships; the default paths are configured by `GLP1_MRCONSO` and `GLP1_MRREL` in the `Makefile`.
- When checking a reviewed SNOMED CT identifier, inspect its `SNOMEDCT_US` rows in `MRCONSO.RRF`, including `SCUI`, `CODE`, `TTY`, `ISPREF`, and `SUPPRESS`.
- Do not use OHDSI `CONCEPT.csv`, `CONCEPT_RELATIONSHIP.csv`, or OMOP `standard_concept` status as the authority for whether a SNOMED CT code exists, is active, or belongs to SNOMED CT. OHDSI may be used only when the task specifically concerns OMOP/OHDSI mappings.
- If terminology sources disagree, report the UMLS release and path checked, the exact UMLS evidence, and the disagreement instead of substituting an OHDSI conclusion.

## DailyMed Workflow

Use `pipelines/glp1_dailymed/README.md` as the source of truth for the label workflow.

Main entry points:

- `scripts/build_dailymed_label_concepts_cache.py`
- `scripts/build_dailymed_label_concepts_report.py`
- `scripts/build_dailymed_full_label_cache.py`
- `scripts/build_dailymed_indications_cache.py`
- `scripts/build_dailymed_adverse_reactions_cache.py`

Key DailyMed artifacts:

- `outputs/reports/drug_label_glp-1_reactions_indications.html`
- `outputs/reviews/drug_label_glp-1_reactions_indications.csv`
- `outputs/reviews/drug_label_glp-1_reactions_indications_core.csv`
- `outputs/cache/dailymed_label_concepts.csv`
- `outputs/cache/dailymed_label_concept_summary.csv`
- `data/reference/glp1_target_drugs.csv`

DailyMed guardrails:

- This workflow summarizes label-derived indications, adverse reactions, and boxed warnings.
- Do not use DailyMed adverse-reaction or indication caches as FAERS inputs unless the task explicitly asks for label-summary mode or a cross-source comparison.

## Testing And Validation

Prefer focused tests for the files changed. Existing tests live under `tests/`.

Useful commands:

- `python3 -m pytest tests/test_validate_glp1_faers_pipeline.py`
- `python3 -m pytest tests/test_export_faers_pairs.py`
- `python3 -m pytest tests/test_map_drug_effect_pairs_snomed.py`
- `python3 -m pytest tests/test_dailymed_label_concepts.py`
- `python3 -m pytest tests/test_dailymed_glp1_canonical_concepts.py`

For broad changes, run the relevant make validation target and the focused pytest files covering the changed scripts.

## Generated Artifacts

This repo contains generated reports, tables, reviews, caches, and metadata under `outputs/`. Before editing or regenerating them:

- Check the relevant pipeline README and Makefile target.
- Prefer pipeline commands over manual edits.
- Preserve unrelated existing changes in the worktree.
- Do not clean, delete, or regenerate broad output directories unless the task explicitly asks for that scope.

If unsure, ask questions.
