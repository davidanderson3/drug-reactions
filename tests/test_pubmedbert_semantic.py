import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import _pubmedbert_semantic as semantic_mod  # noqa: E402


class PubMedBertSemanticTests(unittest.TestCase):
    def test_semantic_model_label_detects_sapbert_from_snapshot_path(self):
        self.assertEqual(
            semantic_mod.semantic_model_label(
                Path("/tmp/models--cambridgeltl--SapBERT-from-PubMedBERT-fulltext/snapshots/090663c3")
            ),
            "sapbert",
        )

    def test_rerank_candidate_specs_with_pubmedbert_ensembles_multiple_models(self):
        original_resolve = semantic_mod.resolve_semantic_model_paths
        original_worker = semantic_mod._run_semantic_worker
        try:
            semantic_mod.resolve_semantic_model_paths = lambda _model_path="": [
                Path("/tmp/sapbert"),
                Path("/tmp/pubmedbert"),
            ]

            def fake_worker(specs, python_path, model_path, batch_size, top_k):
                self.assertEqual(top_k, 2)
                if model_path == Path("/tmp/sapbert"):
                    return [
                        {
                            "row_index": 0,
                            "code": "1",
                            "name": "Candidate one",
                            "semantic_score": 0.9,
                            "lexical_score": 0.6,
                            "combined_score": 0.81,
                        },
                        {
                            "row_index": 0,
                            "code": "2",
                            "name": "Candidate two",
                            "semantic_score": 0.7,
                            "lexical_score": 0.5,
                            "combined_score": 0.64,
                        },
                    ]
                return [
                    {
                        "row_index": 0,
                        "code": "1",
                        "name": "Candidate one",
                        "semantic_score": 0.4,
                        "lexical_score": 0.6,
                        "combined_score": 0.45,
                    },
                    {
                        "row_index": 0,
                        "code": "2",
                        "name": "Candidate two",
                        "semantic_score": 0.95,
                        "lexical_score": 0.5,
                        "combined_score": 0.815,
                    },
                ]

            semantic_mod._run_semantic_worker = fake_worker
            matches = semantic_mod.rerank_candidate_specs_with_pubmedbert(
                [
                    {
                        "row_index": 0,
                        "term": "Example term",
                        "candidates": [
                            {"code": "1", "name": "Candidate one", "lexical_score": 0.6},
                            {"code": "2", "name": "Candidate two", "lexical_score": 0.5},
                        ],
                    }
                ],
                sys.executable,
                "/tmp/primary-model",
                top_k=1,
            )
        finally:
            semantic_mod.resolve_semantic_model_paths = original_resolve
            semantic_mod._run_semantic_worker = original_worker

        self.assertEqual(matches[0]["code"], "2")
        self.assertEqual(matches[0]["semantic_model_names"], ["pubmedbert", "sapbert"])
        self.assertAlmostEqual(matches[0]["semantic_score"], 0.825, places=6)


if __name__ == "__main__":
    unittest.main()
