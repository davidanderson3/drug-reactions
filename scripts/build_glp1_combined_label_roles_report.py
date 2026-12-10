#!/usr/bin/env python3

import importlib.util
from collections import defaultdict
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
BASE_SCRIPT = REPO_ROOT / "scripts/build_glp1_dailymed_vs_triple_label_side_by_side.py"
OUT_PATH = REPO_ROOT / "outputs/reports/glp1_combined_label_roles_report.html"

spec = importlib.util.spec_from_file_location("side_by_side", BASE_SCRIPT)
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)


ROLE_PRIORITY = {
    "Primary risk": 0,
    "Clinical consequence": 1,
    "Evidence basis": 2,
    "Uncertainty qualifier": 3,
    "Affected/high-risk population": 3,
    "Contraindication": 4,
    "Risk modifier": 5,
    "Monitoring": 6,
    "Required action": 7,
    "Patient warning signs": 8,
    "Primary indicated condition": 20,
    "Therapeutic objective": 21,
    "Eligible population": 22,
    "Risk-defined population": 23,
    "Disease severity/subtype": 24,
    "Clinical endpoint": 25,
    "Required context of use": 26,
    "Limitation of use": 27,
    "Serious cross-reference": 40,
    "Common clinical-trial reaction": 41,
    "Other clinical-trial reaction": 42,
    "Postmarketing reaction": 43,
    "Special safety finding": 44,
    "Grouped reaction term": 45,
    "Included lower-level terms": 46,
    "Frequency qualifier": 47,
    "Severity qualifier": 48,
    "Population/study context": 49,
    "Causality qualifier": 50,
    "Section 6 extracted mention": 51,
}


def role_sort_key(role):
    return (ROLE_PRIORITY.get(role, 999), role)


def evidence_text(row):
    evidence = row.get("evidence") or {}
    return base.norm_text(" ".join([evidence.get("section", ""), evidence.get("text", "")]))


def is_serious_cross_reference(row):
    if row.get("concept_type") != "adverse_reaction":
        return False
    text = evidence_text(row)
    return (
        "the following serious" in text
        or "serious adverse reactions are described" in text
        or ("see warnings and precautions" in text and "section 6 adverse reactions" in text)
    )


def has_any(text, tokens):
    return any(token in text for token in tokens)


def row_roles(row):
    concept_type = row["concept_type"]
    key = row["alignment_key"]
    term_text = base.norm_text(" ".join([row.get("term", ""), row.get("mapped_name", "")]))
    text = evidence_text(row)
    roles = set()

    if concept_type == "boxed_warning":
        if key == "risk of thyroid c-cell tumors":
            roles.update(["Primary risk", "Clinical consequence"])
        if key == "animal-study tumor detail" or (key == "risk of thyroid c-cell tumors" and has_any(text, ["rats", "animal", "lifetime exposure", "adenomas", "carcinomas"])):
            roles.add("Evidence basis")
        if key == "men2 contraindication context" or has_any(text, ["contraindicated", "personal or family history", "men 2"]):
            roles.update(["Affected/high-risk population", "Contraindication"])
        if key == "calcitonin monitoring mention" or has_any(text, ["monitoring", "calcitonin", "ultrasound"]):
            roles.add("Monitoring")
        if key == "symptoms/signs mentioned in warning" or has_any(text, ["symptoms", "dysphagia", "dyspnea", "hoarseness", "neck mass"]):
            roles.add("Patient warning signs")
        if key == "product/drug name mention":
            roles.add("Drug mention in warning narrative")
        if has_any(text, ["unknown", "uncertain"]):
            roles.add("Uncertainty qualifier")
        return roles or {"Boxed-warning component"}

    if concept_type == "indication":
        if has_any(key, ["diabetes", "obesity", "overweight", "kidney disease", "sleep apnea", "nash", "mash", "fibrosis"]):
            roles.add("Primary indicated condition")
        if has_any(key, ["cardiovascular risk", "weight management"]) or has_any(text, ["improve glycemic control", "reduce the risk", "weight management"]):
            roles.add("Therapeutic objective")
        if has_any(text, ["adults", "pediatric", "patients 10 years", "12 years", "older"]):
            roles.add("Eligible population")
        if has_any(key, ["overweight with", "cardiovascular risk"]) or has_any(text, ["risk factors", "established cardiovascular disease", "weight related"]):
            roles.add("Risk-defined population")
        if has_any(key, ["nash", "mash", "fibrosis", "sleep apnea"]) or has_any(text, ["noncirrhotic", "moderate to severe", "fibrosis"]):
            roles.add("Disease severity/subtype")
        if has_any(key, ["myocardial infarction", "stroke", "cardiovascular death", "mace"]) or has_any(text, ["cardiovascular death", "myocardial infarction", "stroke", "kidney failure"]):
            roles.add("Clinical endpoint")
        if has_any(text, ["adjunct to diet", "diet and exercise", "reduced calorie diet", "increased physical activity"]):
            roles.add("Required context of use")
        if has_any(text, ["limitations of use", "not indicated", "not recommended", "should not be used"]):
            roles.add("Limitation of use")
        return roles or {"Indication component"}

    if concept_type == "contraindication":
        if has_any(key, ["hypersensitivity", "anaphyl", "angioedema"]):
            roles.add("Hypersensitivity contraindication")
        if has_any(key, ["medullary thyroid", "men2", "multiple endocrine"]):
            roles.add("Risk-history contraindication")
        if has_any(key, ["hypoglycemia", "thrombocytopenia"]):
            roles.add("Prior-event contraindication")
        if key == "product/drug name mention":
            roles.add("Drug mention in contraindication narrative")
        return roles or {"Contraindication component"}

    if concept_type == "warning_precaution":
        if has_any(key, ["thyroid", "pancreatitis", "gallbladder", "kidney", "retinopathy", "hypoglycemia", "hypokalemia", "heart failure", "gastrointestinal", "aspiration"]):
            roles.add("Safety risk")
        if has_any(key, ["hypersensitivity", "anaphyl", "angioedema"]):
            roles.add("Hypersensitivity warning")
        if has_any(key, ["symptom", "abdominal pain", "vomiting", "dehydration", "diarrhea"]):
            roles.add("Patient symptom/context")
        if has_any(key, ["concomitant", "insulin", "ppar", "drug class"]):
            roles.add("Risk modifier")
        if has_any(key, ["discontinue", "overdose"]):
            roles.add("Required action")
        if has_any(key, ["lab", "calcitonin", "monitoring"]):
            roles.add("Monitoring")
        if key == "product/drug name mention":
            roles.add("Drug mention in warning narrative")
        return roles or {"Warning/precaution component"}

    if concept_type == "adverse_reaction":
        bucket = row.get("bucket") or ""
        if is_serious_cross_reference(row):
            roles.add("Serious cross-reference")
        if bucket == "Common clinical-trial reactions":
            roles.add("Common clinical-trial reaction")
        if bucket == "Other clinical-trial reactions":
            roles.add("Other clinical-trial reaction")
        if bucket == "Postmarketing reactions" or has_any(text, ["post approval", "postmarketing", "reported voluntarily"]):
            roles.add("Postmarketing reaction")
        if bucket == "Special safety findings":
            roles.add("Special safety finding")
        if row["source"] == "Chandra" and not roles:
            roles.add("Section 6 extracted mention")
        if has_any(term_text, ["reactions", "adverse reactions"]) or key in {
            "gastrointestinal adverse reactions",
            "gallbladder disease / cholelithiasis / cholecystitis",
            "injection site reaction",
        }:
            roles.add("Grouped reaction term")
        if has_any(text, ["includes", "including", "such as"]):
            roles.add("Included lower-level terms")
        if has_any(text, ["%", "occurred", "reported in", "more frequently", "more common", "incidence", "frequency"]):
            roles.add("Frequency qualifier")
        if has_any(text, ["serious", "severe", "fatal", "death", "hospitalization", "hemodialysis"]):
            roles.add("Severity qualifier")
        if has_any(text, ["adult", "pediatric", "trial", "study", "patients with"]):
            roles.add("Population/study context")
        if has_any(text, ["reported voluntarily", "uncertain size", "causal relationship", "cannot be reliably estimated"]):
            roles.add("Causality qualifier")
        return roles or {"Adverse-reaction component"}

    return {"Label component"}


def source_class(sources):
    if sources == {"David", "Chandra"}:
        return "both"
    if sources == {"David"}:
        return "david"
    return "chandra"


def concept_display_name(rows, key):
    david_terms = [row["term"] for row in rows if row["source"] == "David"]
    if david_terms:
        return sorted(set(david_terms), key=lambda value: (len(value), value.lower()))[0]
    return base.display_key(key)


def unique_terms(rows, source):
    return base.unique(row["term"] for row in rows if row["source"] == source)


def code_entries(rows, source=None):
    entries = {}
    seen = set()
    for row in rows:
        if source and row["source"] != source:
            continue
        vocab = row.get("target_vocab") or ""
        code = row.get("target_code") or ""
        if not code:
            continue
        key = (vocab, code)
        name = row.get("mapped_name") or row.get("term") or ""
        if key not in entries or (name and not entries[key]):
            entries[key] = name
        seen.add(key)
    return [(vocab, code, entries[(vocab, code)]) for vocab, code in sorted(seen)]


def render_codes(rows):
    blocks = []
    for source in ("David", "Chandra"):
        source_rows = [row for row in rows if row["source"] == source]
        if not source_rows:
            continue
        entries = code_entries(rows, source=source)
        source_lines = [f'<div class="code-source"><span class="source-pill {source.lower()}">{source}</span>']
        if entries:
            for vocab, code, name in entries:
                source_lines.append(
                    '<span class="code-line">'
                    + base.code_link(vocab, code)
                    + (f' <span class="mapped">{base.escape(name)}</span>' if name else "")
                    + "</span>"
                )
        else:
            source_lines.append('<span class="muted">No code</span>')
        source_lines.append("</div>")
        blocks.append("".join(source_lines))
    if not blocks:
        return '<span class="muted">No code</span>'
    return "".join(blocks)


def evidence_snippets(rows, max_snippets=6):
    snippets = []
    seen = set()
    for row in rows:
        evidence = row.get("evidence") or {}
        if not evidence:
            continue
        key = (evidence.get("section", ""), evidence.get("text", ""), row.get("source", ""))
        if key in seen:
            continue
        seen.add(key)
        snippets.append(
            {
                "source": row["source"],
                "section": evidence.get("section", ""),
                "text": evidence.get("text", ""),
                "roles": sorted(row_roles(row), key=role_sort_key),
            }
        )
    snippets.sort(key=lambda item: (item["source"] != "David", item["section"], item["text"]))
    return snippets[:max_snippets], max(0, len(snippets) - max_snippets)


def render_role_tags(roles):
    return "".join(f'<span class="role">{base.escape(role)}</span>' for role in sorted(roles, key=role_sort_key))


def render_source_terms(rows):
    david = unique_terms(rows, "David")
    chandra = unique_terms(rows, "Chandra")
    parts = []
    if david:
        parts.append(f'<div><span class="source-pill david">David</span> {base.escape("; ".join(david))}</div>')
    if chandra:
        parts.append(f'<div><span class="source-pill chandra">Chandra</span> {base.escape("; ".join(chandra))}</div>')
    return "".join(parts)


def render_evidence(rows):
    snippets, hidden = evidence_snippets(rows)
    if not snippets:
        return '<span class="muted">No snippet recovered</span>'
    out = []
    for item in snippets:
        out.append(
            '<div class="snippet">'
            f'<div><span class="source-pill {item["source"].lower()}">{base.escape(item["source"])}</span> '
            f'<span class="snippet-section">{base.escape(item["section"])}</span></div>'
            f'<div class="snippet-roles">{render_role_tags(item["roles"])}</div>'
            f'<p>{base.escape(item["text"])}</p>'
            "</div>"
        )
    if hidden:
        out.append(f'<div class="muted">+ {hidden} additional snippets not shown</div>')
    return "".join(out)


def render_product_rxcuis(values):
    links = []
    for code in sorted(values, key=lambda value: (len(value), value)):
        href = base.RXNAV_URL.format(code=code)
        links.append(f'<a href="{base.escape(href)}" target="_blank" rel="noopener"><code>{base.escape(code)}</code></a>')
    return ", ".join(links)


def label_meta(set_id, label):
    set_href = base.DAILYMED_URL.format(set_id=set_id)
    display = " / ".join(sorted(label.get("drugs") or [])) or label.get("title", "")
    return (
        '<div class="meta">'
        f'<span><strong>SetID</strong> <a href="{base.escape(set_href)}" target="_blank" rel="noopener"><code>{base.escape(set_id)}</code></a></span>'
        f'<span><strong>Drug aliases</strong> {base.escape(display)}</span>'
        f'<span><strong>Product RXCUIs</strong> {render_product_rxcuis(label.get("product_rxcuis") or [])}</span>'
        "</div>"
    )


def combined_groups(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[(row["concept_type"], row["alignment_key"])].append(row)
    return groups


def render_concept_row(concept_type, key, rows):
    roles = set()
    for row in rows:
        roles.update(row_roles(row))
    sources = {row["source"] for row in rows}
    klass = source_class(sources)
    david_count = sum(1 for row in rows if row["source"] == "David")
    chandra_count = sum(1 for row in rows if row["source"] == "Chandra")
    return (
        f'<tr class="{klass}">'
        f'<th><span class="concept-name">{base.escape(concept_display_name(rows, key))}</span>'
        f'<span class="concept-key">{base.escape(base.display_key(key))}</span></th>'
        f'<td>{render_role_tags(roles)}</td>'
        f'<td>{render_codes(rows)}</td>'
        f'<td>{render_evidence(rows)}</td>'
        "</tr>"
    )


def render_label(set_id, label, rows):
    title = label.get("title") or next((row.get("label_title") for row in rows if row.get("label_title")), "")
    ingredient = label.get("ingredient_name") or next((row.get("ingredient_name") for row in rows if row.get("ingredient_name")), "")
    groups = combined_groups(rows)
    concepts = set((row["concept_type"], row["alignment_key"]) for row in rows)
    multi_role = 0
    for concept in concepts:
        roles = set()
        for row in groups[concept]:
            roles.update(row_roles(row))
        if len(roles) > 1:
            multi_role += 1

    out = [
        '<details class="label" open>',
        "<summary>",
        f'<span class="ingredient">{base.escape(ingredient)}</span>',
        f'<span class="title">{base.escape(title)}</span>',
        "</summary>",
        label_meta(set_id, label),
        '<div class="stats">',
        f'<div><span>Combined concepts</span><b>{len(concepts)}</b></div>',
        f'<div><span>Multi-role concepts</span><b>{multi_role}</b></div>',
        f'<div><span>David rows</span><b>{sum(1 for row in rows if row["source"] == "David")}</b></div>',
        f'<div><span>Chandra rows</span><b>{sum(1 for row in rows if row["source"] == "Chandra")}</b></div>',
        f'<div><span>Coded rows</span><b>{sum(1 for row in rows if row.get("target_code"))}</b></div>',
        "</div>",
    ]
    for concept_type in base.TYPE_ORDER:
        section_groups = {
            key: grouped_rows
            for (row_type, key), grouped_rows in groups.items()
            if row_type == concept_type
        }
        if not section_groups:
            continue
        out.append('<section class="concept-section">')
        out.append(f'<h3>{base.TYPE_TITLES[concept_type]} <span>{len(section_groups)} combined concepts</span></h3>')
        out.append(
            '<table class="combined-table"><thead><tr>'
            "<th>Concept</th><th>Evidence / label roles</th><th>Source-specific codes</th><th>Evidence snippets</th>"
            "</tr></thead><tbody>"
        )
        for key in sorted(section_groups, key=lambda value: (source_class({row["source"] for row in section_groups[value]}) != "both", value)):
            out.append(render_concept_row(concept_type, key, section_groups[key]))
        out.append("</tbody></table></section>")
    out.append("</details>")
    return "".join(out)


def page_style():
    return """
:root { --david:#0f766e; --chandra:#b45309; --both:#334155; --ink:#18181b; --muted:#62646b; --line:#d9d4ca; --paper:#fffdf9; --bg:#f5f0e8; --soft-david:#e6f5f2; --soft-chandra:#fff0da; --soft-both:#eef2ff; }
* { box-sizing:border-box; }
body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; color:var(--ink); background:var(--bg); }
header { padding:26px 28px 18px; border-bottom:1px solid var(--line); background:#fffaf0; position:sticky; top:0; z-index:2; }
h1 { margin:0 0 8px; font-size:24px; letter-spacing:0; }
p { margin:0.35rem 0; color:var(--muted); line-height:1.45; }
main { max-width:1780px; margin:0 auto; padding:20px 22px 56px; }
.summary-grid { display:grid; grid-template-columns:repeat(6,minmax(130px,1fr)); gap:10px; margin-top:16px; }
.summary-grid div,.stats div { background:var(--paper); border:1px solid var(--line); border-radius:6px; padding:10px 12px; }
.summary-grid span,.stats span { display:block; font-size:12px; color:var(--muted); }
.summary-grid b,.stats b { font-size:20px; }
.legend { display:flex; gap:8px; flex-wrap:wrap; margin-top:12px; }
.legend span { border:1px solid var(--line); border-radius:999px; padding:4px 8px; font-size:12px; background:white; }
.label { margin:18px 0; border:1px solid var(--line); border-radius:8px; background:var(--paper); overflow:hidden; }
summary { cursor:pointer; padding:14px 16px; display:grid; grid-template-columns:160px 1fr; gap:12px; align-items:baseline; background:#fff8ec; border-bottom:1px solid var(--line); }
.ingredient { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; color:var(--david); font-weight:700; }
.title { font-weight:650; }
.meta { display:flex; flex-wrap:wrap; gap:8px 16px; padding:10px 16px; color:var(--muted); font-size:13px; border-bottom:1px solid #e8e0d4; }
.meta strong { color:var(--ink); margin-right:4px; }
.meta a { color:var(--david); text-decoration:none; }
.meta a:hover,.tag.code:hover { text-decoration:underline; }
.stats { display:grid; grid-template-columns:repeat(5,minmax(120px,1fr)); gap:8px; padding:12px 16px; border-bottom:1px solid #e8e0d4; }
.concept-section { padding:14px 16px 4px; }
.concept-section + .concept-section { border-top:1px solid #e8e0d4; }
.concept-section h3 { margin:0 0 10px; font-size:17px; display:flex; justify-content:space-between; gap:16px; }
.concept-section h3 span { color:var(--muted); font-weight:500; font-size:13px; }
.combined-table { width:100%; border-collapse:separate; border-spacing:0; table-layout:fixed; border:1px solid var(--line); border-radius:7px; overflow:hidden; background:white; }
.combined-table th,.combined-table td { text-align:left; vertical-align:top; border-bottom:1px solid #ece4d8; padding:9px 10px; }
.combined-table tr:last-child th,.combined-table tr:last-child td { border-bottom:0; }
.combined-table thead th { background:#efe6d5; font-size:12px; color:#52525b; text-transform:uppercase; letter-spacing:.03em; }
.combined-table thead th:nth-child(1) { width:18%; }
.combined-table thead th:nth-child(2) { width:20%; }
.combined-table thead th:nth-child(3) { width:26%; }
.combined-table thead th:nth-child(4) { width:36%; }
.combined-table tbody th { font-size:13px; color:#3f3f46; background:#faf7f0; font-weight:650; }
.combined-table tr.both th { border-left:4px solid var(--both); }
.combined-table tr.david th { border-left:4px solid var(--david); }
.combined-table tr.chandra th { border-left:4px solid var(--chandra); }
.combined-table tr.both td { background:var(--soft-both); }
.combined-table tr.david td { background:var(--soft-david); }
.combined-table tr.chandra td { background:var(--soft-chandra); }
.concept-name { display:block; font-weight:700; }
.concept-key { display:block; margin-top:3px; color:#71717a; font-size:12px; }
.role { display:inline-block; margin:0 4px 5px 0; padding:2px 7px; border-radius:999px; border:1px solid #d4d4d8; background:#fff; font-size:11px; color:#3f3f46; }
.source-pill { display:inline-block; margin:0 5px 4px 0; padding:1px 6px; border-radius:999px; font-size:11px; font-weight:700; color:white; }
.source-pill.david { background:var(--david); }
.source-pill.chandra { background:var(--chandra); }
.counts { margin:5px 0; color:var(--muted); font-size:12px; }
.code-source { margin-top:6px; padding-top:5px; border-top:1px solid #ececec; }
.code-line { display:block; margin-top:4px; }
.tag { border-radius:999px; padding:1px 5px; font-size:11px; background:#f4f4f5; color:#3f3f46; }
.tag.code { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; text-decoration:none; }
.mapped { display:inline-block; margin-left:5px; color:#52525b; font-size:12px; }
.snippet { margin:0 0 8px; padding:7px 8px; border:1px solid #e5e7eb; border-radius:6px; background:#fff; }
.snippet p { margin:3px 0 0; color:#3f3f46; font-size:12px; line-height:1.35; }
.snippet-section { color:#71717a; font-weight:650; font-size:12px; }
.snippet-roles { margin-top:3px; }
.muted { color:var(--muted); font-size:12px; }
@media (max-width:1100px) {
  header { position:static; }
  .summary-grid,.stats { grid-template-columns:1fr; }
  summary { grid-template-columns:1fr; }
  .combined-table,.combined-table thead,.combined-table tbody,.combined-table tr,.combined-table th,.combined-table td { display:block; width:100% !important; }
  .combined-table thead { display:none; }
  .combined-table tbody th { border-bottom:0; }
}
"""


def build_report():
    reference_labels = base.load_reference_labels()
    david_rows_all = base.load_david_rows()
    chandra_rows_all = base.load_chandra_rows()
    common_set_ids = {row["set_id"] for row in david_rows_all} & {row["set_id"] for row in chandra_rows_all}
    rows = [row for row in david_rows_all + chandra_rows_all if row["set_id"] in common_set_ids]
    sections_by_set_id = base.load_sections()
    base.add_evidence(rows, sections_by_set_id)

    by_set_id = defaultdict(list)
    for row in rows:
        by_set_id[row["set_id"]].append(row)

    labels = []
    for set_id in common_set_ids:
        label = reference_labels.get(set_id, {})
        if not label:
            first = next((row for row in rows if row["set_id"] == set_id), {})
            label = {
                "ingredient_name": first.get("ingredient_name", ""),
                "title": first.get("label_title", ""),
                "drugs": set(),
                "product_rxcuis": set(first.get("product_rxcuis", [])),
            }
        labels.append((set_id, label))
    labels.sort(key=lambda item: (base.norm_text(item[1].get("ingredient_name")), base.norm_text(item[1].get("title")), item[0]))

    all_concepts = {(row["set_id"], row["concept_type"], row["alignment_key"]) for row in rows}
    multi_role_count = 0
    for set_id, concept_type, key in all_concepts:
        concept_rows = [row for row in rows if row["set_id"] == set_id and row["concept_type"] == concept_type and row["alignment_key"] == key]
        roles = set()
        for row in concept_rows:
            roles.update(row_roles(row))
        if len(roles) > 1:
            multi_role_count += 1

    summary = [
        ("Labels", len(labels)),
        ("Combined concepts", len(all_concepts)),
        ("Multi-role concepts", multi_role_count),
        ("David rows", sum(1 for row in rows if row["source"] == "David")),
        ("Chandra rows", sum(1 for row in rows if row["source"] == "Chandra")),
        ("Evidence snippets", sum(1 for row in rows if row.get("evidence"))),
    ]

    out = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>Combined GLP-1 DailyMed Label Roles</title>",
        "<style>",
        page_style(),
        "</style>",
        "</head>",
        "<body>",
        "<header>",
        "<h1>Combined GLP-1 DailyMed Label Roles</h1>",
        f"<p>Per-label combined report for the {len(labels)} DailyMed labels present in both David and Chandra outputs. Scope: black box warnings, contraindications, warnings and precautions, indications, and adverse reactions.</p>",
        "<p>Concepts are grouped by aligned clinical meaning. A concept can carry multiple evidence/label roles, so trial frequency evidence, serious warning cross-references, postmarketing reports, and Chandra high-recall mentions are preserved together.</p>",
        '<div class="legend"><span>Blue rows have both sources</span><span>Green rows are David-only</span><span>Orange rows are Chandra-only</span><span>Role tags are non-exclusive</span></div>',
        '<div class="summary-grid">',
    ]
    for label, value in summary:
        out.append(f"<div><span>{base.escape(label)}</span><b>{value}</b></div>")
    out.extend(["</div>", "</header>", "<main>"])
    for set_id, label in labels:
        out.append(render_label(set_id, label, by_set_id[set_id]))
    out.extend(["</main>", "</body>", "</html>", ""])
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text("\n".join(out), encoding="utf-8")
    return {
        "labels": len(labels),
        "rows": len(rows),
        "combined_concepts": len(all_concepts),
        "multi_role_concepts": multi_role_count,
        "evidence_rows": sum(1 for row in rows if row.get("evidence")),
    }


def main():
    stats = build_report()
    print(f"Wrote {OUT_PATH}")
    for key, value in stats.items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
