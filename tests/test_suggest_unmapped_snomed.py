import sys
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from suggest_unmapped_snomed import (  # noqa: E402
    discover_rf2_files,
    discover_rf2_relationship_file,
    suggest_from_snomed_broader,
)


class SuggestUnmappedSnomedTests(unittest.TestCase):
    def test_discover_rf2_files_can_use_sibling_full_refset_from_snapshot_root(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            release_root = Path(tmpdir) / "SnomedCT_Test"
            snapshot_root = release_root / "Snapshot"
            terminology_dir = snapshot_root / "Terminology"
            terminology_dir.mkdir(parents=True)
            (terminology_dir / "sct2_Description_Snapshot-en_TEST.txt").write_text("", encoding="utf-8")
            (terminology_dir / "sct2_Concept_Snapshot-en_TEST.txt").write_text("", encoding="utf-8")
            (terminology_dir / "sct2_Relationship_Snapshot-en_TEST.txt").write_text("", encoding="utf-8")

            full_language_dir = release_root / "Full" / "Refset" / "Language"
            full_language_dir.mkdir(parents=True)
            expected_language = full_language_dir / "der2_cRefset_LanguageFull-en_TEST.txt"
            expected_language.write_text("", encoding="utf-8")

            description_path, concept_path, language_path = discover_rf2_files(str(snapshot_root))
            relationship_path = discover_rf2_relationship_file(str(snapshot_root))

        self.assertEqual(Path(description_path).name, "sct2_Description_Snapshot-en_TEST.txt")
        self.assertEqual(Path(concept_path).name, "sct2_Concept_Snapshot-en_TEST.txt")
        self.assertEqual(Path(language_path).name, expected_language.name)
        self.assertEqual(Path(relationship_path).name, "sct2_Relationship_Snapshot-en_TEST.txt")

    def test_suggest_from_snomed_broader_uses_immediate_parent(self):
        candidate_matches = [
            {
                "code": "192019001",
                "name": "Specific food craving",
                "lexical_score": 0.79,
            }
        ]
        snomed_parent_index = {
            "192019001": ["248132003"],
        }
        concepts_by_code = {
            "192019001": {
                "code": "192019001",
                "name": "Specific food craving",
                "names": ["Specific food craving"],
            },
            "248132003": {
                "code": "248132003",
                "name": "Craving for food or drink",
                "names": ["Craving for food or drink"],
            },
        }
        idf = {
            "food": 2.0,
            "craving": 2.0,
            "specific": 1.0,
            "drink": 1.0,
        }

        suggestion = suggest_from_snomed_broader(
            "Food craving",
            candidate_matches,
            snomed_parent_index,
            concepts_by_code,
            idf,
        )

        self.assertIsNotNone(suggestion)
        self.assertEqual(suggestion["source"], "snomed_broader")
        self.assertEqual(suggestion["code"], "248132003")
        self.assertEqual(suggestion["child_code"], "192019001")

    def test_suggest_from_snomed_broader_returns_none_without_parent_match(self):
        suggestion = suggest_from_snomed_broader(
            "Food craving",
            [],
            {},
            {},
            {},
        )

        self.assertIsNone(suggestion)

    def test_suggest_from_snomed_broader_rejects_directional_mismatch(self):
        candidate_matches = [
            {
                "code": "296884001",
                "name": "Accidental nandrolone overdose",
                "lexical_score": 0.74,
            }
        ]
        snomed_parent_index = {
            "296884001": ["1149223009"],
        }
        concepts_by_code = {
            "296884001": {
                "code": "296884001",
                "name": "Accidental nandrolone overdose",
                "names": ["Accidental nandrolone overdose"],
            },
            "1149223009": {
                "code": "1149223009",
                "name": "Accidental overdose",
                "names": ["Accidental overdose"],
            },
        }
        idf = {
            "accidental": 1.0,
            "underdose": 3.0,
            "overdose": 3.0,
            "nandrolone": 2.0,
        }

        suggestion = suggest_from_snomed_broader(
            "Accidental underdose",
            candidate_matches,
            snomed_parent_index,
            concepts_by_code,
            idf,
        )

        self.assertIsNone(suggestion)


if __name__ == "__main__":
    unittest.main()
