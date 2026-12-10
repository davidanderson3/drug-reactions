import csv
import gzip
import pickle
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_faers_snomed_candidates_by_source_csv import (  # noqa: E402
    build_row,
    collect_target_codes,
    collect_target_string_keys,
    load_active_mondo_ids,
    load_mondo_mapping_index,
    load_mondo_string_index,
    load_umls_external_bridge_from_mrconso,
    load_umls_bridge_from_cache,
    load_umls_string_match_index,
    mondo_mapping_for_row,
    mondo_string_mapping_for_row,
    umls_string_mapping_for_row,
)


class BuildFaersSnomedCandidatesBySourceCsvTests(unittest.TestCase):
    def write_mondo_sssom(self, path):
        rows = [
            {
                "subject_id": "MONDO:0002203",
                "subject_label": "constipation disorder",
                "predicate_id": "skos:exactMatch",
                "object_id": "SCTID:14760008",
                "object_label": "",
                "mapping_justification": "semapv:ManualMappingCuration",
            },
            {
                "subject_id": "MONDO:0004982",
                "subject_label": "pancreatitis",
                "predicate_id": "skos:exactMatch",
                "object_id": "UMLS:C0030305",
                "object_label": "Pancreatitis",
                "mapping_justification": "semapv:UnspecifiedMatching",
            },
            {
                "subject_id": "MONDO:0004982",
                "subject_label": "pancreatitis",
                "predicate_id": "skos:exactMatch",
                "object_id": "SCTID:75694006",
                "object_label": "Pancreatitis",
                "mapping_justification": "semapv:ManualMappingCuration",
            },
        ]
        with path.open("w", newline="", encoding="utf-8") as handle:
            handle.write("# metadata\n")
            writer = csv.DictWriter(
                handle,
                fieldnames=[
                    "subject_id",
                    "subject_label",
                    "predicate_id",
                    "object_id",
                    "object_label",
                    "mapping_justification",
                ],
                delimiter="\t",
            )
            writer.writeheader()
            writer.writerows(rows)

    def test_mondo_mapping_for_row_uses_direct_snomed(self):
        with TemporaryDirectory() as tmpdir:
            mondo_path = Path(tmpdir) / "mondo.sssom.tsv"
            self.write_mondo_sssom(mondo_path)
            mondo_by_object_id = load_mondo_mapping_index(mondo_path)

            source_row = {
                "effect_meddra_id": "10010774",
                "preferred_mapping_codes": "14760008",
            }
            mapping = mondo_mapping_for_row(source_row, mondo_by_object_id)

            self.assertEqual(mapping["mondo_ids"], "MONDO:0002203")
            self.assertEqual(mapping["mondo_names"], "constipation disorder")
            self.assertEqual(mapping["mondo_mapping_sources"], "direct_snomed")
            self.assertEqual(mapping["mondo_mapping_match_ids"], "SCTID:14760008")
            self.assertEqual(mapping["mondo_snomed_candidate_codes"], "14760008")

    def test_mondo_mapping_for_row_uses_umls_bridge_from_meddra_and_snomed(self):
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            mondo_path = tmp_path / "mondo.sssom.tsv"
            cache_path = tmp_path / "mrconso_cache.pkl.gz"
            self.write_mondo_sssom(mondo_path)
            with gzip.open(cache_path, "wb") as handle:
                pickle.dump(
                    {
                        "mdr_by_cui": {"C0030305": [{"code": "10033645"}]},
                        "snomed_by_cui": {"C0030305": [{"code": "75694006"}]},
                    },
                    handle,
                )

            source_row = {
                "effect_meddra_id": "10033645",
                "preferred_mapping_codes": "75694006",
            }
            target_meddra_codes, target_snomed_codes = collect_target_codes([source_row])
            meddra_to_umls, snomed_to_umls, snomed_name_by_code = load_umls_bridge_from_cache(
                cache_path,
                target_meddra_codes,
                target_snomed_codes,
            )
            mapping = mondo_mapping_for_row(
                source_row,
                load_mondo_mapping_index(mondo_path),
                meddra_to_umls,
                snomed_to_umls,
                snomed_name_by_code,
            )

            self.assertEqual(mapping["mondo_ids"], "MONDO:0004982")
            self.assertEqual(mapping["mondo_names"], "pancreatitis")
            self.assertEqual(
                mapping["mondo_mapping_sources"],
                "umls_from_meddra | direct_snomed | umls_from_snomed",
            )
            self.assertEqual(mapping["mondo_mapping_match_ids"], "UMLS:C0030305 | SCTID:75694006")
            self.assertEqual(mapping["mondo_snomed_candidate_codes"], "75694006")
            self.assertEqual(mapping["mondo_snomed_new_candidate_codes"], "")

    def test_mondo_mapping_for_row_adds_new_snomed_candidate_from_mondo_path(self):
        with TemporaryDirectory() as tmpdir:
            mondo_path = Path(tmpdir) / "mondo.sssom.tsv"
            self.write_mondo_sssom(mondo_path)

            source_row = {
                "effect_meddra_id": "10033645",
                "preferred_mapping_codes": "",
            }
            mapping = mondo_mapping_for_row(
                source_row,
                load_mondo_mapping_index(mondo_path),
                {"10033645": {"C0030305"}},
                {},
            )

            self.assertEqual(mapping["mondo_ids"], "MONDO:0004982")
            self.assertEqual(mapping["mondo_snomed_candidate_codes"], "75694006")
            self.assertEqual(mapping["mondo_snomed_new_candidate_codes"], "75694006")

    def test_mondo_mapping_index_can_filter_obsolete_mondo_terms(self):
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            mondo_obo_path = tmp_path / "mondo.obo"
            mondo_path = tmp_path / "mondo.sssom.tsv"
            mondo_obo_path.write_text(
                "format-version: 1.2\n\n"
                "[Term]\n"
                "id: MONDO:0002203\n"
                "name: constipation disorder\n\n"
                "[Term]\n"
                "id: MONDO:9999999\n"
                "name: obsolete example disease\n"
                "is_obsolete: true\n",
                encoding="utf-8",
            )
            with mondo_path.open("w", newline="", encoding="utf-8") as handle:
                handle.write("# metadata\n")
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "subject_id",
                        "subject_label",
                        "predicate_id",
                        "object_id",
                        "object_label",
                        "mapping_justification",
                    ],
                    delimiter="\t",
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "subject_id": "MONDO:0002203",
                            "subject_label": "constipation disorder",
                            "predicate_id": "skos:exactMatch",
                            "object_id": "SCTID:14760008",
                            "object_label": "Constipation",
                            "mapping_justification": "semapv:ManualMappingCuration",
                        },
                        {
                            "subject_id": "MONDO:9999999",
                            "subject_label": "obsolete example disease",
                            "predicate_id": "skos:exactMatch",
                            "object_id": "SCTID:999999",
                            "object_label": "Obsolete example disease",
                            "mapping_justification": "semapv:ManualMappingCuration",
                        },
                        {
                            "subject_id": "MONDO:0002203",
                            "subject_label": "constipation disorder",
                            "predicate_id": "skos:exactMatch",
                            "object_id": "SCTID:888888",
                            "object_label": "Inactive SNOMED concept",
                            "mapping_justification": "semapv:ManualMappingCuration",
                        },
                    ]
                )

            active_mondo_ids = load_active_mondo_ids(mondo_obo_path)
            mondo_index = load_mondo_mapping_index(
                mondo_path,
                active_mondo_ids=active_mondo_ids,
                active_snomed_codes={"14760008"},
            )

            self.assertIn("SCTID:14760008", mondo_index["object_to_mondo"])
            self.assertNotIn("SCTID:888888", mondo_index["object_to_mondo"])
            self.assertNotIn("SCTID:999999", mondo_index["object_to_mondo"])
            self.assertNotIn("MONDO:9999999", mondo_index["mondo_to_objects"])

    def test_mondo_mapping_for_row_uses_full_mrconso_external_xref_bridge(self):
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            mondo_path = tmp_path / "mondo.sssom.tsv"
            mrconso_path = tmp_path / "MRCONSO.RRF"
            with mondo_path.open("w", newline="", encoding="utf-8") as handle:
                handle.write("# metadata\n")
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "subject_id",
                        "subject_label",
                        "predicate_id",
                        "object_id",
                        "object_label",
                        "mapping_justification",
                    ],
                    delimiter="\t",
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "subject_id": "MONDO:0000001",
                            "subject_label": "example disease",
                            "predicate_id": "skos:exactMatch",
                            "object_id": "mesh:D012345",
                            "object_label": "Example disease",
                            "mapping_justification": "semapv:ManualMappingCuration",
                        },
                        {
                            "subject_id": "MONDO:0000001",
                            "subject_label": "example disease",
                            "predicate_id": "skos:exactMatch",
                            "object_id": "SCTID:12345",
                            "object_label": "Example disease",
                            "mapping_justification": "semapv:ManualMappingCuration",
                        },
                    ]
                )
            row = [""] * 18
            row[0] = "C0000001"
            row[1] = "ENG"
            row[11] = "MSH"
            row[13] = "D012345"
            row[14] = "Example disease"
            mrconso_path.write_text("|".join(row) + "|\n", encoding="latin-1")

            mondo_index = load_mondo_mapping_index(mondo_path)
            cui_to_external_ids = load_umls_external_bridge_from_mrconso(
                mrconso_path,
                {"C0000001"},
                mondo_index["object_to_mondo"].keys(),
            )
            mapping = mondo_mapping_for_row(
                {"effect_meddra_id": "10000001", "preferred_mapping_codes": ""},
                mondo_index,
                {"10000001": {"C0000001"}},
                {},
                {},
                cui_to_external_ids,
            )

            self.assertEqual(mapping["mondo_ids"], "MONDO:0000001")
            self.assertEqual(mapping["mondo_mapping_sources"], "umls_xref_from_meddra")
            self.assertEqual(mapping["mondo_mapping_match_ids"], "mesh:D012345")
            self.assertEqual(mapping["mondo_snomed_new_candidate_codes"], "12345")

    def test_mondo_string_mapping_for_row_uses_label_match_in_separate_columns(self):
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            mondo_obo_path = tmp_path / "mondo.obo"
            mondo_sssom_path = tmp_path / "mondo.sssom.tsv"
            mondo_obo_path.write_text(
                "format-version: 1.2\n\n"
                "[Term]\n"
                "id: MONDO:0700226\n"
                "name: food allergy\n"
                "synonym: \"Allergy to food\" EXACT []\n",
                encoding="utf-8",
            )
            with mondo_sssom_path.open("w", newline="", encoding="utf-8") as handle:
                handle.write("# metadata\n")
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "subject_id",
                        "subject_label",
                        "predicate_id",
                        "object_id",
                        "object_label",
                        "mapping_justification",
                    ],
                    delimiter="\t",
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "subject_id": "MONDO:0700226",
                        "subject_label": "food allergy",
                        "predicate_id": "skos:exactMatch",
                        "object_id": "SCTID:414285001",
                        "object_label": "Allergy to food",
                        "mapping_justification": "semapv:ManualMappingCuration",
                    }
                )

            mapping = mondo_string_mapping_for_row(
                {"effect_name": "Food allergy", "preferred_mapping_codes": ""},
                load_mondo_string_index(mondo_obo_path),
                load_mondo_mapping_index(mondo_sssom_path),
            )

            self.assertEqual(mapping["mondo_string_match_ids"], "MONDO:0700226")
            self.assertEqual(mapping["mondo_string_match_scopes"], "label")
            self.assertEqual(mapping["mondo_string_snomed_new_candidate_codes"], "414285001")

    def test_umls_string_mapping_for_row_uses_mrconso_string_match_in_separate_columns(self):
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            mondo_sssom_path = tmp_path / "mondo.sssom.tsv"
            mrconso_path = tmp_path / "MRCONSO.RRF"
            with mondo_sssom_path.open("w", newline="", encoding="utf-8") as handle:
                handle.write("# metadata\n")
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "subject_id",
                        "subject_label",
                        "predicate_id",
                        "object_id",
                        "object_label",
                        "mapping_justification",
                    ],
                    delimiter="\t",
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {
                            "subject_id": "MONDO:0700226",
                            "subject_label": "food allergy",
                            "predicate_id": "skos:exactMatch",
                            "object_id": "UMLS:C0016470",
                            "object_label": "Food allergy",
                            "mapping_justification": "semapv:ManualMappingCuration",
                        },
                        {
                            "subject_id": "MONDO:0700226",
                            "subject_label": "food allergy",
                            "predicate_id": "skos:exactMatch",
                            "object_id": "SCTID:414285001",
                            "object_label": "Allergy to food",
                            "mapping_justification": "semapv:ManualMappingCuration",
                        },
                    ]
                )
            row = [""] * 18
            row[0] = "C0016470"
            row[1] = "ENG"
            row[11] = "MSH"
            row[12] = "MH"
            row[13] = "D005512"
            row[14] = "Food allergy"
            row[16] = "N"
            mrconso_path.write_text("|".join(row) + "|\n", encoding="latin-1")

            source_row = {"effect_name": "Food allergy", "preferred_mapping_codes": ""}
            string_index = load_umls_string_match_index(
                mrconso_path,
                collect_target_string_keys([source_row]),
            )
            mapping = umls_string_mapping_for_row(
                source_row,
                string_index,
                load_mondo_mapping_index(mondo_sssom_path),
            )

            self.assertEqual(mapping["umls_string_match_cuis"], "C0016470")
            self.assertEqual(mapping["umls_string_mondo_ids"], "MONDO:0700226")
            self.assertEqual(mapping["umls_string_snomed_new_candidate_codes"], "414285001")

    def test_build_row_includes_mondo_columns(self):
        row = build_row(
            {
                "rxcui": "1991302",
                "ingredient_names": "semaglutide",
                "effect_meddra_id": "10033645",
                "effect_name": "Pancreatitis",
                "preferred_mapping_codes": "75694006",
                "preferred_mapping_strings": "Pancreatitis",
            },
            {
                "mondo_ids": "MONDO:0004982",
                "mondo_names": "pancreatitis",
                "mondo_mapping_sources": "direct_snomed",
                "mondo_mapping_match_ids": "SCTID:75694006",
                "mondo_mapping_predicates": "skos:exactMatch",
                "mondo_mapping_justifications": "semapv:ManualMappingCuration",
                "mondo_mapping_files": "mondo_exactmatch_sctid.sssom.tsv",
                "mondo_snomed_candidate_codes": "75694006",
                "mondo_snomed_candidate_names": "Pancreatitis",
                "mondo_snomed_candidate_mondo_ids": "MONDO:0004982",
                "mondo_snomed_candidate_predicates": "skos:exactMatch",
                "mondo_snomed_candidate_files": "mondo_exactmatch_sctid.sssom.tsv",
                "mondo_snomed_new_candidate_codes": "",
                "mondo_snomed_new_candidate_names": "",
            },
        )

        self.assertEqual(row["meddra_name"], "Pancreatitis")
        self.assertEqual(row["mondo_ids"], "MONDO:0004982")
        self.assertEqual(row["preferred_snomed_codes"], "75694006")


if __name__ == "__main__":
    unittest.main()
