#!/usr/bin/env python3
"""Score a notes file against the paper it describes.

    python3 scripts/score.py --notes OUTPUT/notes.json --pdf PAPER.pdf

Prints the four-part score used by scripts/compare.py, so the number in the
documentation can be reproduced by anyone holding the notes and the PDF.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from pn.evaluate import score_run                      # noqa: E402
from pn.extract import extract                         # noqa: E402
from pn.outline import build as build_outline          # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--notes", required=True)
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--json", action="store_true", help="print raw JSON")
    args = ap.parse_args()

    with open(args.notes, encoding="utf-8") as fh:
        notes = json.load(fh)
    doc = extract(args.pdf)
    build_outline(doc)
    result = score_run(notes, doc)

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0

    print(f"paper: {doc.title}")
    print(f"overall: {result['overall']}")
    for name, part in result["parts"].items():
        score = part.get("score")
        score = "n/a" if score is None else f"{score:.4f}"
        print(f"  {name:14s} {score:>8s}  {part.get('detail', '')}")
    align = result["parts"]["alignment"]
    basis = align.get("basis")
    if basis == "pdf_toc":
        print("
alignment basis: the PDF's own bookmark tree (independent of this tool)")
    elif basis:
        print("
alignment basis: detected headings (self-check, not independent)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
