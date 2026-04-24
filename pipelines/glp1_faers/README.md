# Archived GLP-1 FAERS Mapped-TSV Pipeline

This is the archived legacy dependency chain for the mapped-TSV GLP-1 FAERS report. It is retained for audit/debug work, but it no longer owns `outputs/reports/glp1_target_faers.html`.

## Artifacts

- Legacy mapped CSV:
  - `outputs/tables/faers_glp1_report_mapped.csv`
  - `outputs/tables/faers_glp1_report_mapped_derivative.csv`
- Archived legacy HTML report:
  - `outputs/archive/reports/glp1_target_faers_legacy_canonical.html`
- Archived legacy MedDRA-parent sidecar:
  - `outputs/archive/reports/glp1_target_faers_legacy_canonical_mdr_parent.html`
- Validation config:
  - `pipelines/glp1_faers/validation.json`
- Provenance sidecars:
  - `outputs/metadata/glp1_target_faers_mapped.provenance.json`
  - `outputs/metadata/glp1_target_faers_report.provenance.json`

## Direct Dependencies

The archived legacy HTML report depends on:

- `outputs/tables/faers_glp1_report_mapped.csv`
- `data/reference/glp1_target_drugs.csv`

The FAERS compare report is intended to summarize FAERS-derived reactions. It should not require DailyMed-derived
indication or adverse-reaction caches unless you explicitly run the report builder in the separate label-summary mode.

`faers_glp1_report_mapped.csv` depends on:

- `outputs/tables/glp1_target_faers_input.tsv`
- `scripts/map_drug_effect_pairs_snomed.py`
- UMLS caches and MRCONSO/MRREL inputs
- SNOMED candidate and parent caches

## Approved Commands

Use only these archived legacy targets for the mapped-TSV GLP-1 FAERS report:

- `make glp1-map-full`
- `make glp1-report`
- `make glp1-validate`
- `make glp1-refresh`

These targets rebuild to temporary files first, validate counts and required sections, then promote the outputs into the archive path.

## Ownership Guard

- `outputs/reports/glp1_target_faers.html` is reserved for the active FAERS report workflow and must not be overwritten by this pipeline.
- `make glp1-report` now writes only to `outputs/archive/reports/glp1_target_faers_legacy_canonical.html`.

## Script Tiers

- Full canonical mapper:
  - `scripts/map_drug_effect_pairs_snomed.py`
- Report builder:
  - `scripts/build_drug_effect_pairs_snomed_report.py`
- Validation gate:
  - `scripts/validate_glp1_faers_pipeline.py`
- Lower-fidelity overlay helper:
  - `scripts/build_faers_rxcui_meddra_snomed_mapped.py`

The overlay helper is not allowed to write the canonical GLP-1 mapped outputs unless explicitly overridden. That guard exists to prevent the exact overwrite that can inflate unmatched counts.
