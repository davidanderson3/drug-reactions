# GLP-1 OFFSIDES

Primary goal: build and inspect the current GLP-1 OFFSIDES reporting-signal outputs.

Main entry points:

- `scripts/build_fresh_offsides_glp1_report.py`: fresh GLP-1 OFFSIDES rerun path
- `scripts/map_drug_effect_pairs_snomed.py`: SNOMED mapping step for OFFSIDES-derived pairs

Key artifacts:

- `outputs/offsides.html`
- `outputs/offsides_drug_effect_pairs.csv`
- `outputs/offsides_drug_effect_pairs_snomed.csv`

Reference input:

- `inputs/glp1_target_drugs.csv`
