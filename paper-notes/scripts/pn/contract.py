"""Frozen contract for the notes this skill produces.

Every field a consumer may rely on is declared here once. The pipeline validates
its own output against this file before writing it, so a downstream agent can
code against the contract instead of guessing what a key means.
"""

from __future__ import annotations

PAPER_NOTES_V1 = {
    "schema": "paper-notes/v1",
    "required_top_level": [
        "schema", "generator", "source", "sections", "brief",
        "knowledge_points", "anchors", "verification", "uncertainty", "audit",
    ],
    "source": ["path", "title", "pages", "backend", "case_id"],
    "section": ["section_id", "number", "title", "level", "page_start", "page_end",
                "kind", "parent", "children", "paragraph_count", "word_count", "slots"],
    "slot_names": ["purpose", "method", "result", "conclusion"],
    "field_card_keys": ["research_question", "data", "method", "findings", "limitations"],
    "anchor": ["id", "kind", "section", "page", "lines", "quote", "quote_sha256"],
    "anchor_kinds": ["field", "section_slot", "knowledge", "caption"],
    "audit_verdicts": ["satisfied", "partial", "not_attempted",
                       "not_available_this_paper"],
    "statuses": {
        "run": ["success", "partial", "refused", "failed"],
        "field": ["quoted", "not_reported"],
        "anchor": ["verified", "page_mismatch", "line_mismatch", "failed"],
    },
    "result": {
        "schema": "paper-notes-result/v1",
        "required": ["case_id", "input_identifiers", "status", "reason",
                     "detail", "generated_at", "environment", "sources"],
    },
}


class ContractError(Exception):
    """Raised when an output would not satisfy the declared contract."""


def validate_notes(payload: dict) -> list[str]:
    """Return a list of contract violations; empty means the payload conforms."""
    spec = PAPER_NOTES_V1
    problems: list[str] = []

    for key in spec["required_top_level"]:
        if key not in payload:
            problems.append("missing top-level key: " + key)
    if problems:
        return problems

    if payload.get("schema") != spec["schema"]:
        problems.append("schema must be " + spec["schema"])

    for key in spec["source"]:
        if key not in payload["source"]:
            problems.append("source missing key: " + key)

    kinds = set(spec["anchor_kinds"])
    ids: set[str] = set()
    for a in payload["anchors"]:
        for key in spec["anchor"]:
            if key not in a:
                problems.append(a.get("id", "?") + " missing key: " + key)
        if a["id"] in ids:
            problems.append("duplicate anchor id: " + a["id"])
        ids.add(a["id"])
        if a.get("kind") not in kinds:
            problems.append(a["id"] + " has unknown kind: " + str(a.get("kind")))
        if not a.get("quote"):
            problems.append(a["id"] + " has an empty quote")
        if not a.get("page"):
            problems.append(a["id"] + " has no page")

    referenced = set()
    for f in payload["brief"]["fields"]:
        if f["status"] == "quoted":
            referenced.add(f["anchor"])
        elif f["status"] != "not_reported":
            problems.append("field " + f["key"] + " has status " + f["status"])
    for note in payload["sections"]:
        for name, slot in note["slots"].items():
            if slot.get("anchor"):
                referenced.add(slot["anchor"])
    for c in payload["brief"]["captions"]:
        if c.get("anchor"):
            referenced.add(c["anchor"])
    for p in payload["knowledge_points"]:
        referenced.add(p["anchor"])

    for ref in sorted(referenced - ids):
        problems.append("note references an anchor that does not exist: " + str(ref))

    for note in payload["sections"]:
        for key in spec["section"]:
            if key not in note:
                problems.append("section missing key: " + key)
        for name in spec["slot_names"]:
            if name not in note["slots"]:
                problems.append(note["section_id"] + " missing slot: " + name)

    audit = payload.get("audit") or {}
    if not audit:
        problems.append("missing audit block")
    for r in audit.get("claims", []):
        if r.get("verdict") not in spec["audit_verdicts"]:
            problems.append("audit claim has unknown verdict: " + str(r.get("verdict")))
        if "metric" not in r or "value" not in r:
            problems.append("audit claim missing metric or value")
    return problems
