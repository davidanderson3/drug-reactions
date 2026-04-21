# GLP-1 FAERS Pipeline

This is the canonical dependency chain for the GLP-1 FAERS mapping report.

## Artifacts

- Canonical mapped TSV:
  - `outputs/tables/glp1_target_faers_mapped.tsv`
- Canonical HTML report:
  - `outputs/reports/glp1_target_faers.html`
- Validation config:
  - `pipelines/glp1_faers/validation.json`
- Provenance sidecars:
  - `outputs/metadata/glp1_target_faers_mapped.provenance.json`
  - `outputs/metadata/glp1_target_faers_report.provenance.json`

## Direct Dependencies

`glp1_target_faers.html` depends on:

- `outputs/tables/glp1_target_faers_mapped.tsv`
- `data/reference/glp1_target_drugs.csv`
- current DailyMed adverse-reaction caches used by the report builder

`glp1_target_faers_mapped.tsv` depends on:

- `outputs/tables/glp1_target_faers_input.tsv`
- `scripts/map_drug_effect_pairs_snomed.py`
- UMLS caches and MRCONSO/MRREL inputs
- SNOMED candidate and parent caches

## Approved Commands

Use only these canonical targets for the GLP-1 FAERS report:

- `make glp1-map-full`
- `make glp1-report`
- `make glp1-validate`
- `make glp1-refresh`

These targets rebuild to temporary files first, validate counts and required sections, then promote the outputs into place.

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
