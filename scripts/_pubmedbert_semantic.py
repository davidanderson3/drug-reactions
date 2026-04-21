#!/usr/bin/env python3

import json
import subprocess
import tempfile
from pathlib import Path

from _paths import repo_path


DEFAULT_SAPBERT_CACHE_GLOB = (
    Path.home()
    / ".cache"
    / "huggingface"
    / "hub"
    / "models--cambridgeltl--SapBERT-from-PubMedBERT-fulltext"
    / "snapshots"
)


def default_pubmedbert_python_path():
    candidate = Path(repo_path("onsides", ".venv", "bin", "python"))
    return candidate if candidate.exists() else Path("")


def default_pubmedbert_model_path():
    local_candidate = Path(
        repo_path(
            "onsides",
            "models",
            "microsoft",
            "BiomedNLP-PubMedBERT-base-uncased-abstract",
        )
    )
    if local_candidate.exists():
        return local_candidate

    if DEFAULT_SAPBERT_CACHE_GLOB.exists():
        snapshots = sorted(path for path in DEFAULT_SAPBERT_CACHE_GLOB.iterdir() if path.is_dir())
        if snapshots:
            return snapshots[-1]
    return Path("")


def pubmedbert_available(python_path, model_path):
    python_path = Path(python_path) if python_path else Path("")
    model_path = Path(model_path) if model_path else Path("")
    return python_path.exists() and model_path.exists()


def rerank_candidate_specs_with_pubmedbert(
    specs,
    python_path,
    model_path,
    batch_size=64,
):
    if not specs:
        return {}
    if not pubmedbert_available(python_path, model_path):
        return {}

    python_path = str(Path(python_path))
    model_path = str(Path(model_path))
    worker_path = repo_path("scripts", "pubmedbert_semantic_worker.py")

    with tempfile.TemporaryDirectory(prefix="pubmedbert-rerank-") as tmpdir:
        tmpdir_path = Path(tmpdir)
        in_path = tmpdir_path / "specs.json"
        out_path = tmpdir_path / "results.json"
        in_path.write_text(json.dumps(specs), encoding="utf-8")
        subprocess.run(
            [
                python_path,
                worker_path,
                "--model-path",
                model_path,
                "--in",
                str(in_path),
                "--out",
                str(out_path),
                "--batch-size",
                str(batch_size),
            ],
            check=True,
        )
        results = json.loads(out_path.read_text(encoding="utf-8"))
    return {result["row_index"]: result for result in results}
