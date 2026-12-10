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


def default_sapbert_model_path():
    if DEFAULT_SAPBERT_CACHE_GLOB.exists():
        snapshots = sorted(path for path in DEFAULT_SAPBERT_CACHE_GLOB.iterdir() if path.is_dir())
        if snapshots:
            return snapshots[-1]
    return Path("")


def default_local_pubmedbert_model_path():
    candidate = Path(
        repo_path(
            "onsides",
            "models",
            "microsoft",
            "BiomedNLP-PubMedBERT-base-uncased-abstract",
        )
    )
    if candidate.exists():
        return candidate
    return Path("")


def default_pubmedbert_model_path():
    sapbert_candidate = default_sapbert_model_path()
    if sapbert_candidate.exists():
        return sapbert_candidate
    local_candidate = default_local_pubmedbert_model_path()
    if local_candidate.exists():
        return local_candidate
    return Path("")


def resolve_semantic_model_paths(primary_model_path=""):
    resolved = []
    seen = set()
    candidates = []
    if primary_model_path:
        candidates.append(Path(primary_model_path))
    candidates.extend(
        [
            default_sapbert_model_path(),
            default_local_pubmedbert_model_path(),
        ]
    )
    for candidate in candidates:
        if str(candidate).strip() in {"", "."}:
            continue
        if not candidate.exists():
            continue
        normalized = str(candidate.resolve())
        if normalized in seen:
            continue
        seen.add(normalized)
        resolved.append(candidate)
    return resolved


def pubmedbert_available(python_path, model_path):
    if not str(python_path or "").strip():
        return False
    resolved_python_path = Path(python_path)
    return (
        resolved_python_path.exists()
        and not resolved_python_path.is_dir()
        and bool(resolve_semantic_model_paths(model_path))
    )


def _run_semantic_worker(specs, python_path, model_path, batch_size, top_k):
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
                "--top-k",
                str(max(1, int(top_k or 1))),
            ],
            check=True,
        )
        return json.loads(out_path.read_text(encoding="utf-8"))


def semantic_model_label(model_path):
    model_text = str(model_path).lower()
    if "sapbert" in model_text:
        return "sapbert"
    if "pubmedbert" in model_text or "biomednlp" in model_text:
        return "pubmedbert"
    return Path(model_path).name


def rerank_candidate_specs_with_pubmedbert(
    specs,
    python_path,
    model_path,
    batch_size=64,
    top_k=1,
):
    if not specs:
        return {}
    if not pubmedbert_available(python_path, model_path):
        return {}

    requested_top_k = max(1, int(top_k or 1))
    full_top_k = max(
        requested_top_k,
        max(len(spec.get("candidates") or []) for spec in specs) if specs else requested_top_k,
    )
    aggregated = {}
    model_paths = resolve_semantic_model_paths(model_path)
    for semantic_model_path in model_paths:
        results = _run_semantic_worker(
            specs,
            python_path,
            semantic_model_path,
            batch_size=batch_size,
            top_k=full_top_k,
        )
        model_label = semantic_model_label(semantic_model_path)
        for result in results:
            row_index = result.get("row_index")
            key = (
                row_index,
                result.get("code") or "",
                result.get("name") or "",
            )
            entry = aggregated.get(key)
            if entry is None:
                entry = dict(result)
                entry["semantic_model_names"] = []
                entry["_semantic_scores"] = []
                aggregated[key] = entry
            entry["semantic_model_names"].append(model_label)
            entry["_semantic_scores"].append(float(result.get("semantic_score") or 0.0))

    grouped = {}
    for entry in aggregated.values():
        row_index = entry.get("row_index")
        if row_index is None:
            continue
        semantic_scores = entry.pop("_semantic_scores", [])
        semantic_model_names = entry.get("semantic_model_names") or []
        semantic_score = (
            sum(semantic_scores) / len(semantic_scores)
            if semantic_scores
            else float(entry.get("semantic_score") or 0.0)
        )
        lexical_score = float(entry.get("lexical_score") or 0.0)
        combined_score = 0.75 * semantic_score + 0.25 * lexical_score
        entry["semantic_score"] = round(float(semantic_score), 6)
        entry["combined_score"] = round(float(combined_score), 6)
        entry["semantic_model_names"] = sorted(set(semantic_model_names))
        grouped.setdefault(row_index, []).append(entry)

    for row_results in grouped.values():
        row_results.sort(
            key=lambda item: (
                -item["combined_score"],
                -item["semantic_score"],
                -float(item.get("lexical_score") or 0.0),
                item.get("name", ""),
                item.get("code", ""),
            )
        )

    if requested_top_k <= 1:
        return {
            row_index: row_results[0]
            for row_index, row_results in grouped.items()
            if row_results
        }

    trimmed = {}
    for row_index, row_results in grouped.items():
        trimmed[row_index] = row_results[:requested_top_k]
    return trimmed
