# GLP-1 DailyMed Label Pipeline

Primary goal: build and inspect the DailyMed-derived GLP-1 label report artifacts.

Main entry points:

- `scripts/build_dailymed_label_concepts_cache.py`: refresh current DailyMed label caches, unified concept tables, and downstream report outputs
- `scripts/build_dailymed_label_concepts_report.py`: render the HTML report from the unified DailyMed concept CSVs
- `scripts/build_dailymed_full_label_cache.py`: fetch current DailyMed full-label section structure
- `scripts/build_dailymed_indications_cache.py`: fetch current DailyMed indication sections
- `scripts/build_dailymed_adverse_reactions_cache.py`: fetch current DailyMed adverse-reaction sections

Key artifacts:

- `outputs/reports/drug_label_glp-1_reactions_indications.html`
- `outputs/reviews/drug_label_glp-1_reactions_indications.csv`
- `outputs/reviews/drug_label_glp-1_reactions_indications_core.csv`
- `outputs/cache/dailymed_label_concepts.csv`
- `outputs/cache/dailymed_label_concept_summary.csv`

Reference input:

- `data/reference/glp1_target_drugs.csv`

Notes:

- This is the DailyMed label-text workflow. It is separate from the FAERS compare pipeline.
- The filtered report `drug_label_glp-1_reactions_indications.html` is produced by the downstream refresh inside `build_dailymed_label_concepts_cache.py`.
- That filtered GLP-1 output includes indications, adverse reactions, and boxed warnings.
