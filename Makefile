.PHONY: glp1-map-full glp1-report glp1-validate glp1-refresh

PYTHON ?= python3
GLP1_INPUT_TSV := outputs/tables/glp1_target_faers_input.tsv
GLP1_MAPPED_TSV := outputs/tables/glp1_target_faers_mapped.tsv
GLP1_REPORT_HTML := outputs/reports/glp1_target_faers.html
GLP1_REFERENCE_COUNTS := data/reference/glp1_target_drugs.csv
GLP1_VALIDATION_CONFIG := pipelines/glp1_faers/validation.json
GLP1_MAPPED_PROVENANCE := outputs/metadata/glp1_target_faers_mapped.provenance.json
GLP1_REPORT_PROVENANCE := outputs/metadata/glp1_target_faers_report.provenance.json

glp1-map-full:
	@set -e; \
	tmp_tsv="$$(mktemp outputs/tables/glp1_target_faers_mapped.tmp.XXXXXX.tsv)"; \
	trap 'rm -f "$$tmp_tsv"' EXIT; \
	$(PYTHON) scripts/map_drug_effect_pairs_snomed.py --in "$(GLP1_INPUT_TSV)" --out "$$tmp_tsv" --in-delimiter '\t' --out-delimiter '\t'; \
	$(PYTHON) scripts/validate_glp1_faers_pipeline.py --mapped-tsv "$$tmp_tsv" --config "$(GLP1_VALIDATION_CONFIG)" --mapped-provenance-out "$(GLP1_MAPPED_PROVENANCE)"; \
	mv "$$tmp_tsv" "$(GLP1_MAPPED_TSV)"

glp1-report:
	@set -e; \
	tmp_html="$$(mktemp outputs/reports/glp1_target_faers.tmp.XXXXXX.html)"; \
	trap 'rm -f "$$tmp_html"' EXIT; \
	$(PYTHON) scripts/validate_glp1_faers_pipeline.py --mapped-tsv "$(GLP1_MAPPED_TSV)" --config "$(GLP1_VALIDATION_CONFIG)" --mapped-provenance-out "$(GLP1_MAPPED_PROVENANCE)"; \
	$(PYTHON) scripts/build_drug_effect_pairs_snomed_report.py --in "$(GLP1_MAPPED_TSV)" --out "$$tmp_html" --delimiter '\t' --title 'GLP-1 Target FAERS Mapping Summary' --ingredient-column ingredient_names --drug-summary-mode reactions --reference-counts "$(GLP1_REFERENCE_COUNTS)"; \
	$(PYTHON) scripts/validate_glp1_faers_pipeline.py --mapped-tsv "$(GLP1_MAPPED_TSV)" --report-html "$$tmp_html" --config "$(GLP1_VALIDATION_CONFIG)" --mapped-provenance-out "$(GLP1_MAPPED_PROVENANCE)" --report-provenance-out "$(GLP1_REPORT_PROVENANCE)"; \
	mv "$$tmp_html" "$(GLP1_REPORT_HTML)"

glp1-validate:
	$(PYTHON) scripts/validate_glp1_faers_pipeline.py --mapped-tsv "$(GLP1_MAPPED_TSV)" --report-html "$(GLP1_REPORT_HTML)" --config "$(GLP1_VALIDATION_CONFIG)" --mapped-provenance-out "$(GLP1_MAPPED_PROVENANCE)" --report-provenance-out "$(GLP1_REPORT_PROVENANCE)"

glp1-refresh: glp1-map-full glp1-report
