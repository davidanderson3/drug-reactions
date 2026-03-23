#!/usr/bin/env python3
import argparse
import csv
import json

from _drug_matching import (
    resolve_drug_list_to_ingredients,
    resolve_drug_row_ingredient_ids,
)
from _paths import repo_path
from _source_requirements import require_sources


def as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def load_snomed_names(concept_path, target_codes):
    names = {}
    if not target_codes:
        return names

    with open(concept_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            if row.get("vocabulary_id") != "SNOMED":
                continue
            code = (row.get("concept_code") or "").strip()
            if not code or code not in target_codes or code in names:
                continue
            names[code] = (row.get("concept_name") or "").strip()
    return names


def sorted_join(values):
    return " | ".join(sorted(value for value in values if value))


def sorted_code_join(values):
    return " | ".join(sorted((value for value in values if value), key=lambda value: (not value.isdigit(), value)))


def sort_roles(values):
    role_order = {"PS": 0, "SS": 1}
    return sorted(values, key=lambda value: (role_order.get(value, 99), value))


def format_role_case_counts(role_case_counts):
    parts = []
    for role in sort_roles(role_case_counts):
        count = role_case_counts.get(role)
        if count:
            parts.append(f"{role}:{count}")
    return " | ".join(parts)


def main():
    csv.field_size_limit(10 * 1024 * 1024)
    parser = argparse.ArgumentParser(
        description="Export FAERS-derived RXCUI/MedDRA/SNOMED pairs as a TSV."
    )
    parser.add_argument(
        "--input",
        default=repo_path("outputs", "json", "precomputed_reaction_drug.jsonl"),
        help="Path to precomputed reaction->drug JSONL",
    )
    parser.add_argument(
        "--concept",
        default=repo_path("data", "reference", "ohdsi", "CONCEPT.csv"),
        help="Path to OHDSI CONCEPT.csv for SNOMED names",
    )
    parser.add_argument(
        "--output",
        default=repo_path("outputs", "tables", "faers_rxcui_meddra_snomed_pairs.tsv"),
        help="Output TSV path",
    )
    parser.add_argument(
        "--drug-list",
        default=repo_path("nSIDES for REAL-KG", "drugs.csv"),
        help="Drug list CSV used to filter allowed RxCUIs",
    )
    parser.add_argument(
        "--ingredient-vocab",
        default=repo_path("nSIDES for REAL-KG", "vocab_rxnorm_ingredient.csv"),
        help="Ingredient vocabulary CSV used to resolve drug-list rows to ingredient RxCUIs.",
    )
    parser.add_argument(
        "--ingredient-to-product",
        default=repo_path("nSIDES for REAL-KG", "vocab_rxnorm_ingredient_to_product.csv"),
        help="Ingredient-to-product CSV used to resolve product RxCUIs to ingredients.",
    )
    parser.add_argument(
        "--product-vocab",
        default=repo_path("nSIDES for REAL-KG", "vocab_rxnorm_product.csv"),
        help="RxNorm product vocabulary CSV used for brand-name expansion.",
    )
    args = parser.parse_args()
    require_sources(
        "scripts/export_faers_rxcui_meddra_snomed_pairs.py",
        [
            {
                "path": args.input,
                "label": "Precomputed FAERS reaction->drug JSONL",
                "source_key": "derived_precomputed_faers",
                "flag": "--input",
            },
            {"path": args.concept, "label": "OHDSI CONCEPT.csv", "source_key": "ohdsi_vocab", "flag": "--concept"},
            {"path": args.drug_list, "label": "nSIDES drugs.csv", "source_key": "nsides_bundle", "flag": "--drug-list"},
            {
                "path": args.ingredient_vocab,
                "label": "RxNorm ingredient vocabulary CSV",
                "source_key": "nsides_bundle",
                "flag": "--ingredient-vocab",
            },
            {
                "path": args.ingredient_to_product,
                "label": "RxNorm ingredient-to-product CSV",
                "source_key": "nsides_bundle",
                "flag": "--ingredient-to-product",
            },
            {
                "path": args.product_vocab,
                "label": "RxNorm product vocabulary CSV",
                "source_key": "nsides_bundle",
                "flag": "--product-vocab",
            },
        ],
    )

    drug_list_resolution = resolve_drug_list_to_ingredients(
        args.drug_list,
        ingredient_vocab_path=args.ingredient_vocab,
        ingredient_to_product_path=args.ingredient_to_product,
        product_vocab_path=args.product_vocab,
    )
    allowed_rxcuis = drug_list_resolution["selected_ingredient_ids"]
    ingredient_name = drug_list_resolution["ingredient_name"]
    ingredient_name_index = drug_list_resolution["ingredient_name_index"]
    brand_name_index = drug_list_resolution["brand_name_index"]
    ingredient_brand_names = drug_list_resolution["ingredient_brand_names"]
    canonical_output_ids_by_member = drug_list_resolution["canonical_output_ids_by_member"]
    output_labels_by_id = drug_list_resolution["output_labels_by_id"]
    pair_rows = {}
    snomed_codes_needed = set()
    input_reactions = 0
    skipped_no_meddra = 0
    skipped_no_rxcui = 0
    skipped_filtered_rxcui = 0
    recovered_missing_rxcui = 0
    recovered_filtered_rxcui = 0
    exploded_combo_rows = 0

    with open(args.input, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            input_reactions += 1
            record = json.loads(line)

            effect_code = (record.get("code") or "").strip()
            effect_name = (record.get("label") or "").strip()
            if not effect_code:
                skipped_no_meddra += 1
                continue
            reaction_snomed_codes = [code for code in record.get("snomed_codes") or [] if code]
            for code in reaction_snomed_codes:
                snomed_codes_needed.add(code)

            avg_incidence = as_float(record.get("avg_incidence_per_1000"))

            for drug in record.get("drugs") or []:
                drug_label = (drug.get("label") or "").strip()
                ingredient_name = (drug.get("ingredient") or "").strip()
                source_rxcuis = [code for code in drug.get("rxcui") or [] if code]
                had_source_rxcui = bool(source_rxcuis)
                filtered_source_rxcuis = [code for code in source_rxcuis if code in allowed_rxcuis]
                rxcuis = resolve_drug_row_ingredient_ids(
                    drug_label,
                    ingredient_name,
                    source_rxcuis,
                    allowed_rxcuis,
                    drug_list_resolution["ingredient_name"],
                    ingredient_name_index,
                    brand_name_index=brand_name_index,
                    canonical_output_ids_by_member=canonical_output_ids_by_member,
                )
                matched_faers_drugnames = [value for value in drug.get("matched_faers_drugnames") or [] if value]
                matched_faers_prod_ai = [value for value in drug.get("matched_faers_prod_ai") or [] if value]
                if not rxcuis and not had_source_rxcui:
                    skipped_no_rxcui += 1
                    continue
                if not rxcuis:
                    skipped_filtered_rxcui += 1
                    continue
                if had_source_rxcui and not filtered_source_rxcuis:
                    if len(source_rxcuis) > 1:
                        exploded_combo_rows += 1
                    else:
                        recovered_filtered_rxcui += 1
                elif not had_source_rxcui:
                    recovered_missing_rxcui += 1

                count = int(drug.get("count") or 0)
                supporting_drug_rows = int(drug.get("supporting_drug_rows") or 0)
                exposed_case_count = int(drug.get("exposed_case_count") or 0)
                incidence = as_float(drug.get("incidence_per_1000"))
                multiple = as_float(drug.get("multiple_of_avg"))
                role_codes = [value for value in drug.get("role_codes") or [] if value]
                role_case_counts = {
                    (role or "").strip(): int(value)
                    for role, value in (drug.get("role_case_counts") or {}).items()
                    if role and value
                }

                for rxcui in rxcuis:
                    canonical_drug_labels = output_labels_by_id.get(rxcui) or []
                    canonical_ingredient_name = (drug_list_resolution["ingredient_name"].get(rxcui) or "").strip()
                    key = (rxcui, effect_code)
                    row = pair_rows.setdefault(
                        key,
                        {
                            "rxcui": rxcui,
                            "effect_meddra_id": effect_code,
                            "effect_name": effect_name,
                            "drug_labels": set(),
                            "source_rxcuis": set(),
                            "source_combo_drug_labels": set(),
                            "source_co_ingredient_rxcuis": set(),
                            "ingredient_names": set(),
                            "expanded_brand_names": set(),
                            "matched_faers_drugnames": set(),
                            "matched_faers_prod_ai": set(),
                            "role_codes": set(),
                            "role_case_counts": {},
                            "supporting_drug_rows": 0,
                            "faers_case_count": 0,
                            "faers_exposed_case_count": 0,
                            "max_incidence_per_1000": None,
                            "avg_incidence_per_1000": avg_incidence,
                            "max_multiple_of_avg": None,
                            "snomed_codes": set(),
                        },
                    )
                    if canonical_drug_labels:
                        row["drug_labels"].update(canonical_drug_labels)
                    elif drug_label:
                        row["drug_labels"].add(drug_label)
                    row["source_rxcuis"].update(source_rxcuis)
                    if len(rxcuis) > 1:
                        if drug_label:
                            row["source_combo_drug_labels"].add(drug_label)
                        row["source_co_ingredient_rxcuis"].update(code for code in rxcuis if code != rxcui)
                    if canonical_ingredient_name:
                        row["ingredient_names"].add(canonical_ingredient_name)
                    elif ingredient_name:
                        row["ingredient_names"].add(ingredient_name)
                    row["expanded_brand_names"].update(ingredient_brand_names.get(rxcui, []))
                    row["matched_faers_drugnames"].update(matched_faers_drugnames)
                    row["matched_faers_prod_ai"].update(matched_faers_prod_ai)
                    row["role_codes"].update(role_codes)
                    for role, role_count in role_case_counts.items():
                        row["role_case_counts"][role] = row["role_case_counts"].get(role, 0) + role_count
                    row["supporting_drug_rows"] += supporting_drug_rows or 1
                    row["faers_case_count"] += count
                    row["faers_exposed_case_count"] = max(row["faers_exposed_case_count"], exposed_case_count)
                    row["snomed_codes"].update(reaction_snomed_codes)

                    if incidence is not None and (
                        row["max_incidence_per_1000"] is None or incidence > row["max_incidence_per_1000"]
                    ):
                        row["max_incidence_per_1000"] = incidence

                    if multiple is not None and (
                        row["max_multiple_of_avg"] is None or multiple > row["max_multiple_of_avg"]
                    ):
                        row["max_multiple_of_avg"] = multiple

    snomed_name_map = load_snomed_names(args.concept, snomed_codes_needed)

    rows = []
    for row in pair_rows.values():
        snomed_codes = sorted(code for code in row["snomed_codes"] if code)
        snomed_strings = []
        seen_snomed_strings = set()
        for code in snomed_codes:
            name = snomed_name_map.get(code, "")
            if not name or name in seen_snomed_strings:
                continue
            seen_snomed_strings.add(name)
            snomed_strings.append(name)
        rows.append(
            {
                "rxcui": row["rxcui"],
                "effect_meddra_id": row["effect_meddra_id"],
                "effect_name": row["effect_name"],
                "drug_labels": sorted_join(row["drug_labels"]),
                "source_rxcuis": sorted_code_join(row["source_rxcuis"]),
                "source_combo_drug_labels": sorted_join(row["source_combo_drug_labels"]),
                "source_co_ingredient_rxcuis": sorted_code_join(row["source_co_ingredient_rxcuis"]),
                "source_co_ingredient_names": sorted_join(
                    drug_list_resolution["ingredient_name"].get(code, "") for code in row["source_co_ingredient_rxcuis"]
                ),
                "ingredient_names": sorted_join(row["ingredient_names"]),
                "expanded_brand_names": sorted_join(row["expanded_brand_names"]),
                "matched_faers_drugnames": sorted_join(row["matched_faers_drugnames"]),
                "matched_faers_prod_ai": sorted_join(row["matched_faers_prod_ai"]),
                "role_codes": ", ".join(sort_roles(row["role_codes"])),
                "role_case_counts": format_role_case_counts(row["role_case_counts"]),
                "supporting_drug_rows": row["supporting_drug_rows"],
                "faers_case_count": row["faers_case_count"],
                "faers_exposed_case_count": row["faers_exposed_case_count"],
                "max_incidence_per_1000": (
                    f"{row['max_incidence_per_1000']:.4f}" if row["max_incidence_per_1000"] is not None else ""
                ),
                "avg_incidence_per_1000": (
                    f"{row['avg_incidence_per_1000']:.4f}" if row["avg_incidence_per_1000"] is not None else ""
                ),
                "max_multiple_of_avg": (
                    f"{row['max_multiple_of_avg']:.2f}" if row["max_multiple_of_avg"] is not None else ""
                ),
                "snomed_codes": ", ".join(snomed_codes),
                "snomed_strings": ", ".join(name for name in snomed_strings if name),
            }
        )

    rows.sort(
        key=lambda row: (
            -int(row["faers_case_count"]),
            row["effect_name"].lower(),
            row["rxcui"],
        )
    )

    fieldnames = [
        "rxcui",
        "effect_meddra_id",
        "effect_name",
        "drug_labels",
        "source_rxcuis",
        "source_combo_drug_labels",
        "source_co_ingredient_rxcuis",
        "source_co_ingredient_names",
        "ingredient_names",
        "expanded_brand_names",
        "matched_faers_drugnames",
        "matched_faers_prod_ai",
        "role_codes",
        "role_case_counts",
        "supporting_drug_rows",
        "faers_case_count",
        "faers_exposed_case_count",
        "max_incidence_per_1000",
        "avg_incidence_per_1000",
        "max_multiple_of_avg",
        "snomed_codes",
        "snomed_strings",
    ]
    with open(args.output, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)

    print(f"Input reaction rows: {input_reactions}")
    print(
        f"Allowed ingredient RxCUIs resolved from drug list: {len(allowed_rxcuis)}"
    )
    print(f"Skipped reaction rows without MedDRA code: {skipped_no_meddra}")
    print(f"Skipped drug rows without RxCUI: {skipped_no_rxcui}")
    print(f"Skipped drug rows after drug-list RxCUI filter: {skipped_filtered_rxcui}")
    print(f"Recovered drug rows via drug-list fallback from missing RxCUI: {recovered_missing_rxcui}")
    print(f"Recovered drug rows via drug-list fallback after RxCUI filter: {recovered_filtered_rxcui}")
    print(f"Exploded combo drug rows to ingredient RxCUIs: {exploded_combo_rows}")
    print(f"Exported unique RXCUI/MedDRA pairs: {len(rows)}")
    print(f"Wrote: {args.output}")


if __name__ == "__main__":
    main()
