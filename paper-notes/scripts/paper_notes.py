#!/usr/bin/env python3
"""Command line front door for the paper-notes skill.

    python3 scripts/paper_notes.py --pdf PAPER.pdf --out ./notes --case case.json
    python3 scripts/paper_notes.py --pdf PAPER.pdf --verify-only

Exit codes: 0 success, 1 partial/refused (notes still written), 2 internal error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from pn.pipeline import main as pipeline_main           # noqa: E402


def verify_only(pdf: str, notes_dir: str, log_path: str | None) -> int:
    """Re-check every anchor in an existing notes.json against the PDF."""
    from pn.anchors import AnchorBook
    from pn.extract import ExtractError, extract
    from pn.outline import build as build_outline

    anchors_path = os.path.join(notes_dir, "anchors.json")
    if not os.path.exists(anchors_path):
        print(f"no anchors.json under {notes_dir}", file=sys.stderr)
        return 2
    with open(anchors_path, "r", encoding="utf-8") as fh:
        stored = json.load(fh)["anchors"]

    doc = extract(pdf)
    build_outline(doc)
    book = AnchorBook(doc)
    for a in stored:
        book.records[a["id"]] = a
    report = book.verify_all()
    print(json.dumps({"anchors_total": report["anchors_total"],
                      "by_status": report["by_status"],
                      "verified_ratio": report["verified_ratio"]},
                     indent=2))
    if log_path:
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write("verify-only: " + json.dumps(report["by_status"]) + "\n")
    return 0 if report["by_status"].get("failed", 0) == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="paper-notes skill entry point")
    ap.add_argument("--pdf")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--case")
    ap.add_argument("--log")
    ap.add_argument("--verify-only", action="store_true",
                    help="re-verify anchors in an existing run instead of producing notes")
    args, rest = ap.parse_known_args()

    if args.verify_only:
        if not args.pdf:
            print("--verify-only needs --pdf", file=sys.stderr)
            return 2
        return verify_only(args.pdf, args.out, args.log)

    forwarded = [sys.argv[0]]
    for flag in ("--pdf", "--out", "--case", "--log"):
        val = getattr(args, flag[2:].replace("-", "_"))
        if val:
            forwarded += [flag, val]
    return pipeline_main(forwarded[1:])


if __name__ == "__main__":
    sys.exit(main())
