#!/usr/bin/env python3

import argparse
import csv
import re
from collections import defaultdict
from pathlib import Path

from _paths import repo_path


REPO_ROOT = Path(repo_path())
DEFAULT_TRIPLES_DIR = REPO_ROOT / "triples_from_chandra"
DEFAULT_EXISTING_REFERENCE = REPO_ROOT / "data" / "reference" / "glp1_target_drugs.csv"
DEFAULT_OUT = REPO_ROOT / "outputs" / "cache" / "chandra_label_set_reference.csv"

INGREDIENT_BY_RXCUI = {
    "1991302": "semaglutide",
    "475968": "liraglutide",
    "2601723": "tirzepatide",
    "60548": "exenatide",
    "1440051": "lixisenatide",
    "1727493": "insulin degludec / liraglutide",
}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Build a glp1_target_drugs-shaped reference CSV from Chandra's exported DailyMed labels."
    )
    parser.add_argument("--triples-dir", type=Path, default=DEFAULT_TRIPLES_DIR)
    parser.add_argument("--existing-reference", type=Path, default=DEFAULT_EXISTING_REFERENCE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    return parser.parse_args()


def read_tsv(path):
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def split_pipe(value):
    return [part.strip() for part in (value or "").split("|") if part.strip()]


def title_case_name(value):
    value = re.sub(r"\s+", " ", value or "").strip()
    if not value:
        return ""
    return value if value.isupper() else value[:1].upper() + value[1:]


def set_ids_from_publications(value):
    set_ids = []
    for publication in split_pipe(value):
        if publication.startswith("MTHSPL:"):
            set_ids.append(publication.removeprefix("MTHSPL:"))
    return set_ids


def rxnorm_subject(edge):
    subject = (edge.get("subject") or "").strip()
    if subject.startswith("RXCUI:"):
        return subject.removeprefix("RXCUI:")
    return ""


def node_label(nodes, curie):
    return (nodes.get(curie, {}) or {}).get("name", "").strip()


def load_existing_reference(path):
    by_set_id = {}
    if not path.exists():
        return by_set_id
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            set_id = (row.get("SetID") or "").strip()
            if set_id and set_id not in by_set_id:
                by_set_id[set_id] = row
    return by_set_id


def main():
    args = parse_args()
    nodes = {row["id"]: row for row in read_tsv(args.triples_dir / "nodes.tsv")}
    existing_reference = load_existing_reference(args.existing_reference)
    by_set_id = defaultdict(lambda: {"rxcuis": set(), "drug_names": set()})

    for edge in read_tsv(args.triples_dir / "edges.tsv"):
        if not (edge.get("assertion_source") or "").startswith("llm_"):
            continue
        rxcui = rxnorm_subject(edge)
        drug_name = node_label(nodes, f"RXCUI:{rxcui}")
        for set_id in set_ids_from_publications(edge.get("publications") or ""):
            entry = by_set_id[set_id]
            if rxcui:
                entry["rxcuis"].add(rxcui)
            if drug_name:
                entry["drug_names"].add(drug_name)

    rows = []
    for set_id, info in sorted(by_set_id.items()):
        existing = existing_reference.get(set_id)
        if existing:
            rows.append(
                {
                    "Drug": existing.get("Drug", ""),
                    "RxCUI": existing.get("RxCUI", ""),
                    "Ingredient": existing.get("Ingredient", ""),
                    "AliasType": "chandra_label_set",
                    "Source": "Chandra TSV export",
                    "PublishedDate": existing.get("PublishedDate", ""),
                    "ProductRxCUI": existing.get("ProductRxCUI", ""),
                    "SetID": set_id,
                    "Title": existing.get("Title", ""),
                }
            )
            continue
        label_node = nodes.get(f"MTHSPL:{set_id}", {})
        title = title_case_name(label_node.get("name") or set_id)
        rxcuis = sorted(info["rxcuis"], key=lambda value: (value not in INGREDIENT_BY_RXCUI, value))
        ingredient_rxcui = rxcuis[0] if rxcuis else ""
        ingredient = INGREDIENT_BY_RXCUI.get(ingredient_rxcui)
        if not ingredient:
            drug_names = sorted(info["drug_names"])
            ingredient = drug_names[0] if drug_names else title.split("(", 1)[0].strip()
        drug = title.split("(", 1)[0].strip() or ingredient
        rows.append(
            {
                "Drug": drug,
                "RxCUI": ingredient_rxcui,
                "Ingredient": ingredient,
                "AliasType": "chandra_label_set",
                "Source": "Chandra TSV export",
                "PublishedDate": "",
                "ProductRxCUI": "|".join(rxcuis),
                "SetID": set_id,
                "Title": title,
            }
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        fieldnames = [
            "Drug",
            "RxCUI",
            "Ingredient",
            "AliasType",
            "Source",
            "PublishedDate",
            "ProductRxCUI",
            "SetID",
            "Title",
        ]
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} labels to {args.out}")


if __name__ == "__main__":
    main()
