import gzip
import pickle
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from extract_drug_reac_json import load_mrconso_matches  # noqa: E402
from precompute_tables import reaction_display_code, reaction_display_label  # noqa: E402


class FaersMeddraIdentityTests(unittest.TestCase):
    def test_cached_umls_lookup_does_not_expand_meddra_through_other_vocab_homonym(self):
        index = {
            "term_to_cuis": {"coma": {"C_WRONG", "C_RIGHT"}},
            "mdr_by_cui": {
                "C_WRONG": [
                    {
                        "cui": "C_WRONG",
                        "code": "10053877",
                        "tty": "PT",
                        "str": "Congenital oculomotor apraxia",
                    }
                ],
                "C_RIGHT": [
                    {
                        "cui": "C_RIGHT",
                        "code": "10010071",
                        "tty": "PT",
                        "str": "Coma",
                    }
                ],
            },
            "snomed_by_cui": {
                "C_WRONG": [
                    {
                        "cui": "C_WRONG",
                        "code": "405809000",
                        "tty": "PT",
                        "str": "Ocular motor apraxia Cogan type",
                    }
                ],
                "C_RIGHT": [
                    {
                        "cui": "C_RIGHT",
                        "code": "371632003",
                        "tty": "PT",
                        "str": "Coma",
                    }
                ],
            },
            "rxnorm_by_term": {},
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = Path(tmpdir) / "mrconso.pkl.gz"
            with gzip.open(cache_path, "wb") as handle:
                pickle.dump(index, handle)
            _, meddra, snomed = load_mrconso_matches(
                "unused.rrf",
                set(),
                {"coma"},
                cache_path,
                False,
            )

        self.assertEqual({row["code"] for row in meddra["coma"]}, {"10010071"})
        self.assertEqual({row["code"] for row in snomed["coma"]}, {"371632003"})

    def test_exact_meddra_atom_wins_over_unrelated_pt_from_homonym_cui(self):
        reaction = {
            "pt": "Coma",
            "meddra_matches": [
                {
                    "cui": "C0543874",
                    "code": "10053877",
                    "tty": "PT",
                    "str": "Congenital oculomotor apraxia",
                },
                {
                    "cui": "C0009421",
                    "code": "10010071",
                    "tty": "PT",
                    "str": "Coma",
                },
            ],
        }

        self.assertEqual(reaction_display_code(reaction), "10010071")

    def test_exact_llt_beats_nonmatching_pt(self):
        reaction = {
            "pt": "Choking",
            "meddra_matches": [
                {
                    "code": "10011951",
                    "tty": "PT",
                    "str": "Decompression sickness",
                },
                {
                    "code": "10008589",
                    "tty": "LLT",
                    "str": "Choking",
                },
            ],
        }

        self.assertEqual(reaction_display_code(reaction), "10008589")

    def test_display_label_normalizes_only_known_faers_punctuation_variant(self):
        reaction = {
            "pt": "Attention deficit/hyperactivity disorder",
            "meddra_matches": [
                {
                    "code": "10083622",
                    "tty": "LLT",
                    "str": "Attention deficit hyperactivity disorder",
                },
                {
                    "code": "10083622",
                    "tty": "PT",
                    "str": "Attention deficit hyperactivity disorder",
                },
            ],
        }

        self.assertEqual(
            reaction_display_label(reaction, reaction_display_code(reaction)),
            "Attention deficit hyperactivity disorder",
        )
        self.assertEqual(
            reaction_display_label({"pt": "Another/raw FAERS term"}, "10000001"),
            "Another/raw FAERS term",
        )


if __name__ == "__main__":
    unittest.main()
