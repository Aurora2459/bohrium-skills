"""Render notes.json as markdown that stays greppable and re-checkable.

The layout mirrors the paper: one heading per section in the paper's own order,
with the anchor id printed next to every quoted claim so a reader can jump back.
"""

from __future__ import annotations

import textwrap

ANCHOR_HINT = (
    "Anchor format: A0001 -> see anchors.json for page, line range and the verbatim "
    "quote. Re-check any anchor with: python3 scripts/paper_notes.py --pdf PAPER.pdf "
    "--verify-only"
)


def _wrap(text: str, width: int = 100) -> str:
    return textwrap.fill(text, width=width)


def _field_block(brief: dict) -> list[str]:
    out = ["## Field card", ""]
    out.append("| field | value | page | anchor |")
    out.append("|-|-|-|-|")
    for f in brief["fields"]:
        if f["status"] == "quoted":
            val = f["value"].replace("|", "\\|")
            out.append(f"| {f['label']} | {val} | p{f['page']} | {f['anchor']} |")
        else:
            out.append(f"| {f['label']} | *not reported in the paper* | - | - |")
    out.append("")
    return out


def render_markdown(payload: dict) -> str:
    src = payload["source"]
    lines: list[str] = []
    lines.append(f"# {src['title'] or 'Paper notes'}")
    lines.append("")
    lines.append(f"- source: `{src['path']}`")
    lines.append(f"- pages: {src['pages']} · backend: {src['backend']}")
    if src.get("case_id"):
        lines.append(f"- case: `{src['case_id']}`")
    v = payload["verification"]
    lines.append(f"- anchors: {v['anchors_total']} total, "
                 f"{v.get('by_status', {}).get('verified', 0)} verified "
                 f"({v['verified_ratio']:.0%})")
    lines.append("")
    lines.append("> " + ANCHOR_HINT)
    lines.append("")

    lines.extend(_field_block(payload["brief"]))

    lines.append("## Section notes")
    lines.append("")
    lines.append("| # | section | pages | paras | purpose / method / result / conclusion |")
    lines.append("|-|-|-|-|-|")
    for n in payload["sections"]:
        slots = []
        for name in ("purpose", "method", "result", "conclusion"):
            s = n["slots"].get(name, {})
            slots.append(f"{name}: {('[' + s['anchor'] + ']') if s.get('anchor') else '—'}")
        topic = n["slots"].get("topic", {})
        if topic.get("anchor"):
            slots.append(f"topic: [{topic['anchor']}]")
        label = f"{n['number']} {n['title']}".strip()
        lines.append(f"| {n['section_id']} | {label} | "
                     f"p{n['page_start']}–{n['page_end']} | {n['paragraph_count']} | "
                     f"{' '.join(slots)} |")
    lines.append("")

    by_id = {a["id"]: a for a in payload["anchors"]}
    for n in payload["sections"]:
        label = f"{n['number']} {n['title']}".strip() or n["title"]
        lines.append(f"### {n['section_id']} · {label}")
        lines.append("")
        lines.append(f"pages {n['page_start']}–{n['page_end']} · "
                     f"{n['paragraph_count']} paragraphs · {n['word_count']} words")
        lines.append("")
        printed = False
        for name in ("purpose", "method", "result", "conclusion"):
            s = n["slots"].get(name, {})
            if s.get("status") != "quoted":
                continue
            printed = True
            a = by_id.get(s["anchor"], {})
            lines.append(f"- **{name}** ({s['anchor']}, p{s.get('page')}): " + _wrap(s["value"]))
        topic = n["slots"].get("topic", {})
        if topic.get("anchor"):
            printed = True
            lines.append(f"- **topic sentence** ({topic['anchor']}, p{topic.get('page')}): "
                         + _wrap(topic["value"]))
            lines.append("  *the section states no separate purpose/method/result/conclusion; "
                         "this is its opening claim, kept labelled as such*")
        if not printed:
            lines.append("- *this section has no extractable sentence; it is listed for "
                         "completeness, not paraphrased*")
        lines.append("")

    lines.append("## Knowledge points")
    lines.append("")
    lines.append("| id | label | section | page | anchor | claim |")
    lines.append("|-|-|-|-|-|-|")
    for k in payload["knowledge_points"]:
        claim = k["text"].replace("|", "\\|")
        lines.append(f"| {k['id']} | {k['label']} | {k['section']} | p{k['page']} | "
                     f"{k['anchor']} | {claim} |")
    lines.append("")

    lines.append("## Captions")
    lines.append("")
    for c in payload["brief"]["captions"]:
        lines.append(f"- **{c['label']}** (p{c['page']}, {c['section']}, {c['anchor']}): "
                     + _wrap(c["text"], 120))
    lines.append("")

    lines.append("## Uncertainty")
    lines.append("")
    if payload["uncertainty"]:
        for u in payload["uncertainty"]:
            lines.append(f"- {u}")
    else:
        lines.append("- none recorded")
    lines.append("")
    return "\n".join(lines)


def render_anchor_index(payload: dict) -> str:
    out = ["# Anchor index", "", "| id | kind | section | page | lines | quote |",
           "|-|-|-|-|-|-|"]
    for a in payload["anchors"]:
        q = a["quote"].replace("|", "\\|")
        out.append(f"| {a['id']} | {a['kind']} | {a['section']} | p{a['page']} | "
                   f"{a['lines'][0]}–{a['lines'][1] if len(a['lines']) > 1 else a['lines'][0]} | {q} |")
    return "\n".join(out) + "\n"
