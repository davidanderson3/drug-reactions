import sys
import types
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "offsides" / "src"))

sys.modules.setdefault("yaml", types.ModuleType("yaml"))
cfuzzyset_module = sys.modules.setdefault("cfuzzyset", types.ModuleType("cfuzzyset"))
if not hasattr(cfuzzyset_module, "cFuzzySet"):
    cfuzzyset_module.cFuzzySet = type(
        "DummyFuzzySet",
        (),
        {"__init__": lambda self, *args, **kwargs: None},
    )
tqdm_module = sys.modules.setdefault("tqdm", types.ModuleType("tqdm"))
auto_module = sys.modules.setdefault("tqdm.auto", types.ModuleType("tqdm.auto"))
if not hasattr(auto_module, "tqdm"):
    auto_module.tqdm = object()

from faers_processor import (  # noqa: E402
    resolve_drug_row_workspace,
    resolve_labels_workspace_with_release,
    resolve_source_rxcuis_workspace,
)


class WorkspaceReleaseFallbackTests(unittest.TestCase):
    def build_normalizer(self):
        return {
            "allowed_ingredient_ids": {"155046", "6809", "593411"},
            "ingredient_name": {
                "155046": "pentosan polysulfate",
                "6809": "metformin",
                "593411": "sitagliptin",
            },
            "ingredient_name_index": {},
            "brand_name_index": None,
            "product_to_ingredients": {},
            "rxnorm_release_index": {
                "name_to_rxcuis": {},
            },
        }

    def test_unmapped_product_rxcui_uses_release_lookup(self):
        normalizer = self.build_normalizer()

        def fake_release_lookup(rxcui, _normalizer):
            self.assertEqual(rxcui, "211140")
            return ["155046"]

        normalizer["rxnorm_release_rxcui_lookup"] = fake_release_lookup

        resolved = resolve_source_rxcuis_workspace(["211140"], normalizer)
        self.assertEqual(resolved, ["155046"])

    def test_unresolved_brand_name_uses_release_name_lookup(self):
        normalizer = self.build_normalizer()
        normalizer["rxnorm_release_index"]["name_to_rxcuis"] = {"elmiron": ["211140"]}

        def fake_release_lookup(rxcui, _normalizer):
            if rxcui == "211140":
                return ["155046"]
            return []

        normalizer["rxnorm_release_rxcui_lookup"] = fake_release_lookup

        resolved = resolve_labels_workspace_with_release(["Elmiron"], normalizer)
        self.assertEqual(resolved, ["155046"])

    def test_workspace_row_can_resolve_combo_product_via_release(self):
        normalizer = self.build_normalizer()

        def fake_release_lookup(rxcui, _normalizer):
            if rxcui == "2677162":
                return ["6809", "593411"]
            return []

        normalizer["rxnorm_release_rxcui_lookup"] = fake_release_lookup

        row = {
            "rxcui": "2677162",
            "medicinalproduct": "ZITUVIMET",
            "generic_name": "",
        }
        resolved = resolve_drug_row_workspace(row, normalizer)
        self.assertEqual(resolved, ["593411", "6809"])


if __name__ == "__main__":
    unittest.main()
