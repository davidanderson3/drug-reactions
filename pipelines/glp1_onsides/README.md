# GLP-1 OnSIDES

Primary goal: build and inspect the current GLP-1 OnSIDES label-evidence outputs.

Main entry points:

- `scripts/build_fresh_onsides_glp1_report.py`: fresh US DailyMed-based rerun path
- `scripts/build_nsides_source_reports.py`: split combined nSIDES output into OnSIDES/OFFSIDES report artifacts
- `scripts/build_openfda_label_qa.py`: third-party openFDA section-presence QA for the current GLP-1 label set

Key artifacts:

- `outputs/dailymed_GLP-1_reactions.html`
- `outputs/dailymed_openfda_label_qa.html`
- `outputs/glp1_target_nsides.html`
- `outputs/onsides_drug_effect_pairs.csv`
- `outputs/onsides_drug_effect_pairs_snomed.csv`
- `outputs/glp1_target_nsides.csv`

Reference input:

- `inputs/glp1_target_drugs.csv`
