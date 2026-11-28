#!/usr/bin/env python3
"""Run the baseline and the skill on the same papers and report the gap.

    python3 scripts/compare.py --papers corpus/a.pdf corpus/b.pdf --out eval/

Both conditions read the same PDF, use the same extractor and the same wall-clock
class of run; only the note-building differs. The comparison writes JSON so the
numbers can be re-derived by anyone who reruns it.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from pn.anchors import AnchorBook
from pn.baseline import build_baseline
from pn.evaluate import score_run
from pn.extract import ExtractError, extract
from pn.outline import build as build_outline
from pn.pipeline import run as run_pipeline


def skill_notes(pdf: str, out_dir: str) -> dict:
    run_pipeline(pdf, out_dir, None, os.path.join(out_dir, "run.log"))
    with open(os.path.join(out_dir, "notes.json"), encoding="utf-8") as fh:
        return json.load(fh)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--papers", nargs="+", required=True)
    ap.add_argument("--out", default="eval")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    rows = []
    for pdf in args.papers:
        name = os.path.splitext(os.path.basename(pdf))[0]
        record = {"paper": name, "pdf": pdf}

        t0 = time.time()
        try:
            base = build_baseline(pdf)
            base_doc = base.pop("_doc")
            record["baseline"] = {"seconds": round(time.time() - t0, 2),
                                  "score": score_run(base, base_doc)}
        except ExtractError as exc:
            record["baseline"] = {"error": str(exc)}

        t0 = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                notes = skill_notes(pdf, tmp)
                doc = extract(pdf)
                build_outline(doc)
                record["skill"] = {"seconds": round(time.time() - t0, 2),
                                   "score": score_run(notes, doc)}
            except ExtractError as exc:
                record["skill"] = {"error": str(exc)}

        b = record.get("baseline", {}).get("score", {}).get("overall")
        s = record.get("skill", {}).get("score", {}).get("overall")
        if b is not None and s is not None:
            record["delta"] = round(s - b, 4)
        rows.append(record)
        print(f"{name}: baseline={b} skill={s} delta={record.get('delta')}")

    valid = [r for r in rows if "delta" in r]
    summary = {
        "papers": len(rows),
        "compared": len(valid),
        "baseline_mean": round(sum(r["baseline"]["score"]["overall"] for r in valid) / len(valid), 4)
                         if valid else None,
        "skill_mean": round(sum(r["skill"]["score"]["overall"] for r in valid) / len(valid), 4)
                      if valid else None,
        "mean_delta": round(sum(r["delta"] for r in valid) / len(valid), 4) if valid else None,
        "per_part": {},
    }
    for part in ("alignment", "fields", "slots", "traceability", "usable"):
        bs = [r["baseline"]["score"]["parts"][part]["score"] for r in valid
              if r["baseline"]["score"]["parts"].get(part, {}).get("score") is not None]
        ss = [r["skill"]["score"]["parts"][part]["score"] for r in valid
              if r["skill"]["score"]["parts"].get(part, {}).get("score") is not None]
        summary["per_part"][part] = {
            "baseline_mean": round(sum(bs) / len(bs), 4) if bs else None,
            "skill_mean": round(sum(ss) / len(ss), 4) if ss else None,
        }

    summary["alignment_basis"] = {
        "pdf_toc": sum(1 for r in valid
                        if r["skill"]["score"]["parts"]["alignment"].get("basis") == "pdf_toc"),
        "detected_headings": sum(1 for r in valid
                                 if r["skill"]["score"]["parts"]["alignment"].get("basis")
                                 == "detected_headings"),
        "note": "pdf_toc means the paper's own bookmarks were the ground truth; "
                "detected_headings means the score is a self-check",
    }
    payload = {"summary": summary, "rows": rows,
               "note": "Same PDF, same extractor, same scorer. Baseline is a template "
                       "summarizer standing in for a general agent; skill is this pipeline."}
    path = os.path.join(args.out, "comparison.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    print(json.dumps(summary, indent=2))
    print("wrote", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
