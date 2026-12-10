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
- `manual-mapping.xlsx`
- `data/reference/faers_glp1_meddra_snomed_review_overrides.csv`
- UMLS caches and MRCONSO/MRREL inputs
- SNOMED candidate and parent caches

The mapper folds the workbook and the 108-row review CSV into the mapped FAERS output before report rendering. The review CSV wins on overlapping MedDRA codes.

## Approved Commands

Use only these archived legacy targets for the mapped-TSV GLP-1 FAERS report:

- `make glp1-map-full`
- `make glp1-report`
- `make glp1-validate`
- `make glp1-refresh`

For a four-ingredient FAERS ingredient/adverse-event pair export, use:

- `make glp1-faers-pairs`
- `make glp1-faers-pair-counts`
- `make glp1-faers-event-report-counts`
- `make glp1-faers-pair-counts-all`

For the min-5 unmatched MedDRA review report and reproducible Excel workbook, use:

- `make glp1-apply-manual-reviews`
- `make glp1-repair-umls-matches`
- `make glp1-audit-manager-release`
- `make glp1-report-min5-unmatched`
- `make glp1-report-min5-latest`
- `make glp1-medgen-refresh`

The first target reapplies the latest reviewed decisions—including changed targets and explicit No Map/wrong-vocabulary dispositions—to an existing mapped table without rebuilding unrelated automatic mapping sources. The UMLS repair target restores active SNOMEDCT_US mappings supported by a direct MedDRA/SNOMED UMLS CUI, an exact UMLS SNOMED term, or existing UMLS-validated mapping evidence; it does not use OHDSI vocabulary status to decide SNOMED identity. The report target excludes concepts with a recorded manual-review disposition from unmatched counts and candidate sheets. It writes the HTML, candidate CSV/TSV, and XLSX artifacts under `outputs/reports/`, then promotes the review HTML/XLSX files to `outputs/reports/latest/`.

Run `make glp1-audit-manager-release` before sharing the bundle. It checks MedDRA code/name identity and active SNOMED targets against UMLS, verifies that the latest manual decisions won, and blocks duplicate ingredient/reaction rows, OHDSI evidence in manager output, numeric-only target names, inactive automatic targets, and known semantic regressions such as metastatic-to-primary mappings. Reviewed post-release SNOMED codes are reported as warnings rather than rejected.

Use `make glp1-report-min5-latest` to rebuild and promote the complete review bundle: mapping risks, the one-row-per-MedDRA summary, a compact coverage-only HTML report, the path-provenance report/summary/counts, the MedGen delta table, NCBI_KG/CELL_KG MONDO coverage, MONDO/HPO coverage, and the unmatched HTML/XLSX artifacts. This focused target starts from the existing mapped CSV and does not walk backward into quarterly raw FAERS extraction. Local UMLS HTTP search, semantic reranking, and MedDRA-parent fallback are disabled for this manager bundle. The summary and unmatched counts both exclude completed manual-review dispositions.

The bundle also includes a deduplicated SNOMED parent review CSV and a compact four-column HTML report. The HTML starts with every selected SNOMED code that lacks a MONDO mapping before parent expansion, checks every active direct RF2 `is-a` parent, and keeps rows even when that parent produces no MONDO target. A SNOMED code with no active direct parent remains visible with blank parent and target cells. The four columns contain only the MedDRA, mapped SNOMED, parent SNOMED, and MONDO strings.

The compact coverage report presents direct MONDO/HPO coverage, exact versus broader/related routes, the incremental coverage and novel target pairs added by MedGen, and separate CELL_KG and NCBI_KG inclusion rates. It also reports the broader coverage added by one directed, active SNOMED CT RF2 `is-a` parent hop. The parent fallback cannot continue through a second parent, excludes generic ontology anchors such as `Clinical finding` and `Disease`, and is never counted as exact. The report omits both/only/either/neither partitions. It also includes the current CPRD adverse-event source, `AdverseEvents_v2.txt`, as a separate denominator. `make glp1-cprd-mapping-coverage` validates and deduplicates its SNOMED CT codes, checks active `SNOMEDCT_US` identity in the configured UMLS cache, and measures MedDRA and exact/broader MONDO coverage using the same file-based mapping resources. It writes per-code evidence and aggregate counts under `outputs/reports/`; no UMLS HTTP lookup is used.

`make glp1-faers-cprd-union-xlsx` writes `outputs/reports/faers_cprd_v2_snomed_union_min5_mondo_hpo.xlsx`, with one row per unique SNOMED CT code in the min-5 FAERS set or the deduplicated `AdverseEvents_v2.txt` CPRD set. It includes source membership and pre-parent MONDO/HPO concepts. The target is part of `make glp1-report-min5-latest`, so the shareable workbook is refreshed whenever the current manager bundle is rebuilt.

`make glp1-cprd-snomed-to-mondo` writes the CPRD-v2-only workbook `outputs/reports/cprd_v2_snomed_to_mondo.xlsx` and companion HTML report. The workbook contains a SNOMED CT-to-MONDO mapping sheet, an unmapped CPRD sheet, and coverage statistics. Direct exact assertions are labeled `exact map`; broader/related, indirect, and one-hop SNOMED-parent relationships are labeled `approximate map`. Parent fallback is evaluated only for a CPRD SNOMED code with no direct MONDO mapping. Although the upstream hierarchy audit covers the FAERS/CPRD union, this exporter filters by the 237 codes in `AdverseEvents_v2.txt`; no FAERS-only code or row enters the mapping view.

`make glp1-cross-kg-mapping-files` rebuilds its CPRD coverage, FAERS/CPRD union, parent evaluation, the Cell KG parent-delta HTML/XLSX, and whole-SNOMED bridge before writing direction-specific CSV, XLSX, and companion HTML relationship reports under `outputs/reports/cross_kg_mapping_files/`. The directory also contains CSV and HTML coverage summaries linking all six bundles: REAL-KG SNOMED CT to Cell KG MONDO, REAL-KG SNOMED CT to NCBI KG MONDO, both reverse directions, and Cell/NCBI KG MONDO to any SNOMED CT code supported by the full bridge. The mapping tables contain mapped pairs only and expose a single `mapping_basis` column with `exact` or `approximate`; they do not duplicate that information in a relationship-label column. Each SNOMED code displays its single active UMLS `SNOMEDCT_US` preferred term (`PT`), rather than joining per-CUI synonyms; a deterministic single-name fallback is used only for legacy codes without an active `PT`. For the entire-SNOMED calculation, exact requires a direct active MONDO-to-SCTID exact assertion; an exact predicate embedded in an indirect UMLS/source-xref route remains approximate. Only active MONDO concepts and SNOMED codes with a non-suppressed UMLS `SNOMEDCT_US` atom are eligible. Indirect source-xref bridges require the active preferred source-concept atom, preventing MeSH entry terms and OMIM entry terms from redirecting a descriptor to a different CUI. Reviewed upstream scope conflicts are quarantined in `data/reference/cross_kg_mondo_snomed_exclusions.csv` and are applied at every downstream export stage.

The CPRD mapper treats MONDO and HPO concepts as terminal targets: it can follow a direct SCTID or canonical UMLS-CUI mapping into MONDO, but it cannot leave that MONDO term through a shared ICD, MeSH, OMIM, or other xref and enter another MONDO term. Broader/related routes and any route using one directed SNOMED or MONDO parent are approximate. The exporter permits at most one hierarchy edge and never stacks SNOMED-parent and MONDO-parent expansion. A MONDO parent is checked only when the original KG MONDO identifier has no direct bridge; its immediate parent must have a direct active exact SNOMED assertion, and that parent-supported fallback for the original identifier is approximate. Identifiers that already have a direct mapping never invoke MONDO-parent fallback. As in the earlier Cell KG parent-delta report, parent-derived rows are retained only when they make a previously unmapped denominator identifier mappable. Its coverage summary and build-time checks reproduce the freshly rebuilt FAERS/CPRD denominator counts before the files are promoted.

NCBI MedGen is an alternative mapping source. The mapper downloads or reuses NCBI's weekly `MedGenIDMappings.txt.gz`, joins the original MedDRA code to its UMLS CUI, and collects same-concept identifiers that can connect to the local graph: SNOMEDCT_US, HPO, MONDO, MedGen UID, MeSH, OMIM, Orphanet, and GARD. Relationship-like MedGen rows (`OMIM allelic variant`, `OMIM included`, and `OMIM Phenotypic Series`) are excluded from equivalence traversal because a shared variant, included phenotype, or disease series does not make two disease concepts identical. Curated upstream association/lexical-collision rows are also excluded by complete CUI/source/source-ID key while the rest of that CUI remains usable. MedGen parent/child relationships are not treated as equivalence mappings. Path-provenance traversal stops at the first MONDO or HPO target and cannot cross from one UMLS CUI to another through a shared external identifier. SNOMED candidates are retained automatically only when the configured UMLS release contains an active, non-suppressed `SNOMEDCT_US` code. Run `make glp1-medgen-refresh` to refresh the local weekly file explicitly.

Required mapping files are never skipped silently: the mapper and path-provenance targets stop with the missing source name and path. The focused latest-report build intentionally disables the local UMLS HTTP search and PubMedBERT reranker; those are runtime enrichments rather than inputs to the MedGen/MONDO/HPO graph. Report any unavailable required file or enabled runtime source when handing off generated artifacts.

The min-5 path-provenance report compares the graph with and without MedGen edges and with and without one-hop SNOMED parents. Graph-completeness inputs include accepted row-level MedDRA-to-SNOMED mappings, the configured raw `MRCONSO.RRF` for same-CUI alternative identifiers, and the configured SNOMED CT RF2 Snapshot for directed active parent relationships. Parent fallback may terminate at a directly mapped MONDO term or traverse the parent's active SNOMED fully specified-name CUI and then terminate; it cannot fan out through NCIt, ICD, MeSH, alternate SNOMED codes, synonym-only CUIs, or a second parent. Reverse MONDO traversal accepts exact or `narrowMatch` predicates but rejects `broadMatch` and `relatedMatch`; parent-derived HPO coverage requires same-CUI corroboration, and reused or curated directionally unsafe HPO xrefs are excluded or labeled broader/related. The report also evaluates exceptionally well-corroborated alternative active SNOMED mappings: exact label agreement, same-CUI and string evidence, both UMLS map directions, and MedGen or exact-MONDO support are all required, and their incremental parent coverage is reported separately. It reports newly covered MedDRA codes and novel MedDRA-to-SNOMED/MONDO/HPO target pairs attributable to MedGen separately from the broader coverage attributable to the parent fallback. Broader and related MONDO mappings are retained outside the strict parent fallback, their SSSOM predicates are written into edge provenance, and every path is labeled `exact` or `broader_or_related`; exact-only coverage excludes non-exact row mappings and SNOMED parent traversal. Its KG coverage CSV uses the distinct MONDO IDs in `NCBI_KG_MONDO.csv` and `CELL_KG_MONDO.csv` as separate denominators and reports expanded and exact-only min-5 MedDRA coverage, baseline coverage without MedGen, and incremental MedGen coverage with exact matched/unmatched ID rows. The focused min-5 report can perform this graph comparison even when its existing mapped CSV predates the new row-level MedGen mapping columns; a subsequent mapper rebuild populates those columns directly.

`make glp1-faers-pairs` reads the copied source pair table
`outputs/tables/faers_glp1_source_all_pairs.csv`, limits it to `dulaglutide`, `exenatide`, `liraglutide`,
and `semaglutide` via `data/reference/glp1_faers_target_drugs.csv`, then writes
`outputs/tables/faers_glp1_ingredient_adverse_event_pairs.tsv`. If the local source CSV is missing, `make` copies it
from the configured source path. Each row is one ingredient/adverse-event pair with RxCUI and MedDRA IDs, SNOMED
crosswalk fields when available, FAERS counts, and OFFSIDES-style PRR/PRR-error signal weighting computed within the
selected target-ingredient universe.

`make glp1-faers-pair-counts` writes
`outputs/tables/faers_glp1_ingredient_adverse_event_pair_counts.tsv`, a counts-only version with identifiers, mapping
evidence, role counts, and the count cells needed for downstream users to compute their own disproportionality
statistics. It excludes weights, PRR/ROR, incidence rates, reporting frequencies, and expected/observed ratios.

`make glp1-faers-event-report-counts` writes
`outputs/tables/faers_glp1_ingredient_adverse_event_report_counts.tsv`, the minimal report-count version. Each row has
only ingredient/adverse-event identifiers, the report count for that ingredient/event pair, and the total FAERS report
count for that adverse-event name. It has no comparator counts, rates, weights, or utilization assumptions.

`make glp1-faers-pair-counts-all` writes
`outputs/tables/faers_glp1_ingredient_adverse_event_pair_counts_all_faers_comparator.tsv`. This is also counts-only,
but adds all-FAERS primary-suspect counts for the same adverse-event names. `other_target_*` columns mean the other
three target ingredients. `non_target_*` columns mean primary-suspect FAERS cases that do not mention any of the four
target ingredients.

To force the slower raw FAERS JSONL/precompute path, use:

- `make glp1-faers-pairs-raw`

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
