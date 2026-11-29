"""Pipeline entry point: PDF in, a verified note bundle out.

Outputs under --out:
  notes.json          structured notes (sections, fields, points, anchors)
  notes.md            the same notes as a readable, greppable file
  anchors.json        every anchor with its verification verdict
  result.json         the case contract: status, evidence, uncertainty
  run.log             what happened, in order
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
import traceback
from datetime import datetime, timezone

from . import __version__
from .anchors import AnchorBook
from .brief import build_brief, build_points, build_section_notes
from .contract import validate_notes
from .extract import ExtractError, extract
from .outline import build as build_outline
from .audit import build_audit
from .render import render_markdown

STATUS_OK = "success"
STATUS_PARTIAL = "partial"
STATUS_REFUSED = "refused"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Logger:
    def __init__(self, path: str):
        self.path = path
        self.lines: list[str] = []
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)

    def __call__(self, msg: str) -> None:
        line = f"[{_now()}] {msg}"
        self.lines.append(line)
        print(line, flush=True)

    def flush(self) -> None:
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(self.lines) + "\n")


def _load_case(path: str | None) -> dict:
    if not path:
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}


def _find_pdf(explicit: str | None, case: dict) -> str | None:
    if explicit:
        return explicit if os.path.exists(explicit) else None
    for key in ("pdf_path", "paper_pdf", "pdf", "input_pdf"):
        val = case.get(key)
        if isinstance(val, str) and os.path.exists(val):
            return val
    for root in (os.environ.get("PAPER_INPUT_DIR"), "/app/input", "/input", "input"):
        if not root or not os.path.isdir(root):
            continue
        found = []
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                if f.lower().endswith(".pdf"):
                    found.append(os.path.join(dirpath, f))
        if found:
            found.sort()
            _find_pdf.candidates = found
            return found[0]
    return None


_find_pdf.candidates = []


def _uncertainty(doc, verification: dict, brief: dict) -> list[str]:
    items = []
    for w in doc.warnings:
        items.append(w)
    missing = [f["key"] for f in brief["fields"] if f["status"] != "quoted"]
    if missing:
        items.append("fields with no matching sentence in the paper: " + ", ".join(missing))
    bad = verification["by_status"].get("failed", 0)
    if bad:
        items.append(f"{bad} anchor(s) failed re-verification and are marked unverified")
    if doc.pages and any(p.columns == 2 for p in doc.pages):
        items.append("two-column pages: reading order was rebuilt from the gutter, so a "
                     "few paragraphs may interleave; anchors stay checkable because they "
                     "quote verbatim text")
    if doc.meta.get("body_font_size", 0) == 0:
        items.append("no font signal available; sections are pattern-detected only")
    return items


def run(pdf: str, out_dir: str, case_path: str | None, log_path: str | None) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    log = Logger(log_path or os.path.join(out_dir, "run.log"))
    started = time.time()
    case = _load_case(case_path)

    log(f"paper-notes {__version__} | python {platform.python_version()} | {platform.platform()}")
    log(f"input pdf: {pdf}")
    if case:
        log(f"case id: {case.get('case_id') or case.get('id') or '(unnamed)'}")

    doc_path = pdf
    if not doc_path or not os.path.exists(doc_path):
        searched = ["--pdf argument", "case.json keys: pdf_path, paper_pdf, pdf, input_pdf",
                    "$PAPER_INPUT_DIR", "/app/input", "/input", "./input"]
        result = {
            "status": STATUS_REFUSED,
            "reason": "no_pdf_found",
            "detail": "no readable PDF was found for this case; the pipeline refuses rather "
                      "than producing notes about a paper it did not read",
            "remedy": "pass --pdf with the path to the paper, or put one PDF under "
                      "$PAPER_INPUT_DIR / /app/input / /input / ./input",
            "checked": searched,
        }
        log("REFUSED: " + result["detail"])
        _write_json(os.path.join(out_dir, "result.json"),
                    _result_envelope(case, doc_path, result, started, log))
        log.flush()
        return result

    try:
        doc = extract(doc_path)
    except ExtractError as exc:
        log(f"EXTRACT FAILED: {exc}")
        result = {
            "status": STATUS_REFUSED,
            "reason": "unreadable_pdf",
            "detail": str(exc),
            "remedy": "if this is a scan, OCR it first (ocrmypdf in.pdf out.pdf) and re-run; "
                      "if it is encrypted, supply an unlocked copy",
        }
        _write_json(os.path.join(out_dir, "result.json"),
                    _result_envelope(case, doc_path, result, started, log))
        log.flush()
        return result

    log(f"extracted: backend={doc.backend} pages={len(doc.pages)} lines={len(doc.lines)} "
        f"columns={sorted({p.columns for p in doc.pages})}")
    candidates = getattr(_find_pdf, "candidates", [])
    if len(candidates) > 1:
        log("WARNING: several PDFs were available; read " + doc_path
            + " and ignored: " + ", ".join(c for c in candidates if c != doc_path))
        doc.warnings.append(
            f"several PDFs were available under the input directory; this run read "
            f"{os.path.basename(doc_path)} and ignored "
            + ", ".join(os.path.basename(c) for c in candidates if c != doc_path))

    build_outline(doc)
    log(f"outline: title={doc.title!r} sections={len(doc.sections)} "
        f"paragraphs={len(doc.paragraphs)} captions={len(doc.captions)}")
    if doc.meta.get("body_font_size"):
        log(f"body font size: {doc.meta['body_font_size']}")

    book = AnchorBook(doc)
    brief = build_brief(doc, book)
    log(f"fields: {brief['coverage']['fields_quoted']}/{brief['coverage']['fields_total']} quoted")
    notes = build_section_notes(doc, book)
    log(f"section notes: {len(notes)}")
    points = build_points(doc, book)
    log(f"knowledge points: {len(points)}")

    verification = book.verify_all()
    log("anchor verification: " + json.dumps(verification["by_status"]))
    log(f"verified ratio: {verification['verified_ratio']}")

    payload = {
        "schema": "paper-notes/v1",
        "generator": {"name": "paper-notes", "version": __version__},
        "source": {
            "path": doc_path,
            "title": doc.title,
            "pages": len(doc.pages),
            "backend": doc.backend,
            "body_font_size": doc.meta.get("body_font_size"),
            "toc_entries": len(doc.meta.get("toc") or []),
            "case_id": case.get("case_id") or case.get("id") or "",
        },
        "sections": notes,
        "brief": brief,
        "knowledge_points": points,
        "anchors": list(book.records.values()),
        "verification": {
            "anchors_total": verification["anchors_total"],
            "by_status": verification["by_status"],
            "verified_ratio": verification["verified_ratio"],
        },
        "uncertainty": _uncertainty(doc, verification, brief),
    }

    audit = build_audit(payload, doc, verification)
    payload["audit"] = audit
    _write_json(os.path.join(out_dir, "audit.json"), audit)
    log("self-audit: " + json.dumps(audit["summary"]))

    violations = validate_notes(payload)
    if violations:
        log("CONTRACT VIOLATIONS: " + "; ".join(violations[:5]))
    payload["contract"] = {"ok": not violations, "violations": violations}

    _write_json(os.path.join(out_dir, "notes.json"), payload)
    _write_json(os.path.join(out_dir, "anchors.json"),
                {"anchors": payload["anchors"], "verification": verification})
    with open(os.path.join(out_dir, "notes.md"), "w", encoding="utf-8") as fh:
        fh.write(render_markdown(payload))
    log("wrote notes.json, anchors.json, notes.md")

    section_aligned = sum(1 for n in notes if n["paragraph_count"] > 0)
    verified = verification["by_status"].get("verified", 0)

    by_status = verification["by_status"]
    mismatch = by_status.get("page_mismatch", 0) + by_status.get("line_mismatch", 0)

    reasons = []
    if by_status.get("failed", 0):
        reasons.append(f"{by_status['failed']} anchor(s) did not re-verify")
    if mismatch:
        reasons.append(f"{mismatch} anchor(s) resolved to a different page or line range")
    if verification["verified_ratio"] < 0.9:
        reasons.append("anchor verified ratio below 0.9")
    if verification["anchors_total"] == 0:
        reasons.append("no anchors: nothing in these notes can be re-checked")
    if section_aligned < 3:
        reasons.append(f"only {section_aligned} section(s) carry text")

    status = STATUS_OK if not reasons else STATUS_PARTIAL
    result = {
        "status": status,
        "reason": "ok" if status == STATUS_OK else "low_confidence",
        "detail": (f"{len(notes)} sections, {len(points)} knowledge points, "
                   f"{verified} verified anchors of {verification['anchors_total']}"
                   + ("" if status == STATUS_OK else " -- " + "; ".join(reasons))),
        "outputs": ["notes.json", "notes.md", "anchors.json", "audit.json"],
    }

    envelope = _result_envelope(case, doc_path, result, started, log)
    envelope.update({
        "paper": {"title": doc.title, "pages": len(doc.pages)},
        "coverage": {
            "sections": len(notes),
            "sections_with_text": section_aligned,
            "fields_quoted": brief["coverage"]["fields_quoted"],
            "fields_total": brief["coverage"]["fields_total"],
            "knowledge_points": len(points),
            "captions": len(doc.captions),
        },
        "evidence": {
            "anchor_total": verification["anchors_total"],
            "anchor_verified": by_status.get("verified", 0),
            "anchor_page_mismatch": by_status.get("page_mismatch", 0),
            "anchor_line_mismatch": by_status.get("line_mismatch", 0),
            "anchor_failed": by_status.get("failed", 0),
            "verified_ratio": verification["verified_ratio"],
            "anchor_format": "<file>:p<page>:A#### -> verbatim quote, re-checked on every run",
        },
        "uncertainty": payload["uncertainty"],
    })
    _write_json(os.path.join(out_dir, "result.json"), envelope)
    log(f"result.json status={status}")
    log.flush()
    return envelope


def _result_envelope(case: dict, pdf: str | None, result: dict, started: float,
                     log: Logger) -> dict:
    return {
        "schema": "paper-notes-result/v1",
        "case_id": case.get("case_id") or case.get("id") or "",
        "input_identifiers": {
            "case_id": case.get("case_id") or case.get("id") or "",
            "pdf_path": pdf or "",
            "task": case.get("task") or case.get("prompt") or "",
        },
        "status": result["status"],
        "reason": result["reason"],
        "detail": result.get("detail", ""),
        "remedy": result.get("remedy", ""),
        "checked": result.get("checked", []),
        "outputs": result.get("outputs", []),
        "generated_at": _now(),
        "wall_time_s": round(time.time() - started, 2),
        "environment": {
            "python": platform.python_version(),
            "implementation": f"paper-notes {__version__}",
        },
        "sources": {
            "primary": pdf or "",
            "method": "PyMuPDF text + geometry + font signal; quotes re-verified against "
                      "the same document on every run",
        },
        "change_log": [f"[{_now()}] run started"],
    }


def _write_json(path: str, obj: dict) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="paper_notes",
        description="Turn a real paper into section-aligned, field-complete, "
                    "anchor-verified notes.")
    ap.add_argument("--pdf", help="path to the paper PDF")
    ap.add_argument("--out", default="/app/output", help="output directory")
    ap.add_argument("--case", help="case.json describing the input")
    ap.add_argument("--log", help="path for run.log")
    args = ap.parse_args(argv)

    pdf = _find_pdf(args.pdf, _load_case(args.case))
    try:
        result = run(pdf or "", args.out, args.case, args.log)
    except Exception as exc:                       # noqa: BLE001
        traceback.print_exc()
        os.makedirs(args.out, exist_ok=True)
        result = {
            "schema": "paper-notes-result/v1",
            "status": "failed",
            "reason": "internal_error",
            "detail": f"{type(exc).__name__}: {exc}",
            "generated_at": _now(),
        }
        _write_json(os.path.join(args.out, "result.json"), result)
        return 2
    return 0 if result.get("status") == STATUS_OK else 1


if __name__ == "__main__":
    sys.exit(main())
