#!/usr/bin/env python3
import argparse
import contextlib
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--network-path", required=True)
    parser.add_argument("--weights-path", required=True)
    parser.add_argument("--server", action="store_true")
    parser.add_argument("--in", dest="in_path", required=True)
    parser.add_argument("--out", dest="out_path", required=True)
    parser.add_argument("--batch-size", type=int, default=64)
    return parser.parse_args()


def load_predict():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "onsides" / "src"))
    with contextlib.redirect_stdout(sys.stderr):
        import torch
        from onsides.clinicalbert import ClinicalBertClassifier
        from onsides.predict import TrainModelSettings
        from transformers import AutoTokenizer
    return torch, ClinicalBertClassifier, TrainModelSettings, AutoTokenizer


def load_resources(network_path, weights_path):
    torch, ClinicalBertClassifier, TrainModelSettings, AutoTokenizer = load_predict()
    network_path = Path(network_path)
    weights_path = Path(weights_path)
    train_settings = TrainModelSettings.from_filename(weights_path)

    print(f"Loading model from {network_path}", file=sys.stderr)
    model = ClinicalBertClassifier(network_path)

    print(f"Loading model data from {weights_path}", file=sys.stderr)
    state_dict = torch.load(weights_path, weights_only=True, map_location="cpu")
    state_dict.pop("bert.embeddings.position_ids")
    model.load_state_dict(state_dict)

    print(f"Loading tokenizer from {network_path}", file=sys.stderr)
    tokenizer = AutoTokenizer.from_pretrained(network_path)
    if torch.cuda.is_available():
        device = torch.device("cuda")
        model = model.cuda()
    else:
        device = torch.device("cpu")
    model.eval()
    return {
        "torch": torch,
        "device": device,
        "model": model,
        "tokenizer": tokenizer,
        "max_length": train_settings.max_length,
        "default_batch_size": train_settings.batch_size * 2,
    }


def predict_scores(resources, texts, batch_size):
    if not texts:
        return []
    torch = resources["torch"]
    device = resources["device"]
    model = resources["model"]
    tokenizer = resources["tokenizer"]
    max_length = resources["max_length"]
    batch_size = min(batch_size or resources["default_batch_size"], max(len(texts), 1))
    outputs = []
    print("Evaluating text with the model...", file=sys.stderr)
    with torch.no_grad():
        for start in range(0, len(texts), batch_size):
            batch_texts = texts[start : start + batch_size]
            encoded = tokenizer(
                batch_texts,
                padding="max_length",
                max_length=max_length,
                truncation=True,
                return_tensors="pt",
            )
            mask = encoded["attention_mask"].to(device)
            input_id = encoded["input_ids"].to(device)
            output = model(input_id, mask)
            outputs.extend(float(row[1]) for row in output.cpu().detach().numpy())
    print(f"Predictions have shape: ({len(texts)}, 2)", file=sys.stderr)
    return outputs


def run_server(args):
    resources = load_resources(args.network_path, args.weights_path)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            texts = request.get("texts") or []
            scores = predict_scores(
                resources,
                texts,
                int(request.get("batch_size") or args.batch_size),
            )
            sys.stdout.write(json.dumps({"scores": scores}) + "\n")
            sys.stdout.flush()
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            sys.stdout.write(json.dumps({"error": str(exc)}) + "\n")
            sys.stdout.flush()


def run_oneshot(args):
    resources = load_resources(args.network_path, args.weights_path)
    texts = json.loads(Path(args.in_path).read_text(encoding="utf-8"))
    scores = predict_scores(
        resources,
        texts,
        args.batch_size,
    )
    Path(args.out_path).write_text(json.dumps(scores), encoding="utf-8")


def main():
    args = parse_args()
    if args.server:
        run_server(args)
    else:
        run_oneshot(args)


if __name__ == "__main__":
    main()
