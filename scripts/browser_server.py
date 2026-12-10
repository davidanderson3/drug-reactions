#!/usr/bin/env python3

import argparse
import csv
import json
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


REPO_ROOT = Path(__file__).resolve().parents[1]
REPORTS_ROOT = REPO_ROOT / "outputs" / "reports"


def parse_args():
    parser = argparse.ArgumentParser(description="Serve local reports and save unmatched-choice edits.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    return parser.parse_args()


def resolve_choice_file(filename):
    if not filename:
        raise ValueError("Missing file")
    candidate = (REPORTS_ROOT / filename).resolve()
    if REPORTS_ROOT.resolve() not in candidate.parents:
        raise ValueError("Invalid file path")
    if not candidate.name.endswith("_unmatched_choices.tsv"):
        raise ValueError("Invalid choice file")
    return candidate


def read_tsv_rows(path):
    if not path.exists():
        return [], []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        return reader.fieldnames or [], list(reader)


def write_tsv_rows(path, fieldnames, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)


def unmatched_choice_row_key(effect_meddra_id, effect_name):
    return json.dumps(
        [
            (effect_meddra_id or "").strip(),
            (effect_name or "").strip(),
        ],
        ensure_ascii=True,
        separators=(",", ":"),
    )


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(REPO_ROOT), **kwargs)

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        super().end_headers()

    def send_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(HTTPStatus.NO_CONTENT)
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            self.send_json(HTTPStatus.OK, {"ok": True})
            return
        if parsed.path == "/api/unmatched_choices":
            params = parse_qs(parsed.query)
            try:
                choice_path = resolve_choice_file((params.get("file") or [""])[0])
                fieldnames, rows = read_tsv_rows(choice_path)
            except ValueError as exc:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            primary_header = fieldnames[0] if fieldnames else ""
            payload_rows = [
                {
                    "primary_header": primary_header,
                    "primary_value": row.get(primary_header, "") if primary_header else "",
                    "row_key": unmatched_choice_row_key(
                        row.get("effect_meddra_id", ""),
                        row.get("effect_name", ""),
                    ),
                    "effect_meddra_id": row.get("effect_meddra_id", ""),
                    "effect_name": row.get("effect_name", ""),
                    "selected_candidate_rank": row.get("selected_candidate_rank", ""),
                    "selected_candidate_code": row.get("selected_candidate_code", ""),
                    "selected_candidate_name": row.get("selected_candidate_name", ""),
                    "selection_notes": row.get("selection_notes", ""),
                }
                for row in rows
            ]
            self.send_json(HTTPStatus.OK, {"file": choice_path.name, "rows": payload_rows})
            return
        super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/unmatched_choices":
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid content length"})
            return
        try:
            payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
        except json.JSONDecodeError:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON"})
            return

        try:
            choice_path = resolve_choice_file(payload.get("file") or "")
        except ValueError as exc:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        fieldnames, rows = read_tsv_rows(choice_path)
        if not fieldnames:
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "Choice file not found"})
            return

        primary_header = payload.get("primary_header") or fieldnames[0]
        primary_value = payload.get("primary_value") or ""
        row_key = payload.get("row_key") or unmatched_choice_row_key(
            payload.get("effect_meddra_id") or "",
            payload.get("effect_name") or "",
        )
        effect_meddra_id = payload.get("effect_meddra_id") or ""
        effect_name = payload.get("effect_name") or ""

        matched = False
        for row in rows:
            if unmatched_choice_row_key(
                row.get("effect_meddra_id") or "",
                row.get("effect_name") or "",
            ) == row_key or (
                (row.get(primary_header) or "") == primary_value
                and (row.get("effect_meddra_id") or "") == effect_meddra_id
                and (row.get("effect_name") or "") == effect_name
            ):
                row["selected_candidate_rank"] = payload.get("selected_candidate_rank") or ""
                row["selected_candidate_code"] = payload.get("selected_candidate_code") or ""
                row["selected_candidate_name"] = payload.get("selected_candidate_name") or ""
                row["selection_notes"] = payload.get("selection_notes") or ""
                matched = True
                break

        if not matched:
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "Row not found"})
            return

        write_tsv_rows(choice_path, fieldnames, rows)
        self.send_json(HTTPStatus.OK, {"ok": True, "file": choice_path.name})


def main():
    args = parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Serving {REPO_ROOT} at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
