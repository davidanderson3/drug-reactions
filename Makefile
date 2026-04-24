.PHONY: glp1-map-full glp1-report glp1-validate glp1-refresh

PYTHON ?= python3
GLP1_INPUT_TSV := outputs/tables/glp1_target_faers_input.tsv
GLP1_MAPPED_CSV := outputs/tables/faers_glp1_report_mapped.csv
GLP1_MAPPED_DERIVATIVE_CSV := outputs/tables/faers_glp1_report_mapped_derivative.csv
GLP1_REPORT_HTML := outputs/reports/faers_glp1_report.html
GLP1_REPORT_MDR_PARENT_HTML := outputs/reports/faers_glp1_report_mdr_parent.html
GLP1_REFERENCE_COUNTS := data/reference/glp1_target_drugs.csv
GLP1_VALIDATION_CONFIG := pipelines/glp1_faers/validation.json
GLP1_MAPPED_PROVENANCE := outputs/metadata/glp1_target_faers_mapped.provenance.json
GLP1_REPORT_PROVENANCE := outputs/metadata/glp1_target_faers_report.provenance.json

glp1-map-full:
	@set -e; \
	tmp_csv="$$(mktemp outputs/tables/faers_glp1_report_mapped.tmp.XXXXXX.csv)"; \
	trap 'rm -f "$$tmp_csv"' EXIT; \
	$(PYTHON) scripts/map_drug_effect_pairs_snomed.py --in "$(GLP1_INPUT_TSV)" --out "$$tmp_csv" --in-delimiter '\t' --out-delimiter ','; \
	$(PYTHON) scripts/validate_glp1_faers_pipeline.py --mapped-tsv "$$tmp_csv" --config "$(GLP1_VALIDATION_CONFIG)" --mapped-provenance-out "$(GLP1_MAPPED_PROVENANCE)"; \
	mv "$$tmp_csv" "$(GLP1_MAPPED_CSV)"; \
	$(PYTHON) scripts/export_faers_glp1_report_mapped_derivative.py --in "$(GLP1_MAPPED_CSV)" --out "$(GLP1_MAPPED_DERIVATIVE_CSV)"

glp1-report:
	@set -e; \
	mkdir -p "$(dir $(GLP1_REPORT_HTML))"; \
	tmp_html="$$(mktemp outputs/reports/faers_glp1_report.tmp.XXXXXX.html)"; \
	tmp_mdr_parent="$${tmp_html%.html}_mdr_parent.html"; \
	final_unmatched_choices="$(GLP1_REPORT_HTML:.html=_unmatched_choices.tsv)"; \
	trap 'rm -f "$$tmp_html" "$$tmp_mdr_parent"' EXIT; \
	$(PYTHON) scripts/validate_glp1_faers_pipeline.py --mapped-tsv "$(GLP1_MAPPED_CSV)" --config "$(GLP1_VALIDATION_CONFIG)" --mapped-provenance-out "$(GLP1_MAPPED_PROVENANCE)"; \
	$(PYTHON) scripts/build_drug_effect_pairs_snomed_report.py --in "$(GLP1_MAPPED_CSV)" --out "$$tmp_html" --unmatched-choice-out "$$final_unmatched_choices" --delimiter ',' --title 'GLP-1 Target FAERS Mapping Summary' --ingredient-column ingredient_names --drug-summary-mode matched --reference-counts "$(GLP1_REFERENCE_COUNTS)"; \
	$(PYTHON) scripts/validate_glp1_faers_pipeline.py --mapped-tsv "$(GLP1_MAPPED_CSV)" --report-html "$$tmp_html" --config "$(GLP1_VALIDATION_CONFIG)" --mapped-provenance-out "$(GLP1_MAPPED_PROVENANCE)" --report-provenance-out "$(GLP1_REPORT_PROVENANCE)"; \
	[ ! -f "$$tmp_mdr_parent" ] || mv "$$tmp_mdr_parent" "$(GLP1_REPORT_MDR_PARENT_HTML)"; \
	mv "$$tmp_html" "$(GLP1_REPORT_HTML)"

glp1-validate:
	$(PYTHON) scripts/validate_glp1_faers_pipeline.py --mapped-tsv "$(GLP1_MAPPED_CSV)" --report-html "$(GLP1_REPORT_HTML)" --config "$(GLP1_VALIDATION_CONFIG)" --mapped-provenance-out "$(GLP1_MAPPED_PROVENANCE)" --report-provenance-out "$(GLP1_REPORT_PROVENANCE)"

glp1-refresh: glp1-map-full glp1-report
