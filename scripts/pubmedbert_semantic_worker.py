#!/usr/bin/env python3

import argparse
import json
import os
from pathlib import Path

import torch
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
from transformers import AutoModel, AutoTokenizer


def parse_args():
    parser = argparse.ArgumentParser(
        description="Rerank candidate SNOMED names against unmatched terms with a local PubMedBERT-family encoder."
    )
    parser.add_argument("--model-path", required=True, help="Local transformer model directory")
    parser.add_argument("--in", dest="in_path", required=True, help="Input JSON candidate spec path")
    parser.add_argument("--out", dest="out_path", required=True, help="Output JSON path")
    parser.add_argument("--batch-size", type=int, default=64, help="Embedding batch size")
    parser.add_argument("--top-k", type=int, default=1, help="How many top reranked candidates to return per row")
    return parser.parse_args()


def mean_pool(last_hidden_state, attention_mask):
    mask = attention_mask.unsqueeze(-1).expand(last_hidden_state.size()).float()
    masked = last_hidden_state * mask
    summed = masked.sum(dim=1)
    counts = mask.sum(dim=1).clamp(min=1e-9)
    return summed / counts


def encode_texts(model, tokenizer, texts, batch_size):
    vectors = {}
    if not texts:
        return vectors

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = model.to(device)
    model.eval()

    with torch.no_grad():
        for offset in range(0, len(texts), batch_size):
            batch = texts[offset : offset + batch_size]
            encoded = tokenizer(
                batch,
                padding=True,
                truncation=True,
                max_length=64,
                return_tensors="pt",
            )
            encoded = {key: value.to(device) for key, value in encoded.items()}
            outputs = model(**encoded)
            pooled = mean_pool(outputs.last_hidden_state, encoded["attention_mask"])
            pooled = torch.nn.functional.normalize(pooled, p=2, dim=1)
            for text, vector in zip(batch, pooled.cpu()):
                vectors[text] = vector.tolist()
    return vectors


def cosine(left, right):
    return sum(a * b for a, b in zip(left, right))


def main():
    args = parse_args()

    specs = json.loads(Path(args.in_path).read_text(encoding="utf-8"))
    unique_texts = []
    seen = set()
    for spec in specs:
        term = (spec.get("term") or "").strip()
        if term and term not in seen:
            seen.add(term)
            unique_texts.append(term)
        for candidate in spec.get("candidates") or []:
            name = (candidate.get("name") or "").strip()
            if name and name not in seen:
                seen.add(name)
                unique_texts.append(name)

    tokenizer = AutoTokenizer.from_pretrained(args.model_path)
    model = AutoModel.from_pretrained(args.model_path)
    vectors = encode_texts(model, tokenizer, unique_texts, args.batch_size)

    results = []
    for spec in specs:
        term = (spec.get("term") or "").strip()
        term_vector = vectors.get(term)
        if not term_vector:
            continue
        scored_candidates = []
        for candidate in spec.get("candidates") or []:
            name = (candidate.get("name") or "").strip()
            candidate_vector = vectors.get(name)
            if not candidate_vector:
                continue
            semantic_score = cosine(term_vector, candidate_vector)
            lexical_score = float(candidate.get("lexical_score") or 0.0)
            combined_score = 0.7 * semantic_score + 0.3 * lexical_score
            scored_candidates.append(
                {
                    "row_index": spec["row_index"],
                    "term": term,
                    "code": candidate.get("code") or "",
                    "name": name,
                    "semantic_score": round(float(semantic_score), 6),
                    "lexical_score": round(float(lexical_score), 6),
                    "combined_score": round(float(combined_score), 6),
                }
            )
        scored_candidates.sort(
            key=lambda item: (-item["combined_score"], -item["semantic_score"], -item["lexical_score"], item["name"], item["code"])
        )
        results.extend(scored_candidates[: max(1, args.top_k)])

    Path(args.out_path).write_text(json.dumps(results), encoding="utf-8")


if __name__ == "__main__":
    main()
