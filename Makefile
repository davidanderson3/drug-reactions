.PHONY: glp1-map-full glp1-medgen-refresh glp1-apply-manual-reviews glp1-repair-umls-matches glp1-audit-manager-release glp1-report glp1-report-min5-filter glp1-report-min5-unmatched glp1-report-min5-mondo-hpo glp1-report-min5-path-provenance glp1-report-min5-parent-review glp1-cprd-mapping-coverage glp1-cprd-snomed-to-mondo glp1-faers-cprd-union-xlsx glp1-faers-cprd-parent-evaluation glp1-faers-cprd-cell-kg-parent-report glp1-mondo-snomed-bridge glp1-cross-kg-mapping-files glp1-report-min5-coverage-summary glp1-report-min5-latest glp1-validate glp1-refresh glp1-faers-coded-jsonl glp1-faers-pairs-precompute glp1-faers-pairs glp1-faers-pair-counts glp1-faers-event-report-counts glp1-faers-four-ingredient-report-counts glp1-faers-pair-counts-all glp1-faers-pairs-raw glp1-faers-map-raw glp1-faers-raw-report mondo-meddra-provenance-report

PYTHON ?= python3
GLP1_INPUT_TSV := outputs/tables/glp1_target_faers_input.tsv
GLP1_MAPPED_CSV := outputs/tables/faers_glp1_report_mapped.csv
GLP1_MAPPED_DERIVATIVE_CSV := outputs/tables/faers_glp1_report_mapped_derivative.csv
GLP1_REPORT_MIN5_MAPPED_CSV = outputs/tables/faers_glp1_$(GLP1_FAERS_PERIOD)_report_min5_mapped.csv
GLP1_REPORT_MIN5_UNMATCHED_HTML = outputs/reports/faers_glp1_$(GLP1_FAERS_PERIOD)_report_min5_unmatched_suggestions.html
GLP1_REPORT_MIN5_UNMATCHED_MDR_PARENT_HTML = outputs/reports/faers_glp1_$(GLP1_FAERS_PERIOD)_report_min5_unmatched_suggestions_mdr_parent.html
GLP1_REPORT_MIN5_UNMATCHED_CHOICES = outputs/reports/faers_glp1_$(GLP1_FAERS_PERIOD)_report_min5_unmatched_choices.tsv
GLP1_REPORT_MIN5_UNMATCHED_TOP5_CSV = outputs/reports/faers_glp1_$(GLP1_FAERS_PERIOD)_report_min5_unmatched_top5.csv
GLP1_REPORT_MIN5_UNMATCHED_XLSX = outputs/reports/faers_glp1_$(GLP1_FAERS_PERIOD)_report_min5_unmatched_suggestions.xlsx
GLP1_REPORT_MIN5_MAPPINGS_TO_CHECK_XLSX = outputs/reports/faers_glp1_$(GLP1_FAERS_PERIOD)_report_min5_mappings_to_check.xlsx
GLP1_REPORT_MIN5_MEDDRA_SUMMARY_XLSX = outputs/reports/faers_glp1_$(GLP1_FAERS_PERIOD)_report_min5_meddra_code_summary.xlsx
GLP1_REPORT_LATEST_DIR := outputs/reports/latest
GLP1_REPORT_HTML := outputs/reports/faers_glp1_report.html
GLP1_REPORT_MDR_PARENT_HTML := outputs/reports/faers_glp1_report_mdr_parent.html
GLP1_REPORT_MIN5_MONDO_HPO_HTML = outputs/reports/faers_glp1_$(GLP1_FAERS_PERIOD)_report_min5_mondo_hpo.html
GLP1_REPORT_MIN5_MONDO_HPO_MDR_PARENT_HTML = outputs/reports/faers_glp1_$(GLP1_FAERS_PERIOD)_report_min5_mondo_hpo_mdr_parent.html
GLP1_REPORT_MIN5_MONDO_HPO_PROVENANCE = outputs/metadata/faers_glp1_$(GLP1_FAERS_PERIOD)_report_min5_mondo_hpo.provenance.json
GLP1_REPORT_MIN5_PATH_PROVENANCE_PREFIX = outputs/reports/faers_glp1_$(GLP1_FAERS_PERIOD)_report_min5_path_provenance
GLP1_REPORT_MIN5_PATH_PROVENANCE_HTML = $(GLP1_REPORT_MIN5_PATH_PROVENANCE_PREFIX)_report.html
GLP1_REPORT_MIN5_PATH_PROVENANCE_SUMMARY_CSV = $(GLP1_REPORT_MIN5_PATH_PROVENANCE_PREFIX)_summary.csv
GLP1_REPORT_MIN5_PATH_PROVENANCE_PATHS_CSV = $(GLP1_REPORT_MIN5_PATH_PROVENANCE_PREFIX)_paths.csv
GLP1_REPORT_MIN5_PATH_PROVENANCE_COUNTS_CSV = $(GLP1_REPORT_MIN5_PATH_PROVENANCE_PREFIX)_counts.csv
GLP1_REPORT_MIN5_MEDGEN_DELTA_CSV = $(GLP1_REPORT_MIN5_PATH_PROVENANCE_PREFIX)_medgen_delta.csv
GLP1_REPORT_MIN5_KG_MONDO_COVERAGE_CSV = $(GLP1_REPORT_MIN5_PATH_PROVENANCE_PREFIX)_kg_mondo_coverage.csv
GLP1_REPORT_MIN5_STRONG_ALTERNATIVE_SNOMED_CSV = $(GLP1_REPORT_MIN5_PATH_PROVENANCE_PREFIX)_strong_alternative_snomed.csv
GLP1_REPORT_MIN5_SNOMED_PARENT_REVIEW_CSV = $(GLP1_REPORT_MIN5_PATH_PROVENANCE_PREFIX)_snomed_parent_review.csv
GLP1_REPORT_MIN5_SNOMED_PARENT_REVIEW_HTML = $(GLP1_REPORT_MIN5_PATH_PROVENANCE_PREFIX)_snomed_parent_review.html
GLP1_REPORT_MIN5_COVERAGE_SUMMARY_HTML = outputs/reports/faers_glp1_$(GLP1_FAERS_PERIOD)_report_min5_coverage_summary.html
GLP1_CPRD_SNOMED = AdverseEvents_v2.txt
GLP1_CPRD_MAPPING_COVERAGE_CSV = outputs/reports/cprd_snomed_mapping_coverage.csv
GLP1_CPRD_MAPPING_COVERAGE_COUNTS_CSV = outputs/reports/cprd_snomed_mapping_coverage_counts.csv
GLP1_CPRD_HPO_MAPPING_XLSX = outputs/reports/clinical_findings_snomed_hpo_mondo.xlsx
GLP1_CPRD_SNOMED_TO_MONDO_XLSX = outputs/reports/cprd_v2_snomed_to_mondo.xlsx
GLP1_CPRD_SNOMED_TO_MONDO_HTML = outputs/reports/cprd_v2_snomed_to_mondo.html
GLP1_FAERS_CPRD_SNOMED_UNION_XLSX = outputs/reports/faers_cprd_v2_snomed_union_min5_mondo_hpo.xlsx
GLP1_CROSS_KG_MAPPING_DIR := outputs/reports/cross_kg_mapping_files
GLP1_CROSS_KG_MAPPING_EXCLUSIONS := data/reference/cross_kg_mondo_snomed_exclusions.csv
GLP1_FAERS_CPRD_PARENT_COUNTS := outputs/reports/faers_cprd_v2_parent_coverage_counts.csv
GLP1_FAERS_CPRD_PARENT_REVIEW := outputs/reports/faers_cprd_v2_mondo_parent_review.csv
GLP1_FAERS_CPRD_CELL_KG_PARENT_HTML := $(GLP1_CROSS_KG_MAPPING_DIR)/faers_cprd_v2_cell_kg_snomed_parent_delta.html
GLP1_FAERS_CPRD_CELL_KG_PARENT_XLSX := $(GLP1_CROSS_KG_MAPPING_DIR)/faers_cprd_v2_cell_kg_snomed_parent_delta.xlsx
GLP1_REFERENCE_COUNTS := data/reference/glp1_target_drugs.csv
GLP1_NCBI_KG_MONDO := NCBI_KG_MONDO.csv
GLP1_CELL_KG_MONDO := CELL_KG_MONDO.csv
GLP1_FAERS_TARGET_DRUGS := data/reference/glp1_faers_target_drugs.csv
GLP1_MANUAL_MAPPING_XLSX := manual-mapping.xlsx
GLP1_REVIEW_SAMPLE_XLSX := faers_glp1_meddra_snomed_mondo_mapping_samples_removeDups.xlsx
GLP1_HPO_OBO := outputs/cache/hp.obo
GLP1_MANUAL_REVIEW_OVERRIDES := data/reference/faers_glp1_meddra_snomed_review_overrides.csv
GLP1_MONDO_MEDDRA_BRIDGE_PATHS := outputs/reports/mondo_meddra_umls_xref_bridge_paths.csv
GLP1_MONDO_SNOMED_BRIDGE_PATHS := outputs/reports/mondo_snomed_umls_xref_bridge_paths.csv
GLP1_FAERS_QUARTERS := 2018q1 2018q2 2018q3 2018q4 2019q1 2019q2 2019q3 2019q4 2020q1 2020q2 2020q3 2020q4 2021q1 2021q2 2021q3 2021q4 2022q1 2022q2 2022q3 2022q4 2023q1 2023q2 2023q3 2023q4 2024q1 2024q2 2024q3 2024q4 2025q1 2025q2 2025q3 2025q4 2026q1
GLP1_FAERS_PERIOD := 2018q1_2026q1
GLP1_FAERS_SOURCE_PERIOD := 2018Q1-2026Q1
GLP1_FAERS_CODED_JSONLS := $(addprefix outputs/json/faers_drug_reac_,$(addsuffix _with_codes.jsonl,$(GLP1_FAERS_QUARTERS)))
GLP1_FAERS_CODED_JSONL := outputs/json/faers_drug_reac_$(GLP1_FAERS_PERIOD)_with_codes.jsonl
GLP1_FAERS_DRUG_ASCII := $(shell $(PYTHON) -c 'quarters="$(GLP1_FAERS_QUARTERS)".split(); print(" ".join("data/raw/faers_ascii_%s/ASCII/DRUG%sQ%s.txt" % (q, q[2:4], q[-1]) for q in quarters))')
GLP1_FAERS_REAC_ASCII := $(shell $(PYTHON) -c 'quarters="$(GLP1_FAERS_QUARTERS)".split(); print(" ".join("data/raw/faers_ascii_%s/ASCII/REAC%sQ%s.txt" % (q, q[2:4], q[-1]) for q in quarters))')
GLP1_MRCONSO ?= /Volumes/Crucial X10/2026AA/META/MRCONSO.RRF
GLP1_MRREL ?= /Volumes/Crucial X10/2026AA/META/MRREL.RRF
GLP1_MRREL_ARG := $(if $(strip $(GLP1_MRREL)),--mrrel "$(GLP1_MRREL)",--mrrel "")
GLP1_SNOMED_SNAPSHOT ?= $(shell PYTHONPATH=scripts $(PYTHON) -c 'from _paths import default_snomed_snapshot_root; print(default_snomed_snapshot_root())' 2>/dev/null)
GLP1_MEDGEN_ID_MAPPINGS ?= outputs/cache/MedGenIDMappings.txt.gz
GLP1_MEDGEN_ID_MAPPINGS_URL ?= https://ftp.ncbi.nlm.nih.gov/pub/medgen/MedGenIDMappings.txt.gz
GLP1_RXNORM_RELEASE_DIR ?= /Volumes/Crucial X10/RxNorm_full_prescribe_current/rrf
GLP1_PUBMEDBERT_PYTHON ?= $(shell command -v $(PYTHON) 2>/dev/null)
GLP1_PUBMEDBERT_MODEL ?= $(shell PYTHONPATH=scripts $(PYTHON) -c 'from _pubmedbert_semantic import default_pubmedbert_model_path; print(default_pubmedbert_model_path())' 2>/dev/null)
GLP1_LOCAL_UMLS_SEARCH_URL ?= http://localhost:3000/api/search
GLP1_LOCAL_UMLS_SEARCH_TIMEOUT ?= 2.0
GLP1_LOCAL_UMLS_SEARCH_LIMIT ?= 3
GLP1_FAERS_PAIRS_PRECOMPUTED_DRUG_JSONL := outputs/json/precomputed_glp1_faers_$(GLP1_FAERS_PERIOD)_pairs_drug_reaction.jsonl
GLP1_FAERS_PAIRS_PRECOMPUTED_REACTION_JSONL := outputs/json/precomputed_glp1_faers_$(GLP1_FAERS_PERIOD)_pairs_reaction_drug.jsonl
GLP1_FAERS_ONEDRIVE_SOURCE_ORIGINAL ?= /Users/andersondm2/Library/CloudStorage/OneDrive-NationalInstitutesofHealth/projects/faers/outputs/tables/glp1_target_faers.csv
GLP1_FAERS_SOURCE_PAIRS_CSV := outputs/tables/faers_glp1_source_all_pairs.csv
GLP1_FAERS_PAIRS_TSV := outputs/tables/faers_glp1_ingredient_adverse_event_pairs.tsv
GLP1_FAERS_RAW_PAIRS_TSV := outputs/tables/faers_glp1_$(GLP1_FAERS_PERIOD)_ingredient_adverse_event_pairs.tsv
GLP1_FAERS_PAIR_COUNTS_TSV := outputs/tables/faers_glp1_ingredient_adverse_event_pair_counts.tsv
GLP1_FAERS_EVENT_REPORT_COUNTS_TSV := outputs/tables/faers_glp1_ingredient_adverse_event_report_counts.tsv
GLP1_FAERS_PAIR_COUNTS_ALL_TSV := outputs/tables/faers_glp1_ingredient_adverse_event_pair_counts_all_faers_comparator.tsv
GLP1_FAERS_MAPPER_INPUT_CSV := outputs/tables/faers_glp1_$(GLP1_FAERS_PERIOD)_report_input.csv
GLP1_FAERS_REPORT_INPUT_CSV := outputs/tables/faers_glp1_$(GLP1_FAERS_PERIOD)_report_mapped.csv
GLP1_FAERS_RAW_REPORT_HTML := outputs/reports/faers_glp1_$(GLP1_FAERS_PERIOD)_report.html
GLP1_FAERS_FOUR_INGREDIENTS_REPORT_COUNTS_CSV := outputs/reports/faers_glp1_$(GLP1_FAERS_PERIOD)_cases.csv
GLP1_VALIDATION_CONFIG := pipelines/glp1_faers/validation.json
GLP1_VALIDATION_MIN5_CONFIG := pipelines/glp1_faers/validation_min5.json
GLP1_MAPPED_PROVENANCE := outputs/metadata/glp1_target_faers_mapped.provenance.json
GLP1_REPORT_PROVENANCE := outputs/metadata/glp1_target_faers_report.provenance.json
MONDO_MEDDRA_BRIDGE_PREFIX := outputs/reports/mondo_meddra_umls_xref_bridge
MONDO_MEDDRA_BRIDGE_SUMMARY_CSV := $(MONDO_MEDDRA_BRIDGE_PREFIX)_meddra_summary.csv
MONDO_MEDDRA_BRIDGE_PATHS_CSV := $(MONDO_MEDDRA_BRIDGE_PREFIX)_paths.csv
MONDO_MEDDRA_BRIDGE_COUNTS_CSV := $(MONDO_MEDDRA_BRIDGE_PREFIX)_counts.csv
MONDO_MEDDRA_PROVENANCE_HTML := $(MONDO_MEDDRA_BRIDGE_PREFIX)_provenance_report.html

glp1-map-full: $(GLP1_MEDGEN_ID_MAPPINGS)
	@set -e; \
	tmp_csv="$$(mktemp outputs/tables/faers_glp1_report_mapped.tmp.XXXXXX.csv)"; \
	trap 'rm -f "$$tmp_csv"' EXIT; \
	$(PYTHON) scripts/map_drug_effect_pairs_snomed.py --in "$(GLP1_INPUT_TSV)" --out "$$tmp_csv" --in-delimiter '\t' --out-delimiter ',' --mrconso "$(GLP1_MRCONSO)" $(GLP1_MRREL_ARG) --medgen-id-mappings "$(GLP1_MEDGEN_ID_MAPPINGS)" --medgen-id-mappings-url "$(GLP1_MEDGEN_ID_MAPPINGS_URL)" --local-umls-search-url "$(GLP1_LOCAL_UMLS_SEARCH_URL)" --local-umls-search-limit "$(GLP1_LOCAL_UMLS_SEARCH_LIMIT)" --local-umls-search-timeout "$(GLP1_LOCAL_UMLS_SEARCH_TIMEOUT)" --pubmedbert-python "$(GLP1_PUBMEDBERT_PYTHON)" --pubmedbert-model "$(GLP1_PUBMEDBERT_MODEL)" --enable-hpo-xrefs --hpo-obo "$(GLP1_HPO_OBO)" --manual-mapping-xlsx "$(GLP1_MANUAL_MAPPING_XLSX)" --manual-review-overrides "$(GLP1_MANUAL_REVIEW_OVERRIDES)"; \
	$(PYTHON) scripts/validate_glp1_faers_pipeline.py --mapped-tsv "$$tmp_csv" --config "$(GLP1_VALIDATION_CONFIG)" --mapped-provenance-out "$(GLP1_MAPPED_PROVENANCE)"; \
	mv "$$tmp_csv" "$(GLP1_MAPPED_CSV)"; \
	$(PYTHON) scripts/export_faers_glp1_report_mapped_derivative.py --in "$(GLP1_MAPPED_CSV)" --out "$(GLP1_MAPPED_DERIVATIVE_CSV)"

$(GLP1_MEDGEN_ID_MAPPINGS): scripts/fetch_medgen_id_mappings.py scripts/_medgen_mapping.py
	$(PYTHON) scripts/fetch_medgen_id_mappings.py --output "$(GLP1_MEDGEN_ID_MAPPINGS)" --url "$(GLP1_MEDGEN_ID_MAPPINGS_URL)"

glp1-medgen-refresh: scripts/fetch_medgen_id_mappings.py scripts/_medgen_mapping.py
	$(PYTHON) scripts/fetch_medgen_id_mappings.py --output "$(GLP1_MEDGEN_ID_MAPPINGS)" --url "$(GLP1_MEDGEN_ID_MAPPINGS_URL)"

glp1-apply-manual-reviews: scripts/apply_faers_manual_review_overrides.py $(GLP1_MANUAL_MAPPING_XLSX) $(GLP1_MANUAL_REVIEW_OVERRIDES)
	@set -e; \
	[ -f "$(GLP1_FAERS_REPORT_INPUT_CSV)" ] || { echo "Missing mapped CSV: $(GLP1_FAERS_REPORT_INPUT_CSV)"; exit 1; }; \
	tmp_csv="$$(mktemp outputs/tables/faers_glp1_$(GLP1_FAERS_PERIOD)_report_mapped.manual.tmp.XXXXXX)"; \
	trap 'rm -f "$$tmp_csv"' EXIT; \
	$(PYTHON) scripts/apply_faers_manual_review_overrides.py --in "$(GLP1_FAERS_REPORT_INPUT_CSV)" --out "$$tmp_csv" --mrconso "$(GLP1_MRCONSO)" --manual-mapping-xlsx "$(GLP1_MANUAL_MAPPING_XLSX)" --manual-review-overrides "$(GLP1_MANUAL_REVIEW_OVERRIDES)"; \
	mv "$$tmp_csv" "$(GLP1_FAERS_REPORT_INPUT_CSV)"

glp1-repair-umls-matches: scripts/repair_faers_umls_false_unmatched.py
	@set -e; \
	[ -f "$(GLP1_FAERS_REPORT_INPUT_CSV)" ] || { echo "Missing mapped CSV: $(GLP1_FAERS_REPORT_INPUT_CSV)"; exit 1; }; \
	tmp_csv="$$(mktemp outputs/tables/faers_glp1_$(GLP1_FAERS_PERIOD)_report_mapped.umls.tmp.XXXXXX)"; \
	trap 'rm -f "$$tmp_csv"' EXIT; \
	$(PYTHON) scripts/repair_faers_umls_false_unmatched.py --in "$(GLP1_FAERS_REPORT_INPUT_CSV)" --out "$$tmp_csv" --mrconso "$(GLP1_MRCONSO)"; \
	mv "$$tmp_csv" "$(GLP1_FAERS_REPORT_INPUT_CSV)"

glp1-audit-manager-release: scripts/audit_faers_manager_release.py
	$(PYTHON) scripts/audit_faers_manager_release.py --mapped "$(GLP1_FAERS_REPORT_INPUT_CSV)" --mrconso "$(GLP1_MRCONSO)" --manual-mapping-xlsx "$(GLP1_MANUAL_MAPPING_XLSX)" --manual-review-overrides "$(GLP1_MANUAL_REVIEW_OVERRIDES)"

glp1-report:
	@set -e; \
	mkdir -p "$(dir $(GLP1_REPORT_HTML))"; \
	tmp_dir="$$(mktemp -d outputs/reports/.glp1-report.XXXXXX)"; \
	tmp_html="$$tmp_dir/$$(basename "$(GLP1_REPORT_HTML)")"; \
	tmp_mdr_parent="$${tmp_html%.html}_mdr_parent.html"; \
	final_unmatched_choices="$(GLP1_REPORT_HTML:.html=_unmatched_choices.tsv)"; \
	trap 'rm -f "$$tmp_html" "$$tmp_mdr_parent"; rmdir "$$tmp_dir" 2>/dev/null || true' EXIT; \
	$(PYTHON) scripts/validate_glp1_faers_pipeline.py --mapped-tsv "$(GLP1_MAPPED_CSV)" --config "$(GLP1_VALIDATION_CONFIG)" --mapped-provenance-out "$(GLP1_MAPPED_PROVENANCE)"; \
	$(PYTHON) scripts/build_drug_effect_pairs_snomed_report.py --in "$(GLP1_MAPPED_CSV)" --out "$$tmp_html" --unmatched-choice-out "$$final_unmatched_choices" --reuse-existing-unmatched-candidates --delimiter ',' --title 'GLP-1 Target FAERS Mapping Summary' --ingredient-column ingredient_names --drug-summary-mode matched --reference-counts "$(GLP1_REFERENCE_COUNTS)" --local-umls-search-url "$(GLP1_LOCAL_UMLS_SEARCH_URL)" --local-umls-search-limit "$(GLP1_LOCAL_UMLS_SEARCH_LIMIT)" --local-umls-search-timeout "$(GLP1_LOCAL_UMLS_SEARCH_TIMEOUT)" --pubmedbert-python "$(GLP1_PUBMEDBERT_PYTHON)" --pubmedbert-model "$(GLP1_PUBMEDBERT_MODEL)"; \
	$(PYTHON) scripts/validate_glp1_faers_pipeline.py --mapped-tsv "$(GLP1_MAPPED_CSV)" --report-html "$$tmp_html" --config "$(GLP1_VALIDATION_CONFIG)" --mapped-provenance-out "$(GLP1_MAPPED_PROVENANCE)" --report-provenance-out "$(GLP1_REPORT_PROVENANCE)"; \
	[ ! -f "$$tmp_mdr_parent" ] || mv "$$tmp_mdr_parent" "$(GLP1_REPORT_MDR_PARENT_HTML)"; \
	mv "$$tmp_html" "$(GLP1_REPORT_HTML)"; \
	trap - EXIT; \
	rmdir "$$tmp_dir"

glp1-report-min5-filter: scripts/filter_faers_mapped_min_case_count.py
	@set -e; \
	[ -f "$(GLP1_FAERS_REPORT_INPUT_CSV)" ] || { echo "Missing mapped CSV: $(GLP1_FAERS_REPORT_INPUT_CSV)"; exit 1; }; \
	mkdir -p "$(dir $(GLP1_REPORT_MIN5_MAPPED_CSV))"; \
	tmp_csv="$$(mktemp outputs/tables/faers_glp1_$(GLP1_FAERS_PERIOD)_report_min5_mapped.tmp.csv.XXXXXX)"; \
	trap 'rm -f "$$tmp_csv"' EXIT; \
	$(PYTHON) scripts/filter_faers_mapped_min_case_count.py --in "$(GLP1_FAERS_REPORT_INPUT_CSV)" --out "$$tmp_csv" --min-case-count 5; \
	mv "$$tmp_csv" "$(GLP1_REPORT_MIN5_MAPPED_CSV)"

glp1-report-min5-unmatched: glp1-report-min5-filter scripts/build_drug_effect_pairs_snomed_report.py scripts/build_mapping_workbook.py
	@set -e; \
	mkdir -p "$(dir $(GLP1_REPORT_MIN5_UNMATCHED_HTML))" "$(GLP1_REPORT_LATEST_DIR)"; \
	tmp_dir="$$(mktemp -d outputs/reports/.min5-unmatched.XXXXXX)"; \
	tmp_html="$$tmp_dir/$$(basename "$(GLP1_REPORT_MIN5_UNMATCHED_HTML)")"; \
	trap 'rm -f "$$tmp_html"; rmdir "$$tmp_dir" 2>/dev/null || true' EXIT; \
	rm -f "$(GLP1_REPORT_MIN5_UNMATCHED_MDR_PARENT_HTML)" "$(GLP1_REPORT_LATEST_DIR)/$$(basename "$(GLP1_REPORT_MIN5_UNMATCHED_MDR_PARENT_HTML)")"; \
	$(PYTHON) scripts/build_drug_effect_pairs_snomed_report.py --in "$(GLP1_REPORT_MIN5_MAPPED_CSV)" --out "$$tmp_html" --unmatched-choice-out "$(GLP1_REPORT_MIN5_UNMATCHED_CHOICES)" --reuse-existing-unmatched-candidates --disable-mdr-parent-fallback --unmatched-candidate-reranker off --delimiter ',' --title 'FAERS GLP-1 MedDRA Unmatched Suggestions (min 5)' --ingredient-column ingredient_names --drug-summary-mode matched --reference-counts "$(GLP1_REFERENCE_COUNTS)" --manual-unmatched-section none --mrconso "$(GLP1_MRCONSO)" $(GLP1_MRREL_ARG) --local-umls-search-url "" --local-umls-search-limit 0; \
	mv "$$tmp_html" "$(GLP1_REPORT_MIN5_UNMATCHED_HTML)"; \
	trap - EXIT; \
	rmdir "$$tmp_dir"; \
	$(PYTHON) scripts/build_mapping_workbook.py --in "$(GLP1_REPORT_MIN5_UNMATCHED_TOP5_CSV)" --out "$(GLP1_REPORT_MIN5_UNMATCHED_XLSX)" --delimiter ',' --sheet-name unmatched_suggestions; \
	cp "$(GLP1_REPORT_MIN5_UNMATCHED_HTML)" "$(GLP1_REPORT_LATEST_DIR)/"; \
	cp "$(GLP1_REPORT_MIN5_UNMATCHED_XLSX)" "$(GLP1_REPORT_LATEST_DIR)/"

glp1-report-min5-mondo-hpo: glp1-report-min5-path-provenance
	@set -e; \
	mkdir -p "$(dir $(GLP1_REPORT_MIN5_MONDO_HPO_HTML))"; \
	tmp_base="$$(mktemp outputs/reports/faers_glp1_$(GLP1_FAERS_PERIOD)_report_min5_mondo_hpo.tmp.XXXXXX)"; \
	tmp_html="$${tmp_base}.html"; \
	trap 'rm -f "$$tmp_base" "$$tmp_html"' EXIT; \
	[ -f "$(GLP1_REPORT_MIN5_MAPPED_CSV)" ] || { echo "Missing min-5 mapped CSV: $(GLP1_REPORT_MIN5_MAPPED_CSV)"; exit 1; }; \
	rm -f "$(GLP1_REPORT_MIN5_MONDO_HPO_HTML:.html=_unmatched_choices.tsv)" "$(GLP1_REPORT_MIN5_MONDO_HPO_HTML:.html=_unmatched_top5.csv)" "$(GLP1_REPORT_MIN5_MONDO_HPO_MDR_PARENT_HTML)"; \
	$(PYTHON) scripts/build_drug_effect_pairs_snomed_report.py --in "$(GLP1_REPORT_MIN5_MAPPED_CSV)" --out "$$tmp_html" --delimiter ',' --title 'GLP-1 Target FAERS Mapping Summary (min 5 pair reports with MONDO/HPO bridge coverage)' --ingredient-column ingredient_names --drug-summary-mode matched --report-mode bridge-overview --bridge-meddra-paths "$(GLP1_REPORT_MIN5_PATH_PROVENANCE_SUMMARY_CSV)" --bridge-snomed-paths "$(GLP1_REPORT_MIN5_PATH_PROVENANCE_SUMMARY_CSV)" --local-umls-search-url "" --local-umls-search-limit 0 --unmatched-candidate-reranker off; \
	$(PYTHON) scripts/validate_glp1_faers_pipeline.py --mapped-tsv "$(GLP1_REPORT_MIN5_MAPPED_CSV)" --report-html "$$tmp_html" --config "$(GLP1_VALIDATION_MIN5_CONFIG)" --report-provenance-out "$(GLP1_REPORT_MIN5_MONDO_HPO_PROVENANCE)"; \
	mv "$$tmp_html" "$(GLP1_REPORT_MIN5_MONDO_HPO_HTML)"

glp1-cprd-mapping-coverage: $(GLP1_CPRD_SNOMED) $(GLP1_MEDGEN_ID_MAPPINGS) scripts/build_cprd_snomed_mapping_coverage.py
	$(PYTHON) scripts/build_cprd_snomed_mapping_coverage.py --cprd "$(GLP1_CPRD_SNOMED)" --medgen-id-mappings "$(GLP1_MEDGEN_ID_MAPPINGS)" --mapping-exclusions "$(GLP1_CROSS_KG_MAPPING_EXCLUSIONS)" --output-csv "$(GLP1_CPRD_MAPPING_COVERAGE_CSV)" --counts-csv "$(GLP1_CPRD_MAPPING_COVERAGE_COUNTS_CSV)"

glp1-faers-cprd-union-xlsx: glp1-report-min5-path-provenance glp1-cprd-mapping-coverage scripts/export_faers_cprd_snomed_union_xlsx.py $(GLP1_CPRD_HPO_MAPPING_XLSX)
	$(PYTHON) scripts/export_faers_cprd_snomed_union_xlsx.py \
		--faers-summary "$(GLP1_REPORT_MIN5_PATH_PROVENANCE_SUMMARY_CSV)" \
		--faers-paths "$(GLP1_REPORT_MIN5_PATH_PROVENANCE_PATHS_CSV)" \
		--cprd-coverage "$(GLP1_CPRD_MAPPING_COVERAGE_CSV)" \
		--cprd-hpo-workbook "$(GLP1_CPRD_HPO_MAPPING_XLSX)" \
		--cprd-source "$(GLP1_CPRD_SNOMED)" \
		--mondo-obo "outputs/cache/mondo.obo" \
		--hpo-obo "$(GLP1_HPO_OBO)" \
		--mapping-exclusions "$(GLP1_CROSS_KG_MAPPING_EXCLUSIONS)" \
		--output "$(GLP1_FAERS_CPRD_SNOMED_UNION_XLSX)"

glp1-faers-cprd-parent-evaluation: glp1-faers-cprd-union-xlsx scripts/evaluate_faers_cprd_mondo_parent.py
	$(PYTHON) scripts/evaluate_faers_cprd_mondo_parent.py \
		--union-workbook "$(GLP1_FAERS_CPRD_SNOMED_UNION_XLSX)" \
		--faers-paths "$(GLP1_REPORT_MIN5_PATH_PROVENANCE_PATHS_CSV)" \
		--cprd-coverage "$(GLP1_CPRD_MAPPING_COVERAGE_CSV)" \
		--mrconso-cache "outputs/cache/mrconso_cache.pkl.gz" \
		--mrconso "$(GLP1_MRCONSO)" \
		--snomed-snapshot-root "$(GLP1_SNOMED_SNAPSHOT)" \
		--medgen "$(GLP1_MEDGEN_ID_MAPPINGS)" \
		--mondo-mappings-dir "outputs/cache/mondo_mappings" \
		--mondo-obo "outputs/cache/mondo.obo" \
		--hpo-obo "$(GLP1_HPO_OBO)" \
		--cell-kg-mondo "$(GLP1_CELL_KG_MONDO)" \
		--ncbi-kg-mondo "$(GLP1_NCBI_KG_MONDO)" \
		--mapping-exclusions "$(GLP1_CROSS_KG_MAPPING_EXCLUSIONS)" \
		--output-counts "$(GLP1_FAERS_CPRD_PARENT_COUNTS)" \
		--output-review "$(GLP1_FAERS_CPRD_PARENT_REVIEW)"

glp1-faers-cprd-cell-kg-parent-report: glp1-faers-cprd-parent-evaluation scripts/build_faers_cprd_cell_kg_snomed_parent_report.py
	$(PYTHON) scripts/build_faers_cprd_cell_kg_snomed_parent_report.py \
		--union-workbook "$(GLP1_FAERS_CPRD_SNOMED_UNION_XLSX)" \
		--parent-review "$(GLP1_FAERS_CPRD_PARENT_REVIEW)" \
		--counts "$(GLP1_FAERS_CPRD_PARENT_COUNTS)" \
		--mrconso-cache "outputs/cache/mrconso_cache.pkl.gz" \
		--snomed-snapshot-root "$(GLP1_SNOMED_SNAPSHOT)" \
		--medgen "$(GLP1_MEDGEN_ID_MAPPINGS)" \
		--mondo-mappings-dir "outputs/cache/mondo_mappings" \
		--mondo-obo "outputs/cache/mondo.obo" \
		--hpo-obo "$(GLP1_HPO_OBO)" \
		--cell-kg-mondo "$(GLP1_CELL_KG_MONDO)" \
		--output-html "$(GLP1_FAERS_CPRD_CELL_KG_PARENT_HTML)" \
		--output-xlsx "$(GLP1_FAERS_CPRD_CELL_KG_PARENT_XLSX)"

glp1-cprd-snomed-to-mondo: glp1-faers-cprd-parent-evaluation scripts/export_cprd_v2_snomed_to_mondo.py
	$(PYTHON) scripts/export_cprd_v2_snomed_to_mondo.py \
		--cprd-coverage "$(GLP1_CPRD_MAPPING_COVERAGE_CSV)" \
		--parent-review "$(GLP1_FAERS_CPRD_PARENT_REVIEW)" \
		--mrconso-cache "outputs/cache/mrconso_cache.pkl.gz" \
		--snomed-snapshot-root "$(GLP1_SNOMED_SNAPSHOT)" \
		--medgen "$(GLP1_MEDGEN_ID_MAPPINGS)" \
		--mondo-mappings-dir "outputs/cache/mondo_mappings" \
		--mondo-obo "outputs/cache/mondo.obo" \
		--hpo-obo "$(GLP1_HPO_OBO)" \
		--mapping-exclusions "$(GLP1_CROSS_KG_MAPPING_EXCLUSIONS)" \
		--output-xlsx "$(GLP1_CPRD_SNOMED_TO_MONDO_XLSX)" \
		--output-html "$(GLP1_CPRD_SNOMED_TO_MONDO_HTML)"

glp1-mondo-snomed-bridge: scripts/build_mondo_snomed_umls_xref_bridge_report.py
	$(PYTHON) scripts/build_mondo_snomed_umls_xref_bridge_report.py \
		--mapping-dir "outputs/cache/mondo_mappings" \
		--mrconso "$(GLP1_MRCONSO)" \
		--mondo-obo "outputs/cache/mondo.obo" \
		--hpo-obo "$(GLP1_HPO_OBO)" \
		--mapping-exclusions "$(GLP1_CROSS_KG_MAPPING_EXCLUSIONS)" \
		--output-prefix "outputs/reports/mondo_snomed_umls_xref_bridge"

glp1-report-min5-coverage-summary: glp1-report-min5-path-provenance glp1-cprd-mapping-coverage scripts/build_glp1_coverage_summary_report.py
	$(PYTHON) scripts/build_glp1_coverage_summary_report.py --counts-csv "$(GLP1_REPORT_MIN5_PATH_PROVENANCE_COUNTS_CSV)" --cprd-counts-csv "$(GLP1_CPRD_MAPPING_COVERAGE_COUNTS_CSV)" --cprd-source "$(GLP1_CPRD_SNOMED)" --output "$(GLP1_REPORT_MIN5_COVERAGE_SUMMARY_HTML)"

glp1-report-min5-latest: glp1-report-min5-unmatched glp1-report-min5-mondo-hpo glp1-report-min5-parent-review glp1-report-min5-coverage-summary glp1-faers-cprd-union-xlsx scripts/compare_glp1_manual_review_and_rank_risks.py scripts/build_faers_meddra_code_summary.py
	@set -e; \
	[ -f "$(GLP1_REVIEW_SAMPLE_XLSX)" ] || { echo "Missing manual review workbook: $(GLP1_REVIEW_SAMPLE_XLSX)"; exit 1; }; \
	$(PYTHON) scripts/compare_glp1_manual_review_and_rank_risks.py --review-xlsx "$(GLP1_REVIEW_SAMPLE_XLSX)" --mapped-csv "$(GLP1_REPORT_MIN5_MAPPED_CSV)" --out "$(GLP1_REPORT_MIN5_MAPPINGS_TO_CHECK_XLSX)" --top-n 150; \
	$(PYTHON) scripts/build_faers_meddra_code_summary.py --mapped-csv "$(GLP1_REPORT_MIN5_MAPPED_CSV)" --path-summary "$(GLP1_REPORT_MIN5_PATH_PROVENANCE_SUMMARY_CSV)" --out "$(GLP1_REPORT_MIN5_MEDDRA_SUMMARY_XLSX)"; \
	mkdir -p "$(GLP1_REPORT_LATEST_DIR)"; \
	for artifact in \
		"$(GLP1_REPORT_MIN5_MAPPINGS_TO_CHECK_XLSX)" \
		"$(GLP1_REPORT_MIN5_MEDDRA_SUMMARY_XLSX)" \
		"$(GLP1_REPORT_MIN5_PATH_PROVENANCE_HTML)" \
		"$(GLP1_REPORT_MIN5_COVERAGE_SUMMARY_HTML)" \
		"$(GLP1_REPORT_MIN5_PATH_PROVENANCE_SUMMARY_CSV)" \
		"$(GLP1_REPORT_MIN5_PATH_PROVENANCE_COUNTS_CSV)" \
		"$(GLP1_REPORT_MIN5_MEDGEN_DELTA_CSV)" \
		"$(GLP1_REPORT_MIN5_KG_MONDO_COVERAGE_CSV)" \
		"$(GLP1_REPORT_MIN5_STRONG_ALTERNATIVE_SNOMED_CSV)" \
		"$(GLP1_REPORT_MIN5_SNOMED_PARENT_REVIEW_CSV)" \
		"$(GLP1_REPORT_MIN5_SNOMED_PARENT_REVIEW_HTML)" \
		"$(GLP1_CPRD_MAPPING_COVERAGE_CSV)" \
		"$(GLP1_CPRD_MAPPING_COVERAGE_COUNTS_CSV)" \
		"$(GLP1_FAERS_CPRD_SNOMED_UNION_XLSX)" \
		"$(GLP1_REPORT_MIN5_MONDO_HPO_HTML)" \
		"$(GLP1_REPORT_MIN5_UNMATCHED_HTML)" \
		"$(GLP1_REPORT_MIN5_UNMATCHED_XLSX)"; do \
		cp "$$artifact" "$(GLP1_REPORT_LATEST_DIR)/"; \
	done

glp1-report-min5-path-provenance: glp1-report-min5-filter $(GLP1_MEDGEN_ID_MAPPINGS) $(GLP1_NCBI_KG_MONDO) $(GLP1_CELL_KG_MONDO) scripts/build_glp1_path_provenance_report.py
	@set -e; \
	mkdir -p "$(dir $(GLP1_REPORT_MIN5_PATH_PROVENANCE_HTML))"; \
	[ -f "$(GLP1_REPORT_MIN5_MAPPED_CSV)" ] || { echo "Missing min-5 mapped CSV: $(GLP1_REPORT_MIN5_MAPPED_CSV)"; exit 1; }; \
	$(PYTHON) scripts/build_glp1_path_provenance_report.py \
		--mapped-csv "$(GLP1_REPORT_MIN5_MAPPED_CSV)" \
		--mrconso-cache "outputs/cache/mrconso_cache.pkl.gz" \
		--mrconso "$(GLP1_MRCONSO)" \
		--snomed-snapshot-root "$(GLP1_SNOMED_SNAPSHOT)" \
		--medgen-id-mappings "$(GLP1_MEDGEN_ID_MAPPINGS)" \
		--mondo-mappings-dir "outputs/cache/mondo_mappings" \
		--mondo-obo "outputs/cache/mondo.obo" \
		--hpo-obo "$(GLP1_HPO_OBO)" \
		--ncbi-kg-mondo "$(GLP1_NCBI_KG_MONDO)" \
		--cell-kg-mondo "$(GLP1_CELL_KG_MONDO)" \
		--mapping-exclusions "$(GLP1_CROSS_KG_MAPPING_EXCLUSIONS)" \
		--output-prefix "$(GLP1_REPORT_MIN5_PATH_PROVENANCE_PREFIX)"

glp1-report-min5-parent-review: glp1-report-min5-path-provenance scripts/build_glp1_snomed_parent_review.py
	$(PYTHON) scripts/build_glp1_snomed_parent_review.py \
		--paths-csv "$(GLP1_REPORT_MIN5_PATH_PROVENANCE_PATHS_CSV)" \
		--summary-csv "$(GLP1_REPORT_MIN5_PATH_PROVENANCE_SUMMARY_CSV)" \
		--mapped-csv "$(GLP1_REPORT_MIN5_MAPPED_CSV)" \
		--snomed-snapshot-root "$(GLP1_SNOMED_SNAPSHOT)" \
		--output "$(GLP1_REPORT_MIN5_SNOMED_PARENT_REVIEW_CSV)" \
		--html-output "$(GLP1_REPORT_MIN5_SNOMED_PARENT_REVIEW_HTML)"

glp1-cross-kg-mapping-files: glp1-faers-cprd-cell-kg-parent-report glp1-mondo-snomed-bridge scripts/export_cross_kg_mondo_snomed_mappings.py
	$(PYTHON) scripts/export_cross_kg_mondo_snomed_mappings.py \
		--union-workbook "$(GLP1_FAERS_CPRD_SNOMED_UNION_XLSX)" \
		--faers-paths "$(GLP1_REPORT_MIN5_PATH_PROVENANCE_PATHS_CSV)" \
		--cprd-coverage "$(GLP1_CPRD_MAPPING_COVERAGE_CSV)" \
		--bridge-paths "$(GLP1_MONDO_SNOMED_BRIDGE_PATHS)" \
		--mrconso-cache "outputs/cache/mrconso_cache.pkl.gz" \
		--snomed-snapshot-root "$(GLP1_SNOMED_SNAPSHOT)" \
		--medgen "$(GLP1_MEDGEN_ID_MAPPINGS)" \
		--mondo-mappings-dir "outputs/cache/mondo_mappings" \
		--mondo-obo "outputs/cache/mondo.obo" \
		--hpo-obo "$(GLP1_HPO_OBO)" \
		--cell-kg-mondo "$(GLP1_CELL_KG_MONDO)" \
		--ncbi-kg-mondo "$(GLP1_NCBI_KG_MONDO)" \
		--mapping-exclusions "$(GLP1_CROSS_KG_MAPPING_EXCLUSIONS)" \
		--output-dir "$(GLP1_CROSS_KG_MAPPING_DIR)"

mondo-meddra-provenance-report: $(MONDO_MEDDRA_BRIDGE_SUMMARY_CSV) $(MONDO_MEDDRA_BRIDGE_PATHS_CSV) $(MONDO_MEDDRA_BRIDGE_COUNTS_CSV) scripts/build_mondo_meddra_xref_provenance_report.py
	@set -e; \
	mkdir -p "$(dir $(MONDO_MEDDRA_PROVENANCE_HTML))"; \
	$(PYTHON) scripts/build_mondo_meddra_xref_provenance_report.py --summary-csv "$(MONDO_MEDDRA_BRIDGE_SUMMARY_CSV)" --paths-csv "$(MONDO_MEDDRA_BRIDGE_PATHS_CSV)" --counts-csv "$(MONDO_MEDDRA_BRIDGE_COUNTS_CSV)" --output "$(MONDO_MEDDRA_PROVENANCE_HTML)"

glp1-validate:
	$(PYTHON) scripts/validate_glp1_faers_pipeline.py --mapped-tsv "$(GLP1_MAPPED_CSV)" --report-html "$(GLP1_REPORT_HTML)" --config "$(GLP1_VALIDATION_CONFIG)" --mapped-provenance-out "$(GLP1_MAPPED_PROVENANCE)" --report-provenance-out "$(GLP1_REPORT_PROVENANCE)"

glp1-refresh: glp1-map-full glp1-report

$(GLP1_FAERS_SOURCE_PAIRS_CSV):
	@mkdir -p "$(dir $(GLP1_FAERS_SOURCE_PAIRS_CSV))"
	@if [ ! -f "$(GLP1_FAERS_ONEDRIVE_SOURCE_ORIGINAL)" ]; then \
		echo "Missing OneDrive source CSV: $(GLP1_FAERS_ONEDRIVE_SOURCE_ORIGINAL)"; \
		echo "Copy it to $(GLP1_FAERS_SOURCE_PAIRS_CSV), or override GLP1_FAERS_ONEDRIVE_SOURCE_ORIGINAL."; \
		exit 1; \
	fi
	cp "$(GLP1_FAERS_ONEDRIVE_SOURCE_ORIGINAL)" "$(GLP1_FAERS_SOURCE_PAIRS_CSV)"

$(GLP1_FAERS_PAIRS_TSV): scripts/export_glp1_faers_pairs_from_source_csv.py scripts/export_faers_rxcui_meddra_snomed_pairs.py $(GLP1_FAERS_SOURCE_PAIRS_CSV) $(GLP1_FAERS_TARGET_DRUGS)
	@mkdir -p "$(dir $(GLP1_FAERS_PAIRS_TSV))"
	$(PYTHON) scripts/export_glp1_faers_pairs_from_source_csv.py --input-csv "$(GLP1_FAERS_SOURCE_PAIRS_CSV)" --drug-list "$(GLP1_FAERS_TARGET_DRUGS)" --output "$(GLP1_FAERS_PAIRS_TSV)"

glp1-faers-pairs: $(GLP1_FAERS_PAIRS_TSV)

$(GLP1_FAERS_PAIR_COUNTS_TSV): scripts/export_glp1_faers_pairs_from_source_csv.py scripts/export_faers_rxcui_meddra_snomed_pairs.py $(GLP1_FAERS_SOURCE_PAIRS_CSV) $(GLP1_FAERS_TARGET_DRUGS)
	@mkdir -p "$(dir $(GLP1_FAERS_PAIR_COUNTS_TSV))"
	$(PYTHON) scripts/export_glp1_faers_pairs_from_source_csv.py --counts-only --input-csv "$(GLP1_FAERS_SOURCE_PAIRS_CSV)" --drug-list "$(GLP1_FAERS_TARGET_DRUGS)" --output "$(GLP1_FAERS_PAIR_COUNTS_TSV)"

glp1-faers-pair-counts: $(GLP1_FAERS_PAIR_COUNTS_TSV)

$(GLP1_FAERS_EVENT_REPORT_COUNTS_TSV): scripts/export_glp1_faers_event_report_counts.py scripts/export_glp1_faers_pairs_from_source_csv.py $(GLP1_FAERS_SOURCE_PAIRS_CSV) $(GLP1_FAERS_TARGET_DRUGS) $(GLP1_FAERS_REAC_ASCII)
	@mkdir -p "$(dir $(GLP1_FAERS_EVENT_REPORT_COUNTS_TSV))"
	$(PYTHON) scripts/export_glp1_faers_event_report_counts.py --input-csv "$(GLP1_FAERS_SOURCE_PAIRS_CSV)" --drug-list "$(GLP1_FAERS_TARGET_DRUGS)" $(foreach path,$(GLP1_FAERS_REAC_ASCII),--reac "$(path)") --output "$(GLP1_FAERS_EVENT_REPORT_COUNTS_TSV)"

glp1-faers-event-report-counts: $(GLP1_FAERS_EVENT_REPORT_COUNTS_TSV)

$(GLP1_FAERS_FOUR_INGREDIENTS_REPORT_COUNTS_CSV): scripts/export_faers_glp1_four_ingredient_report_counts_with_ids.py $(GLP1_FAERS_REPORT_INPUT_CSV) $(GLP1_FAERS_TARGET_DRUGS) $(GLP1_FAERS_REAC_ASCII)
	@mkdir -p "$(dir $(GLP1_FAERS_FOUR_INGREDIENTS_REPORT_COUNTS_CSV))"
	$(PYTHON) scripts/export_faers_glp1_four_ingredient_report_counts_with_ids.py --input-csv "$(GLP1_FAERS_REPORT_INPUT_CSV)" --drug-list "$(GLP1_FAERS_TARGET_DRUGS)" $(foreach path,$(GLP1_FAERS_REAC_ASCII),--reac "$(path)") --output "$(GLP1_FAERS_FOUR_INGREDIENTS_REPORT_COUNTS_CSV)"

glp1-faers-four-ingredient-report-counts: $(GLP1_FAERS_FOUR_INGREDIENTS_REPORT_COUNTS_CSV)

$(GLP1_FAERS_PAIR_COUNTS_ALL_TSV): scripts/export_glp1_faers_pair_counts_all_faers_comparator.py scripts/export_glp1_faers_pairs_from_source_csv.py $(GLP1_FAERS_SOURCE_PAIRS_CSV) $(GLP1_FAERS_TARGET_DRUGS) $(GLP1_FAERS_DRUG_ASCII) $(GLP1_FAERS_REAC_ASCII)
	@mkdir -p "$(dir $(GLP1_FAERS_PAIR_COUNTS_ALL_TSV))"
	$(PYTHON) scripts/export_glp1_faers_pair_counts_all_faers_comparator.py --input-csv "$(GLP1_FAERS_SOURCE_PAIRS_CSV)" --drug-list "$(GLP1_FAERS_TARGET_DRUGS)" $(foreach path,$(GLP1_FAERS_DRUG_ASCII),--drug "$(path)") $(foreach path,$(GLP1_FAERS_REAC_ASCII),--reac "$(path)") --output "$(GLP1_FAERS_PAIR_COUNTS_ALL_TSV)"

glp1-faers-pair-counts-all: $(GLP1_FAERS_PAIR_COUNTS_ALL_TSV)

outputs/json/faers_drug_reac_%_with_codes.jsonl: scripts/extract_drug_reac_json.py $(GLP1_FAERS_TARGET_DRUGS)
	@set -e; \
	mkdir -p "$(dir $@)"; \
	quarter="$*"; \
	year="$${quarter%q*}"; \
	q="$${quarter#*q}"; \
	yy="$${year#20}"; \
	suffix="$${yy}Q$${q}"; \
	raw_dir="data/raw/faers_ascii_$${quarter}/ASCII"; \
	drug="$${raw_dir}/DRUG$${suffix}.txt"; \
	reac="$${raw_dir}/REAC$${suffix}.txt"; \
	indi="$${raw_dir}/INDI$${suffix}.txt"; \
	tmp="$@.tmp"; \
	trap 'rm -f "$$tmp"' EXIT; \
	$(PYTHON) scripts/extract_drug_reac_json.py --drug "$$drug" --reac "$$reac" --indi "$$indi" --out "$$tmp" --format jsonl --drug-list "$(GLP1_FAERS_TARGET_DRUGS)" --mrconso "$(GLP1_MRCONSO)" --case-key-prefix "$$quarter"; \
	mv "$$tmp" "$@"

$(GLP1_FAERS_CODED_JSONL): $(GLP1_FAERS_CODED_JSONLS)
	@set -e; \
	mkdir -p "$(dir $(GLP1_FAERS_CODED_JSONL))"; \
	tmp="$(GLP1_FAERS_CODED_JSONL).tmp"; \
	trap 'rm -f "$$tmp"' EXIT; \
	: > "$$tmp"; \
	for jsonl in $(GLP1_FAERS_CODED_JSONLS); do \
		cat "$$jsonl" >> "$$tmp"; \
	done; \
	mv "$$tmp" "$(GLP1_FAERS_CODED_JSONL)"

glp1-faers-coded-jsonl: $(GLP1_FAERS_CODED_JSONL)

$(GLP1_FAERS_PAIRS_PRECOMPUTED_REACTION_JSONL): scripts/precompute_tables.py $(GLP1_FAERS_CODED_JSONL) $(GLP1_FAERS_TARGET_DRUGS)
	@mkdir -p "$(dir $(GLP1_FAERS_PAIRS_PRECOMPUTED_DRUG_JSONL))"
	$(PYTHON) scripts/precompute_tables.py --jsonl "$(GLP1_FAERS_CODED_JSONL)" --drug-list "$(GLP1_FAERS_TARGET_DRUGS)" --out-drug "$(GLP1_FAERS_PAIRS_PRECOMPUTED_DRUG_JSONL)" --out-reaction "$(GLP1_FAERS_PAIRS_PRECOMPUTED_REACTION_JSONL)"

glp1-faers-pairs-precompute: $(GLP1_FAERS_PAIRS_PRECOMPUTED_REACTION_JSONL)

$(GLP1_FAERS_RAW_PAIRS_TSV): scripts/export_faers_rxcui_meddra_snomed_pairs.py $(GLP1_FAERS_PAIRS_PRECOMPUTED_REACTION_JSONL) $(GLP1_FAERS_TARGET_DRUGS)
	@mkdir -p "$(dir $(GLP1_FAERS_RAW_PAIRS_TSV))"
	$(PYTHON) scripts/export_faers_rxcui_meddra_snomed_pairs.py --input "$(GLP1_FAERS_PAIRS_PRECOMPUTED_REACTION_JSONL)" --drug-list "$(GLP1_FAERS_TARGET_DRUGS)" --mrconso "$(GLP1_MRCONSO)" --rxnorm-release-dir "$(GLP1_RXNORM_RELEASE_DIR)" --output "$(GLP1_FAERS_RAW_PAIRS_TSV)"

glp1-faers-pairs-raw: $(GLP1_FAERS_RAW_PAIRS_TSV)

$(GLP1_FAERS_MAPPER_INPUT_CSV): scripts/export_faers_glp1_report_input_from_pairs.py $(GLP1_FAERS_RAW_PAIRS_TSV)
	@mkdir -p "$(dir $(GLP1_FAERS_MAPPER_INPUT_CSV))"
	$(PYTHON) scripts/export_faers_glp1_report_input_from_pairs.py --input "$(GLP1_FAERS_RAW_PAIRS_TSV)" --output "$(GLP1_FAERS_MAPPER_INPUT_CSV)" --source-period "$(GLP1_FAERS_SOURCE_PERIOD)"

$(GLP1_FAERS_REPORT_INPUT_CSV): scripts/map_drug_effect_pairs_snomed.py scripts/_medgen_mapping.py scripts/_mondo_xref_mapping.py $(GLP1_MEDGEN_ID_MAPPINGS) $(GLP1_FAERS_MAPPER_INPUT_CSV) $(GLP1_MANUAL_MAPPING_XLSX) $(GLP1_MANUAL_REVIEW_OVERRIDES)
	@set -e; \
	mkdir -p "$(dir $(GLP1_FAERS_REPORT_INPUT_CSV))"; \
	tmp_csv="$$(mktemp outputs/tables/faers_glp1_$(GLP1_FAERS_PERIOD)_report_mapped.tmp.csv.XXXXXX)"; \
	trap 'rm -f "$$tmp_csv"' EXIT; \
	$(PYTHON) scripts/map_drug_effect_pairs_snomed.py --in "$(GLP1_FAERS_MAPPER_INPUT_CSV)" --out "$$tmp_csv" --in-delimiter ',' --out-delimiter ',' --mrconso "$(GLP1_MRCONSO)" $(GLP1_MRREL_ARG) --medgen-id-mappings "$(GLP1_MEDGEN_ID_MAPPINGS)" --medgen-id-mappings-url "$(GLP1_MEDGEN_ID_MAPPINGS_URL)" --local-umls-search-url "$(GLP1_LOCAL_UMLS_SEARCH_URL)" --local-umls-search-limit "$(GLP1_LOCAL_UMLS_SEARCH_LIMIT)" --local-umls-search-timeout "$(GLP1_LOCAL_UMLS_SEARCH_TIMEOUT)" --pubmedbert-python "$(GLP1_PUBMEDBERT_PYTHON)" --pubmedbert-model "$(GLP1_PUBMEDBERT_MODEL)" --enable-hpo-xrefs --hpo-obo "$(GLP1_HPO_OBO)" --manual-mapping-xlsx "$(GLP1_MANUAL_MAPPING_XLSX)" --manual-review-overrides "$(GLP1_MANUAL_REVIEW_OVERRIDES)"; \
	mv "$$tmp_csv" "$(GLP1_FAERS_REPORT_INPUT_CSV)"

glp1-faers-map-raw: $(GLP1_FAERS_REPORT_INPUT_CSV)

$(GLP1_FAERS_RAW_REPORT_HTML): scripts/build_drug_effect_pairs_snomed_report.py $(GLP1_FAERS_REPORT_INPUT_CSV)
	@set -e; \
	mkdir -p "$(dir $(GLP1_FAERS_RAW_REPORT_HTML))"; \
	tmp_base="$$(mktemp outputs/reports/faers_glp1_$(GLP1_FAERS_PERIOD)_report.tmp.XXXXXX)"; \
	tmp_html="$${tmp_base}.html"; \
	tmp_mdr_parent="$${tmp_html%.html}_mdr_parent.html"; \
	final_unmatched_choices="$(GLP1_FAERS_RAW_REPORT_HTML:.html=_unmatched_choices.tsv)"; \
	final_mdr_parent="$(GLP1_FAERS_RAW_REPORT_HTML:.html=_mdr_parent.html)"; \
	trap 'rm -f "$$tmp_base" "$$tmp_html" "$$tmp_mdr_parent"' EXIT; \
	$(PYTHON) scripts/build_drug_effect_pairs_snomed_report.py --in "$(GLP1_FAERS_REPORT_INPUT_CSV)" --out "$$tmp_html" --unmatched-choice-out "$$final_unmatched_choices" --delimiter ',' --title 'GLP-1 Target FAERS Mapping Summary ($(GLP1_FAERS_SOURCE_PERIOD))' --ingredient-column ingredient_names --drug-summary-mode matched --reference-counts "$(GLP1_REFERENCE_COUNTS)" --manual-unmatched-section none --mrconso "$(GLP1_MRCONSO)" $(GLP1_MRREL_ARG) --local-umls-search-url "$(GLP1_LOCAL_UMLS_SEARCH_URL)" --local-umls-search-limit "$(GLP1_LOCAL_UMLS_SEARCH_LIMIT)" --local-umls-search-timeout "$(GLP1_LOCAL_UMLS_SEARCH_TIMEOUT)" --pubmedbert-python "$(GLP1_PUBMEDBERT_PYTHON)" --pubmedbert-model "$(GLP1_PUBMEDBERT_MODEL)"; \
	[ ! -f "$$tmp_mdr_parent" ] || mv "$$tmp_mdr_parent" "$$final_mdr_parent"; \
	mv "$$tmp_html" "$(GLP1_FAERS_RAW_REPORT_HTML)"

glp1-faers-raw-report: $(GLP1_FAERS_RAW_REPORT_HTML)
