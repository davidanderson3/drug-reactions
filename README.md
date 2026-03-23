# FAERS / nSIDES Mapping Pipeline

This repo builds drug-effect tables from two sources:

- FAERS adverse event data
- nSIDES label and OFFSIDES data

It normalizes drugs to RxNorm ingredients, maps MedDRA effects to SNOMED, and produces:

- tabular outputs for downstream analysis
- HTML summary reports
- optional Excel workbooks

## Main Outputs

- `outputs/tables/faers_rxcui_meddra_snomed_pairs.tsv`
- `outputs/tables/faers_rxcui_meddra_snomed_pairs_mapped.tsv`
- `outputs/reports/faers.html`
- `nSIDES for REAL-KG/drug_effect_pairs_snomed.csv`
- `nSIDES for REAL-KG/drug_effect_pairs_snomed_report.html`
- `outputs/reports/nsides.html`
- `outputs/workbooks/faers.xlsx`
- `outputs/workbooks/nsides.xlsx`

## Core Workflows

### Shared MedDRA -> SNOMED Mapping Base

Build the combined mapping table and mapping summary:

```sh
python3 scripts/rebuild_snomed_combined.py
```

Key outputs:

- `outputs/tables/snomed_combined_codes.tsv`
- `outputs/reports/snomed_combined_coverage_report.txt`
- `outputs/reports/snomed_mapping_summary.md`

### nSIDES

Build the base ingredient/effect table:

```sh
python3 scripts/build_drugs_label_offsides_report.py
```

Add SNOMED mappings:

```sh
python3 scripts/map_drug_effect_pairs_snomed.py
```

Build the HTML report:

```sh
python3 scripts/build_drug_effect_pairs_snomed_report.py
```

### FAERS

Extract coded FAERS rows:

```sh
python3 scripts/extract_drug_reac_json.py
```

Build precomputed JSONL tables:

```sh
python3 scripts/precompute_tables.py
```

Export ingredient/MedDRA pairs:

```sh
python3 scripts/export_faers_rxcui_meddra_snomed_pairs.py
```

Add SNOMED mappings:

```sh
python3 scripts/build_faers_rxcui_meddra_snomed_mapped.py
```

Build the FAERS HTML report with the generic report builder:

```sh
python3 scripts/build_drug_effect_pairs_snomed_report.py
```

## Required External Inputs

The pipeline depends on local copies of:

- UMLS `MRCONSO.RRF` and `MRREL.RRF`
- FAERS ASCII quarterly files
- OHDSI / Athena vocabulary files
- `MedDRA - SNOMED Map.csv`
- `SNOMED - MedDRA Map.csv`
- the nSIDES source bundle under `nSIDES for REAL-KG/`

If a required file is missing, the active scripts now exit with instructions showing what file is missing, how to obtain it, and which CLI flag overrides the default path.

## Important Scripts

- `scripts/rebuild_snomed_combined.py`: shared mapping base
- `scripts/build_drugs_label_offsides_report.py`: nSIDES base table
- `scripts/map_drug_effect_pairs_snomed.py`: nSIDES SNOMED mapping
- `scripts/extract_drug_reac_json.py`: FAERS raw extraction
- `scripts/precompute_tables.py`: FAERS precomputed tables
- `scripts/export_faers_rxcui_meddra_snomed_pairs.py`: FAERS pair export
- `scripts/build_faers_rxcui_meddra_snomed_mapped.py`: FAERS SNOMED mapping
- `scripts/build_drug_effect_pairs_snomed_report.py`: shared HTML report builder
- `scripts/build_mapping_workbook.py`: workbook writer

## Notes

- The main active workflows are the FAERS pipeline, the nSIDES pipeline, and the shared MedDRA/SNOMED mapping rebuild.
- Some older utility scripts remain in `scripts/`, but they are not required for the primary outputs above.
