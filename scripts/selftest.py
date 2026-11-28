#!/usr/bin/env python3
"""Run the skill's own acceptance checks on a corpus of real PDFs.

    python3 scripts/selftest.py --corpus corpus/

Every check is one assertion about behaviour that is cheap to verify and
expensive to fake: structure is aligned, fields are quoted, anchors resolve,
bad input is refused, and two runs agree. Exit code 0 only when all pass.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from pn.anchors import AnchorBook
from pn.contract import validate_notes
from pn.evaluate import score_run
from pn.extract import ExtractError, extract
from pn.outline import build as build_outline
from pn.pipeline import run as run_pipeline

PASS, FAIL = "PASS", "FAIL"


class Report:
    def __init__(self):
        self.rows = []

    def check(self, name, ok, detail=""):
        self.rows.append((PASS if ok else FAIL, name, detail))
        print(f"{PASS if ok else FAIL}  {name}" + (f"  -- {detail}" if detail else ""))
        return ok

    def summary(self):
        failed = [r for r in self.rows if r[0] == FAIL]
        print(f"\n{len(self.rows) - len(failed)}/{len(self.rows)} checks passed")
        return len(failed) == 0


def check_good_pdf(pdf, rep):
    name = os.path.splitext(os.path.basename(pdf))[0]
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "out")
        res = run_pipeline(pdf, out, None, os.path.join(out, "run.log"))
        notes = json.load(open(os.path.join(out, "notes.json"), encoding="utf-8"))

        rep.check(f"{name}: status is success or partial",
                  res["status"] in ("success", "partial"), res["status"])
        rep.check(f"{name}: sections follow the paper",
                  len(notes["sections"]) >= 5, f"{len(notes['sections'])} sections")
        rep.check(f"{name}: all five fields present",
                  all(f["status"] in ("quoted", "not_reported")
                      for f in notes["brief"]["fields"]),
                  f"{sum(1 for f in notes['brief']['fields'] if f['status'] == 'quoted')}/5 quoted")
        rep.check(f"{name}: contract holds",
                  not validate_notes(notes), str(validate_notes(notes)[:2]))

        doc = extract(pdf)
        build_outline(doc)
        book = AnchorBook(doc)
        for a in notes["anchors"]:
            book.records[a["id"]] = a
        report = book.verify_all()
        rep.check(f"{name}: every anchor re-verifies",
                  report["by_status"].get("failed", 0) == 0
                  and report["by_status"].get("page_mismatch", 0) == 0
                  and report["by_status"].get("line_mismatch", 0) == 0,
                  json.dumps(report["by_status"]))

        score = score_run(notes, doc)
        rep.check(f"{name}: scores above 0.75", score["overall"] >= 0.75,
                  f"{score['overall']}")

        # determinism: a second run must produce identical notes
        out2 = os.path.join(tmp, "out2")
        run_pipeline(pdf, out2, None, os.path.join(out2, "run.log"))
        a = json.load(open(os.path.join(out, "notes.json"), encoding="utf-8"))
        b = json.load(open(os.path.join(out2, "notes.json"), encoding="utf-8"))
        a.pop("contract", None)
        b.pop("contract", None)
        rep.check(f"{name}: two runs agree", a == b, "notes.json is identical")


def check_refusal(pdf, reason, rep, label):
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "out")
        res = run_pipeline(pdf, out, None, os.path.join(out, "run.log"))
        rep.check(f"{label}: refused with {reason}",
                  res["status"] == "refused" and res["reason"] == reason,
                  f"{res['status']}/{res['reason']}")
        rep.check(f"{label}: refusal explains itself",
                  bool(res.get("detail")), (res.get("detail") or "")[:70])
        rep.check(f"{label}: no notes written",
                  not os.path.exists(os.path.join(out, "notes.json")), "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default="corpus")
    args = ap.parse_args()

    rep = Report()
    pdfs = sorted(f for f in os.listdir(args.corpus) if f.lower().endswith(".pdf")) \
        if os.path.isdir(args.corpus) else []
    good = [os.path.join(args.corpus, f) for f in pdfs]

    if not good:
        rep.check("corpus present", False, f"no PDFs under {args.corpus}")
    for pdf in good:
        check_good_pdf(pdf, rep)

    fail_dir = os.path.join(args.corpus, "fail")
    if os.path.isdir(fail_dir):
        for f, reason, label in (
                ("scanned.pdf", "unreadable_pdf", "scanned pdf"),
                ("encrypted.pdf", "unreadable_pdf", "encrypted pdf"),
                ("broken.pdf", "unreadable_pdf", "corrupt pdf")):
            path = os.path.join(fail_dir, f)
            if os.path.exists(path):
                check_refusal(path, reason, rep, label)
        rep.check("no pdf -> no_pdf_found",
                  _no_pdf_refuses(), "reported no_pdf_found")

    ok = rep.summary()
    return 0 if ok else 1


def _no_pdf_refuses() -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "out")
        saved = os.environ.pop("PAPER_INPUT_DIR", None)
        try:
            res = run_pipeline("", out, None, os.path.join(out, "run.log"))
        finally:
            if saved is not None:
                os.environ["PAPER_INPUT_DIR"] = saved
        return res["status"] == "refused" and res["reason"] == "no_pdf_found"


if __name__ == "__main__":
    sys.exit(main())
