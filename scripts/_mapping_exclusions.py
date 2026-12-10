"""Shared reviewed exclusions for MONDO-to-SNOMED mapping exports."""

from __future__ import annotations

import csv
from pathlib import Path

from _paths import repo_path


DEFAULT_MONDO_SNOMED_EXCLUSIONS = repo_path(
    "data", "reference", "cross_kg_mondo_snomed_exclusions.csv"
)


def clean(value) -> str:
    return str(value or "").strip()


def load_mondo_snomed_exclusions(path=DEFAULT_MONDO_SNOMED_EXCLUSIONS):
    """Return reviewed ``(MONDO ID, SNOMED code)`` pairs to quarantine."""

    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Missing MONDO/SNOMED exclusion file: {path}")
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required = {"mondo_id", "snomed_code", "reason"}
        missing = required - set(reader.fieldnames or ())
        if missing:
            raise ValueError(
                f"Missing exclusion columns in {path}: {', '.join(sorted(missing))}"
            )
        result = set()
        for line_number, row in enumerate(reader, 2):
            mondo_id = clean(row.get("mondo_id"))
            snomed_code = clean(row.get("snomed_code")).removeprefix("SCTID:")
            if not mondo_id.startswith("MONDO:") or not snomed_code.isdigit():
                raise ValueError(
                    f"Invalid MONDO/SNOMED exclusion at {path}:{line_number}"
                )
            result.add((mondo_id, snomed_code))
    return result


def is_excluded_mondo_snomed_pair(exclusions, mondo_id, snomed_code) -> bool:
    return (
        clean(mondo_id),
        clean(snomed_code).removeprefix("SCTID:"),
    ) in exclusions
