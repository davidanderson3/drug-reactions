#!/usr/bin/env python3

import csv
from pathlib import Path

from _paths import REPO_ROOT


DEFAULT_GLP1_REFERENCE_PATH = REPO_ROOT / "data" / "reference" / "glp1_target_drugs.csv"


def load_glp1_reference_ingredient_ids(path=None):
    reference_path = Path(path) if path is not None else DEFAULT_GLP1_REFERENCE_PATH
    with reference_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        rxcui_column = "ingredient_rxcui" if "ingredient_rxcui" in fieldnames else "RxCUI"
        ingredient_ids = []
        for row in reader:
            value = (row.get(rxcui_column) or "").strip()
            if value:
                ingredient_ids.append(value)
    return tuple(dict.fromkeys(ingredient_ids))
