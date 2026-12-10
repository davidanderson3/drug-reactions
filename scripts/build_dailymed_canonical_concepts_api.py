#!/usr/bin/env python3

import argparse
import csv
import json
import os
import re
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib import error, request

from _paths import repo_path
from build_dailymed_label_concepts_cache import build_label_display_name, load_reference_products


SECTION_SCOPE = ("1", "4", "5", "6", "7", "8", "10", "12", "17")
BUCKET_TO_TYPE = {
    "Boxed warnings": "boxed_warning",
    "Indication conditions": "indication",
    "Contraindications": "contraindication",
    "Warnings and precautions": "warning_precaution",
    "Common clinical-trial reactions": "adverse_reaction",
    "Other clinical-trial reactions": "adverse_reaction",
    "Postmarketing reactions": "adverse_reaction",
    "Special safety findings": "adverse_reaction",
    "Drug interactions": "drug_interaction",
    "Drug interaction effects": "drug_interaction_effect",
    "Use in specific populations": "use_in_specific_populations",
    "Overdosage effects": "overdosage",
    "Clinical pharmacology": "clinical_pharmacology",
    "Patient counseling": "patient_counseling",
}
ALLOWED_BUCKETS = list(BUCKET_TO_TYPE)
ALLOWED_TYPES = sorted(set(BUCKET_TO_TYPE.values()))

LABEL_REVIEW_SYSTEM_PROMPT = """You are reviewing one DailyMed drug label to build a canonical concept set for a production pipeline.

Your job:
- identify clinically relevant concepts from the label
- normalize noisy or overly literal source terms into clean canonical concepts
- classify each retained concept into exactly one allowed concept bucket and concept type
- use section headings and section text as primary evidence
- use the current extracted concepts as hints, not ground truth

Requirements:
- keep only clinically relevant concepts
- remove product-name noise, dosage-form noise, ontology-label garbage, and formatting artifacts
- preserve clinically meaningful distinctions when the label makes them explicit
- do not invent concepts unsupported by the provided label material
- return only JSON matching the schema
"""

LABEL_QA_SYSTEM_PROMPT = """You are performing quality assurance on a first-pass DailyMed label concept review.

Your job:
- review the first-pass concepts against the label evidence
- remove false positives and noisy concepts
- add missing clinically relevant concepts that the first pass omitted
- normalize synonyms or variants into a cleaner canonical set
- preserve clinically meaningful bucket distinctions

Requirements:
- be stricter than the first pass
- do not keep concepts that are only ontology artifacts or product-name noise
- do not invent concepts unsupported by the provided label material
- return only JSON matching the schema
"""

BUCKET_REVIEW_SYSTEM_PROMPT = """You are performing the final cross-label review for one concept bucket after multiple label-level review passes.

Your job:
- review merged candidate canonical concepts for this bucket across all labels
- collapse duplicates and near-duplicates into one final canonical concept when appropriate
- remove concepts that still look noisy, overly literal, or not clinically meaningful
- preserve distinctions that are genuinely useful for the pipeline

Requirements:
- use the merged provenance and source terms to judge whether a concept is real
- be conservative about keeping low-value or weakly supported concepts
- return only JSON matching the schema
"""

LABEL_REVIEW_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["label_display_name", "set_id", "review_summary", "concepts"],
    "properties": {
        "label_display_name": {"type": "string"},
        "set_id": {"type": "string"},
        "review_summary": {"type": "string"},
        "concepts": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "canonical_term",
                    "concept_bucket",
                    "concept_type",
                    "evidence_section_number",
                    "evidence_section_title",
                    "source_terms",
                    "decision_reason",
                    "confidence",
                ],
                "properties": {
                    "canonical_term": {"type": "string"},
                    "concept_bucket": {"type": "string", "enum": ALLOWED_BUCKETS},
                    "concept_type": {"type": "string", "enum": ALLOWED_TYPES},
                    "evidence_section_number": {"type": "string", "enum": list(SECTION_SCOPE)},
                    "evidence_section_title": {"type": "string"},
                    "source_terms": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "decision_reason": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                },
            },
        },
    },
}

BUCKET_REVIEW_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["concept_bucket", "review_summary", "concepts"],
    "properties": {
        "concept_bucket": {"type": "string", "enum": ALLOWED_BUCKETS},
        "review_summary": {"type": "string"},
        "concepts": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "canonical_term",
                    "concept_bucket",
                    "concept_type",
                    "label_count",
                    "source_terms",
                    "decision_reason",
                    "confidence",
                ],
                "properties": {
                    "canonical_term": {"type": "string"},
                    "concept_bucket": {"type": "string", "enum": ALLOWED_BUCKETS},
                    "concept_type": {"type": "string", "enum": ALLOWED_TYPES},
                    "label_count": {"type": "integer", "minimum": 1},
                    "source_terms": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "decision_reason": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                },
            },
        },
    },
}


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Build a staged API-driven canonical concept review for DailyMed labels. "
            "This script is opt-in only and never calls the API unless explicitly invoked."
        )
    )
    parser.add_argument(
        "--reference",
        type=Path,
        default=Path(repo_path("data", "reference", "glp1_target_drugs.csv")),
        help="Reference CSV with label metadata.",
    )
    parser.add_argument(
        "--full-labels",
        type=Path,
        default=Path(repo_path("outputs", "cache", "dailymed_full_label_sections.csv")),
        help="Full-label section cache CSV.",
    )
    parser.add_argument(
        "--concepts",
        type=Path,
        default=Path(repo_path("outputs", "cache", "dailymed_label_concepts.csv")),
        help="Current extracted concept CSV.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(repo_path("outputs", "reviews", "api_canonical_concepts")),
        help="Output directory for request payloads, API responses, and merged canonical outputs.",
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("OPENAI_MODEL", "gpt-5.2"),
        help="OpenAI model name. Defaults to OPENAI_MODEL or gpt-5.2.",
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        help="Base URL for the OpenAI-compatible API.",
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=4,
        help="Maximum number of concurrent API workers when --run-api is used.",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=3,
        help="Maximum retries per request on transient API failures.",
    )
    parser.add_argument(
        "--bucket-review-size",
        type=int,
        default=80,
        help="Maximum merged candidate concepts per bucket-review shard.",
    )
    parser.add_argument(
        "--bucket-sample-limit",
        type=int,
        default=12,
        help="Maximum labels, evidence sections, and source terms to include per merged candidate in bucket review prompts.",
    )
    parser.add_argument(
        "--labels",
        nargs="*",
        default=[],
        help="Optional set_id filters. If omitted, review all labels in the caches.",
    )
    parser.add_argument(
        "--run-api",
        action="store_true",
        help="Actually call the API. Without this flag, the script only stages requests that can be built locally.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-request objects even when cached response JSONs already exist.",
    )
    return parser.parse_args()


def normalize_text(value):
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def slugify(value):
    collapsed = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return collapsed or "item"


def load_csv(path):
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def group_rows_by_label(rows):
    grouped = defaultdict(list)
    for row in rows:
        ingredient_id = (row.get("ingredient_id") or "").strip()
        set_id = (row.get("set_id") or "").strip()
        grouped[(ingredient_id, set_id)].append(row)
    return grouped


def section_sort_key(section_number):
    try:
        return (0, int(section_number))
    except (TypeError, ValueError):
        return (1, section_number or "")


def build_label_review_prompt(label_payload):
    lines = [
        "Review this label and return the clinically relevant canonical concepts for pipeline use.",
        "",
        "Allowed concept buckets:",
        ", ".join(ALLOWED_BUCKETS),
        "",
        "Allowed concept types:",
        ", ".join(ALLOWED_TYPES),
        "",
        "Label metadata:",
        json.dumps(
            {
                "label_display_name": label_payload["label_display_name"],
                "label_title": label_payload["label_title"],
                "ingredient_name": label_payload["ingredient_name"],
                "ingredient_id": label_payload["ingredient_id"],
                "set_id": label_payload["set_id"],
            },
            ensure_ascii=True,
            indent=2,
        ),
        "",
        "Current extracted concepts by bucket. These are hints, not ground truth:",
        json.dumps(label_payload["current_concepts_by_bucket"], ensure_ascii=True, indent=2, sort_keys=True),
        "",
        "Relevant full-label sections:",
        json.dumps(label_payload["sections"], ensure_ascii=True, indent=2),
        "",
        "Instructions:",
        "- Normalize noisy source terms into clean canonical concepts.",
        "- Keep clinically meaningful distinctions when the label makes them explicit.",
        "- Do not output product names, dosage forms, document headings, or ontology garbage terms.",
        "- Use source_terms to list the raw terms or headings that support each retained concept.",
        "- Use evidence_section_number and evidence_section_title from the supporting label section.",
    ]
    return "\n".join(lines)


def build_label_qa_prompt(label_payload, first_pass_review):
    lines = [
        "QA this first-pass label concept review and return a corrected concept set.",
        "",
        "Allowed concept buckets:",
        ", ".join(ALLOWED_BUCKETS),
        "",
        "Allowed concept types:",
        ", ".join(ALLOWED_TYPES),
        "",
        "Label metadata:",
        json.dumps(
            {
                "label_display_name": label_payload["label_display_name"],
                "label_title": label_payload["label_title"],
                "ingredient_name": label_payload["ingredient_name"],
                "ingredient_id": label_payload["ingredient_id"],
                "set_id": label_payload["set_id"],
            },
            ensure_ascii=True,
            indent=2,
        ),
        "",
        "First-pass review output to critique and correct:",
        json.dumps(first_pass_review, ensure_ascii=True, indent=2, sort_keys=True),
        "",
        "Current extracted concepts by bucket. These are hints, not ground truth:",
        json.dumps(label_payload["current_concepts_by_bucket"], ensure_ascii=True, indent=2, sort_keys=True),
        "",
        "Relevant full-label sections:",
        json.dumps(label_payload["sections"], ensure_ascii=True, indent=2),
        "",
        "Instructions:",
        "- Remove false positives and noisy concepts from the first pass.",
        "- Add missing clinically relevant concepts supported by the label.",
        "- Normalize near-duplicates and variants into a cleaner final label-level set.",
        "- Be stricter than the first pass.",
    ]
    return "\n".join(lines)


def build_bucket_review_prompt(bucket_payload):
    lines = [
        f"Perform the final cross-label review for concept bucket: {bucket_payload['concept_bucket']}",
        "",
        "Allowed concept buckets:",
        ", ".join(ALLOWED_BUCKETS),
        "",
        "Allowed concept types:",
        ", ".join(ALLOWED_TYPES),
        "",
        "Merged candidate concepts for this bucket after label-level QA:",
        json.dumps(bucket_payload["candidate_concepts"], ensure_ascii=True, indent=2, sort_keys=True),
        "",
        "Instructions:",
        "- Collapse duplicate or near-duplicate concepts when they should be one canonical concept.",
        "- Remove concepts that still look noisy, overly literal, or clinically weak.",
        "- Keep distinctions that matter for the pipeline.",
        "- Return only the final approved concepts for this bucket.",
    ]
    return "\n".join(lines)


def chunked(items, size):
    if size <= 0:
        raise ValueError("size must be positive")
    for start in range(0, len(items), size):
        yield items[start : start + size]


def build_label_payload(reference_entry, label_sections, label_concepts):
    ingredient_id = (reference_entry.get("ingredient_id") or "").strip()
    ingredient_name = (reference_entry.get("ingredient_name") or "").strip()
    set_id = (reference_entry.get("set_id") or "").strip()
    payload = {
        "ingredient_id": ingredient_id,
        "ingredient_name": ingredient_name,
        "set_id": set_id,
        "label_display_name": build_label_display_name(reference_entry, reference_entry.get("title") or ""),
        "label_title": reference_entry.get("title") or "",
        "sections": [],
        "current_concepts_by_bucket": {},
    }

    concept_terms_by_bucket = defaultdict(set)
    for row in label_concepts:
        bucket = (row.get("concept_bucket") or "").strip()
        term = (row.get("concept_term") or "").strip()
        if bucket and term:
            concept_terms_by_bucket[bucket].add(term)
    payload["current_concepts_by_bucket"] = {
        bucket: sorted(terms)
        for bucket, terms in sorted(concept_terms_by_bucket.items())
    }

    sort_key = lambda item: (
        section_sort_key(item.get("section_number")),
        item.get("subsection_title") or item.get("section_title") or "",
    )
    for row in sorted(label_sections, key=sort_key):
        section_number = (row.get("section_number") or "").strip()
        if section_number not in SECTION_SCOPE:
            continue
        payload["sections"].append(
            {
                "section_number": section_number,
                "section_title": (row.get("section_title") or "").strip(),
                "subsection_title": (row.get("subsection_title") or "").strip(),
                "text": (row.get("text") or row.get("source_text") or "").strip(),
            }
        )
    return payload


def response_filename(identifier):
    return f"{slugify(identifier)}.json"


def request_filename(identifier):
    return f"{slugify(identifier)}.request.json"


def build_responses_api_body(model, system_prompt, user_prompt, schema_name, schema_description, schema):
    return {
        "model": model,
        "input": [
            {
                "role": "system",
                "content": [{"type": "input_text", "text": system_prompt}],
            },
            {
                "role": "user",
                "content": [{"type": "input_text", "text": user_prompt}],
            },
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": schema_name,
                "description": schema_description,
                "strict": True,
                "schema": schema,
            }
        },
    }


def build_pass1_request_body(label_payload, model):
    return build_responses_api_body(
        model=model,
        system_prompt=LABEL_REVIEW_SYSTEM_PROMPT,
        user_prompt=build_label_review_prompt(label_payload),
        schema_name="dailymed_canonical_label_review_pass1",
        schema_description="First-pass canonical clinically relevant concepts for one DailyMed label.",
        schema=LABEL_REVIEW_SCHEMA,
    )


def build_pass2_request_body(label_payload, first_pass_review, model):
    return build_responses_api_body(
        model=model,
        system_prompt=LABEL_QA_SYSTEM_PROMPT,
        user_prompt=build_label_qa_prompt(label_payload, first_pass_review),
        schema_name="dailymed_canonical_label_review_pass2",
        schema_description="Second-pass QA and adjudication for one DailyMed label.",
        schema=LABEL_REVIEW_SCHEMA,
    )


def build_bucket_request_body(bucket_payload, model):
    return build_responses_api_body(
        model=model,
        system_prompt=BUCKET_REVIEW_SYSTEM_PROMPT,
        user_prompt=build_bucket_review_prompt(bucket_payload),
        schema_name="dailymed_canonical_bucket_review_final",
        schema_description="Final cross-label canonical review for one concept bucket.",
        schema=BUCKET_REVIEW_SCHEMA,
    )


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")


def extract_output_text(response_payload):
    output_text = response_payload.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text
    for item in response_payload.get("output", []):
        if item.get("type") != "message":
            continue
        for content in item.get("content", []):
            text = content.get("text")
            if isinstance(text, str) and text.strip():
                return text
    raise ValueError("Unable to locate structured response text in API response.")


def http_post_json(url, headers, payload, timeout=300):
    body = json.dumps(payload).encode("utf-8")
    req = request.Request(url, data=body, headers=headers, method="POST")
    with request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def call_openai_review_api(base_url, api_key, request_body, max_retries):
    url = f"{base_url.rstrip('/')}/responses"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    last_error = None
    for attempt in range(1, max_retries + 1):
        try:
            response_payload = http_post_json(url, headers, request_body)
            parsed_text = extract_output_text(response_payload)
            return {
                "request": request_body,
                "response": response_payload,
                "parsed_review": json.loads(parsed_text),
            }
        except (error.HTTPError, error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt == max_retries:
                break
            time.sleep(min(2 ** attempt, 10))
    raise SystemExit(f"API review failed after {max_retries} attempts: {last_error}")


def write_request_stub(path, request_body):
    write_json(path, request_body)


def load_completed_reviews(response_dir):
    reviews = {}
    if not response_dir.exists():
        return reviews
    for path in sorted(response_dir.glob("*.json")):
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if "parsed_review" in payload:
            reviews[path.stem] = payload["parsed_review"]
    return reviews


def run_requests(items, request_builder, request_dir, response_dir, args, api_key=None):
    created_count = 0
    cached_count = 0
    parsed = {}

    for identifier, payload in items:
        request_path = request_dir / request_filename(identifier)
        write_request_stub(request_path, request_builder(payload))

    if not args.run_api:
        return parsed, created_count, cached_count

    lock = threading.Lock()

    def worker(identifier, payload):
        response_path = response_dir / response_filename(identifier)
        request_body = request_builder(payload)
        if response_path.exists() and not args.force:
            with response_path.open("r", encoding="utf-8") as handle:
                cached = json.load(handle)
            return identifier, cached["parsed_review"], "cached"
        result = call_openai_review_api(args.base_url, api_key, request_body, args.max_retries)
        with lock:
            write_json(response_path, result)
        return identifier, result["parsed_review"], "created"

    with ThreadPoolExecutor(max_workers=max(1, args.max_workers)) as pool:
        futures = {
            pool.submit(worker, identifier, payload): identifier
            for identifier, payload in items
        }
        for future in as_completed(futures):
            identifier, review, status = future.result()
            parsed[identifier] = review
            if status == "created":
                created_count += 1
            else:
                cached_count += 1
    return parsed, created_count, cached_count


def merge_label_reviews(label_reviews):
    merged = {}
    for review in label_reviews:
        label_name = review["label_display_name"]
        set_id = review["set_id"]
        for concept in review.get("concepts", []):
            key = (
                normalize_text(concept["canonical_term"]),
                concept["concept_bucket"],
                concept["concept_type"],
            )
            record = merged.setdefault(
                key,
                {
                    "canonical_term": concept["canonical_term"].strip(),
                    "concept_bucket": concept["concept_bucket"],
                    "concept_type": concept["concept_type"],
                    "labels": set(),
                    "set_ids": set(),
                    "evidence_sections": set(),
                    "source_terms": set(),
                    "confidence_levels": set(),
                    "decision_reasons": [],
                },
            )
            record["labels"].add(label_name)
            record["set_ids"].add(set_id)
            record["evidence_sections"].add(
                f"{concept['evidence_section_number']}|{concept['evidence_section_title']}".strip("|")
            )
            for source_term in concept.get("source_terms", []):
                if source_term:
                    record["source_terms"].add(source_term)
            if concept.get("confidence"):
                record["confidence_levels"].add(concept["confidence"])
            reason = concept.get("decision_reason")
            if reason and reason not in record["decision_reasons"]:
                record["decision_reasons"].append(reason)

    rows = []
    for record in merged.values():
        rows.append(
            {
                "canonical_term": record["canonical_term"],
                "concept_bucket": record["concept_bucket"],
                "concept_type": record["concept_type"],
                "label_count": len(record["labels"]),
                "labels": " | ".join(sorted(record["labels"])),
                "set_ids": " | ".join(sorted(record["set_ids"])),
                "evidence_sections": " | ".join(sorted(record["evidence_sections"])),
                "source_terms": " | ".join(sorted(record["source_terms"])),
                "confidence_levels": " | ".join(sorted(record["confidence_levels"])),
                "decision_reasons": " | ".join(record["decision_reasons"]),
            }
        )
    return sorted(rows, key=lambda row: (row["concept_bucket"], row["canonical_term"].lower(), row["concept_type"]))


def build_bucket_shard_payloads(merged_rows, shard_size, sample_limit):
    by_bucket = defaultdict(list)
    for row in merged_rows:
        by_bucket[row["concept_bucket"]].append(
            {
                "canonical_term": row["canonical_term"],
                "concept_type": row["concept_type"],
                "label_count": int(row["label_count"]),
                "labels": (row["labels"].split(" | ") if row["labels"] else [])[:sample_limit],
                "set_ids": (row["set_ids"].split(" | ") if row["set_ids"] else [])[:sample_limit],
                "evidence_sections": (row["evidence_sections"].split(" | ") if row["evidence_sections"] else [])[
                    :sample_limit
                ],
                "source_terms": (row["source_terms"].split(" | ") if row["source_terms"] else [])[:sample_limit],
                "confidence_levels": row["confidence_levels"].split(" | ") if row["confidence_levels"] else [],
                "decision_reasons": row["decision_reasons"].split(" | ") if row["decision_reasons"] else [],
            }
        )
    payloads = []
    for bucket, candidate_concepts in sorted(by_bucket.items()):
        for index, shard in enumerate(chunked(candidate_concepts, shard_size), start=1):
            identifier = f"{bucket}__part_{index}"
            payloads.append((identifier, {"concept_bucket": bucket, "candidate_concepts": shard}))
    return payloads


def merge_bucket_reviews(bucket_reviews):
    rows = []
    for review in bucket_reviews:
        for concept in review.get("concepts", []):
            rows.append(
                {
                    "canonical_term": concept["canonical_term"],
                    "concept_bucket": concept["concept_bucket"],
                    "concept_type": concept["concept_type"],
                    "label_count": concept["label_count"],
                    "source_terms": " | ".join(sorted(set(concept.get("source_terms", [])))),
                    "confidence_levels": concept.get("confidence", ""),
                    "decision_reasons": concept.get("decision_reason", ""),
                }
            )
    return sorted(rows, key=lambda row: (row["concept_bucket"], row["canonical_term"].lower(), row["concept_type"]))


def build_bucket_final_payloads(bucket_review_rows, sample_limit):
    by_bucket = defaultdict(list)
    for row in bucket_review_rows:
        key = (
            normalize_text(row["canonical_term"]),
            row["concept_bucket"],
            row["concept_type"],
        )
        record = by_bucket[row["concept_bucket"]]
        record.append(
            {
                "canonical_term": row["canonical_term"],
                "concept_type": row["concept_type"],
                "label_count": int(row["label_count"]),
                "source_terms": (row["source_terms"].split(" | ") if row["source_terms"] else [])[:sample_limit],
                "confidence_levels": (
                    row["confidence_levels"].split(" | ") if row["confidence_levels"] else []
                )[:sample_limit],
                "decision_reasons": (
                    row["decision_reasons"].split(" | ") if row["decision_reasons"] else []
                )[:sample_limit],
                "_dedupe_key": key,
            }
        )

    payloads = []
    for bucket, candidate_concepts in sorted(by_bucket.items()):
        deduped = {}
        for concept in candidate_concepts:
            dedupe_key = concept.pop("_dedupe_key")
            existing = deduped.setdefault(
                dedupe_key,
                {
                    "canonical_term": concept["canonical_term"],
                    "concept_type": concept["concept_type"],
                    "label_count": concept["label_count"],
                    "source_terms": set(concept["source_terms"]),
                    "confidence_levels": set(concept["confidence_levels"]),
                    "decision_reasons": set(concept["decision_reasons"]),
                },
            )
            existing["label_count"] = max(existing["label_count"], concept["label_count"])
            existing["source_terms"].update(concept["source_terms"])
            existing["confidence_levels"].update(concept["confidence_levels"])
            existing["decision_reasons"].update(concept["decision_reasons"])
        payloads.append(
            (
                bucket,
                {
                    "concept_bucket": bucket,
                    "candidate_concepts": [
                        {
                            "canonical_term": item["canonical_term"],
                            "concept_type": item["concept_type"],
                            "label_count": item["label_count"],
                            "source_terms": sorted(item["source_terms"])[:sample_limit],
                            "confidence_levels": sorted(item["confidence_levels"])[:sample_limit],
                            "decision_reasons": sorted(item["decision_reasons"])[:sample_limit],
                        }
                        for item in sorted(
                            deduped.values(),
                            key=lambda value: (value["canonical_term"].lower(), value["concept_type"]),
                        )
                    ],
                },
            )
        )
    return payloads


def build_label_payloads(reference_products, full_label_rows, concept_rows, include_set_ids):
    section_rows = group_rows_by_label(full_label_rows)
    concept_rows_by_label = group_rows_by_label(concept_rows)
    payloads = []
    for key, reference_entry in sorted(reference_products.items(), key=lambda item: item[1].get("title") or ""):
        ingredient_id, set_id = key
        if include_set_ids and set_id not in include_set_ids:
            continue
        payloads.append(
            (
                set_id,
                build_label_payload(
                    reference_entry=reference_entry,
                    label_sections=section_rows.get((ingredient_id, set_id), []),
                    label_concepts=concept_rows_by_label.get((ingredient_id, set_id), []),
                ),
            )
        )
    return payloads


def write_csv(path, fieldnames, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main():
    args = parse_args()
    reference_products = load_reference_products(args.reference)
    full_label_rows = load_csv(args.full_labels)
    concept_rows = load_csv(args.concepts)
    include_set_ids = set(args.labels)

    pass1_request_dir = args.out_dir / "pass1_requests"
    pass1_response_dir = args.out_dir / "pass1_responses"
    pass2_request_dir = args.out_dir / "pass2_requests"
    pass2_response_dir = args.out_dir / "pass2_responses"
    bucket_shard_request_dir = args.out_dir / "bucket_shard_requests"
    bucket_shard_response_dir = args.out_dir / "bucket_shard_responses"
    final_request_dir = args.out_dir / "final_bucket_requests"
    final_response_dir = args.out_dir / "final_bucket_responses"

    pass1_merged_path = args.out_dir / "dailymed_canonical_concepts_api_pass1.csv"
    pass2_merged_path = args.out_dir / "dailymed_canonical_concepts_api_pass2.csv"
    bucket_shard_merged_path = args.out_dir / "dailymed_canonical_concepts_api_bucket_shards.csv"
    final_json_path = args.out_dir / "dailymed_canonical_concepts_api_final.json"
    final_csv_path = args.out_dir / "dailymed_canonical_concepts_api_final.csv"

    label_payloads = build_label_payloads(reference_products, full_label_rows, concept_rows, include_set_ids)
    api_key = None
    if args.run_api:
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise SystemExit("OPENAI_API_KEY is required when --run-api is used.")

    pass1_reviews, pass1_created, pass1_cached = run_requests(
        items=label_payloads,
        request_builder=lambda payload: build_pass1_request_body(payload, args.model),
        request_dir=pass1_request_dir,
        response_dir=pass1_response_dir,
        args=args,
        api_key=api_key,
    )
    if not args.run_api:
        pass1_reviews = load_completed_reviews(pass1_response_dir)
    pass1_merged = merge_label_reviews(pass1_reviews.values())
    write_csv(
        pass1_merged_path,
        [
            "canonical_term",
            "concept_bucket",
            "concept_type",
            "label_count",
            "labels",
            "set_ids",
            "evidence_sections",
            "source_terms",
            "confidence_levels",
            "decision_reasons",
        ],
        pass1_merged,
    )

    label_payload_map = {identifier: payload for identifier, payload in label_payloads}
    pass2_items = []
    for set_id, first_pass_review in sorted(pass1_reviews.items()):
        if set_id not in label_payload_map:
            continue
        pass2_items.append((set_id, {"label_payload": label_payload_map[set_id], "first_pass_review": first_pass_review}))

    pass2_reviews, pass2_created, pass2_cached = run_requests(
        items=pass2_items,
        request_builder=lambda payload: build_pass2_request_body(
            payload["label_payload"], payload["first_pass_review"], args.model
        ),
        request_dir=pass2_request_dir,
        response_dir=pass2_response_dir,
        args=args,
        api_key=api_key,
    )
    if not args.run_api:
        pass2_reviews = load_completed_reviews(pass2_response_dir)
    pass2_merged = merge_label_reviews(pass2_reviews.values())
    write_csv(
        pass2_merged_path,
        [
            "canonical_term",
            "concept_bucket",
            "concept_type",
            "label_count",
            "labels",
            "set_ids",
            "evidence_sections",
            "source_terms",
            "confidence_levels",
            "decision_reasons",
        ],
        pass2_merged,
    )

    bucket_shard_payloads = build_bucket_shard_payloads(
        pass2_merged,
        shard_size=args.bucket_review_size,
        sample_limit=args.bucket_sample_limit,
    )
    bucket_shard_reviews, bucket_shard_created, bucket_shard_cached = run_requests(
        items=bucket_shard_payloads,
        request_builder=lambda payload: build_bucket_request_body(payload, args.model),
        request_dir=bucket_shard_request_dir,
        response_dir=bucket_shard_response_dir,
        args=args,
        api_key=api_key,
    )
    if not args.run_api:
        bucket_shard_reviews = load_completed_reviews(bucket_shard_response_dir)

    bucket_shard_rows = merge_bucket_reviews(bucket_shard_reviews.values()) if bucket_shard_reviews else []
    write_csv(
        bucket_shard_merged_path,
        [
            "canonical_term",
            "concept_bucket",
            "concept_type",
            "label_count",
            "source_terms",
            "confidence_levels",
            "decision_reasons",
        ],
        bucket_shard_rows,
    )

    final_bucket_payloads = build_bucket_final_payloads(
        bucket_shard_rows,
        sample_limit=args.bucket_sample_limit,
    )
    final_reviews, final_created, final_cached = run_requests(
        items=final_bucket_payloads,
        request_builder=lambda payload: build_bucket_request_body(payload, args.model),
        request_dir=final_request_dir,
        response_dir=final_response_dir,
        args=args,
        api_key=api_key,
    )
    if not args.run_api:
        final_reviews = load_completed_reviews(final_response_dir)

    final_rows = merge_bucket_reviews(final_reviews.values()) if final_reviews else []
    write_json(final_json_path, final_rows)
    write_csv(
        final_csv_path,
        [
            "canonical_term",
            "concept_bucket",
            "concept_type",
            "label_count",
            "source_terms",
            "confidence_levels",
            "decision_reasons",
        ],
        final_rows,
    )

    print(f"Pass1 labels staged: {len(label_payloads)}")
    print(f"Pass1 merged concepts: {len(pass1_merged)}")
    print(f"Pass2 labels staged: {len(pass2_items)}")
    print(f"Pass2 merged concepts: {len(pass2_merged)}")
    print(f"Bucket review shards staged: {len(bucket_shard_payloads)}")
    print(f"Bucket shard merged concepts: {len(bucket_shard_rows)}")
    print(f"Final bucket reviews staged: {len(final_bucket_payloads)}")
    print(f"Final merged concepts: {len(final_rows)}")
    if args.run_api:
        print(f"Pass1 created: {pass1_created} cached: {pass1_cached}")
        print(f"Pass2 created: {pass2_created} cached: {pass2_cached}")
        print(f"Bucket shard created: {bucket_shard_created} cached: {bucket_shard_cached}")
        print(f"Final created: {final_created} cached: {final_cached}")
    else:
        print("API execution skipped. Use --run-api to call the API.")
    print(f"Wrote: {pass1_merged_path}")
    print(f"Wrote: {pass2_merged_path}")
    print(f"Wrote: {bucket_shard_merged_path}")
    print(f"Wrote: {final_csv_path}")
    print(f"Wrote: {final_json_path}")


if __name__ == "__main__":
    main()
