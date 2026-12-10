#!/usr/bin/env python3
import argparse
import csv
import gzip
import json
import pickle
import re
from pathlib import Path
from urllib.request import Request, urlopen

from _paths import default_mrconso_path, repo_path


DEFAULT_INPUT = repo_path("outputs", "tables", "faers_glp1_source_all_pairs.csv")
DEFAULT_OUTPUT = repo_path("outputs", "reports", "faers_glp1_meddra_all_with_all_sources.csv")
DEFAULT_MONDO_SSSOM = repo_path("outputs", "cache", "mondo.sssom.tsv")
DEFAULT_MONDO_SSSOM_URL = "https://purl.obolibrary.org/obo/mondo/mappings/mondo.sssom.tsv"
DEFAULT_MONDO_OBO = repo_path("outputs", "cache", "mondo.obo")
DEFAULT_MONDO_OBO_URL = "https://purl.obolibrary.org/obo/mondo.obo"
DEFAULT_MONDO_MAPPINGS_DIR = repo_path("outputs", "cache", "mondo_mappings")
DEFAULT_MONDO_MAPPINGS_API_URL = (
    "https://api.github.com/repos/monarch-initiative/mondo/contents/src/ontology/mappings?ref=master"
)
DEFAULT_MRCONSO_CACHE = repo_path("outputs", "cache", "mrconso_cache.pkl.gz")

UMLS_SAB_TO_MONDO_PREFIX = {
    "DO": "DOID",
    "DOID": "DOID",
    "EFO": "EFO",
    "GARD": "GARD",
    "HPO": "HP",
    "ICD10": "ICD10WHO",
    "ICD10CM": "ICD10CM",
    "MDR": "MedDRA",
    "MEDGEN": "MEDGEN",
    "MSH": "mesh",
    "NCIT": "NCIT",
    "NCI": "NCIT",
    "OMIM": "OMIM",
    "ORPHANET": "Orphanet",
    "ORDO": "Orphanet",
    "SNOMEDCT": "SCTID",
    "SNOMEDCT_US": "SCTID",
}

SOURCE_COLUMNS = [
    ("string_match_snomed_codes", "string_match_snomed_names", "string_codes", "string_strings"),
    ("cui_match_snomed_codes", "cui_match_snomed_names", "cui_codes", "cui_strings"),
    ("meddra_to_snomed_map_codes", "meddra_to_snomed_map_names", "meddra_map_codes", "meddra_map_strings"),
    ("snomed_to_meddra_map_codes", "snomed_to_meddra_map_names", "snomed_map_codes", "snomed_map_strings"),
    ("ohdsi_snomed_codes", "ohdsi_snomed_names", "ohdsi_codes", "ohdsi_strings"),
    ("pubmedbert_snomed_codes", "pubmedbert_snomed_names", "pubmedbert_codes", "pubmedbert_strings"),
    (
        "meddra_parent_fallback_snomed_codes",
        "meddra_parent_fallback_snomed_names",
        "mdr_parent_snomed_code",
        "mdr_parent_snomed_string",
    ),
]

SELECTED_COLUMNS = [
    ("preferred_snomed_codes", "preferred_snomed_names", "preferred_mapping_codes", "preferred_mapping_strings"),
]

MONDO_OUTPUT_FIELDNAMES = [
    "mondo_ids",
    "mondo_names",
    "mondo_mapping_sources",
    "mondo_mapping_match_ids",
    "mondo_mapping_predicates",
    "mondo_mapping_justifications",
    "mondo_mapping_files",
    "mondo_snomed_candidate_codes",
    "mondo_snomed_candidate_names",
    "mondo_snomed_candidate_mondo_ids",
    "mondo_snomed_candidate_predicates",
    "mondo_snomed_candidate_files",
    "mondo_snomed_new_candidate_codes",
    "mondo_snomed_new_candidate_names",
    "mondo_string_match_ids",
    "mondo_string_match_names",
    "mondo_string_match_terms",
    "mondo_string_match_scopes",
    "mondo_string_snomed_candidate_codes",
    "mondo_string_snomed_candidate_names",
    "mondo_string_snomed_new_candidate_codes",
    "mondo_string_snomed_new_candidate_names",
    "umls_string_match_cuis",
    "umls_string_match_terms",
    "umls_string_match_sources",
    "umls_string_mondo_ids",
    "umls_string_mondo_names",
    "umls_string_mondo_match_ids",
    "umls_string_mondo_sources",
    "umls_string_snomed_candidate_codes",
    "umls_string_snomed_candidate_names",
    "umls_string_snomed_new_candidate_codes",
    "umls_string_snomed_new_candidate_names",
]

SNOMED_MAPPING_INPUT_COLUMNS = [
    "preferred_mapping_codes",
    "snomed_codes",
    "string_codes",
    "cui_codes",
    "meddra_map_codes",
    "snomed_map_codes",
    "ohdsi_codes",
    "pubmedbert_codes",
    "mdr_parent_snomed_code",
]

OUTPUT_FIELDNAMES = [
    "rxcui",
    "ingredient_name",
    "meddra_code",
    "meddra_name",
    *MONDO_OUTPUT_FIELDNAMES,
]
for output_code_column, output_name_column, _, _ in SELECTED_COLUMNS:
    OUTPUT_FIELDNAMES.extend([output_code_column, output_name_column])
for output_code_column, output_name_column, _, _ in SOURCE_COLUMNS:
    OUTPUT_FIELDNAMES.extend([output_code_column, output_name_column])


def default_available_mrconso_path():
    candidates = [
        Path.home() / "Downloads" / "2026AA" / "META" / "MRCONSO.RRF",
        Path(default_mrconso_path()),
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return ""


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Build a minimal FAERS GLP-1 RxCUI/MedDRA/SNOMED candidate CSV with SNOMED "
            "candidates broken out by mapping source."
        )
    )
    parser.add_argument("--input", default=DEFAULT_INPUT, help="All-source FAERS pair CSV.")
    parser.add_argument("--output", default=DEFAULT_OUTPUT, help="Output CSV path.")
    parser.add_argument(
        "--mondo-sssom",
        action="append",
        default=None,
        help=(
            "Additional MONDO SSSOM mapping TSV to load. By default the full official MONDO "
            "mappings directory is used."
        ),
    )
    parser.add_argument(
        "--mondo-sssom-url",
        default=DEFAULT_MONDO_SSSOM_URL,
        help="Legacy aggregate MONDO SSSOM URL used only if the full mappings directory is unavailable.",
    )
    parser.add_argument(
        "--mondo-obo",
        default=DEFAULT_MONDO_OBO,
        help="MONDO OBO file used for exact label/synonym string matching.",
    )
    parser.add_argument(
        "--mondo-obo-url",
        default=DEFAULT_MONDO_OBO_URL,
        help="URL used to download the MONDO OBO file when --mondo-obo is missing.",
    )
    parser.add_argument(
        "--refresh-mondo-obo",
        action="store_true",
        help="Refresh the cached MONDO OBO file before building string-match columns.",
    )
    parser.add_argument(
        "--mondo-mappings-dir",
        default=DEFAULT_MONDO_MAPPINGS_DIR,
        help="Directory used to cache all official MONDO SSSOM mapping TSVs.",
    )
    parser.add_argument(
        "--mondo-mappings-api-url",
        default=DEFAULT_MONDO_MAPPINGS_API_URL,
        help="GitHub API URL for the official MONDO mappings directory.",
    )
    parser.add_argument(
        "--refresh-mondo-mappings",
        action="store_true",
        help="Refresh the cached official MONDO SSSOM mapping TSVs before building the report.",
    )
    parser.add_argument(
        "--mrconso-cache",
        default=DEFAULT_MRCONSO_CACHE,
        help="MRCONSO cache used for MedDRA/SNOMED -> UMLS -> MONDO bridging when available.",
    )
    parser.add_argument(
        "--mrconso",
        default=default_available_mrconso_path(),
        help=(
            "Full UMLS MRCONSO.RRF used to bridge MedDRA/SNOMED CUIs through every MONDO xref "
            "namespace available in MRCONSO."
        ),
    )
    return parser.parse_args()


def clean(value):
    return (value or "").strip()


def parse_code_list(value):
    normalized = (value or "").replace("|", ",").replace(";", ",")
    return [part.strip() for part in normalized.split(",") if part.strip()]


def normalize_string_match_text(value):
    value = (value or "").strip().lower()
    value = re.sub(r"\([^)]*\)\s*$", "", value).strip()
    value = value.replace("&", " and ")
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return " ".join(value.split())


def string_match_keys(value):
    normalized = normalize_string_match_text(value)
    if not normalized:
        return set()
    keys = {normalized}
    spelling_normalized = normalized
    replacements = [
        ("haem", "hem"),
        ("oesoph", "esoph"),
        ("oedema", "edema"),
        ("diarrhoea", "diarrhea"),
        ("foetal", "fetal"),
        ("tumour", "tumor"),
        ("anaemia", "anemia"),
        ("leukaemia", "leukemia"),
        ("colour", "color"),
    ]
    for source, target in replacements:
        spelling_normalized = spelling_normalized.replace(source, target)
    if spelling_normalized:
        keys.add(spelling_normalized)
    return keys


def unique_join(values):
    seen = set()
    result = []
    for value in values:
        value = clean(value)
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return " | ".join(result)


def ensure_mondo_sssom(path, url):
    path = Path(path)
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    request = Request(url, headers={"User-Agent": "faers-mondo-mapping/1.0"})
    with urlopen(request, timeout=120) as response, path.open("wb") as handle:
        handle.write(response.read())
    return path


def ensure_mondo_obo(path, url, refresh=False):
    path = Path(path)
    if path.exists() and not refresh:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    request = Request(url, headers={"User-Agent": "faers-mondo-mapping/1.0"})
    with urlopen(request, timeout=120) as response, path.open("wb") as handle:
        handle.write(response.read())
    return path


def ensure_mondo_mapping_files(mapping_dir, api_url, refresh=False, fallback_sssom_url=DEFAULT_MONDO_SSSOM_URL):
    mapping_dir = Path(mapping_dir)
    mapping_dir.mkdir(parents=True, exist_ok=True)
    existing_paths = sorted(mapping_dir.glob("*.sssom.tsv"))
    if existing_paths and not refresh:
        return existing_paths

    request = Request(api_url, headers={"User-Agent": "faers-mondo-mapping/1.0"})
    try:
        with urlopen(request, timeout=120) as response:
            manifest = json.load(response)
    except Exception:
        if existing_paths:
            return existing_paths
        return [ensure_mondo_sssom(DEFAULT_MONDO_SSSOM, fallback_sssom_url)]

    mapping_items = [
        item
        for item in manifest
        if item.get("type") == "file"
        and (item.get("name") or "").endswith(".sssom.tsv")
        and item.get("download_url")
    ]
    downloaded_paths = []
    for item in mapping_items:
        output_path = mapping_dir / item["name"]
        download_request = Request(item["download_url"], headers={"User-Agent": "faers-mondo-mapping/1.0"})
        with urlopen(download_request, timeout=120) as response, output_path.open("wb") as handle:
            handle.write(response.read())
        downloaded_paths.append(output_path)

    manifest_path = mapping_dir / "manifest.json"
    with manifest_path.open("w", encoding="utf-8") as handle:
        json.dump(mapping_items, handle, indent=2, sort_keys=True)
        handle.write("\n")

    return sorted(downloaded_paths)


def parse_obo_synonym_value(line):
    match = re.match(r'synonym:\s+"([^"]+)"\s+([A-Z]+)', line)
    if not match:
        return "", ""
    return match.group(1), match.group(2).lower()


def load_active_mondo_ids(obo_path):
    active_ids = set()
    current = None

    def add_term(term):
        if not term or term.get("obsolete"):
            return
        mondo_id = clean(term.get("id"))
        if mondo_id.startswith("MONDO:"):
            active_ids.add(mondo_id)

    with Path(obo_path).open(encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.rstrip("\n")
            if line == "[Term]":
                add_term(current)
                current = {}
                continue
            if line.startswith("["):
                add_term(current)
                current = None
                continue
            if current is None:
                continue
            if line.startswith("id: "):
                current["id"] = line.split("id: ", 1)[1].strip()
            elif line.startswith("is_obsolete: true"):
                current["obsolete"] = True
    add_term(current)
    return active_ids


def load_active_snomed_codes_from_mrconso(mrconso_path):
    mrconso_path = Path(mrconso_path) if mrconso_path else None
    if not mrconso_path or not mrconso_path.exists():
        return None

    active_codes = set()
    with mrconso_path.open("r", encoding="latin-1", errors="replace", newline="") as handle:
        for line in handle:
            row = line.rstrip("\n").split("|")
            if len(row) < 17 or row[11] != "SNOMEDCT_US" or row[16] != "N":
                continue
            code = clean(row[9]) or clean(row[13])
            if code:
                active_codes.add(code)
    return active_codes


def load_mondo_string_index(obo_path):
    string_index = {}
    current = None

    def add_term(term):
        if not term or term.get("obsolete") or not clean(term.get("id")).startswith("MONDO:"):
            return
        mondo_id = clean(term.get("id"))
        mondo_name = clean(term.get("name"))
        labels = []
        if mondo_name:
            labels.append((mondo_name, "label"))
        labels.extend(term.get("synonyms", ()))
        for label, scope in labels:
            for key in string_match_keys(label):
                string_index.setdefault(key, []).append(
                    {
                        "mondo_id": mondo_id,
                        "mondo_name": mondo_name,
                        "match_term": label,
                        "match_scope": scope,
                    }
                )

    with Path(obo_path).open(encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.rstrip("\n")
            if line == "[Term]":
                add_term(current)
                current = {"synonyms": []}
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
            elif line.startswith("is_obsolete: true"):
                current["obsolete"] = True
            elif line.startswith("synonym: "):
                synonym, scope = parse_obo_synonym_value(line)
                if synonym:
                    current["synonyms"].append((synonym, f"synonym_{scope}"))
    add_term(current)
    return string_index


def load_mondo_mapping_index(paths, active_mondo_ids=None, active_snomed_codes=None):
    if isinstance(paths, (str, Path)):
        paths = [paths]
    active_mondo_ids = set(active_mondo_ids or ())
    active_snomed_codes = None if active_snomed_codes is None else set(active_snomed_codes)

    object_to_mondo = {}
    mondo_to_objects = {}
    seen = set()

    for path in paths:
        source_file = Path(path).name
        with Path(path).open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader((line for line in handle if not line.startswith("#")), delimiter="\t")
            for row in reader:
                subject_id = clean(row.get("subject_id"))
                subject_label = clean(row.get("subject_label"))
                object_id = clean(row.get("object_id"))
                object_label = clean(row.get("object_label"))
                predicate = clean(row.get("predicate_id"))
                justification = clean(row.get("mapping_justification"))
                if not subject_id or not object_id:
                    continue

                if subject_id.startswith("MONDO:"):
                    mondo_id = subject_id
                    mondo_name = subject_label
                    external_id = object_id
                    external_label = object_label
                elif object_id.startswith("MONDO:"):
                    mondo_id = object_id
                    mondo_name = object_label
                    external_id = subject_id
                    external_label = subject_label
                else:
                    continue

                if active_mondo_ids and mondo_id not in active_mondo_ids:
                    continue
                if active_snomed_codes is not None and external_id.startswith("SCTID:"):
                    snomed_code = external_id.split(":", 1)[1]
                    if snomed_code not in active_snomed_codes:
                        continue

                key = (source_file, mondo_id, external_id, predicate, justification)
                if key in seen:
                    continue
                seen.add(key)

                mapping = {
                    "mondo_id": mondo_id,
                    "mondo_name": mondo_name,
                    "object_id": external_id,
                    "object_label": external_label,
                    "predicate": predicate,
                    "justification": justification,
                    "source_file": source_file,
                }
                object_to_mondo.setdefault(external_id, []).append(mapping)
                mondo_to_objects.setdefault(mondo_id, []).append(mapping)

    return {
        "object_to_mondo": object_to_mondo,
        "mondo_to_objects": mondo_to_objects,
        "mapping_file_count": len(list(paths)),
    }


def collect_target_codes(rows):
    meddra_codes = set()
    snomed_codes = set()
    for row in rows:
        meddra_code = clean(row.get("effect_meddra_id"))
        if meddra_code:
            meddra_codes.add(meddra_code)
        for column in SNOMED_MAPPING_INPUT_COLUMNS:
            snomed_codes.update(parse_code_list(row.get(column)))
    return meddra_codes, snomed_codes


def collect_target_string_keys(rows):
    keys = set()
    for row in rows:
        keys.update(string_match_keys(row.get("effect_name")))
    return keys


def load_umls_bridge_from_cache(cache_path, target_meddra_codes, target_snomed_codes):
    cache_path = Path(cache_path)
    if not cache_path.exists() or (not target_meddra_codes and not target_snomed_codes):
        return {}, {}, {}

    with gzip.open(cache_path, "rb") as handle:
        index = pickle.load(handle)

    meddra_to_umls = {}
    for cui, entries in index.get("mdr_by_cui", {}).items():
        for entry in entries:
            code = clean(entry.get("code"))
            if code in target_meddra_codes:
                meddra_to_umls.setdefault(code, set()).add(cui)

    snomed_to_umls = {}
    snomed_name_by_code = {}
    tty_rank = {
        "PT": 0,
        "FN": 1,
        "SY": 2,
    }
    snomed_name_rank = {}
    for cui, entries in index.get("snomed_by_cui", {}).items():
        for entry in entries:
            code = clean(entry.get("code"))
            if code in target_snomed_codes:
                snomed_to_umls.setdefault(code, set()).add(cui)
            name = clean(entry.get("str"))
            if code and name:
                rank = (tty_rank.get(clean(entry.get("tty")), 10), len(name), name)
                if code not in snomed_name_rank or rank < snomed_name_rank[code]:
                    snomed_name_rank[code] = rank
                    snomed_name_by_code[code] = name

    return meddra_to_umls, snomed_to_umls, snomed_name_by_code


def load_umls_string_match_index(mrconso_path, target_string_keys):
    mrconso_path = Path(mrconso_path) if mrconso_path else None
    if not mrconso_path or not mrconso_path.exists() or not target_string_keys:
        return {}

    target_string_keys = set(target_string_keys)
    string_index = {}
    seen = set()
    with mrconso_path.open("r", encoding="latin-1", errors="replace", newline="") as handle:
        for line in handle:
            row = line.rstrip("\n").split("|")
            if len(row) < 17:
                continue
            if row[1] != "ENG":
                continue
            suppress = clean(row[16])
            if suppress and suppress != "N":
                continue
            term = clean(row[14])
            matching_keys = string_match_keys(term) & target_string_keys
            if not matching_keys:
                continue
            cui = clean(row[0])
            sab = clean(row[11])
            code = clean(row[13])
            tty = clean(row[12])
            if not cui or not term:
                continue
            for key in matching_keys:
                dedupe_key = (key, cui, sab, code, term)
                if dedupe_key in seen:
                    continue
                seen.add(dedupe_key)
                string_index.setdefault(key, []).append(
                    {
                        "cui": cui,
                        "term": term,
                        "sab": sab,
                        "code": code,
                        "tty": tty,
                    }
                )
    return string_index


def collect_target_cuis(*cui_maps):
    target_cuis = set()
    for cui_map in cui_maps:
        for cuis in cui_map.values():
            target_cuis.update(cuis)
    return target_cuis


def format_mondo_external_id(sab, code):
    sab = clean(sab)
    code = clean(code)
    if not sab or not code:
        return ""

    prefix = UMLS_SAB_TO_MONDO_PREFIX.get(sab)
    if not prefix:
        return ""

    if code.startswith(f"{prefix}:"):
        return code
    if prefix == "mesh" and code.startswith("MESH:"):
        return f"mesh:{code.split(':', 1)[1]}"
    if prefix == "Orphanet":
        if code.startswith("Orphanet:"):
            return code
        if code.startswith("Orphanet_"):
            return f"Orphanet:{code.split('_', 1)[1]}"
    if prefix == "HP" and code.startswith("HPO:"):
        return f"HP:{code.split(':', 1)[1]}"
    return f"{prefix}:{code}"


def load_umls_external_bridge_from_mrconso(mrconso_path, target_cuis, mondo_object_ids):
    mrconso_path = Path(mrconso_path) if mrconso_path else None
    if not mrconso_path or not mrconso_path.exists() or not target_cuis or not mondo_object_ids:
        return {}

    target_cuis = set(target_cuis)
    mondo_object_ids = set(mondo_object_ids)
    cui_to_external_ids = {}
    with mrconso_path.open("r", encoding="latin-1", errors="replace", newline="") as handle:
        for line in handle:
            row = line.rstrip("\n").split("|")
            if len(row) < 15:
                continue
            cui = row[0]
            if cui not in target_cuis:
                continue
            external_id = format_mondo_external_id(row[11], row[13])
            if external_id and external_id in mondo_object_ids:
                cui_to_external_ids.setdefault(cui, set()).add(external_id)
    return cui_to_external_ids


def add_mondo_hits(hits, mondo_index, match_id, source):
    for mapping in mondo_index["object_to_mondo"].get(match_id, ()):
        hits.append(
            {
                **mapping,
                "match_id": match_id,
                "source": source,
            }
        )


def deduplicate_hits(hits):
    seen = set()
    deduplicated = []
    for hit in hits:
        key = (
            hit.get("mondo_id", ""),
            hit.get("match_id", ""),
            hit.get("source", ""),
            hit.get("predicate", ""),
            hit.get("source_file", ""),
        )
        if key in seen:
            continue
        seen.add(key)
        deduplicated.append(hit)
    return deduplicated


def existing_snomed_codes_for_row(row):
    existing_codes = set()
    for column in SNOMED_MAPPING_INPUT_COLUMNS:
        existing_codes.update(parse_code_list(row.get(column)))
    return existing_codes


def mondo_hits_for_row(row, mondo_index, meddra_to_umls=None, snomed_to_umls=None, cui_to_external_ids=None):
    meddra_to_umls = meddra_to_umls or {}
    snomed_to_umls = snomed_to_umls or {}
    cui_to_external_ids = cui_to_external_ids or {}
    hits = []

    meddra_code = clean(row.get("effect_meddra_id"))
    if meddra_code:
        add_mondo_hits(hits, mondo_index, f"MedDRA:{meddra_code}", "direct_meddra")
        for cui in sorted(meddra_to_umls.get(meddra_code, ())):
            add_mondo_hits(hits, mondo_index, f"UMLS:{cui}", "umls_from_meddra")
            for external_id in sorted(cui_to_external_ids.get(cui, ())):
                if external_id not in {f"MedDRA:{meddra_code}", f"UMLS:{cui}"}:
                    add_mondo_hits(hits, mondo_index, external_id, "umls_xref_from_meddra")

    seen_snomed_codes = set()
    for column in SNOMED_MAPPING_INPUT_COLUMNS:
        for snomed_code in parse_code_list(row.get(column)):
            if snomed_code in seen_snomed_codes:
                continue
            seen_snomed_codes.add(snomed_code)
            add_mondo_hits(hits, mondo_index, f"SCTID:{snomed_code}", "direct_snomed")
            for cui in sorted(snomed_to_umls.get(snomed_code, ())):
                add_mondo_hits(hits, mondo_index, f"UMLS:{cui}", "umls_from_snomed")
                for external_id in sorted(cui_to_external_ids.get(cui, ())):
                    if external_id not in {f"SCTID:{snomed_code}", f"UMLS:{cui}"}:
                        add_mondo_hits(hits, mondo_index, external_id, "umls_xref_from_snomed")

    return deduplicate_hits(hits)


def format_mondo_mapping(hits):
    return {
        "mondo_ids": unique_join(hit["mondo_id"] for hit in hits),
        "mondo_names": unique_join(hit["mondo_name"] for hit in hits),
        "mondo_mapping_sources": unique_join(hit["source"] for hit in hits),
        "mondo_mapping_match_ids": unique_join(hit["match_id"] for hit in hits),
        "mondo_mapping_predicates": unique_join(hit["predicate"] for hit in hits),
        "mondo_mapping_justifications": unique_join(hit["justification"] for hit in hits),
        "mondo_mapping_files": unique_join(hit["source_file"] for hit in hits),
    }


def mondo_snomed_candidates_for_hits(hits, mondo_index, existing_snomed_codes=None, snomed_name_by_code=None):
    existing_snomed_codes = existing_snomed_codes or set()
    snomed_name_by_code = snomed_name_by_code or {}
    candidate_hits = []
    seen = set()
    for hit in hits:
        for mapping in mondo_index["mondo_to_objects"].get(hit["mondo_id"], ()):
            object_id = clean(mapping.get("object_id"))
            if not object_id.startswith("SCTID:"):
                continue
            snomed_code = object_id.split(":", 1)[1]
            key = (
                snomed_code,
                mapping["mondo_id"],
                mapping.get("predicate", ""),
                mapping.get("source_file", ""),
            )
            if key in seen:
                continue
            seen.add(key)
            name = clean(mapping.get("object_label")) or clean(snomed_name_by_code.get(snomed_code))
            candidate_hits.append(
                {
                    "snomed_code": snomed_code,
                    "snomed_name": name,
                    "mondo_id": mapping["mondo_id"],
                    "predicate": mapping.get("predicate", ""),
                    "source_file": mapping.get("source_file", ""),
                    "is_new": snomed_code not in existing_snomed_codes,
                }
            )

    return {
        "mondo_snomed_candidate_codes": unique_join(hit["snomed_code"] for hit in candidate_hits),
        "mondo_snomed_candidate_names": unique_join(hit["snomed_name"] for hit in candidate_hits),
        "mondo_snomed_candidate_mondo_ids": unique_join(hit["mondo_id"] for hit in candidate_hits),
        "mondo_snomed_candidate_predicates": unique_join(hit["predicate"] for hit in candidate_hits),
        "mondo_snomed_candidate_files": unique_join(hit["source_file"] for hit in candidate_hits),
        "mondo_snomed_new_candidate_codes": unique_join(
            hit["snomed_code"] for hit in candidate_hits if hit["is_new"]
        ),
        "mondo_snomed_new_candidate_names": unique_join(
            hit["snomed_name"] for hit in candidate_hits if hit["is_new"]
        ),
    }


def remap_candidate_columns(prefix, candidate_mapping):
    return {
        f"{prefix}_snomed_candidate_codes": candidate_mapping.get("mondo_snomed_candidate_codes", ""),
        f"{prefix}_snomed_candidate_names": candidate_mapping.get("mondo_snomed_candidate_names", ""),
        f"{prefix}_snomed_new_candidate_codes": candidate_mapping.get("mondo_snomed_new_candidate_codes", ""),
        f"{prefix}_snomed_new_candidate_names": candidate_mapping.get("mondo_snomed_new_candidate_names", ""),
    }


def mondo_string_mapping_for_row(row, mondo_string_index, mondo_index, snomed_name_by_code=None):
    matches = []
    seen_matches = set()
    for key in string_match_keys(row.get("effect_name")):
        for match in mondo_string_index.get(key, ()):
            dedupe_key = (match["mondo_id"], match["match_term"], match["match_scope"])
            if dedupe_key in seen_matches:
                continue
            seen_matches.add(dedupe_key)
            matches.append(match)

    hits = [
        {
            "mondo_id": match["mondo_id"],
            "mondo_name": match["mondo_name"],
            "object_id": f"STRING:{match['match_term']}",
            "object_label": match["match_term"],
            "predicate": match["match_scope"],
            "justification": "exact_normalized_string_match",
            "source_file": "mondo.obo",
            "match_id": f"STRING:{match['match_term']}",
            "source": "mondo_string",
        }
        for match in matches
    ]
    candidate_mapping = mondo_snomed_candidates_for_hits(
        hits,
        mondo_index,
        existing_snomed_codes_for_row(row),
        snomed_name_by_code,
    )
    return {
        "mondo_string_match_ids": unique_join(match["mondo_id"] for match in matches),
        "mondo_string_match_names": unique_join(match["mondo_name"] for match in matches),
        "mondo_string_match_terms": unique_join(match["match_term"] for match in matches),
        "mondo_string_match_scopes": unique_join(match["match_scope"] for match in matches),
        **remap_candidate_columns("mondo_string", candidate_mapping),
    }


def umls_string_mapping_for_row(
    row,
    umls_string_index,
    mondo_index,
    cui_to_external_ids=None,
    snomed_name_by_code=None,
):
    cui_to_external_ids = cui_to_external_ids or {}
    matches = []
    seen_matches = set()
    for key in string_match_keys(row.get("effect_name")):
        for match in umls_string_index.get(key, ()):
            dedupe_key = (match["cui"], match["sab"], match["code"], match["term"])
            if dedupe_key in seen_matches:
                continue
            seen_matches.add(dedupe_key)
            matches.append(match)

    hits = []
    for match in matches:
        add_mondo_hits(hits, mondo_index, f"UMLS:{match['cui']}", "umls_string")
        external_id = format_mondo_external_id(match.get("sab"), match.get("code"))
        if external_id:
            add_mondo_hits(hits, mondo_index, external_id, "umls_string_xref")
        for bridged_external_id in sorted(cui_to_external_ids.get(match["cui"], ())):
            if bridged_external_id not in {external_id, f"UMLS:{match['cui']}"}:
                add_mondo_hits(hits, mondo_index, bridged_external_id, "umls_string_cui_xref")
    hits = deduplicate_hits(hits)
    candidate_mapping = mondo_snomed_candidates_for_hits(
        hits,
        mondo_index,
        existing_snomed_codes_for_row(row),
        snomed_name_by_code,
    )
    return {
        "umls_string_match_cuis": unique_join(match["cui"] for match in matches),
        "umls_string_match_terms": unique_join(match["term"] for match in matches),
        "umls_string_match_sources": unique_join(match["sab"] for match in matches),
        "umls_string_mondo_ids": unique_join(hit["mondo_id"] for hit in hits),
        "umls_string_mondo_names": unique_join(hit["mondo_name"] for hit in hits),
        "umls_string_mondo_match_ids": unique_join(hit["match_id"] for hit in hits),
        "umls_string_mondo_sources": unique_join(hit["source"] for hit in hits),
        **remap_candidate_columns("umls_string", candidate_mapping),
    }


def mondo_mapping_for_row(
    row,
    mondo_index,
    meddra_to_umls=None,
    snomed_to_umls=None,
    snomed_name_by_code=None,
    cui_to_external_ids=None,
):
    hits = mondo_hits_for_row(row, mondo_index, meddra_to_umls, snomed_to_umls, cui_to_external_ids)
    return {
        **format_mondo_mapping(hits),
        **mondo_snomed_candidates_for_hits(
            hits,
            mondo_index,
            existing_snomed_codes_for_row(row),
            snomed_name_by_code,
        ),
    }


def build_row(row, mondo_mapping=None):
    output = {
        "rxcui": clean(row.get("rxcui")),
        "ingredient_name": clean(row.get("ingredient_names")),
        "meddra_code": clean(row.get("effect_meddra_id")),
        "meddra_name": clean(row.get("effect_name")),
        **{fieldname: "" for fieldname in MONDO_OUTPUT_FIELDNAMES},
    }
    if mondo_mapping:
        output.update(mondo_mapping)
    for output_code_column, output_name_column, code_column, name_column in SOURCE_COLUMNS:
        output[output_code_column] = clean(row.get(code_column))
        output[output_name_column] = clean(row.get(name_column))
    for output_code_column, output_name_column, code_column, name_column in SELECTED_COLUMNS:
        output[output_code_column] = clean(row.get(code_column))
        output[output_name_column] = clean(row.get(name_column))
    return output


def main():
    args = parse_args()
    input_path = Path(args.input)
    output_path = Path(args.output)
    mondo_obo_path = ensure_mondo_obo(args.mondo_obo, args.mondo_obo_url, refresh=args.refresh_mondo_obo)
    active_mondo_ids = load_active_mondo_ids(mondo_obo_path)
    active_snomed_codes = load_active_snomed_codes_from_mrconso(args.mrconso)
    mondo_mapping_paths = ensure_mondo_mapping_files(
        args.mondo_mappings_dir,
        args.mondo_mappings_api_url,
        refresh=args.refresh_mondo_mappings,
        fallback_sssom_url=args.mondo_sssom_url,
    )
    if args.mondo_sssom:
        mondo_mapping_paths.extend(Path(path) for path in args.mondo_sssom)
    mondo_index = load_mondo_mapping_index(
        mondo_mapping_paths,
        active_mondo_ids=active_mondo_ids,
        active_snomed_codes=active_snomed_codes,
    )

    with input_path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        source_rows = list(reader)

    target_meddra_codes, target_snomed_codes = collect_target_codes(source_rows)
    target_string_keys = collect_target_string_keys(source_rows)
    meddra_to_umls, snomed_to_umls, snomed_name_by_code = load_umls_bridge_from_cache(
        args.mrconso_cache,
        target_meddra_codes,
        target_snomed_codes,
    )
    umls_string_index = load_umls_string_match_index(args.mrconso, target_string_keys)
    umls_string_cuis = {
        match["cui"]
        for matches in umls_string_index.values()
        for match in matches
    }
    cui_to_external_ids = load_umls_external_bridge_from_mrconso(
        args.mrconso,
        collect_target_cuis(meddra_to_umls, snomed_to_umls) | umls_string_cuis,
        mondo_index["object_to_mondo"].keys(),
    )
    mondo_string_index = load_mondo_string_index(mondo_obo_path)
    rows = [
        build_row(
            row,
            {
                **mondo_mapping_for_row(
                    row,
                    mondo_index,
                    meddra_to_umls,
                    snomed_to_umls,
                    snomed_name_by_code,
                    cui_to_external_ids,
                ),
                **mondo_string_mapping_for_row(row, mondo_string_index, mondo_index, snomed_name_by_code),
                **umls_string_mapping_for_row(
                    row,
                    umls_string_index,
                    mondo_index,
                    cui_to_external_ids,
                    snomed_name_by_code,
                ),
            },
        )
        for row in source_rows
    ]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUTPUT_FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} rows: {output_path}")
    print(f"Rows with MONDO mappings: {sum(1 for row in rows if row['mondo_ids'])}")
    print(f"Rows with MONDO-derived SNOMED candidates: {sum(1 for row in rows if row['mondo_snomed_candidate_codes'])}")
    print(
        "Rows with new MONDO-derived SNOMED candidates: "
        f"{sum(1 for row in rows if row['mondo_snomed_new_candidate_codes'])}"
    )
    print(f"Loaded MONDO mapping files: {mondo_index['mapping_file_count']}")
    print(f"Loaded UMLS xref bridge CUIs: {len(cui_to_external_ids)}")
    print(f"Rows with MONDO string matches: {sum(1 for row in rows if row['mondo_string_match_ids'])}")
    print(f"Rows with UMLS string matches: {sum(1 for row in rows if row['umls_string_match_cuis'])}")
    print(
        "Rows with new MONDO-string-derived SNOMED candidates: "
        f"{sum(1 for row in rows if row['mondo_string_snomed_new_candidate_codes'])}"
    )
    print(
        "Rows with new UMLS-string-derived SNOMED candidates: "
        f"{sum(1 for row in rows if row['umls_string_snomed_new_candidate_codes'])}"
    )


if __name__ == "__main__":
    main()
