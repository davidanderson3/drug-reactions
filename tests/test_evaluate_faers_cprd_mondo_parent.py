import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from evaluate_faers_cprd_mondo_parent import load_mondo_hierarchy  # noqa: E402


class EvaluateFaersCprdMondoParentTests(unittest.TestCase):
    def test_hierarchy_excludes_root_as_candidate_but_retains_depth(self):
        with TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "mondo.obo"
            path.write_text(
                """format-version: 1.2

[Term]
id: MONDO:0000001
name: disease

[Term]
id: MONDO:0000002
name: system disorder
is_a: MONDO:0000001 ! disease

[Term]
id: MONDO:0000003
name: specific disorder
is_a: MONDO:0000002 ! system disorder
""",
                encoding="utf-8",
            )

            labels, parents, depths = load_mondo_hierarchy(path)

            self.assertEqual(labels["MONDO:0000003"], "specific disorder")
            self.assertEqual(parents["MONDO:0000002"], set())
            self.assertEqual(parents["MONDO:0000003"], {"MONDO:0000002"})
            self.assertEqual(depths["MONDO:0000002"], 1)
            self.assertEqual(depths["MONDO:0000003"], 2)


if __name__ == "__main__":
    unittest.main()
