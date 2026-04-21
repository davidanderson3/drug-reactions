import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_drugs_label_offsides_report import (  # noqa: E402
    canonicalize_effect_name,
    is_non_reaction_effect,
)


class MeddraEffectNameRegressionTests(unittest.TestCase):
    def test_expands_known_reaction_abbreviations(self):
        self.assertEqual(
            canonicalize_effect_name("10012769", "DIC"),
            "Disseminated intravascular coagulation",
        )
        self.assertEqual(
            canonicalize_effect_name("10039249", "RTI"),
            "Respiratory tract infection",
        )
        self.assertEqual(
            canonicalize_effect_name("10046848", "UTI"),
            "Urinary tract infection",
        )

    def test_flags_known_non_reaction_artifacts(self):
        for effect_id, label in [
            ("10011612", "Cu"),
            ("10033336", "P"),
            ("10024985", "LP"),
            ("10041458", "SPECT"),
            ("10087193", "NGS"),
            ("10073550", "LDL cholesterol"),
            ("10074624", "Missed dose"),
        ]:
            name = canonicalize_effect_name(effect_id, label)
            self.assertTrue(is_non_reaction_effect(effect_id, name), msg=(effect_id, name))

    def test_keeps_clinical_reaction_terms(self):
        for effect_id, label in [
            ("10012769", "DIC"),
            ("10017735", "Gas"),
            ("10039249", "RTI"),
            ("10046848", "UTI"),
        ]:
            name = canonicalize_effect_name(effect_id, label)
            self.assertFalse(is_non_reaction_effect(effect_id, name), msg=(effect_id, name))


if __name__ == "__main__":
    unittest.main()
