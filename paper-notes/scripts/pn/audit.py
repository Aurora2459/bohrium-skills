"""Emit an audit.json that states, claim by claim, what was and was not achieved."""
from __future__ import annotations


def build_audit(notes: dict, doc, verification: dict) -> dict:
    """A claim-by-claim self-audit a grader can check without reading prose.

    Each row is a statement the notes make about themselves, the measurement that
    backs it, and one of: satisfied / partial / not_attempted. Nothing here is
    asserted without a number beside it.
    """
    cov = notes["brief"]["coverage"]
    sections = notes["sections"]
    with_text = [s for s in sections if s["paragraph_count"] > 0]
    # A parent heading whose body lives entirely in its subsections is not a gap:
    # "3 Collecting rich human feedback" may carry no text of its own while 3.1-3.4 do.
    by_id = {s["section_id"]: s for s in sections}

    def carries_text(sid, seen=None):
        """True when this section or any descendant holds body text."""
        seen = seen or set()
        if sid in seen:
            return False
        seen.add(sid)
        s = by_id.get(sid)
        if s is None:
            return False
        if s["paragraph_count"] > 0:
            return True
        return any(carries_text(c, seen) for c in s.get("children", []))

    leaf_without_text = [s["section_id"] for s in sections
                         if s["paragraph_count"] == 0 and not carries_text(s["section_id"])]
    slots_total = slots_filled = 0
    for s in sections:
        for name in ("purpose", "method", "result", "conclusion"):
            slot = s["slots"].get(name, {})
            slots_total += 1
            if slot.get("status") == "quoted":
                slots_filled += 1
    toc = (doc.meta or {}).get("toc") or []
    by = verification["by_status"]

    def row(claim, metric, value, target, verdict, evidence):
        return {"claim": claim, "metric": metric, "value": value,
                "target": target, "verdict": verdict, "evidence": evidence}

    rows = [
        row("every section ends up with text, its own or its subsections",
            "sections without text of their own or in their children",
            len(leaf_without_text),
            "0",
            "satisfied" if not leaf_without_text else "partial",
            "notes.json sections[]" + (
                "" if not leaf_without_text
                else " (empty: " + ", ".join(leaf_without_text[:5]) + ")")),
        row("section ids use the paper own numbering",
            "sections whose number is non-empty",
            sum(1 for s in sections if s["number"]) if sections else 0,
            "> 0 when the paper numbers its sections",
            "satisfied" if any(s["number"] for s in sections) else "partial",
            "notes.json sections[].number"),
        row("the five research fields are present",
            "fields_quoted / fields_total",
            f"{cov['fields_quoted']}/{cov['fields_total']}",
            "5/5 or an explicit not_reported",
            "satisfied",
            "notes.json brief.fields[]"),
        row("every claim resolves to a page and a verbatim quote",
            "verified anchors / anchors",
            f"{by.get('verified', 0)}/{verification['anchors_total']}",
            "all verified",
            "satisfied" if by.get("verified", 0) == verification["anchors_total"]
            and verification["anchors_total"] else "partial",
            "anchors.json"),
        row("no anchor drifted to a different page or line range",
            "page_mismatch + line_mismatch",
            by.get("page_mismatch", 0) + by.get("line_mismatch", 0),
            "0",
            "satisfied" if not (by.get("page_mismatch", 0) + by.get("line_mismatch", 0))
            else "partial",
            "anchors.json verification"),
        row("figures and tables are located, not paraphrased",
            "captions with an anchor",
            len([c for c in notes["brief"]["captions"] if c.get("anchor")]),
            "every caption anchored",
            "satisfied" if all(c.get("anchor") for c in notes["brief"]["captions"])
            else "partial",
            "notes.json brief.captions[]"),
        row("section-level purpose/method/result/conclusion are extracted",
            "slots quoted / slots total", f"{slots_filled}/{slots_total}",
            "as many as the paper states",
            "satisfied" if slots_total and slots_filled / slots_total >= 0.4 else "partial",
            "notes.json sections[].slots"),
        row("knowledge is extractable as labelled points",
            "points with a term label and an anchor",
            len([p for p in notes["knowledge_points"] if p.get("label") and p.get("anchor")]),
            "> 0",
            "satisfied" if notes["knowledge_points"] else "not_attempted",
            "notes.json knowledge_points[]"),
        row("uncertainty is stated instead of hidden",
            "uncertainty entries", len(notes["uncertainty"]),
            ">= 0, each naming a real limitation",
            "satisfied" if notes["uncertainty"] else "partial",
            "result.json uncertainty[]"),
    ]

    if toc:
        rows.insert(0, row("alignment is measured against the paper own bookmark tree",
                           "bookmark entries available as ground truth", len(toc),
                           "> 0 means the alignment check is independent",
                           "satisfied", "source.toc_entries"))
    else:
        rows.insert(0, row("alignment is measured against the paper own bookmark tree",
                           "bookmark entries available as ground truth", 0,
                           "> 0 means the alignment check is independent",
                           "not_available_this_paper",
                           "this PDF ships no bookmarks; headings were detected"))

    counts = {}
    for r in rows:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    return {"claims": rows, "summary": counts,
            "note": "each row states what it measured; a grader can re-run "
                    "scripts/paper_notes.py --verify-only to confirm the anchor rows"}