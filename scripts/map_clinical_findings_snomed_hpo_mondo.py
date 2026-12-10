#!/usr/bin/env python3
"""Map a Clinical Findings SNOMED CT workbook to HPO and MONDO.

The mapper is intentionally conservative:

* SNOMED CT identity and row status come from SNOMEDCT_US atoms in MRCONSO.
* MONDO mappings must use an exactMatch predicate and an active MONDO term.
* HPO mappings use an active HPO term connected by a direct SNOMED xref or by
  an unsuppressed HPO atom in the same UMLS CUI as the SNOMED source atom.
* OHDSI and lexical/fuzzy matching are not used as terminology authorities.

The XLSX contains source-level mappings, normalized evidence rows, a summary,
and method/provenance notes.  The HTML is a self-contained searchable report.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from _mondo_xref_mapping import (
    load_active_mondo_ids,
    load_mondo_exact_mapping_index,
    mondo_external_id_variants,
)
from _paths import default_mrconso_path, repo_path


DEFAULT_INPUT = repo_path("Clinical_Findings-SNOMED_CT.xlsx")
DEFAULT_XLSX = repo_path("outputs", "reports", "clinical_findings_snomed_hpo_mondo.xlsx")
DEFAULT_HTML = repo_path("outputs", "reports", "clinical_findings_snomed_hpo_mondo.html")
DEFAULT_MONDO_MAPPINGS_DIR = repo_path("outputs", "cache", "mondo_mappings")
DEFAULT_MONDO_OBO = repo_path("outputs", "cache", "mondo.obo")
DEFAULT_HPO_OBO = repo_path("outputs", "cache", "hp.obo")
CONFIGURED_MRCONSO = Path("/Volumes/Crucial X10/2026AA/META/MRCONSO.RRF")

CLINICAL_FINDING_RE = re.compile(
    r"^\s*SNOMED(?:\s*[-_]?\s*)CT\s+(\d+)\s*:\s*(.*?)\s*$",
    re.IGNORECASE,
)
HPO_PREFIXES = {"HP", "HPO"}
SNOMED_XREF_PREFIXES = {"SCTID", "SNOMEDCT", "SNOMEDCT_US", "SNOMED-CT"}
SNOMED_TTY_PRIORITY = {"PT": 0, "FN": 1, "SY": 2}
EVIDENCE_TIER_PRIORITY = {
    "direct_exact": 0,
    "cui_equivalent": 1,
    "cui_xref_bridge": 2,
    "lexical_exact": 3,
}

MAPPING_COLUMNS = [
    ("source_row", "Source row"),
    ("clinical_finding", "Clinical finding"),
    ("snomed_code", "SNOMED CT code"),
    ("input_snomed_name", "Input SNOMED name"),
    ("umls_snomed_status", "UMLS SNOMEDCT_US status"),
    ("umls_cuis", "Unsuppressed UMLS CUIs"),
    ("umls_preferred_name", "UMLS preferred SNOMED name"),
    ("input_umls_name_match", "Input/UMLS name comparison"),
    ("umls_snomed_scuis", "UMLS SCUI values"),
    ("umls_snomed_codes", "UMLS CODE values"),
    ("umls_snomed_ttys", "UMLS TTY values"),
    ("umls_snomed_ispref", "UMLS ISPREF values"),
    ("umls_snomed_suppress", "UMLS SUPPRESS values"),
    ("mapping_status", "Mapping status"),
    ("maps_to_mondo", "Maps to MONDO"),
    ("mondo_target_count", "MONDO target count"),
    ("mondo_ids", "MONDO IDs"),
    ("mondo_names", "MONDO names"),
    ("mondo_methods", "MONDO mapping methods"),
    ("mondo_best_evidence_tier", "MONDO best evidence tier"),
    ("mondo_match_ids", "MONDO match IDs"),
    ("mondo_predicates", "MONDO predicates"),
    ("mondo_mapping_files", "MONDO mapping files"),
    ("mondo_additional_evidence_ids", "Additional lower-tier MONDO evidence IDs"),
    ("maps_to_hpo", "Maps to HPO"),
    ("hpo_target_count", "HPO target count"),
    ("hpo_ids", "HPO IDs"),
    ("hpo_names", "HPO names"),
    ("hpo_methods", "HPO mapping methods"),
    ("hpo_best_evidence_tier", "HPO best evidence tier"),
    ("hpo_match_ids", "HPO match IDs"),
    ("hpo_additional_evidence_ids", "Additional lower-tier HPO evidence IDs"),
    ("review_flags", "Review flags"),
]

EVIDENCE_COLUMNS = [
    ("source_row", "Source row"),
    ("snomed_code", "SNOMED CT code"),
    ("input_snomed_name", "Input SNOMED name"),
    ("target_vocab", "Target vocabulary"),
    ("target_id", "Target ID"),
    ("target_name", "Target name"),
    ("mapping_method", "Mapping method"),
    ("evidence_tier", "Evidence tier"),
    ("selected_for_mapping", "Selected for mapping"),
    ("match_id", "Match ID"),
    ("umls_cui", "UMLS CUI"),
    ("predicate", "Predicate"),
    ("justification", "Justification"),
    ("source_files", "Source files"),
]

SNOMED_ATOM_COLUMNS = [
    ("source_row", "Source row"),
    ("snomed_code", "Input SNOMED CT code"),
    ("input_snomed_name", "Input SNOMED name"),
    ("cui", "CUI"),
    ("scui", "SCUI"),
    ("code", "CODE"),
    ("tty", "TTY"),
    ("ispref", "ISPREF"),
    ("suppress", "SUPPRESS"),
    ("term", "STR"),
]

METHOD_ROWS = [
    (
        "MONDO: direct_snomed_exact",
        "direct_exact",
        "The source SCTID is the object of an exactMatch MONDO SSSOM mapping. UMLS status is reported separately.",
    ),
    (
        "MONDO: shared_umls_cui_exact",
        "cui_equivalent",
        "An unsuppressed SNOMEDCT_US atom shares a UMLS CUI used by an exactMatch MONDO mapping.",
    ),
    (
        "MONDO: shared_umls_xref_exact",
        "cui_xref_bridge",
        "An unsuppressed atom in the source SNOMED CUI supplies an external ID used by an exactMatch MONDO mapping.",
    ),
    (
        "HPO: direct_snomed_xref",
        "direct_exact",
        "An active HPO term has a direct SNOMED CT xref to the source SCTID. UMLS status is reported separately.",
    ),
    (
        "HPO: shared_umls_cui",
        "cui_equivalent",
        "An unsuppressed HPO atom shares a UMLS CUI with an unsuppressed SNOMEDCT_US source atom.",
    ),
    (
        "MONDO/HPO: exact_name_fallback",
        "lexical_exact",
        "When the source code is absent from SNOMEDCT_US or has suppressed-only atoms, the normalized source name exactly matches an active ontology label or EXACT synonym.",
    ),
]


def clean(value) -> str:
    return " ".join(str(value or "").strip().split())


def unique_join(values, separator=" | ") -> str:
    return separator.join(sorted({clean(value) for value in values if clean(value)}))


def default_available_mrconso() -> str:
    configured = os.environ.get("GLP1_MRCONSO", "").strip()
    if configured:
        return configured
    if CONFIGURED_MRCONSO.exists():
        return str(CONFIGURED_MRCONSO)
    return default_mrconso_path()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def umls_release_from_path(path: Path) -> str:
    for part in reversed(path.parts):
        if re.fullmatch(r"20\d{2}(?:AA|AB)", part, re.IGNORECASE):
            return part.upper()
    return "unknown"


def parse_clinical_finding(value, row_number: int) -> tuple[str, str]:
    match = CLINICAL_FINDING_RE.match(clean(value))
    if not match:
        raise ValueError(
            f"Row {row_number} does not match 'SNOMED-CT <code>: <name>': {value!r}"
        )
    return match.group(1), clean(match.group(2))


def read_input_workbook(path: Path) -> list[dict[str, object]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - environment-specific error path
        raise RuntimeError("openpyxl is required to read the input XLSX") from exc

    workbook = load_workbook(path, read_only=True, data_only=True)
    records = []
    seen_codes = set()
    try:
        for worksheet in workbook.worksheets:
            header_row = None
            header_column = None
            for row in worksheet.iter_rows(min_row=1, max_row=min(20, worksheet.max_row)):
                for column_index, cell in enumerate(row, start=1):
                    if clean(cell.value).casefold() == "clinical findings":
                        header_row = cell.row
                        header_column = column_index
                        break
                if header_row is not None:
                    break
            if header_row is None:
                continue

            for row_number, cells in enumerate(
                worksheet.iter_rows(
                    min_row=header_row + 1,
                    min_col=header_column,
                    max_col=header_column,
                    values_only=True,
                ),
                start=header_row + 1,
            ):
                clinical_finding = clean(cells[0])
                if not clinical_finding:
                    continue
                code, name = parse_clinical_finding(clinical_finding, row_number)
                if code in seen_codes:
                    raise ValueError(f"Duplicate SNOMED CT code {code} at source row {row_number}")
                seen_codes.add(code)
                records.append(
                    {
                        "source_sheet": worksheet.title,
                        "source_row": row_number,
                        "clinical_finding": clinical_finding,
                        "snomed_code": code,
                        "input_snomed_name": name,
                    }
                )
    finally:
        workbook.close()

    if not records:
        raise ValueError(f"No 'Clinical Findings' rows were found in {path}")
    return records


def parse_obo(path: Path, ontology: str):
    labels = {}
    active_ids = set()
    alt_to_primary = {}
    direct_snomed_xrefs = defaultdict(set)
    exact_name_index = defaultdict(set)
    current = None

    def add_term(term):
        if not term or term.get("obsolete"):
            return
        term_id = clean(term.get("id"))
        expected_prefix = "HP:" if ontology == "HPO" else "MONDO:"
        if not term_id.startswith(expected_prefix):
            return
        active_ids.add(term_id)
        labels[term_id] = clean(term.get("name")) or term_id
        lexical_values = [(labels[term_id], "label")]
        lexical_values.extend(term.get("exact_synonyms", ()))
        for lexical_value, scope in lexical_values:
            normalized = normalize_name(lexical_value)
            if normalized:
                exact_name_index[normalized].add((term_id, clean(lexical_value), scope))
        for alt_id in term.get("alt_ids", ()):
            alt_to_primary[clean(alt_id)] = term_id
        if ontology != "HPO":
            return
        for raw_xref in term.get("xrefs", ()):
            token = clean(raw_xref).split()[0] if clean(raw_xref) else ""
            if ":" not in token:
                continue
            prefix, code = token.split(":", 1)
            if prefix.upper() in SNOMED_XREF_PREFIXES and code.isdigit():
                direct_snomed_xrefs[code].add((term_id, token))

    with path.open(encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.rstrip("\n")
            if line == "[Term]":
                add_term(current)
                current = {"xrefs": [], "alt_ids": [], "exact_synonyms": []}
                continue
            if line.startswith("["):
                add_term(current)
                current = None
                continue
            if current is None:
                continue
            if line.startswith("id: "):
                current["id"] = line.split("id: ", 1)[1].strip()
            elif line.startswith("name: "):
                current["name"] = line.split("name: ", 1)[1].strip()
            elif line.startswith("alt_id: "):
                current["alt_ids"].append(line.split("alt_id: ", 1)[1].strip())
            elif line.startswith("xref: "):
                current["xrefs"].append(line.split("xref: ", 1)[1].strip())
            elif line.startswith("synonym: "):
                match = re.match(r'^synonym:\s+"((?:\\.|[^"])*)"\s+EXACT\b', line)
                if match:
                    synonym = match.group(1).replace(r'\"', '"').replace(r"\\", "\\")
                    current["exact_synonyms"].append((synonym, "EXACT synonym"))
            elif line.startswith("is_obsolete: true"):
                current["obsolete"] = True
    add_term(current)
    return {
        "labels": labels,
        "active_ids": active_ids,
        "alt_to_primary": alt_to_primary,
        "direct_snomed_xrefs": direct_snomed_xrefs,
        "exact_name_index": exact_name_index,
    }


def hpo_id_candidates(row) -> set[str]:
    values = (row[9], row[10], row[13])
    candidates = set()
    for value in values:
        value = clean(value)
        if not value:
            continue
        if value.startswith("HPO:"):
            candidates.add(f"HP:{value.split(':', 1)[1]}")
        elif value.startswith("HP:"):
            candidates.add(value)
        elif value.isdigit():
            candidates.add(f"HP:{value}")
    return candidates


def empty_umls_evidence():
    return {
        "snomed_atoms": set(),
        "active_cuis": set(),
        "mondo_external_ids_by_cui": defaultdict(set),
        "hpo_atoms_by_cui": defaultdict(set),
    }


def scan_mrconso(
    path: Path,
    target_codes: set[str],
    mondo_object_ids: set[str],
    hpo_active_ids: set[str],
    hpo_alt_to_primary: dict[str, str],
    progress_every: int = 5_000_000,
):
    evidence = {code: empty_umls_evidence() for code in target_codes}
    started = time.monotonic()
    line_count = 0
    current_cui = None
    group = []

    def process_group(cui, rows):
        if not cui or not rows:
            return
        matches_by_code = defaultdict(list)
        for row in rows:
            if len(row) < 17 or clean(row[11]) != "SNOMEDCT_US":
                continue
            for candidate in (clean(row[9]), clean(row[13])):
                if candidate in target_codes:
                    matches_by_code[candidate].append(row)
        if not matches_by_code:
            return

        for code, matched_rows in matches_by_code.items():
            target = evidence[code]
            for row in matched_rows:
                target["snomed_atoms"].add(
                    (
                        clean(row[0]),
                        clean(row[9]),
                        clean(row[13]),
                        clean(row[12]),
                        clean(row[6]),
                        clean(row[16]),
                        clean(row[14]),
                    )
                )
            if not any(clean(row[16]) == "N" for row in matched_rows):
                continue
            target["active_cuis"].add(cui)
            umls_id = f"UMLS:{cui}"
            if umls_id in mondo_object_ids:
                target["mondo_external_ids_by_cui"][cui].add(umls_id)

            for row in rows:
                if len(row) < 17 or clean(row[16]) != "N":
                    continue
                sab = clean(row[11])
                for external_id in mondo_external_id_variants(
                    sab,
                    (row[9], row[10], row[13]),
                ):
                    if external_id in mondo_object_ids:
                        target["mondo_external_ids_by_cui"][cui].add(external_id)

                if sab not in HPO_PREFIXES:
                    continue
                for raw_hpo_id in hpo_id_candidates(row):
                    hpo_id = hpo_alt_to_primary.get(raw_hpo_id, raw_hpo_id)
                    if hpo_id in hpo_active_ids:
                        target["hpo_atoms_by_cui"][cui].add(
                            (
                                hpo_id,
                                raw_hpo_id,
                                sab,
                                clean(row[12]),
                                clean(row[14]),
                            )
                        )

    with path.open("r", encoding="latin-1", errors="replace", newline="") as handle:
        for raw_line in handle:
            line_count += 1
            row = raw_line.rstrip("\n").split("|")
            if len(row) < 17:
                continue
            cui = clean(row[0])
            if current_cui is None:
                current_cui = cui
            if cui != current_cui:
                process_group(current_cui, group)
                current_cui = cui
                group = []
            group.append(row)
            if progress_every and line_count % progress_every == 0:
                elapsed = time.monotonic() - started
                print(
                    f"MRCONSO scan: {line_count:,} rows in {elapsed:.1f}s",
                    file=sys.stderr,
                    flush=True,
                )
    process_group(current_cui, group)
    print(
        f"MRCONSO scan complete: {line_count:,} rows in {time.monotonic() - started:.1f}s",
        file=sys.stderr,
        flush=True,
    )
    return evidence


def preferred_snomed_atom(atoms):
    if not atoms:
        return None
    return min(
        atoms,
        key=lambda atom: (
            0 if atom[5] == "N" else 1,
            0 if atom[4] == "Y" else 1,
            SNOMED_TTY_PRIORITY.get(atom[3], 20),
            len(atom[6]),
            atom[6].casefold(),
            atom,
        ),
    )


def normalize_name(value) -> str:
    value = clean(value).casefold()
    value = re.sub(r"\s*\((?:disorder|finding|morphologic abnormality|observable entity)\)\s*$", "", value)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())


def name_comparison(input_name: str, umls_name: str) -> str:
    if not umls_name:
        return "unavailable"
    if clean(input_name).casefold() == clean(umls_name).casefold():
        return "exact"
    if normalize_name(input_name) == normalize_name(umls_name):
        return "normalized match"
    return "different"


def aggregate_evidence_rows(rows):
    combined = {}
    for row in rows:
        key = (
            row["source_row"],
            row["snomed_code"],
            row["target_vocab"],
            row["target_id"],
            row["mapping_method"],
            row["evidence_tier"],
            row["match_id"],
            row["umls_cui"],
            row["predicate"],
            row["justification"],
        )
        if key not in combined:
            combined[key] = {**row, "source_files": set()}
        combined[key]["source_files"].update(row.get("source_files") or ())
    result = []
    for row in combined.values():
        result.append({**row, "source_files": unique_join(row["source_files"])})
    result.sort(
        key=lambda row: (
            int(row["source_row"]),
            row["target_vocab"],
            row["target_id"],
            EVIDENCE_TIER_PRIORITY.get(row["evidence_tier"], 99),
            row["mapping_method"],
            row["match_id"],
        )
    )
    return result


def mondo_evidence_for_record(record, umls, mondo_index, mondo_data):
    code = record["snomed_code"]
    rows = []

    def add(match_id, method, tier, cui=""):
        for mapping in mondo_index["object_to_mondo"].get(match_id, ()):
            target_id = clean(mapping.get("mondo_id"))
            if not target_id:
                continue
            rows.append(
                {
                    "source_row": record["source_row"],
                    "snomed_code": code,
                    "input_snomed_name": record["input_snomed_name"],
                    "target_vocab": "MONDO",
                    "target_id": target_id,
                    "target_name": mondo_data["labels"].get(target_id)
                    or clean(mapping.get("mondo_name"))
                    or target_id,
                    "mapping_method": method,
                    "evidence_tier": tier,
                    "match_id": match_id,
                    "umls_cui": cui,
                    "predicate": clean(mapping.get("predicate")),
                    "justification": clean(mapping.get("justification")),
                    "source_files": {clean(mapping.get("source_file"))},
                }
            )

    add(f"SCTID:{code}", "direct_snomed_exact", "direct_exact")
    status = umls_status(umls)
    if status == "unsuppressed":
        for cui in sorted(umls["active_cuis"]):
            umls_id = f"UMLS:{cui}"
            if umls_id in umls["mondo_external_ids_by_cui"].get(cui, ()):
                add(umls_id, "shared_umls_cui_exact", "cui_equivalent", cui)
            for external_id in sorted(umls["mondo_external_ids_by_cui"].get(cui, ())):
                if external_id in {umls_id, f"SCTID:{code}"}:
                    continue
                add(external_id, "shared_umls_xref_exact", "cui_xref_bridge", cui)
    elif status in {"not found", "suppressed only"}:
        name_key = normalize_name(record["input_snomed_name"])
        for target_id, matched_name, scope in sorted(
            mondo_data["exact_name_index"].get(name_key, ())
        ):
            rows.append(
                {
                    "source_row": record["source_row"],
                    "snomed_code": code,
                    "input_snomed_name": record["input_snomed_name"],
                    "target_vocab": "MONDO",
                    "target_id": target_id,
                    "target_name": mondo_data["labels"].get(target_id, target_id),
                    "mapping_method": "exact_name_fallback",
                    "evidence_tier": "lexical_exact",
                    "match_id": f"name:{matched_name}",
                    "umls_cui": "",
                    "predicate": "exact normalized ontology name",
                    "justification": scope,
                    "source_files": {"mondo.obo"},
                }
            )
    return rows


def hpo_evidence_for_record(record, umls, hpo_data):
    code = record["snomed_code"]
    rows = []
    for hpo_id, raw_xref in sorted(hpo_data["direct_snomed_xrefs"].get(code, ())):
        rows.append(
            {
                "source_row": record["source_row"],
                "snomed_code": code,
                "input_snomed_name": record["input_snomed_name"],
                "target_vocab": "HPO",
                "target_id": hpo_id,
                "target_name": hpo_data["labels"].get(hpo_id, hpo_id),
                "mapping_method": "direct_snomed_xref",
                "evidence_tier": "direct_exact",
                "match_id": raw_xref,
                "umls_cui": "",
                "predicate": "oboInOwl:hasDbXref",
                "justification": "HPO direct xref",
                "source_files": {"hp.obo"},
            }
        )

    status = umls_status(umls)
    if status in {"not found", "suppressed only"}:
        name_key = normalize_name(record["input_snomed_name"])
        for hpo_id, matched_name, scope in sorted(
            hpo_data["exact_name_index"].get(name_key, ())
        ):
            rows.append(
                {
                    "source_row": record["source_row"],
                    "snomed_code": code,
                    "input_snomed_name": record["input_snomed_name"],
                    "target_vocab": "HPO",
                    "target_id": hpo_id,
                    "target_name": hpo_data["labels"].get(hpo_id, hpo_id),
                    "mapping_method": "exact_name_fallback",
                    "evidence_tier": "lexical_exact",
                    "match_id": f"name:{matched_name}",
                    "umls_cui": "",
                    "predicate": "exact normalized ontology name",
                    "justification": scope,
                    "source_files": {"hp.obo"},
                }
            )
        return rows
    if status != "unsuppressed":
        return rows

    for cui in sorted(umls["active_cuis"]):
        for hpo_id, raw_hpo_id, sab, tty, term in sorted(
            umls["hpo_atoms_by_cui"].get(cui, ())
        ):
            rows.append(
                {
                    "source_row": record["source_row"],
                    "snomed_code": code,
                    "input_snomed_name": record["input_snomed_name"],
                    "target_vocab": "HPO",
                    "target_id": hpo_id,
                    "target_name": hpo_data["labels"].get(hpo_id, term) or hpo_id,
                    "mapping_method": "shared_umls_cui",
                    "evidence_tier": "cui_equivalent",
                    "match_id": raw_hpo_id,
                    "umls_cui": cui,
                    "predicate": "UMLS shared CUI",
                    "justification": f"{sab} {tty}".strip(),
                    "source_files": {"MRCONSO.RRF"},
                }
            )
    return rows


def umls_status(umls) -> str:
    atoms = umls.get("snomed_atoms", ())
    if not atoms:
        return "not found"
    if any(atom[5] == "N" for atom in atoms):
        return "unsuppressed"
    return "suppressed only"


def best_evidence_tier(evidence_rows) -> str:
    if not evidence_rows:
        return ""
    return min(
        (row["evidence_tier"] for row in evidence_rows),
        key=lambda value: EVIDENCE_TIER_PRIORITY.get(value, 99),
    )


def select_best_evidence(evidence_rows):
    best_by_source_vocab = {}
    for row in evidence_rows:
        key = (row["snomed_code"], row["target_vocab"])
        rank = EVIDENCE_TIER_PRIORITY.get(row["evidence_tier"], 99)
        if key not in best_by_source_vocab or rank < best_by_source_vocab[key]:
            best_by_source_vocab[key] = rank
    for row in evidence_rows:
        key = (row["snomed_code"], row["target_vocab"])
        rank = EVIDENCE_TIER_PRIORITY.get(row["evidence_tier"], 99)
        row["selected_for_mapping"] = "Yes" if rank == best_by_source_vocab[key] else "No"
    return evidence_rows


def mapping_record(record, umls, evidence_rows):
    atoms = umls["snomed_atoms"]
    best_atom = preferred_snomed_atom(atoms)
    status = umls_status(umls)
    all_mondo = [row for row in evidence_rows if row["target_vocab"] == "MONDO"]
    all_hpo = [row for row in evidence_rows if row["target_vocab"] == "HPO"]
    mondo = [row for row in all_mondo if row["selected_for_mapping"] == "Yes"]
    hpo = [row for row in all_hpo if row["selected_for_mapping"] == "Yes"]
    mondo_targets = {row["target_id"]: row["target_name"] for row in mondo}
    hpo_targets = {row["target_id"]: row["target_name"] for row in hpo}
    direct_mondo = {row["target_id"] for row in all_mondo if row["mapping_method"] == "direct_snomed_exact"}
    bridge_mondo = {row["target_id"] for row in all_mondo if row["mapping_method"] != "direct_snomed_exact"}
    direct_hpo = {row["target_id"] for row in all_hpo if row["mapping_method"] == "direct_snomed_xref"}
    bridge_hpo = {row["target_id"] for row in all_hpo if row["mapping_method"] != "direct_snomed_xref"}

    flags = []
    if status == "not found":
        flags.append("snomed_not_in_umls_release")
    elif status == "suppressed only":
        flags.append("snomed_suppressed_only_in_umls_release")
    if len(mondo_targets) > 1:
        flags.append("multiple_mondo_targets")
    if direct_mondo and bridge_mondo and direct_mondo != bridge_mondo:
        flags.append("mondo_direct_bridge_disagreement")
    if direct_hpo and bridge_hpo and direct_hpo != bridge_hpo:
        flags.append("hpo_direct_bridge_disagreement")
    if any(row["evidence_tier"] == "lexical_exact" for row in mondo + hpo):
        flags.append("name_based_fallback_mapping")

    if mondo_targets and hpo_targets:
        mapping_status = "Both"
    elif mondo_targets:
        mapping_status = "MONDO only"
    elif hpo_targets:
        mapping_status = "HPO only"
    else:
        mapping_status = "Neither"

    return {
        **record,
        "umls_snomed_status": status,
        "umls_cuis": unique_join(umls["active_cuis"]),
        "umls_preferred_name": best_atom[6] if best_atom else "",
        "input_umls_name_match": name_comparison(
            record["input_snomed_name"], best_atom[6] if best_atom else ""
        ),
        "umls_snomed_scuis": unique_join(atom[1] for atom in atoms),
        "umls_snomed_codes": unique_join(atom[2] for atom in atoms),
        "umls_snomed_ttys": unique_join(atom[3] for atom in atoms),
        "umls_snomed_ispref": unique_join(atom[4] for atom in atoms),
        "umls_snomed_suppress": unique_join(atom[5] for atom in atoms),
        "mapping_status": mapping_status,
        "maps_to_mondo": "Yes" if mondo_targets else "No",
        "mondo_target_count": len(mondo_targets),
        "mondo_ids": unique_join(mondo_targets),
        "mondo_names": unique_join(
            f"{target_id}: {mondo_targets[target_id]}" for target_id in mondo_targets
        ),
        "mondo_methods": unique_join(row["mapping_method"] for row in mondo),
        "mondo_best_evidence_tier": best_evidence_tier(mondo),
        "mondo_match_ids": unique_join(row["match_id"] for row in mondo),
        "mondo_predicates": unique_join(row["predicate"] for row in mondo),
        "mondo_mapping_files": unique_join(
            file_name
            for row in mondo
            for file_name in row["source_files"].split(" | ")
            if file_name
        ),
        "mondo_additional_evidence_ids": unique_join(
            row["target_id"]
            for row in all_mondo
            if row["selected_for_mapping"] != "Yes" and row["target_id"] not in mondo_targets
        ),
        "maps_to_hpo": "Yes" if hpo_targets else "No",
        "hpo_target_count": len(hpo_targets),
        "hpo_ids": unique_join(hpo_targets),
        "hpo_names": unique_join(
            f"{target_id}: {hpo_targets[target_id]}" for target_id in hpo_targets
        ),
        "hpo_methods": unique_join(row["mapping_method"] for row in hpo),
        "hpo_best_evidence_tier": best_evidence_tier(hpo),
        "hpo_match_ids": unique_join(row["match_id"] for row in hpo),
        "hpo_additional_evidence_ids": unique_join(
            row["target_id"]
            for row in all_hpo
            if row["selected_for_mapping"] != "Yes" and row["target_id"] not in hpo_targets
        ),
        "review_flags": unique_join(flags),
    }


def build_mapping_records(input_records, umls_by_code, mondo_index, mondo_data, hpo_data):
    all_evidence = []
    for record in input_records:
        umls = umls_by_code[record["snomed_code"]]
        all_evidence.extend(mondo_evidence_for_record(record, umls, mondo_index, mondo_data))
        all_evidence.extend(hpo_evidence_for_record(record, umls, hpo_data))
    all_evidence = select_best_evidence(aggregate_evidence_rows(all_evidence))
    evidence_by_source = defaultdict(list)
    for row in all_evidence:
        evidence_by_source[row["snomed_code"]].append(row)
    mappings = [
        mapping_record(
            record,
            umls_by_code[record["snomed_code"]],
            evidence_by_source.get(record["snomed_code"], ()),
        )
        for record in input_records
    ]
    return mappings, all_evidence


def build_snomed_atom_rows(input_records, umls_by_code):
    rows = []
    for record in input_records:
        for atom in sorted(umls_by_code[record["snomed_code"]]["snomed_atoms"]):
            rows.append(
                {
                    "source_row": record["source_row"],
                    "snomed_code": record["snomed_code"],
                    "input_snomed_name": record["input_snomed_name"],
                    "cui": atom[0],
                    "scui": atom[1],
                    "code": atom[2],
                    "tty": atom[3],
                    "ispref": atom[4],
                    "suppress": atom[5],
                    "term": atom[6],
                }
            )
    return rows


def summarize(mappings, evidence, snomed_atoms=None):
    total = len(mappings)
    status_counts = Counter(row["mapping_status"] for row in mappings)
    umls_counts = Counter(row["umls_snomed_status"] for row in mappings)
    return [
        ("Input clinical findings", total),
        ("Unique SNOMED CT codes", len({row["snomed_code"] for row in mappings})),
        ("UMLS SNOMEDCT_US unsuppressed", umls_counts["unsuppressed"]),
        ("UMLS SNOMEDCT_US suppressed only", umls_counts["suppressed only"]),
        ("Not found in UMLS SNOMEDCT_US", umls_counts["not found"]),
        ("Maps to MONDO", sum(row["maps_to_mondo"] == "Yes" for row in mappings)),
        ("Maps to HPO", sum(row["maps_to_hpo"] == "Yes" for row in mappings)),
        ("Maps to both", status_counts["Both"]),
        ("MONDO only", status_counts["MONDO only"]),
        ("HPO only", status_counts["HPO only"]),
        ("Maps to neither", status_counts["Neither"]),
        ("Distinct selected MONDO targets", len({row["target_id"] for row in evidence if row["target_vocab"] == "MONDO" and row["selected_for_mapping"] == "Yes"})),
        ("Distinct selected HPO targets", len({row["target_id"] for row in evidence if row["target_vocab"] == "HPO" and row["selected_for_mapping"] == "Yes"})),
        ("Normalized evidence rows", len(evidence)),
        ("Lower-tier evidence rows", sum(row["selected_for_mapping"] == "No" for row in evidence)),
        ("SNOMEDCT_US atom rows", len(snomed_atoms or ())),
        ("Rows with review flags", sum(bool(row["review_flags"]) for row in mappings)),
    ]


def excel_safe(value):
    value = value if isinstance(value, (int, float)) else str(value or "")
    if isinstance(value, str) and len(value) > 32_767:
        return value[:32_740] + " … [truncated]"
    return value


def write_workbook(path: Path, mappings, evidence, metadata, snomed_atoms=None):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.worksheet.table import Table, TableStyleInfo
    except ImportError as exc:  # pragma: no cover - environment-specific error path
        raise RuntimeError("openpyxl is required to write the output XLSX") from exc

    workbook = Workbook()
    summary_sheet = workbook.active
    summary_sheet.title = "Summary"
    mapping_sheet = workbook.create_sheet("Mappings")
    evidence_sheet = workbook.create_sheet("Evidence")
    snomed_sheet = workbook.create_sheet("SNOMED UMLS atoms")
    methods_sheet = workbook.create_sheet("Methods & provenance")

    snomed_atoms = list(snomed_atoms or ())
    summary_rows = summarize(mappings, evidence, snomed_atoms)
    summary_sheet.append(["Metric", "Value"])
    for metric, value in summary_rows:
        summary_sheet.append([metric, value])

    mapping_sheet.append([label for _key, label in MAPPING_COLUMNS])
    for row in mappings:
        mapping_sheet.append([excel_safe(row.get(key)) for key, _label in MAPPING_COLUMNS])

    evidence_sheet.append([label for _key, label in EVIDENCE_COLUMNS])
    for row in evidence:
        evidence_sheet.append([excel_safe(row.get(key)) for key, _label in EVIDENCE_COLUMNS])

    snomed_sheet.append([label for _key, label in SNOMED_ATOM_COLUMNS])
    for row in snomed_atoms:
        snomed_sheet.append([excel_safe(row.get(key)) for key, _label in SNOMED_ATOM_COLUMNS])

    methods_sheet.append(["Mapping method", "Evidence tier", "Definition"])
    for row in METHOD_ROWS:
        methods_sheet.append(list(row))
    methods_sheet.append([])
    methods_sheet.append(["Provenance field", "Value", ""])
    for key, value in metadata.items():
        if isinstance(value, (list, tuple, set)):
            value = unique_join(value)
        methods_sheet.append([key, excel_safe(value), ""])

    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(color="FFFFFF", bold=True)
    wrap = Alignment(vertical="top", wrap_text=True)
    top = Alignment(vertical="top")

    for worksheet in workbook.worksheets:
        worksheet.freeze_panes = "A2"
        for cell in worksheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = wrap
        for row in worksheet.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = wrap if isinstance(cell.value, str) and len(cell.value) > 30 else top

    mapping_widths = {
        "A": 12,
        "B": 48,
        "C": 20,
        "D": 42,
        "E": 24,
        "F": 24,
        "G": 42,
        "H": 24,
        "N": 16,
        "Q": 28,
        "R": 55,
        "S": 34,
        "W": 30,
        "Z": 28,
        "AA": 55,
        "AB": 30,
        "AG": 42,
    }
    for column, width in mapping_widths.items():
        mapping_sheet.column_dimensions[column].width = width
    for column in ("I", "J", "K", "L", "M", "O", "P", "T", "U", "V", "X", "Y", "AC", "AD", "AE", "AF"):
        mapping_sheet.column_dimensions[column].width = 20
    for column, width in {"A": 12, "B": 18, "C": 42, "D": 16, "E": 20, "F": 45, "G": 32, "H": 22, "I": 20, "J": 28, "K": 18, "L": 24, "M": 34, "N": 45}.items():
        evidence_sheet.column_dimensions[column].width = width
    for column, width in {"A": 12, "B": 22, "C": 42, "D": 18, "E": 22, "F": 22, "G": 12, "H": 12, "I": 12, "J": 55}.items():
        snomed_sheet.column_dimensions[column].width = width
    summary_sheet.column_dimensions["A"].width = 42
    summary_sheet.column_dimensions["B"].width = 18
    methods_sheet.column_dimensions["A"].width = 38
    methods_sheet.column_dimensions["B"].width = 95
    methods_sheet.column_dimensions["C"].width = 60

    for worksheet, table_name in (
        (summary_sheet, "ClinicalFindingSummary"),
        (mapping_sheet, "ClinicalFindingMappings"),
        (evidence_sheet, "ClinicalFindingEvidence"),
        (snomed_sheet, "ClinicalFindingSnomedAtoms"),
    ):
        if worksheet.max_row >= 2:
            table = Table(displayName=table_name, ref=worksheet.dimensions)
            table.tableStyleInfo = TableStyleInfo(
                name="TableStyleMedium2",
                showFirstColumn=False,
                showLastColumn=False,
                showRowStripes=True,
                showColumnStripes=False,
            )
            worksheet.add_table(table)

    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)


def target_links(ids_value: str, names_value: str) -> str:
    ids = [part.strip() for part in ids_value.split(" | ") if part.strip()]
    names = {}
    for part in names_value.split(" | "):
        match = re.match(r"((?:MONDO|HP):\d+):\s*(.*)", part.strip())
        if match:
            names[match.group(1)] = match.group(2)
    rendered = []
    for target_id in ids:
        if target_id.startswith("MONDO:"):
            url = f"https://purl.obolibrary.org/obo/{target_id.replace(':', '_')}"
        elif target_id.startswith("HP:"):
            url = f"https://purl.obolibrary.org/obo/{target_id.replace(':', '_')}"
        else:
            url = ""
        label = f"{target_id}: {names.get(target_id, '')}".rstrip(": ")
        if url:
            rendered.append(
                f'<a href="{html.escape(url)}" target="_blank" rel="noopener">{html.escape(label)}</a>'
            )
        else:
            rendered.append(html.escape(label))
    return "<br>".join(rendered) or '<span class="muted">—</span>'


def write_html(path: Path, mappings, evidence, metadata, snomed_atoms=None):
    summary_rows = summarize(mappings, evidence, snomed_atoms)
    summary = dict(summary_rows)
    total = max(1, int(summary["Input clinical findings"]))

    cards = []
    for label in ("Input clinical findings", "Maps to MONDO", "Maps to HPO", "Maps to both", "Maps to neither"):
        value = int(summary[label])
        percent = "" if label == "Input clinical findings" else f"<small>{value / total * 100:.1f}%</small>"
        cards.append(
            f'<div class="card"><span>{html.escape(label)}</span><strong>{value:,}</strong>{percent}</div>'
        )

    summary_table_rows = "".join(
        f"<tr><th>{html.escape(str(metric))}</th><td>{int(value):,}</td></tr>"
        for metric, value in summary_rows
    )
    method_rows = "".join(
        "<tr>"
        f"<td>{html.escape(method)}</td><td><code>{html.escape(tier)}</code></td>"
        f"<td>{html.escape(description)}</td></tr>"
        for method, tier, description in METHOD_ROWS
    )
    provenance_rows = "".join(
        f"<tr><th>{html.escape(str(key))}</th><td>{html.escape(unique_join(value) if isinstance(value, (list, tuple, set)) else str(value))}</td></tr>"
        for key, value in metadata.items()
    )

    body_rows = []
    for row in mappings:
        search_text = " ".join(
            str(row.get(key, ""))
            for key in (
                "snomed_code",
                "input_snomed_name",
                "umls_preferred_name",
                "mondo_ids",
                "mondo_names",
                "hpo_ids",
                "hpo_names",
                "review_flags",
            )
        ).casefold()
        source_url = f"http://snomed.info/id/{row['snomed_code']}"
        body_rows.append(
            f'<tr data-status="{html.escape(row["mapping_status"])}" '
            f'data-umls="{html.escape(row["umls_snomed_status"])}" '
            f'data-search="{html.escape(search_text)}">'
            f'<td>{int(row["source_row"]):,}</td>'
            f'<td><a href="{html.escape(source_url)}" target="_blank" rel="noopener">{html.escape(row["snomed_code"])}</a></td>'
            f'<td><strong>{html.escape(row["input_snomed_name"])}</strong><br><span class="muted">{html.escape(row["clinical_finding"])}</span></td>'
            f'<td><span class="pill umls-{html.escape(row["umls_snomed_status"].replace(" ", "-"))}">{html.escape(row["umls_snomed_status"])}</span>'
            f'<br>{html.escape(row["umls_preferred_name"] or "—")}<br><span class="muted">{html.escape(row["umls_cuis"] or "No unsuppressed CUI")}</span></td>'
            f'<td><span class="pill status-{html.escape(row["mapping_status"].lower().replace(" ", "-"))}">{html.escape(row["mapping_status"])}</span></td>'
            f'<td>{target_links(row["mondo_ids"], row["mondo_names"])}<br><span class="muted">{html.escape(row["mondo_methods"] or "No exact mapping")}'
            f'{"<br>Lower-tier evidence: " + html.escape(row["mondo_additional_evidence_ids"]) if row["mondo_additional_evidence_ids"] else ""}</span></td>'
            f'<td>{target_links(row["hpo_ids"], row["hpo_names"])}<br><span class="muted">{html.escape(row["hpo_methods"] or "No direct/CUI mapping")}'
            f'{"<br>Lower-tier evidence: " + html.escape(row["hpo_additional_evidence_ids"]) if row["hpo_additional_evidence_ids"] else ""}</span></td>'
            f'<td>{html.escape(row["review_flags"] or "—")}</td>'
            "</tr>"
        )

    generated = html.escape(str(metadata["Generated UTC"]))
    document = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Clinical Findings SNOMED CT to HPO and MONDO</title>
<style>
:root {{--ink:#17202a;--muted:#5f6b76;--blue:#164e72;--blue2:#0f6b8f;--line:#d8e0e7;--paper:#fff;--wash:#f4f7f9;--green:#1d6b45;--amber:#8a5a00;--red:#9b2c2c}}
*{{box-sizing:border-box}} body{{margin:0;background:var(--wash);color:var(--ink);font:14px/1.45 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
header{{background:linear-gradient(125deg,var(--blue),var(--blue2));color:#fff;padding:32px max(24px,calc((100vw - 1500px)/2))}}
h1{{margin:0 0 8px;font-size:30px}} header p{{margin:5px 0;max-width:1100px;color:#e6f2f7}}
main{{max-width:1500px;margin:0 auto;padding:24px}} h2{{margin-top:30px;color:var(--blue)}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:20px 0}}
.card{{background:var(--paper);border:1px solid var(--line);border-radius:10px;padding:15px;box-shadow:0 2px 8px #2233440d}}
.card span,.card small{{display:block;color:var(--muted)}} .card strong{{display:block;font-size:26px;color:var(--blue)}}
.note,details{{background:var(--paper);border:1px solid var(--line);border-radius:9px;padding:14px;margin:14px 0}}
.controls{{position:sticky;top:0;z-index:4;display:flex;gap:10px;flex-wrap:wrap;background:rgba(244,247,249,.96);padding:12px 0}}
input,select{{border:1px solid #aebdca;border-radius:7px;padding:9px 11px;background:#fff;min-width:190px}} input{{flex:1;min-width:280px}}
.table-wrap{{overflow:auto;border:1px solid var(--line);border-radius:9px;background:#fff;max-height:72vh}}
table{{border-collapse:collapse;width:100%}} th,td{{border-bottom:1px solid var(--line);padding:9px 10px;text-align:left;vertical-align:top}}
thead th{{position:sticky;top:0;background:#eaf1f5;color:#123d55;z-index:2;white-space:nowrap}} tbody tr:hover{{background:#f7fbfd}}
.mapping-table td:nth-child(1){{text-align:right}} .mapping-table td:nth-child(3){{min-width:330px}} .mapping-table td:nth-child(6),.mapping-table td:nth-child(7){{min-width:300px}}
a{{color:#075d88;text-decoration:none}} a:hover{{text-decoration:underline}} .muted{{color:var(--muted);font-size:12px}}
.pill{{display:inline-block;border-radius:999px;padding:2px 8px;font-size:12px;font-weight:650;background:#e8eef2}}
.status-both,.umls-unsuppressed{{color:var(--green);background:#e7f4ec}} .status-neither,.umls-suppressed-only,.umls-not-found{{color:var(--red);background:#faeaea}}
.status-mondo-only,.status-hpo-only{{color:var(--amber);background:#fff4d8}} code{{white-space:nowrap}} .hidden{{display:none}}
@media (max-width:700px){{main{{padding:14px}}header{{padding:24px 14px}}h1{{font-size:24px}}}}
</style>
</head>
<body>
<header>
  <h1>Clinical Findings: SNOMED CT → HPO and MONDO</h1>
  <p>Conservative exact/xref mapping with UMLS terminology validation. OHDSI and fuzzy lexical matching are not used.</p>
  <p>Generated {generated}</p>
</header>
<main>
  <section class="cards">{''.join(cards)}</section>
  <div class="note"><strong>Interpretation.</strong> MONDO accepts exactMatch SSSOM mappings to active MONDO terms. HPO accepts direct SNOMED xrefs or active HPO atoms sharing an unsuppressed UMLS CUI with the source. For source codes absent from SNOMEDCT_US or represented only by suppressed atoms, an exact normalized match to an active ontology label or EXACT synonym is allowed and flagged for review. Evidence is selected in this order: direct, shared CUI, external-xref bridge, then exact-name fallback. “Neither” means no mapping under these rules, not that no biological relationship exists.</div>
  <details><summary><strong>Full summary</strong></summary><table><tbody>{summary_table_rows}</tbody></table></details>
  <details><summary><strong>Mapping methods and evidence tiers</strong></summary><table><thead><tr><th>Method</th><th>Tier</th><th>Definition</th></tr></thead><tbody>{method_rows}</tbody></table></details>
  <details><summary><strong>Source provenance</strong></summary><table><tbody>{provenance_rows}</tbody></table></details>
  <h2>Source-level mappings</h2>
  <div class="controls">
    <input id="search" type="search" placeholder="Search SCTID, finding, UMLS, MONDO, HPO, or review flag">
    <select id="status"><option value="">All mapping statuses</option><option>Both</option><option>MONDO only</option><option>HPO only</option><option>Neither</option></select>
    <select id="umls"><option value="">All UMLS statuses</option><option>unsuppressed</option><option>suppressed only</option><option>not found</option></select>
    <span id="visible" class="note" style="margin:0;padding:8px 12px">{len(mappings):,} rows</span>
  </div>
  <div class="table-wrap">
    <table class="mapping-table"><thead><tr><th>Row</th><th>SNOMED CT</th><th>Clinical finding</th><th>UMLS validation</th><th>Status</th><th>MONDO</th><th>HPO</th><th>Review flags</th></tr></thead><tbody id="rows">{''.join(body_rows)}</tbody></table>
  </div>
</main>
<script>
const search=document.getElementById('search'),status=document.getElementById('status'),umls=document.getElementById('umls'),rows=[...document.querySelectorAll('#rows tr')],visible=document.getElementById('visible');
function filterRows(){{const q=search.value.trim().toLowerCase(),s=status.value,u=umls.value;let n=0;for(const row of rows){{const show=(!q||row.dataset.search.includes(q))&&(!s||row.dataset.status===s)&&(!u||row.dataset.umls===u);row.classList.toggle('hidden',!show);if(show)n++;}}visible.textContent=n.toLocaleString()+' rows';}}
for(const control of [search,status,umls]){{control.addEventListener('input',filterRows);control.addEventListener('change',filterRows);}}
</script>
</body></html>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(document, encoding="utf-8")


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path(DEFAULT_INPUT))
    parser.add_argument("--output-xlsx", type=Path, default=Path(DEFAULT_XLSX))
    parser.add_argument("--output-html", type=Path, default=Path(DEFAULT_HTML))
    parser.add_argument("--mrconso", type=Path, default=Path(default_available_mrconso()))
    parser.add_argument("--mondo-mappings-dir", type=Path, default=Path(DEFAULT_MONDO_MAPPINGS_DIR))
    parser.add_argument("--mondo-obo", type=Path, default=Path(DEFAULT_MONDO_OBO))
    parser.add_argument("--hpo-obo", type=Path, default=Path(DEFAULT_HPO_OBO))
    parser.add_argument(
        "--mrconso-progress-every",
        type=int,
        default=5_000_000,
        help="Print progress after this many MRCONSO rows; use 0 to disable.",
    )
    return parser.parse_args()


def require_file(path: Path, label: str):
    if not path.exists():
        raise FileNotFoundError(f"Missing {label}: {path}")


def main():
    args = parse_args()
    require_file(args.input, "input workbook")
    require_file(args.mrconso, "UMLS MRCONSO")
    require_file(args.mondo_obo, "MONDO OBO")
    require_file(args.hpo_obo, "HPO OBO")
    if not args.mondo_mappings_dir.exists():
        raise FileNotFoundError(f"Missing MONDO mappings directory: {args.mondo_mappings_dir}")
    mapping_paths = sorted(args.mondo_mappings_dir.glob("*.sssom.tsv"))
    if not mapping_paths:
        raise FileNotFoundError(f"No *.sssom.tsv mappings in {args.mondo_mappings_dir}")

    print(f"Reading {args.input}", file=sys.stderr, flush=True)
    input_records = read_input_workbook(args.input)
    target_codes = {record["snomed_code"] for record in input_records}
    print(f"Loaded {len(input_records):,} unique SNOMED CT rows", file=sys.stderr, flush=True)

    print("Loading active MONDO and HPO terms", file=sys.stderr, flush=True)
    active_mondo_ids = load_active_mondo_ids(args.mondo_obo)
    mondo_data = parse_obo(args.mondo_obo, "MONDO")
    hpo_data = parse_obo(args.hpo_obo, "HPO")
    print("Loading exact MONDO SSSOM mappings", file=sys.stderr, flush=True)
    mondo_index = load_mondo_exact_mapping_index(
        mapping_paths,
        active_mondo_ids=active_mondo_ids,
    )

    print(f"Validating SNOMED CT codes against {args.mrconso}", file=sys.stderr, flush=True)
    umls_by_code = scan_mrconso(
        args.mrconso,
        target_codes,
        set(mondo_index["object_to_mondo"]),
        hpo_data["active_ids"],
        hpo_data["alt_to_primary"],
        progress_every=args.mrconso_progress_every,
    )
    mappings, evidence = build_mapping_records(
        input_records,
        umls_by_code,
        mondo_index,
        mondo_data,
        hpo_data,
    )
    snomed_atoms = build_snomed_atom_rows(input_records, umls_by_code)

    metadata = {
        "Generated UTC": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "Input workbook": str(args.input.resolve()),
        "Input SHA-256": sha256_file(args.input),
        "UMLS release": umls_release_from_path(args.mrconso),
        "MRCONSO path": str(args.mrconso.resolve()),
        "SNOMED authority": "MRCONSO SNOMEDCT_US rows; SCUI, CODE, TTY, ISPREF, SUPPRESS retained",
        "MONDO OBO": str(args.mondo_obo.resolve()),
        "MONDO mapping directory": str(args.mondo_mappings_dir.resolve()),
        "MONDO SSSOM files scanned": len(mapping_paths),
        "MONDO predicates accepted": "skos:exactMatch | exactMatch",
        "Active MONDO terms": len(active_mondo_ids),
        "HPO OBO": str(args.hpo_obo.resolve()),
        "Active HPO terms": len(hpo_data["active_ids"]),
        "Mapping policy": "Exact MONDO SSSOM mappings; direct HPO xrefs or unsuppressed shared UMLS CUI; exact active ontology label/EXACT-synonym fallback when SNOMEDCT_US code is absent or suppressed-only; prefer direct_exact over cui_equivalent over cui_xref_bridge over lexical_exact; no OHDSI or fuzzy mapping",
    }
    write_workbook(args.output_xlsx, mappings, evidence, metadata, snomed_atoms)
    write_html(args.output_html, mappings, evidence, metadata, snomed_atoms)
    summary = dict(summarize(mappings, evidence, snomed_atoms))
    print(
        f"Wrote {args.output_xlsx} and {args.output_html}: "
        f"{summary['Maps to MONDO']:,} MONDO, {summary['Maps to HPO']:,} HPO, "
        f"{summary['Maps to both']:,} both",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
