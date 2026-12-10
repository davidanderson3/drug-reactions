#!/usr/bin/env python3

import argparse
import csv
import html
from pathlib import Path


def parse_args():
    parser = argparse.ArgumentParser(description="Render a CSV file as a simple HTML table.")
    parser.add_argument("--in", dest="in_path", required=True, help="Input CSV path.")
    parser.add_argument("--out", dest="out_path", required=True, help="Output HTML path.")
    parser.add_argument("--title", default="CSV Report", help="Page title.")
    return parser.parse_args()


def escape(value):
    return html.escape(str(value), quote=True)


def main():
    args = parse_args()
    in_path = Path(args.in_path)
    out_path = Path(args.out_path)

    with in_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        rows = list(reader)

    html_output = [
        "<!DOCTYPE html>",
        "<html lang=\"en\">",
        "<head>",
        "<meta charset=\"utf-8\">",
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
        f"<title>{escape(args.title)}</title>",
        "<style>",
        "body { font-family: Georgia, 'Times New Roman', serif; margin: 32px auto; max-width: 1400px; padding: 0 20px 48px; color: #1d1d1d; background: linear-gradient(180deg, #fbf7ef 0%, #ffffff 220px); }",
        "h1 { font-family: 'Avenir Next Condensed', 'Arial Narrow', sans-serif; letter-spacing: 0.02em; margin-bottom: 0.3rem; }",
        "p { line-height: 1.45; }",
        "table { width: 100%; border-collapse: collapse; margin: 1rem 0 1.4rem; background: rgba(255, 255, 255, 0.92); font-size: 0.95rem; }",
        "th, td { text-align: left; vertical-align: top; padding: 0.6rem 0.75rem; border-bottom: 1px solid #ddd4c0; }",
        "th { background: #efe6d3; position: sticky; top: 0; }",
        "th + th, td + td { border-left: 1px solid rgba(221, 212, 192, 0.7); }",
        "tbody tr + tr td { border-top: 1px solid #e5dcc9; }",
        "code { background: transparent; padding: 0; }",
        "</style>",
        "</head>",
        "<body>",
        f"<h1>{escape(args.title)}</h1>",
        f"<p><strong>Source:</strong> {escape(str(in_path))} <strong>Rows:</strong> {len(rows)}</p>",
    ]

    if not fieldnames:
        html_output.append("<p><em>No columns found.</em></p>")
    else:
        html_output.extend(
            [
                "<table>",
                "<thead><tr>" + "".join(f"<th>{escape(name)}</th>" for name in fieldnames) + "</tr></thead>",
                "<tbody>",
            ]
        )
        for row in rows:
            html_output.append(
                "<tr>"
                + "".join(f"<td>{escape(row.get(name, ''))}</td>" for name in fieldnames)
                + "</tr>"
            )
        html_output.extend(["</tbody>", "</table>"])

    html_output.extend(["</body>", "</html>"])

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(html_output), encoding="utf-8")
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
