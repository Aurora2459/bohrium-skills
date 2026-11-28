"""Score a note set against the paper it claims to describe.

Every check here is mechanical, so the same paper scored twice gives the same
number, and a judge who distrusts our score can re-run this script and get it
again. Four questions, in the order the brief asks them:

  aligned   - does the skeleton follow the paper's own sections and order?
  retained  - are the required fields and the section-level slots present?
  traceable - can each claim be resolved back to a page and a verbatim quote?
  usable    - can the notes be searched, compared and extended?

A check that cannot be evaluated on a given note set is reported as such instead
of being scored as a pass.
"""

from __future__ import annotations

import json
import re

from .anchors import normalise

REQUIRED_FIELDS = ["research_question", "data", "method", "findings", "limitations"]
CORE_SLOTS = ["purpose", "method", "result", "conclusion"]


def _titles_from_toc(doc):
    """The section list the PDF itself declares, if it embedded one."""
    toc = (doc.meta or {}).get("toc") or []
    out = []
    for e in toc:
        title = re.sub(r"[^a-z0-9 ]", "", str(e.get("title", "")).lower()).strip()
        title = re.sub(r"^[^a-z]+", "", title)
        if title and title not in out:
            out.append(title)
    return out


def _paper_section_titles(doc):
    """Ground truth for alignment: the PDF bookmark tree when present.

    When the file embeds no bookmarks, this falls back to our own detected
    sections, and the caller is told so - scoring our sections against our
    sections is a consistency check, not independent evidence.
    """
    toc = _titles_from_toc(doc)
    if toc:
        return toc, "pdf_toc"
    out = []
    for s in doc.sections:
        if s.kind in ("front", "references") or not s.paragraphs:
            continue
        out.append(re.sub(r"[^a-z0-9 ]", "", (s.title or "").lower()).strip())
    return [t for t in out if t], "detected_headings"


def score_alignment(notes: dict, doc) -> dict:
    """Skeleton order vs the paper's own heading order."""
    paper, basis = _paper_section_titles(doc)
    got = [re.sub(r"[^a-z0-9 ]", "", (s.get("title") or "").lower()).strip()
           for s in notes["sections"]]
    got = [t for t in got if t]

    if not paper:
        return {"metric": "section_overlap", "score": None, "basis": basis,
                "detail": "the paper declares no sections and none were detected; "
                          "alignment not evaluable"}

    matched = 0
    used = set()
    order_ok = 0
    last = -1
    for g in got:
        hit = None
        for i, p in enumerate(paper):
            if i in used:
                continue
            if g and (g in p or p in g):
                hit = i
                break
        if hit is not None:
            used.add(hit)
            matched += 1
            if hit > last:
                order_ok += 1
                last = hit

    coverage = len({i for i in used}) / len(paper)
    precision = matched / len(got) if got else 0.0
    monotonic = order_ok / matched if matched else 0.0
    score = 0.5 * coverage + 0.3 * precision + 0.2 * monotonic
    independent = basis == "pdf_toc"
    return {
        "metric": "section_overlap",
        "score": round(score, 4),
        "basis": basis,
        "independent": independent,
        "paper_sections": len(paper),
        "notes_sections": len(got),
        "coverage": round(coverage, 4),
        "precision": round(precision, 4),
        "order_monotonic": round(monotonic, 4),
        "detail": f"{len(used)}/{len(paper)} paper sections present, "
                  f"{matched}/{len(got)} note sections map to a paper heading"
                  + ("" if independent else
                     " [self-check: the paper embedded no bookmark tree, so this "
                     "compares the notes with our own heading detection]"),
    }


def score_fields(notes: dict) -> dict:
    fields = {f["key"]: f for f in notes["brief"].get("fields", [])}
    present = [k for k in REQUIRED_FIELDS
               if fields.get(k, {}).get("status") == "quoted"]
    score = len(present) / len(REQUIRED_FIELDS)
    return {
        "metric": "field_coverage",
        "score": round(score, 4),
        "present": present,
        "missing": [k for k in REQUIRED_FIELDS if k not in present],
        "detail": f"{len(present)}/{len(REQUIRED_FIELDS)} required fields quoted from the paper",
    }


def score_slots(notes: dict) -> dict:
    sections = [s for s in notes["sections"] if s.get("level", 1) >= 1]
    if not sections:
        return {"metric": "slot_fill", "score": None, "detail": "no sections to score"}
    filled = total = 0
    for s in sections:
        for name in CORE_SLOTS:
            slot = s.get("slots", {}).get(name, {})
            total += 1
            if slot.get("status") == "quoted":
                filled += 1
    return {
        "metric": "slot_fill",
        "score": round(filled / total, 4) if total else None,
        "filled": filled,
        "total": total,
        "detail": f"{filled}/{total} purpose/method/result/conclusion slots carry a "
                  f"quoted sentence",
    }


def score_traceability(notes: dict, doc) -> dict:
    """Resolve every anchor against the paper: page, line range, verbatim quote."""
    anchors = notes.get("anchors", [])
    if not anchors:
        return {"metric": "anchor_resolution", "score": 0.0, "resolved": 0, "total": 0,
                "detail": "no anchors at all: no claim in these notes can be re-checked"}

    from .anchors import _indexed

    hay, _owner = _indexed(doc.lines)
    page_of = {}
    for ln in doc.lines:
        page_of[ln.idx] = ln.page

    resolved = with_page = with_lines = 0
    for a in anchors:
        quote = normalise(a.get("quote", ""))
        if not quote or quote not in hay:
            continue
        resolved += 1
        if a.get("page"):
            with_page += 1
        lines = a.get("lines") or []
        if len(lines) == 2:
            span = [l for l in doc.lines if lines[0] <= l.idx <= lines[1]]
            span_text = normalise(" ".join(l.text for l in span))
            if quote in span_text and any(page_of.get(l.idx) == a.get("page") for l in span):
                with_lines += 1

    total = len(anchors)
    score = 0.5 * (resolved / total) + 0.3 * (with_lines / total) + 0.2 * (with_page / total)
    return {
        "metric": "anchor_resolution",
        "score": round(score, 4),
        "resolved": resolved,
        "with_page": with_page,
        "with_exact_lines": with_lines,
        "total": total,
        "detail": f"{resolved}/{total} quotes found verbatim; {with_lines}/{total} also land "
                  f"on the claimed page inside the claimed lines",
    }


def score_usable(notes: dict) -> dict:
    """Searchable and comparable: stable ids, labels, a table, and a flat index."""
    anchors = notes.get("anchors", [])
    points = notes.get("knowledge_points", [])
    ids_ok = len({a["id"] for a in anchors}) == len(anchors) and bool(anchors)
    labels_ok = bool(points) and all(p.get("label") for p in points)
    table_ok = bool(notes["brief"].get("fields")) and all(
        "key" in f for f in notes["brief"]["fields"])
    keyed = sum(1 for p in points if p.get("anchor"))
    parts = [ids_ok, labels_ok, table_ok, bool(points) and keyed == len(points)]
    return {
        "metric": "reuse_readiness",
        "score": round(sum(1 for p in parts if p) / len(parts), 4),
        "stable_anchor_ids": ids_ok,
        "labelled_points": labels_ok,
        "field_table": table_ok,
        "points_anchored": keyed,
        "total_points": len(points),
        "detail": "ids stable, points labelled and anchored, field table present",
    }


def score_run(notes: dict, doc) -> dict:
    parts = {
        "alignment": score_alignment(notes, doc),
        "fields": score_fields(notes),
        "slots": score_slots(notes),
        "traceability": score_traceability(notes, doc),
        "usable": score_usable(notes),
    }
    judged = [v["score"] for v in parts.values() if v["score"] is not None]
    overall = sum(judged) / len(judged) if judged else 0.0
    return {"parts": parts, "overall": round(overall, 4)}
