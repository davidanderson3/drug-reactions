import csv
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_mondo_snomed_umls_xref_bridge_report import (  # noqa: E402
    collect_snomed_atoms,
    parse_mondo_mappings,
    resolve_source_records,
)


def mrconso_row(
    cui,
    sab,
    tty,
    code,
    string,
    *,
    ts="P",
    scui="",
    sdui="",
    suppress="N",
):
    row = [""] * 18
    row[0] = cui
    row[2] = ts
    row[7] = f"A{cui}"
    row[9] = scui
    row[10] = sdui
    row[11] = sab
    row[12] = tty
    row[13] = code
    row[14] = string
    row[16] = suppress
    return "|".join(row)


class MondoSnomedUmlsXrefBridgeTests(unittest.TestCase):
    def test_source_resolution_rejects_entry_terms_and_nonpreferred_omim_atoms(self):
        with TemporaryDirectory() as tmpdir:
            mrconso = Path(tmpdir) / "MRCONSO.RRF"
            mrconso.write_text(
                "\n".join(
                    [
                        mrconso_row("C_EPILEPSY", "MSH", "MH", "D004827", "Epilepsy", sdui="D004827"),
                        mrconso_row("C_AURA", "MSH", "PEP", "D004827", "Aura", sdui="D004827"),
                        mrconso_row("C_MSA", "OMIM", "PT", "146500", "MSA susceptibility", sdui="146500"),
                        mrconso_row("C_HYPOTENSION", "OMIM", "ET", "146500", "Orthostatic hypotension", sdui="146500"),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            targets = {
                "MSH": {"D004827": {0}},
                "OMIM": {"146500": {1}},
            }

            matches, cuis = resolve_source_records(mrconso, targets, {})

        self.assertIn((0, "C_EPILEPSY"), matches)
        self.assertNotIn((0, "C_AURA"), matches)
        self.assertIn((1, "C_MSA"), matches)
        self.assertNotIn((1, "C_HYPOTENSION"), matches)
        self.assertEqual(set(cuis), {"C_EPILEPSY", "C_MSA"})

    def test_snomed_collection_keeps_only_active_atoms(self):
        with TemporaryDirectory() as tmpdir:
            mrconso = Path(tmpdir) / "MRCONSO.RRF"
            mrconso.write_text(
                "\n".join(
                    [
                        mrconso_row("C1", "SNOMEDCT_US", "PT", "100", "Active finding"),
                        mrconso_row("C2", "SNOMEDCT_US", "PT", "200", "Suppressed finding", suppress="O"),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            by_cui, direct = collect_snomed_atoms(
                mrconso, {"C1": {0}, "C2": {1}}, {"100", "200"}
            )

        self.assertIn("100", by_cui["C1"])
        self.assertNotIn("200", by_cui.get("C2", {}))
        self.assertIn("100", direct)
        self.assertNotIn("200", direct)

    def test_mondo_parser_filters_obsolete_and_reviewed_direct_pairs(self):
        with TemporaryDirectory() as tmpdir:
            mapping_dir = Path(tmpdir)
            path = mapping_dir / "mondo_exactmatch_sctid.sssom.tsv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    delimiter="\t",
                    fieldnames=[
                        "subject_id",
                        "subject_label",
                        "predicate_id",
                        "object_id",
                        "object_label",
                        "mapping_justification",
                    ],
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {"subject_id": "MONDO:active", "predicate_id": "skos:exactMatch", "object_id": "SCTID:100"},
                        {"subject_id": "MONDO:excluded", "predicate_id": "skos:exactMatch", "object_id": "SCTID:200"},
                        {"subject_id": "MONDO:obsolete", "predicate_id": "skos:exactMatch", "object_id": "SCTID:300"},
                    ]
                )

            records, _targets, _umls, direct_ids, direct_codes = parse_mondo_mappings(
                mapping_dir,
                active_mondo_ids={"MONDO:active", "MONDO:excluded"},
                exclusions={("MONDO:excluded", "200")},
            )

        self.assertEqual([row["mondo_id"] for row in records], ["MONDO:active"])
        self.assertEqual(direct_ids, [0])
        self.assertEqual(direct_codes, {"100"})


if __name__ == "__main__":
    unittest.main()
