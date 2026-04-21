#!/usr/bin/env python3

import argparse
import csv
import html
from collections import defaultdict
from pathlib import Path

from _paths import repo_path


def parse_args():
    parser = argparse.ArgumentParser(
        description="Build an HTML report that shows the current DailyMed GLP-1 labels section-by-section."
    )
    parser.add_argument(
        "--in",
        dest="in_path",
        type=Path,
        default=repo_path("outputs", "cache", "dailymed_full_label_sections.csv"),
        help="Input full-label section CSV.",
    )
    parser.add_argument(
        "--out",
        dest="out_path",
        type=Path,
        default=repo_path("outputs", "reports", "dailymed_GLP-1_full_labels.html"),
        help="Output HTML path.",
    )
    parser.add_argument(
        "--title",
        default="GLP-1 Full DailyMed Labels",
        help="Report title.",
    )
    return parser.parse_args()


def escape(value):
    return html.escape(str(value), quote=True)


def rxnav_rxcui_url(rxcui):
    return f"https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm={escape(rxcui)}"


def split_pipe_values(value):
    return [part.strip() for part in (value or "").split("|") if part.strip()]


def section_sort_key(row):
    section_number = (row.get("section_number") or "").strip()
    subsection_number = (row.get("subsection_number") or "").strip()
    return (section_number, subsection_number, (row.get("subsection_title") or "").lower())


def load_rows(path):
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def build_groups(rows):
    by_ingredient = defaultdict(
        lambda: {
            "ingredient_name": "",
            "labels": {},
        }
    )
    for row in rows:
        ingredient_id = row["ingredient_id"]
        set_id = row["set_id"]
        ingredient = by_ingredient[ingredient_id]
        ingredient["ingredient_name"] = row["ingredient_name"]
        label = ingredient["labels"].setdefault(
            set_id,
            {
                "set_id": set_id,
                "label_display_name": row["label_display_name"],
                "label_title": row.get("label_title") or "",
                "label_url": row.get("label_url") or "",
                "product_rxcuis": split_pipe_values(row.get("product_rxcuis")),
                "fetch_status": row.get("fetch_status") or "",
                "sections": [],
            },
        )
        label["sections"].append(row)
    return by_ingredient


def render_product_rxcuis(rxcuis):
    if not rxcuis:
        return "<em>(blank)</em>"
    return "<br>".join(
        f"<a href=\"{rxnav_rxcui_url(rxcui)}\"><code>{escape(rxcui)}</code></a>"
        for rxcui in rxcuis
    )


def render_sections(rows):
    valid_rows = [row for row in rows if (row.get("section_text") or "").strip()]
    if not valid_rows:
        return "<em>(blank)</em>"
    blocks = []
    for row in sorted(valid_rows, key=section_sort_key):
        section_title = (row.get("subsection_title") or row.get("section_title") or "").strip()
        number = (row.get("subsection_number") or row.get("section_number") or "").strip()
        heading = f"{number} {section_title}".strip()
        text_length = len((row.get("section_text") or "").strip())
        blocks.append(
            "<div class=\"label-section\">"
            f"<div class=\"label-section__heading\">{escape(heading)}</div>"
            f"<div class=\"label-section__meta\">Extracted text length: {text_length} characters</div>"
            "</div>"
        )
    return "".join(blocks)


def render_label_block(label):
    name = escape(label["label_display_name"] or "(blank)")
    if label["label_url"]:
        name = f"<a href=\"{escape(label['label_url'])}\">{name}</a>"
    fetch_status = escape(label["fetch_status"] or "")
    extracted_section_count = sum(1 for row in label["sections"] if (row.get("section_text") or "").strip())
    return (
        "<div class=\"label-block\">"
        f"<div class=\"label-block__title\">{name}</div>"
        f"<div class=\"label-block__meta\"><strong>Fetch mode:</strong> {fetch_status or '(blank)'}</div>"
        f"<div class=\"label-block__meta\"><strong>Extracted sections:</strong> {extracted_section_count}</div>"
        f"<div class=\"label-block__meta\"><strong>Product RXCUIs:</strong><br>{render_product_rxcuis(label['product_rxcuis'])}</div>"
        f"<div class=\"label-block__sections\">{render_sections(label['sections'])}</div>"
        "</div>"
    )


def render_ingredient_sections(by_ingredient):
    blocks = []
    for ingredient_id, ingredient in sorted(
        by_ingredient.items(),
        key=lambda item: item[1]["ingredient_name"].lower(),
    ):
        label_blocks = []
        for label in sorted(
            ingredient["labels"].values(),
            key=lambda label: label["label_display_name"].lower(),
        ):
            label_blocks.append(render_label_block(label))
        blocks.append(
            "<section class=\"ingredient-group\">"
            f"<h2>{escape(ingredient['ingredient_name'])}</h2>"
            + "".join(label_blocks)
            + "</section>"
        )
    return "".join(blocks)


def main():
    args = parse_args()
    rows = load_rows(args.in_path)
    by_ingredient = build_groups(rows)
    label_count = sum(len(ingredient["labels"]) for ingredient in by_ingredient.values())
    html_output = [
        "<!DOCTYPE html>",
        "<html lang=\"en\">",
        "<head>",
        "<meta charset=\"utf-8\">",
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
        f"<title>{escape(args.title)}</title>",
        "<style>",
        "body { font-family: Georgia, 'Times New Roman', serif; margin: 32px auto; max-width: 1280px; padding: 0 20px 48px; color: #1d1d1d; background: linear-gradient(180deg, #fbf7ef 0%, #ffffff 220px); }",
        "h1, h2 { font-family: 'Avenir Next Condensed', 'Arial Narrow', sans-serif; letter-spacing: 0.02em; }",
        "h1 { margin-bottom: 0.3rem; }",
        "h2 { margin-top: 2rem; border-top: 2px solid #d8cdb5; padding-top: 1rem; }",
        "p { line-height: 1.45; }",
        "a, a:visited, a:hover, a:active { color: #1f5e3b; text-decoration: none; }",
        "code { background: transparent; padding: 0; }",
        ".label-block { margin: 1rem 0 1.5rem; padding: 0.95rem 1rem 1rem; border: 1px solid #ddd4c0; background: rgba(255,255,255,0.94); }",
        ".label-block + .label-block { margin-top: 1.2rem; }",
        ".label-block__title { font-weight: 700; font-size: 1.02rem; margin-bottom: 0.4rem; }",
        ".label-block__meta { color: #5f5a51; font-size: 0.92rem; margin-bottom: 0.55rem; }",
        ".label-section + .label-section { margin-top: 0.9rem; padding-top: 0.8rem; border-top: 1px solid #e7decb; }",
        ".label-section__heading { font-weight: 700; margin-bottom: 0.18rem; color: #3c382f; }",
        ".label-section__meta { color: #5f5a51; font-size: 0.92rem; }",
        "</style>",
        "</head>",
        "<body>",
        f"<h1>{escape(args.title)}</h1>",
        (
            "<p>This report shows extracted section structure from the current GLP-1 DailyMed labels, using the live label XML "
            "when available and falling back to the DailyMed HTML page when XML is unavailable. It does not display the full "
            "label text.</p>"
        ),
        f"<p><strong>Ingredients:</strong> {len(by_ingredient)} <strong>Labels:</strong> {label_count} <strong>Section rows:</strong> {len(rows)}</p>",
        render_ingredient_sections(by_ingredient),
        "</body>",
        "</html>",
    ]
    args.out_path.parent.mkdir(parents=True, exist_ok=True)
    args.out_path.write_text("\n".join(html_output), encoding="utf-8")
    print(f"Wrote {args.out_path}")


if __name__ == "__main__":
    main()
