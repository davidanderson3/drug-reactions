#!/usr/bin/env python3

import argparse
import csv
import re
from collections import defaultdict
from pathlib import Path

from _paths import repo_path
import build_dailymed_label_concepts_cache as label_cache
from build_dailymed_label_concepts_cache import build_label_display_name, load_reference_products


REFERENCE_PATH = Path(repo_path("data", "reference", "glp1_target_drugs.csv"))
CONCEPTS_PATH = Path(repo_path("outputs", "cache", "dailymed_label_concepts.csv"))
FULL_LABELS_PATH = Path(repo_path("outputs", "cache", "dailymed_full_label_sections.csv"))
DECISIONS_PATH = Path(repo_path("outputs", "reviews", "dailymed_glp1_canonical_concept_decisions.csv"))
BY_LABEL_PATH = Path(repo_path("outputs", "reviews", "drug_label_glp-1_reactions_indications.csv"))
BY_LABEL_CORE_PATH = Path(repo_path("outputs", "reviews", "drug_label_glp-1_reactions_indications_core.csv"))
CANONICAL_PATH = Path(repo_path("data", "reference", "dailymed_glp1_canonical_concepts.csv"))

MAPPING_FIELD_NAMES = [
    "target_vocab",
    "target_code",
    "mapping_status",
    "mapping_quality_rating",
    "mapping_basis",
    "mapping_source_term",
    "mapping_match_type",
    "resolver_string_codes",
    "resolver_string_strings",
    "resolver_cui_codes",
    "resolver_cui_strings",
    "resolver_pubmedbert_codes",
    "resolver_pubmedbert_strings",
    "resolver_preferred_codes",
    "resolver_preferred_strings",
    "resolver_mapping_confidence",
    "resolver_mapping_confidence_score",
    "resolver_mapping_confidence_basis",
]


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
    "Clinical pharmacology": "clinical_pharmacology",
}

PRODUCT_NAME_TERMS = {
    "Bydureon",
    "Byetta",
    "Injection",
    "Mounjaro",
    "Ozempic",
    "Rybelsus",
    "Saxenda",
    "Soliqua",
    "Tablet",
    "Trulicity",
    "Victoza",
    "Wegovy",
    "Xultophy",
    "Zepbound",
    "exenatide",
    "exenatide Injection",
    "liraglutide",
    "lixisenatide",
    "semaglutide",
}

DRUG_INTERACTION_KEEP = {
    "Insulin": "Insulin",
    "Sulfonylurea": "Sulfonylureas / insulin secretagogues",
    "warfarin": "Warfarin",
    "levothyroxine": "Levothyroxine",
}

DROP_DRUG_INTERACTION_EFFECTS = {
    "Aniridia type 1",
    "Blister of forearm with infection",
    "Caffeine use disorder",
    "Chronic rejection of renal transplant",
    "Clinical finding",
    "Clinical infection",
    "Constant squint",
    "Disorder of lipid metabolism",
    "Factor II deficiency",
    "Fear of being a burden to others",
    "Hyperplasia of pancreatic islet beta cell",
    "Increased heme-heme interaction",
    "Medium risk pregnancy",
    "Mood disorder",
    "Oral infection",
    "Tooth presence - finding",
    "Toxic effect of cresol",
    "Trial labor",
}

DROP_CLINICAL_PHARMACOLOGY = {
    "Clinical infection",
    "Glaucoma due to combination of mechanisms",
    "Passivity of volitional acts",
}

DROP_WARNINGS = {
    "Atelosteogenesis type 2",
    "Disorder due to and following breast reduction",
    "Trial labor",
}

DROP_SPECIAL_FINDINGS = set()

ADVERSE_NORMALIZATIONS = {
    "Allergic reaction": "Hypersensitivity reaction",
    "Anaphylactic reaction": "Anaphylaxis",
    "Hair loss": "Alopecia",
    "Gastroenteritis viral": "Viral gastroenteritis",
}

SPECIAL_FINDING_NORMALIZATIONS = {
    "Papillary thyroid cancer": "Papillary thyroid carcinoma",
}

USE_SPECIFIC_POP_NORMALIZATIONS = {
    "Abnormal liver function": "Hepatic impairment",
    "Disorder of lactation": "Lactation",
    "Locked pediatric trigger thumb": "Pediatric use",
    "Pregnancy": "Pregnancy",
    "Presentation of pregnancy": "Females and males of reproductive potential",
    "Renal impairment": "Renal impairment",
    "Senile dermatosis": "Geriatric use",
    "Type 2 diabetes mellitus": "Type 2 diabetes mellitus",
}

CONTRAINDICATION_NORMALIZATIONS = {
    "Anaphylactic shock": "Serious hypersensitivity to product or components",
    "Arthropathy associated with a hypersensitivity reaction": "Serious hypersensitivity to product or components",
    "Drug-induced lesion": "History of drug-induced immune-mediated thrombocytopenia from exenatide products",
    "Family history of medullary thyroid carcinoma": "Personal or family history of medullary thyroid carcinoma",
    "Multiple endocrine neoplasia type 2A": "Multiple endocrine neoplasia syndrome type 2",
    "Multiple endocrine neoplasia, type 2": "Multiple endocrine neoplasia syndrome type 2",
}

WARNING_NORMALIZATIONS = {
    "Mass of body structure": "Risk of thyroid C-cell tumors",
    "Neoplasm of thyroid gland": "Risk of thyroid C-cell tumors",
    "Risk of Thyroid C-Cell Tumors": "Risk of thyroid C-cell tumors",
    "Risk of Thyroid C-cell Tumors": "Risk of thyroid C-cell tumors",
    "Diabetic Retinopathy Complications": "Diabetic retinopathy complications",
    "Diabetic Retinopathy Complications in Patients with Type 2 Diabetes": "Diabetic retinopathy complications",
    "Diabetic Retinopathy Complications in Patients with Type 2 Diabetes Mellitus": "Diabetic retinopathy complications",
    "Diabetic Retinopathy Complications in Patients with a History of Diabetic Retinopathy": "Diabetic retinopathy complications",
    "Hypersensitivity": "Serious hypersensitivity reactions",
    "Hypersensitivity Reactions": "Serious hypersensitivity reactions",
    "Anaphylaxis and Serious Hypersensitivity Reactions": "Serious hypersensitivity reactions",
    "Allergic reaction": "Serious hypersensitivity reactions",
    "Injection site disorder": "Serious injection-site reactions",
    "Serious Injection-Site Reactions": "Serious injection-site reactions",
    "Fluid Retention and Congestive Heart Failure with Concomitant Use of a PPAR Gamma Agonist": "Fluid retention and heart failure with concomitant use of PPAR-gamma agonists",
    "Fluid Retention and Heart Failure with Concomitant Use of PPAR-gamma Agonists": "Fluid retention and heart failure with concomitant use of PPAR-gamma agonists",
    "Overdose Due to Medication Errors": "Overdose due to medication errors",
    "Overdose due to Medication Errors": "Overdose due to medication errors",
}

TITLE_BASED_SECTION8 = {
    "Pregnancy": "Pregnancy",
    "Lactation": "Lactation",
    "Pediatric Use": "Pediatric use",
    "Geriatric Use": "Geriatric use",
    "Renal Impairment": "Renal impairment",
    "Hepatic Impairment": "Hepatic impairment",
    "Females and Males of Reproductive Potential": "Females and males of reproductive potential",
    "Type 2 Diabetes Mellitus": "Type 2 diabetes mellitus",
}

TITLE_BASED_SECTION12 = {
    "Mechanism of Action": "Mechanism of action",
    "Pharmacodynamics": "Pharmacodynamics",
    "Pharmacokinetics": "Pharmacokinetics",
    "Immunogenicity": "Immunogenicity",
}

CANONICAL_MAPPING_ALIASES = {
    ("Common clinical-trial reactions", "Alopecia"): "Hair loss",
    ("Contraindications", "Multiple endocrine neoplasia syndrome type 2"): "Multiple endocrine neoplasia, type 2",
    ("Contraindications", "Personal or family history of medullary thyroid carcinoma"): "Family history of medullary thyroid carcinoma",
    ("Drug interaction effects", "Delayed gastric emptying affecting oral medication absorption"): "Delayed gastric emptying",
    ("Drug interaction effects", "Increased INR with warfarin"): "Deviation of international normalized ratio from target range",
    ("Drug interactions", "Levothyroxine"): "levothyroxine",
    ("Drug interactions", "Sulfonylureas / insulin secretagogues"): "Sulfonylurea",
    ("Drug interactions", "Warfarin"): "warfarin",
    ("Other clinical-trial reactions", "Alopecia"): "Hair loss",
    ("Other clinical-trial reactions", "Viral gastroenteritis"): "Gastroenteritis viral",
    ("Warnings and precautions", "Diabetic retinopathy complications"): "Diabetic Retinopathy Complications",
    (
        "Warnings and precautions",
        "Fluid retention and heart failure with concomitant use of PPAR-gamma agonists",
    ): "Fluid Retention and Congestive Heart Failure with Concomitant Use of a PPAR Gamma Agonist",
    ("Warnings and precautions", "Overdose due to medication errors"): "Overdose Due to Medication Errors",
    ("Warnings and precautions", "Serious hypersensitivity reactions"): "Hypersensitivity",
    ("Warnings and precautions", "Serious injection-site reactions"): "Injection site disorder",
}

EXPLICIT_CANONICAL_MAPPINGS = {
    ("Contraindications", "Episodes of hypoglycemia"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Episodes of hypoglycemia",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Contraindications", "History of drug-induced immune-mediated thrombocytopenia from exenatide products"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "History of drug-induced immune-mediated thrombocytopenia from exenatide products",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Contraindications", "Serious hypersensitivity to product or components"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Serious hypersensitivity to product or components",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    (
        "Drug interaction effects",
        "Hyperglycemia or hypoglycemia due to medications affecting glucose metabolism",
    ): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Hyperglycemia or hypoglycemia due to medications affecting glucose metabolism",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Drug interaction effects", "Increased levothyroxine exposure"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Increased levothyroxine exposure",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Drug interaction effects", "Increased risk of hypoglycemia with concomitant insulin or insulin secretagogues"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Increased risk of hypoglycemia with concomitant insulin or insulin secretagogues",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Drug interaction effects", "Reduced oral hormonal contraceptive exposure"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Reduced oral hormonal contraceptive exposure",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Drug interactions", "Medications that affect glucose metabolism"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Medications that affect glucose metabolism",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Drug interactions", "Oral hormonal contraceptives"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Oral hormonal contraceptives",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Drug interactions", "Oral medications"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Oral medications",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Use in specific populations", "Females and males of reproductive potential"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Females and males of reproductive potential",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Use in specific populations", "Geriatric use"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Geriatric use",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Use in specific populations", "Hepatic impairment"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Hepatic impairment",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Use in specific populations", "Lactation"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Lactation",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Use in specific populations", "Pediatric use"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Pediatric use",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Warnings and precautions", "Hyperglycemia or Hypoglycemia with Changes in Insulin Regimen"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Hyperglycemia or Hypoglycemia with Changes in Insulin Regimen",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Warnings and precautions", "Immunogenicity"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Immunogenicity",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Warnings and precautions", "Immunogenicity-Associated Decreased Glycemic Control"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Immunogenicity-Associated Decreased Glycemic Control",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
    ("Warnings and precautions", "Never share pen between patients"): {
        "target_vocab": "",
        "target_code": "",
        "mapping_basis": "explicit_canonical_unmapped",
        "mapping_source_term": "Never share pen between patients",
        "mapping_match_type": "",
        "resolver_preferred_codes": "",
        "resolver_preferred_strings": "",
        "resolver_mapping_confidence": "",
        "resolver_mapping_confidence_score": "",
        "resolver_mapping_confidence_basis": "",
    },
}


def normalize_text(value):
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def split_csv_values(value):
    return [item.strip() for item in (value or "").split("|") if item.strip()]


def first_csv_value(value):
    values = split_csv_values(value)
    return values[0] if values else ""


def load_csv(path):
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def clean_warning_term(term):
    term = (term or "").strip()
    if term.startswith("Severe Gastrointestinal Adverse Reactions"):
        return "Severe Gastrointestinal Adverse Reactions"
    if term.startswith("Never Share "):
        return "Never share pen between patients"
    return term


def empty_mapping_fields():
    return {field: "" for field in MAPPING_FIELD_NAMES}


def normalize_mapping_row(row):
    mapping = empty_mapping_fields()
    mapping.update(
        {
            "target_vocab": (row.get("target_vocab") or "").strip(),
            "target_code": (row.get("target_code") or "").strip(),
            "mapping_status": "mapped" if (row.get("target_code") or "").strip() else "unmapped",
            "mapping_quality_rating": (row.get("mapping_quality_rating") or row.get("resolver_mapping_confidence") or "").strip(),
            "mapping_basis": (row.get("mapping_basis") or "").strip(),
            "mapping_source_term": (row.get("mapping_source_term") or "").strip(),
            "mapping_match_type": (row.get("mapping_match_type") or "").strip(),
            "resolver_string_codes": (row.get("resolver_string_codes") or "").strip(),
            "resolver_string_strings": (row.get("resolver_string_strings") or "").strip(),
            "resolver_cui_codes": (row.get("resolver_cui_codes") or "").strip(),
            "resolver_cui_strings": (row.get("resolver_cui_strings") or "").strip(),
            "resolver_pubmedbert_codes": (row.get("resolver_pubmedbert_codes") or "").strip(),
            "resolver_pubmedbert_strings": (row.get("resolver_pubmedbert_strings") or "").strip(),
            "resolver_preferred_codes": (row.get("resolver_preferred_codes") or "").strip(),
            "resolver_preferred_strings": (row.get("resolver_preferred_strings") or "").strip(),
            "resolver_mapping_confidence": (row.get("resolver_mapping_confidence") or "").strip(),
            "resolver_mapping_confidence_score": (row.get("resolver_mapping_confidence_score") or "").strip(),
            "resolver_mapping_confidence_basis": (row.get("resolver_mapping_confidence_basis") or "").strip(),
        }
    )
    return mapping


def mapping_has_resolver_support(mapping):
    if not (mapping.get("target_code") or "").strip():
        return False
    if (mapping.get("target_vocab") or "").strip() != "SNOMEDCT_US":
        return True
    return any(
        split_csv_values(mapping.get(field))
        for field in ("resolver_string_codes", "resolver_cui_codes", "resolver_pubmedbert_codes")
    ) or (mapping.get("mapping_match_type") or "").strip() == "exact"

def build_exact_mapping_lookups(concept_rows):
    by_bucket_term = defaultdict(list)
    by_term = defaultdict(list)
    for row in concept_rows:
        code = (row.get("target_code") or "").strip()
        vocab = (row.get("target_vocab") or "").strip()
        if not code or not vocab:
            continue
        bucket_key = ((row.get("concept_bucket") or "").strip(), normalize_text(row.get("concept_term") or ""))
        term_key = normalize_text(row.get("concept_term") or "")
        mapping = normalize_mapping_row(
            {
                **row,
                "mapping_basis": "raw_exact_term",
                "mapping_source_term": row.get("concept_term") or "",
                "mapping_match_type": row.get("mapping_match_type") or "",
            }
        )
        if vocab == "SNOMEDCT_US" and not mapping_has_resolver_support(mapping):
            continue
        by_bucket_term[bucket_key].append(mapping)
        by_term[term_key].append(mapping)
    return {
        "by_bucket_term": {key: collapse_consistent_mappings(values) for key, values in by_bucket_term.items()},
        "by_term": {key: collapse_consistent_mappings(values) for key, values in by_term.items()},
    }


def collapse_consistent_mappings(mappings):
    unique_pairs = {(item["target_vocab"], item["target_code"]) for item in mappings}
    if len(unique_pairs) != 1:
        return None
    result = dict(mappings[0])
    result["mapping_status"] = "mapped"
    return result


def mapping_for_canonical(bucket, term, mapping_lookup):
    normalized_bucket = (bucket or "").strip()
    normalized_term = normalize_text(term)
    direct = mapping_lookup["by_bucket_term"].get((normalized_bucket, normalized_term))
    if direct:
        return direct

    cross_bucket = mapping_lookup["by_term"].get(normalized_term)
    if cross_bucket:
        result = dict(cross_bucket)
        result["mapping_basis"] = "raw_cross_bucket_term"
        result["mapping_source_term"] = term
        return result

    alias_term = CANONICAL_MAPPING_ALIASES.get((normalized_bucket, term))
    if alias_term:
        alias_mapping = (
            mapping_lookup["by_bucket_term"].get((normalized_bucket, normalize_text(alias_term)))
            or mapping_lookup["by_term"].get(normalize_text(alias_term))
        )
        if alias_mapping:
            result = dict(alias_mapping)
            result["mapping_basis"] = "raw_alias_term"
            result["mapping_source_term"] = alias_term
            return result

    explicit = EXPLICIT_CANONICAL_MAPPINGS.get((normalized_bucket, term))
    if explicit and not (explicit.get("target_code") or "").strip():
        return normalize_mapping_row(explicit)

    return normalize_mapping_row({})


def decide_raw_concept(bucket, term):
    term = (term or "").strip()
    if bucket not in BUCKET_TO_TYPE:
        return {
            "decision": "drop",
            "canonical_term": "",
            "canonical_bucket": "",
            "concept_type": "",
            "decision_reason": f"Drop unsupported section bucket from canonical GLP-1 label review: {bucket}.",
        }
    concept_type = BUCKET_TO_TYPE[bucket]

    if bucket == "Boxed warnings":
        return {
            "decision": "normalize",
            "canonical_term": "Risk of thyroid C-cell tumors",
            "canonical_bucket": bucket,
            "concept_type": concept_type,
            "decision_reason": "Normalize noisy boxed-warning mappings to the actual warning concept.",
        }

    if bucket == "Clinical pharmacology":
        if term in DROP_CLINICAL_PHARMACOLOGY:
            return {
                "decision": "drop",
                "canonical_term": "",
                "canonical_bucket": "",
                "concept_type": "",
                "decision_reason": "Drop ontology-noise mappings from section 12; rely on section-title concepts instead.",
            }
        return {
            "decision": "keep",
            "canonical_term": term,
            "canonical_bucket": bucket,
            "concept_type": concept_type,
            "decision_reason": "Keep clinically meaningful clinical-pharmacology concepts.",
        }

    if bucket == "Use in specific populations":
        canonical = USE_SPECIFIC_POP_NORMALIZATIONS.get(term)
        if canonical:
            return {
                "decision": "normalize" if canonical != term else "keep",
                "canonical_term": canonical,
                "canonical_bucket": bucket,
                "concept_type": concept_type,
                "decision_reason": "Normalize section-8 mappings to the actual population heading.",
            }
        return {
            "decision": "keep",
            "canonical_term": term,
            "canonical_bucket": bucket,
            "concept_type": concept_type,
            "decision_reason": "Keep clinically meaningful use-in-specific-populations concepts.",
        }

    if bucket == "Contraindications":
        canonical = CONTRAINDICATION_NORMALIZATIONS.get(term, term)
        return {
            "decision": "normalize" if canonical != term else "keep",
            "canonical_term": canonical,
            "canonical_bucket": bucket,
            "concept_type": concept_type,
            "decision_reason": "Normalize contraindication concepts to clinically accurate label-level concepts.",
        }

    if bucket == "Warnings and precautions":
        cleaned = clean_warning_term(term)
        if cleaned in DROP_WARNINGS:
            return {
                "decision": "drop",
                "canonical_term": "",
                "canonical_bucket": "",
                "concept_type": "",
                "decision_reason": "Drop implausible ontology noise from section 5.",
            }
        canonical = WARNING_NORMALIZATIONS.get(cleaned, cleaned)
        return {
            "decision": "normalize" if canonical != term else "keep",
            "canonical_term": canonical,
            "canonical_bucket": bucket,
            "concept_type": concept_type,
            "decision_reason": "Retain clinically meaningful warning concepts and normalize noisy variants.",
        }

    if bucket == "Drug interactions":
        if term in PRODUCT_NAME_TERMS:
            return {
                "decision": "drop",
                "canonical_term": "",
                "canonical_bucket": "",
                "concept_type": "",
                "decision_reason": "Drop product-name and dosage-form noise from section 7.",
            }
        if term in DRUG_INTERACTION_KEEP:
            return {
                "decision": "normalize" if DRUG_INTERACTION_KEEP[term] != term else "keep",
                "canonical_term": DRUG_INTERACTION_KEEP[term],
                "canonical_bucket": bucket,
                "concept_type": concept_type,
                "decision_reason": "Keep only clinically meaningful interacting drug/class entities.",
            }
        return {
            "decision": "drop",
            "canonical_term": "",
            "canonical_bucket": "",
            "concept_type": "",
            "decision_reason": "Drop low-value examples and tested co-medications; use higher-level interaction concepts instead.",
        }

    if bucket == "Drug interaction effects":
        if term in DROP_DRUG_INTERACTION_EFFECTS:
            return {
                "decision": "drop",
                "canonical_term": "",
                "canonical_bucket": "",
                "concept_type": "",
                "decision_reason": "Drop ontology garbage and spurious section-7 mappings.",
            }
        if term == "Delayed gastric emptying":
            canonical = "Delayed gastric emptying affecting oral medication absorption"
        elif term == "Deviation of international normalized ratio from target range":
            canonical = "Increased INR with warfarin"
        elif term in {"Hyperglycemia", "Hyperglycemic disorder"}:
            canonical = "Hyperglycemia or hypoglycemia due to medications affecting glucose metabolism"
        elif term == "Oral contraceptive overdose":
            canonical = "Reduced oral hormonal contraceptive exposure"
        else:
            return {
                "decision": "drop",
                "canonical_term": "",
                "canonical_bucket": "",
                "concept_type": "",
                "decision_reason": "Drop remaining low-confidence interaction-effect mappings that do not read as true label concepts.",
            }
        return {
            "decision": "normalize" if canonical != term else "keep",
            "canonical_term": canonical,
            "canonical_bucket": bucket,
            "concept_type": concept_type,
            "decision_reason": "Normalize section-7 effects to clinically meaningful interaction effects.",
        }

    if bucket == "Special safety findings":
        if term in DROP_SPECIAL_FINDINGS:
            return {
                "decision": "drop",
                "canonical_term": "",
                "canonical_bucket": "",
                "concept_type": "",
                "decision_reason": "Drop non-clinical safety noise.",
            }
        return {
            "decision": "keep",
            "canonical_term": term,
            "canonical_bucket": bucket,
            "concept_type": concept_type,
            "decision_reason": "Keep explicit special safety findings with the exact label wording.",
        }

    if bucket in {"Common clinical-trial reactions", "Other clinical-trial reactions", "Postmarketing reactions"}:
        return {
            "decision": "keep",
            "canonical_term": term,
            "canonical_bucket": bucket,
            "concept_type": concept_type,
            "decision_reason": "Keep clinically plausible adverse-reaction concepts with the exact label wording.",
        }

    if bucket == "Indication conditions":
        return {
            "decision": "keep",
            "canonical_term": term,
            "canonical_bucket": bucket,
            "concept_type": concept_type,
            "decision_reason": "Keep clinically meaningful indication concepts.",
        }

    raise AssertionError(f"Unhandled concept bucket: {bucket}")


def group_rows_by_label(rows):
    grouped = defaultdict(list)
    for row in rows:
        key = ((row.get("ingredient_id") or "").strip(), (row.get("set_id") or "").strip())
        grouped[key].append(row)
    return grouped


def build_decision_rows(concept_rows):
    grouped = defaultdict(list)
    for row in concept_rows:
        key = ((row.get("concept_bucket") or "").strip(), (row.get("concept_term") or "").strip())
        grouped[key].append(row)

    decision_rows = []
    for (bucket, term), rows in sorted(grouped.items(), key=lambda item: (item[0][0], item[0][1].lower())):
        decision = decide_raw_concept(bucket, term)
        decision_rows.append(
            {
                "raw_bucket": bucket,
                "raw_term": term,
                "raw_label_count": len({row.get("set_id") for row in rows}),
                "raw_row_count": len(rows),
                "decision": decision["decision"],
                "canonical_term": decision["canonical_term"],
                "canonical_bucket": decision["canonical_bucket"],
                "canonical_type": decision["concept_type"],
                "decision_reason": decision["decision_reason"],
            }
        )
    return decision_rows


def base_row(reference_entry, ingredient_id, ingredient_name, set_id, canonical_term, bucket, concept_type):
    return {
        "ingredient_id": ingredient_id,
        "ingredient_name": ingredient_name,
        "set_id": set_id,
        "label_display_name": build_label_display_name(reference_entry, reference_entry.get("title") or ""),
        "label_title": reference_entry.get("title") or "",
        "product_rxcuis": "|".join(sorted(reference_entry.get("product_rxcuis") or ())),
        "canonical_term": canonical_term,
        "concept_bucket": bucket,
        "concept_type": concept_type,
        "interaction_heading": "",
    }


def canonical_rows_from_current_concepts(reference_products, concept_rows):
    rows = []
    for row in concept_rows:
        bucket = (row.get("concept_bucket") or "").strip()
        term = (row.get("concept_term") or "").strip()
        decision = decide_raw_concept(bucket, term)
        if decision["decision"] == "drop":
            continue

        ingredient_id = (row.get("ingredient_id") or "").strip()
        ingredient_name = (row.get("ingredient_name") or "").strip()
        set_id = (row.get("set_id") or "").strip()
        reference_entry = reference_products.get((ingredient_id, set_id), {})
        record = base_row(
            reference_entry,
            ingredient_id,
            ingredient_name,
            set_id,
            decision["canonical_term"],
            decision["canonical_bucket"],
            decision["concept_type"],
        )
        record.update(
            {
                "source_kind": "current_concept",
                "source_term": term,
                "source_bucket": bucket,
                "supporting_section_numbers": row.get("section_number") or "",
                "interaction_heading": (row.get("source_subsection_title") or "").strip(),
                "decision_reason": decision["decision_reason"],
            }
        )
        rows.append(record)
    return rows


def section_title_additions(reference_products, full_label_rows):
    rows = []
    for row in full_label_rows:
        ingredient_id = (row.get("ingredient_id") or "").strip()
        ingredient_name = (row.get("ingredient_name") or "").strip()
        set_id = (row.get("set_id") or "").strip()
        reference_entry = reference_products.get((ingredient_id, set_id), {})
        title = (row.get("subsection_title") or row.get("section_title") or "").strip()
        section_number = (row.get("section_number") or "").strip()
        if not section_number and "risk of thyroid c cell tumors" in normalize_text(title):
            section_number = "1"
        normalized_title = normalize_text(title)

        if section_number == "1" and "risk of thyroid c cell tumors" in normalized_title:
            record = base_row(
                reference_entry,
                ingredient_id,
                ingredient_name,
                set_id,
                "Risk of thyroid C-cell tumors",
                "Boxed warnings",
                "boxed_warning",
            )
            record.update(
                {
                    "source_kind": "section_title",
                    "source_term": title,
                    "source_bucket": "Boxed warnings",
                    "supporting_section_numbers": "1",
                    "decision_reason": "Use explicit boxed-warning heading as canonical warning concept.",
                }
            )
            rows.append(record)

        if section_number == "5":
            if title:
                canonical = WARNING_NORMALIZATIONS.get(clean_warning_term(title), clean_warning_term(title))
                if canonical not in DROP_WARNINGS and canonical not in {"Warnings and Precautions"}:
                    record = base_row(
                        reference_entry,
                        ingredient_id,
                        ingredient_name,
                        set_id,
                        canonical,
                        "Warnings and precautions",
                        "warning_precaution",
                    )
                    record.update(
                        {
                            "source_kind": "section_title",
                            "source_term": title,
                            "source_bucket": "Warnings and precautions",
                            "supporting_section_numbers": "5",
                            "decision_reason": "Use explicit section-5 subsection headings as canonical warning concepts.",
                        }
                    )
                    rows.append(record)

        if section_number == "7":
            if "concomitant use with" in normalized_title and "insulin" in normalized_title:
                for canonical_term in ("Insulin", "Sulfonylureas / insulin secretagogues"):
                    record = base_row(
                        reference_entry,
                        ingredient_id,
                        ingredient_name,
                        set_id,
                        canonical_term,
                        "Drug interactions",
                        "drug_interaction",
                    )
                    record.update(
                        {
                            "source_kind": "section_title",
                            "source_term": title,
                            "source_bucket": "Drug interactions",
                            "supporting_section_numbers": "7",
                            "interaction_heading": title,
                            "decision_reason": "Use interaction subsection heading to retain the interacting drug class.",
                        }
                    )
                    rows.append(record)
                effect_record = base_row(
                    reference_entry,
                    ingredient_id,
                    ingredient_name,
                    set_id,
                    "Increased risk of hypoglycemia with concomitant insulin or insulin secretagogues",
                    "Drug interaction effects",
                    "drug_interaction_effect",
                )
                effect_record.update(
                    {
                        "source_kind": "section_title",
                        "source_term": title,
                        "source_bucket": "Drug interaction effects",
                        "supporting_section_numbers": "7",
                        "interaction_heading": title,
                        "decision_reason": "Use interaction subsection heading to retain the clinically relevant effect.",
                    }
                )
                rows.append(effect_record)

            if normalized_title in {
                "oral medications",
                "other oral drugs",
                "effects of delayed gastric emptying on oral medications",
            }:
                for canonical_term, bucket, concept_type in (
                    ("Oral medications", "Drug interactions", "drug_interaction"),
                    (
                        "Delayed gastric emptying affecting oral medication absorption",
                        "Drug interaction effects",
                        "drug_interaction_effect",
                    ),
                ):
                    record = base_row(
                        reference_entry,
                        ingredient_id,
                        ingredient_name,
                        set_id,
                        canonical_term,
                        bucket,
                        concept_type,
                    )
                    record.update(
                        {
                            "source_kind": "section_title",
                            "source_term": title,
                            "source_bucket": bucket,
                            "supporting_section_numbers": "7",
                            "interaction_heading": title,
                            "decision_reason": "Use interaction subsection heading for the oral-medication interaction concept.",
                        }
                    )
                    rows.append(record)

            if "glucose metabolism" in normalized_title:
                for canonical_term, bucket, concept_type in (
                    ("Medications that affect glucose metabolism", "Drug interactions", "drug_interaction"),
                    (
                        "Hyperglycemia or hypoglycemia due to medications affecting glucose metabolism",
                        "Drug interaction effects",
                        "drug_interaction_effect",
                    ),
                ):
                    record = base_row(
                        reference_entry,
                        ingredient_id,
                        ingredient_name,
                        set_id,
                        canonical_term,
                        bucket,
                        concept_type,
                    )
                    record.update(
                        {
                            "source_kind": "section_title",
                            "source_term": title,
                            "source_bucket": bucket,
                            "supporting_section_numbers": "7",
                            "interaction_heading": title,
                            "decision_reason": "Use explicit section-7 heading for glucose-metabolism interaction concepts.",
                        }
                    )
                    rows.append(record)

        if section_number == "8" and title in TITLE_BASED_SECTION8:
            canonical = TITLE_BASED_SECTION8[title]
            record = base_row(
                reference_entry,
                ingredient_id,
                ingredient_name,
                set_id,
                canonical,
                "Use in specific populations",
                "use_in_specific_populations",
            )
            record.update(
                {
                    "source_kind": "section_title",
                    "source_term": title,
                    "source_bucket": "Use in specific populations",
                    "supporting_section_numbers": "8",
                    "decision_reason": "Use explicit section-8 subsection headings as canonical population concepts.",
                }
            )
            rows.append(record)

        if section_number == "12" and title in TITLE_BASED_SECTION12:
            canonical = TITLE_BASED_SECTION12[title]
            record = base_row(
                reference_entry,
                ingredient_id,
                ingredient_name,
                set_id,
                canonical,
                "Clinical pharmacology",
                "clinical_pharmacology",
            )
            record.update(
                {
                    "source_kind": "section_title",
                    "source_term": title,
                    "source_bucket": "Clinical pharmacology",
                    "supporting_section_numbers": "12",
                    "decision_reason": "Use explicit section-12 subsection headings instead of noisy ontology mappings.",
                }
            )
            rows.append(record)
    return rows


def manual_label_additions(reference_products):
    rows = []
    manual = [
        {
            "matcher": "XULTOPHY 100/3.6",
            "canonical_term": "Episodes of hypoglycemia",
            "bucket": "Contraindications",
            "concept_type": "contraindication",
            "reason": "Label contraindications include episodes of hypoglycemia for the insulin-containing combination product.",
        },
        {
            "matcher": "SOLIQUA 100/33",
            "canonical_term": "Episodes of hypoglycemia",
            "bucket": "Contraindications",
            "concept_type": "contraindication",
            "reason": "Label contraindications include episodes of hypoglycemia for the insulin-containing combination product.",
        },
        {
            "matcher": "MOUNJARO",
            "canonical_term": "Oral hormonal contraceptives",
            "bucket": "Drug interactions",
            "concept_type": "drug_interaction",
            "reason": "Tirzepatide labels explicitly call out oral hormonal contraceptives in section 7.",
        },
        {
            "matcher": "MOUNJARO",
            "canonical_term": "Reduced oral hormonal contraceptive exposure",
            "bucket": "Drug interaction effects",
            "concept_type": "drug_interaction_effect",
            "reason": "Tirzepatide labels explicitly describe reduced oral contraceptive exposure from delayed gastric emptying.",
        },
        {
            "matcher": "ZEPBOUND",
            "canonical_term": "Oral hormonal contraceptives",
            "bucket": "Drug interactions",
            "concept_type": "drug_interaction",
            "reason": "Tirzepatide labels explicitly call out oral hormonal contraceptives in section 7.",
        },
        {
            "matcher": "ZEPBOUND",
            "canonical_term": "Reduced oral hormonal contraceptive exposure",
            "bucket": "Drug interaction effects",
            "concept_type": "drug_interaction_effect",
            "reason": "Tirzepatide labels explicitly describe reduced oral contraceptive exposure from delayed gastric emptying.",
        },
        {
            "matcher": "RYBELSUS",
            "canonical_term": "Levothyroxine",
            "bucket": "Drug interactions",
            "concept_type": "drug_interaction",
            "reason": "Semaglutide tablet labels explicitly call out levothyroxine in section 7.",
        },
        {
            "matcher": "RYBELSUS",
            "canonical_term": "Increased levothyroxine exposure",
            "bucket": "Drug interaction effects",
            "concept_type": "drug_interaction_effect",
            "reason": "Semaglutide tablet labels explicitly describe increased levothyroxine exposure.",
        },
        {
            "matcher": "OZEMPIC tablets",
            "canonical_term": "Levothyroxine",
            "bucket": "Drug interactions",
            "concept_type": "drug_interaction",
            "reason": "Combined oral semaglutide tablet label explicitly calls out levothyroxine in section 7.",
        },
        {
            "matcher": "OZEMPIC tablets",
            "canonical_term": "Increased levothyroxine exposure",
            "bucket": "Drug interaction effects",
            "concept_type": "drug_interaction_effect",
            "reason": "Combined oral semaglutide tablet label explicitly describes increased levothyroxine exposure.",
        },
    ]

    for (ingredient_id, set_id), reference_entry in reference_products.items():
        label_display_name = build_label_display_name(reference_entry, reference_entry.get("title") or "")
        label_title = reference_entry.get("title") or ""
        for item in manual:
            if item["matcher"] not in label_display_name and item["matcher"] not in label_title:
                continue
            record = base_row(
                reference_entry,
                ingredient_id,
                reference_entry.get("ingredient_name") or "",
                set_id,
                item["canonical_term"],
                item["bucket"],
                item["concept_type"],
            )
            record.update(
                {
                    "source_kind": "manual_addition",
                    "source_term": item["matcher"],
                    "source_bucket": item["bucket"],
                    "supporting_section_numbers": "4" if item["bucket"] == "Contraindications" else "7",
                    "interaction_heading": item["matcher"] if item["bucket"] in {"Drug interactions", "Drug interaction effects"} else "",
                    "decision_reason": item["reason"],
                }
            )
            rows.append(record)
    return rows


def dedupe_by_label(rows):
    deduped = []
    seen = {}
    for row in rows:
        key = (
            row["ingredient_id"],
            row["set_id"],
            row["canonical_term"],
            row["concept_bucket"],
            row["concept_type"],
        )
        if key not in seen:
            clone = dict(row)
            clone["source_terms"] = {row["source_term"]} if row["source_term"] else set()
            clone["source_kinds"] = {row["source_kind"]}
            clone["supporting_sections"] = {row["supporting_section_numbers"]} if row["supporting_section_numbers"] else set()
            clone["interaction_headings"] = {row["interaction_heading"]} if row.get("interaction_heading") else set()
            seen[key] = clone
            deduped.append(clone)
            continue
        existing = seen[key]
        if row["source_term"]:
            existing["source_terms"].add(row["source_term"])
        existing["source_kinds"].add(row["source_kind"])
        if row["supporting_section_numbers"]:
            existing["supporting_sections"].add(row["supporting_section_numbers"])
        if row.get("interaction_heading"):
            existing["interaction_headings"].add(row["interaction_heading"])
    output = []
    for row in deduped:
        flattened = {
            "ingredient_id": row["ingredient_id"],
            "ingredient_name": row["ingredient_name"],
            "set_id": row["set_id"],
            "label_display_name": row["label_display_name"],
            "label_title": row["label_title"],
            "product_rxcuis": row.get("product_rxcuis") or "",
            "canonical_term": row["canonical_term"],
            "concept_bucket": row["concept_bucket"],
            "concept_type": row["concept_type"],
            "source_kinds": " | ".join(sorted(row["source_kinds"])),
            "source_terms": " | ".join(sorted(row["source_terms"])),
            "supporting_sections": " | ".join(sorted(row["supporting_sections"])),
            "interaction_headings": " | ".join(sorted(row["interaction_headings"])),
            "decision_reason": row["decision_reason"],
            **empty_mapping_fields(),
        }
        output.append(flattened)
    return sorted(
        output,
        key=lambda row: (
            row["ingredient_name"].lower(),
            row["label_display_name"].lower(),
            row["concept_bucket"],
            row["canonical_term"].lower(),
        ),
    )


def aggregate_canonical_rows(by_label_rows):
    grouped = {}
    for row in by_label_rows:
        key = (row["canonical_term"], row["concept_bucket"], row["concept_type"])
        record = grouped.setdefault(
            key,
            {
                "canonical_term": row["canonical_term"],
                "concept_bucket": row["concept_bucket"],
                "concept_type": row["concept_type"],
                "label_display_names": set(),
                "set_ids": set(),
                "ingredient_names": set(),
                "source_terms": set(),
                "source_kinds": set(),
                "supporting_sections": set(),
                "interaction_headings": set(),
                "mapping": normalize_mapping_row(row),
            },
        )
        record["label_display_names"].add(row["label_display_name"])
        record["set_ids"].add(row["set_id"])
        record["ingredient_names"].add(row["ingredient_name"])
        for field in ("source_terms", "source_kinds", "supporting_sections", "interaction_headings"):
            for value in filter(None, row[field].split(" | ")):
                record[field].add(value)

    rows = []
    for record in grouped.values():
        rows.append(
            {
                "canonical_term": record["canonical_term"],
                "concept_bucket": record["concept_bucket"],
                "concept_type": record["concept_type"],
                "label_count": len(record["set_ids"]),
                "ingredient_names": " | ".join(sorted(record["ingredient_names"])),
                "set_ids": " | ".join(sorted(record["set_ids"])),
                "label_display_names": " | ".join(sorted(record["label_display_names"])),
                "source_terms": " | ".join(sorted(record["source_terms"])),
                "source_kinds": " | ".join(sorted(record["source_kinds"])),
                "supporting_sections": " | ".join(sorted(record["supporting_sections"])),
                "interaction_headings": " | ".join(sorted(record["interaction_headings"])),
                **record["mapping"],
            }
        )
    return sorted(rows, key=lambda row: (row["concept_bucket"], row["canonical_term"].lower()))


def apply_canonical_mappings(by_label_rows, concept_rows):
    mapping_lookup = build_exact_mapping_lookups(concept_rows)
    mapped_rows = []
    for row in by_label_rows:
        mapping = mapping_for_canonical(row["concept_bucket"], row["canonical_term"], mapping_lookup)
        mapped_rows.append({**row, **mapping})
    return mapped_rows


def write_csv(path, fieldnames, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def by_label_output_rows(rows):
    output = []
    for row in rows:
        if row.get("concept_type") not in {"indication", "adverse_reaction", "boxed_warning"}:
            continue
        record = dict(row)
        record["extracted_term"] = record.pop("canonical_term", "")
        record["mapping_quality_rating"] = (
            record.get("mapping_quality_rating") or record.get("resolver_mapping_confidence") or ""
        )
        record["snomed_name"] = (
            first_csv_value(record.get("resolver_preferred_strings"))
            if (record.get("target_vocab") or "").strip() == "SNOMEDCT_US"
            else ""
        )
        output.append(record)
    return output


def select_columns(rows, fieldnames):
    output = []
    for row in rows:
        output.append({field: row.get(field, "") for field in fieldnames})
    return output


def parse_args():
    parser = argparse.ArgumentParser(
        description="Build reviewed canonical DailyMed GLP-1 concepts from raw label-concept rows."
    )
    parser.add_argument("--reference", type=Path, default=REFERENCE_PATH)
    parser.add_argument("--concepts", type=Path, default=CONCEPTS_PATH)
    parser.add_argument("--full-labels", type=Path, default=FULL_LABELS_PATH)
    parser.add_argument("--decisions-out", type=Path, default=DECISIONS_PATH)
    parser.add_argument("--by-label-out", type=Path, default=BY_LABEL_PATH)
    parser.add_argument("--by-label-core-out", type=Path, default=BY_LABEL_CORE_PATH)
    parser.add_argument("--canonical-out", type=Path, default=CANONICAL_PATH)
    return parser.parse_args()


def main():
    args = parse_args()
    reference_products = load_reference_products(args.reference)
    concept_rows = load_csv(args.concepts)
    full_label_rows = load_csv(args.full_labels)

    decision_rows = build_decision_rows(concept_rows)
    current_rows = canonical_rows_from_current_concepts(reference_products, concept_rows)
    title_rows = section_title_additions(reference_products, full_label_rows)
    manual_rows = manual_label_additions(reference_products)

    by_label_rows = dedupe_by_label(current_rows + title_rows + manual_rows)
    by_label_rows = apply_canonical_mappings(by_label_rows, concept_rows)
    canonical_rows = aggregate_canonical_rows(by_label_rows)

    write_csv(
        args.decisions_out,
        [
            "raw_bucket",
            "raw_term",
            "raw_label_count",
            "raw_row_count",
            "decision",
            "canonical_term",
            "canonical_bucket",
            "canonical_type",
            "decision_reason",
        ],
        decision_rows,
    )
    by_label_output = by_label_output_rows(by_label_rows)
    by_label_core_fields = [
        "ingredient_id",
        "ingredient_name",
        "set_id",
        "label_display_name",
        "label_title",
        "product_rxcuis",
        "extracted_term",
        "concept_bucket",
        "concept_type",
        "target_vocab",
        "target_code",
        "snomed_name",
        "mapping_status",
        "mapping_quality_rating",
    ]
    write_csv(
        args.by_label_out,
        [
            "ingredient_id",
            "ingredient_name",
            "set_id",
            "label_display_name",
            "label_title",
            "product_rxcuis",
            "extracted_term",
            "concept_bucket",
            "concept_type",
            "source_kinds",
            "source_terms",
            "supporting_sections",
            "interaction_headings",
            "decision_reason",
            *MAPPING_FIELD_NAMES,
            "snomed_name",
        ],
        by_label_output,
    )
    write_csv(
        args.by_label_core_out,
        by_label_core_fields,
        select_columns(by_label_output, by_label_core_fields),
    )
    write_csv(
        args.canonical_out,
        [
            "canonical_term",
            "concept_bucket",
            "concept_type",
            "label_count",
            "ingredient_names",
            "set_ids",
            "label_display_names",
            "source_terms",
            "source_kinds",
            "supporting_sections",
            "interaction_headings",
            *MAPPING_FIELD_NAMES,
        ],
        canonical_rows,
    )

    print(f"Decision rows: {len(decision_rows)}")
    print(f"Canonical per-label rows: {len(by_label_rows)}")
    print(f"Canonical unique concepts: {len(canonical_rows)}")
    print(f"Wrote: {args.decisions_out}")
    print(f"Wrote: {args.by_label_out}")
    print(f"Wrote: {args.by_label_core_out}")
    print(f"Wrote: {args.canonical_out}")


if __name__ == "__main__":
    main()
