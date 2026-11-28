"""Doc -> sections and paragraphs, aligned to the paper's own numbering.

The skeleton of the notes is the paper's, not a template: sections come from the
paper's headings in the order they appear, and every paragraph records the line
range it occupies so a note can anchor back to it.

Heading detection runs per text block, not per line, because LaTeX commonly emits
the section number and its title as separate lines ("3" / "Model Architecture").
"""

from __future__ import annotations

import re

from .model import Caption, Doc, Paragraph, Section

NUM_ONLY = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s*$")
NUM_TITLE = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+(\S.*)$")
BARE = re.compile(
    r"^\s*(abstract|introduction|related works?|background|method|methods|approach|"
    r"model|models|results|experiments?|evaluation|discussion|conclusions?|"
    r"limitations|future work|appendix|acknowledg(e)?ments|references|bibliography)"
    r"\s*$", re.I)
CAPTION = re.compile(r"^\s*(table|figure|fig[.])\s*(\d{1,2})\b[:.]?\s*(.*)$", re.I)
# "Table 1 shows that our method..." is prose *about* a table, not a caption. Treating
# it as one deletes the sentence from its paragraph and invents a caption the paper
# does not have -- and it is the most common opening of a results paragraph.
CAPTION_REPORTING = re.compile(
    r"^\s*(table|figure|fig[.]?)\s*\d{1,2}[a-z]?\s+"
    r"(shows?|reports?|presents?|summari[sz]es?|lists?|compares?|illustrates?|"
    r"depicts?|gives?|provides?|contains?|indicates?|suggests?|confirms?|"
    r"demonstrates?|describes?|displays?|is|are|can|will)\b", re.I)
CAPTION_MAX_CHARS = 400
CAPTION_MAX_LINES = 8

MAX_HEADING_CHARS = 100
TITLE_LINE_CHARS = 80
HEADING_OVERSIZE = 0.4       # points above body size that count as "bigger"


def _body_size(doc: Doc) -> float:
    """The size carrying most characters: the body text of this paper."""
    hist: dict[float, int] = {}
    for ln in doc.lines:
        if ln.size > 0:
            hist[ln.size] = hist.get(ln.size, 0) + len(ln.text.strip())
    if not hist:
        return 0.0
    return max(hist, key=lambda s: hist[s])


def _gap(prev, cur) -> float:
    if prev is None or prev.page != cur.page or prev.y1 <= 0 or cur.y0 <= 0:
        return 1.0
    height = max(cur.y1 - cur.y0, 1.0)
    return (cur.y0 - prev.y1) / height


def _blocks(doc: Doc):
    """Group consecutive lines that came from the same layout block."""
    cur = []
    key = None
    for ln in doc.lines:
        k = (ln.page, ln.block)
        if key is not None and k != key:
            yield cur
            cur = []
        key = k
        cur.append(ln)
    if cur:
        yield cur


def _headingify(block, body: float):
    """Return (number, level, title) when this block opens a section, else None."""
    if not block:
        return None
    head = block[0]
    raw = head.text.strip()
    if not raw or len(raw) > MAX_HEADING_CHARS:
        return None
    if raw.endswith(",") or raw.endswith(";"):
        return None

    oversized = body == 0 or head.size > body + HEADING_OVERSIZE
    if not (head.bold or oversized):
        return None

    m = NUM_ONLY.match(raw)
    if m:
        number = m.group(1)
        rest = " ".join(l.text.strip() for l in block[1:3]).strip()
        if not rest or len(rest) > MAX_HEADING_CHARS:
            return None
        if not rest[:1].isupper() and not rest[:1].isdigit():
            return None
        return number, number.count(".") + 1, re.sub(r"\s+", " ", rest)

    m = NUM_TITLE.match(raw)
    if m:
        number, title = m.group(1), m.group(2).strip()
        if len(title) > TITLE_LINE_CHARS:
            return None
        if title.endswith(".") and len(title) > 40:
            return None
        if sum(len(l.text.strip()) for l in block) > 2 * MAX_HEADING_CHARS:
            return None
        return number, number.count(".") + 1, re.sub(r"\s+", " ", title)

    if BARE.match(raw) and len(block) <= 2:
        return "", 1, re.sub(r"\s+", " ", raw)
    return None


def build_skeleton(doc: Doc) -> None:
    body = _body_size(doc)
    doc.meta["body_font_size"] = round(body, 2)

    heads = []                                   # (first line index, number, level, title)
    for block in _blocks(doc):
        got = _headingify(block, body)
        if got is None:
            continue
        number, level, title = got
        heads.append((block[0].idx, block[-1].idx, number, level, title))

    sections = [Section(sid="S0", number="", title="Front matter",
                        level=0, page=1, line_start=0, kind="front")]
    seen_nums: dict[str, str] = {}
    stack = ["S0"]

    for k, (idx, head_end, number, level, title) in enumerate(heads):
        if number and number in seen_nums and level > 1:
            sid = seen_nums[number] + "_" + str(k)
        elif number:
            sid = "S" + number
            seen_nums[number] = sid
        else:
            slug = re.sub(r"[^a-z]+", "", title.lower())[:8] or "x"
            sid = "S_" + slug
        if any(s.sid == sid for s in sections):
            sid = sid + "_" + str(k)

        parent = stack[min(level - 1, len(stack) - 1)]
        sec = Section(sid=sid, number=number, title=title, level=level,
                      page=doc.lines[idx].page, line_start=idx,
                      head_line_end=head_end, parent=parent)
        low = title.lower()
        if low.startswith("abstract"):
            sec.kind = "abstract"
        elif low.startswith("appendix"):
            sec.kind = "appendix"
        elif low.startswith(("references", "bibliography")):
            sec.kind = "references"
        sections.append(sec)
        if len(stack) > level:
            stack = stack[:level]
        stack.append(sid)

    if len(sections) <= 1:
        doc.warnings.append(
            "no headings detected; the whole document is treated as one section. "
            "Notes are body-anchored only, not chapter-aligned.")

    for a, b in zip(sections, sections[1:]):
        a.line_end = b.line_start - 1
    # The final section always runs to the end of the document. Leaving it at its
    # default when there is only S0 would give it line_end = -1, so the document
    # would parse to zero paragraphs, zero anchors and zero fields.
    sections[-1].line_end = len(doc.lines) - 1

    by_sid = {s.sid: s for s in sections}
    for s in sections:
        p = by_sid.get(s.parent)
        if p is not None and p is not s and s.sid not in p.children:
            p.children.append(s.sid)
    doc.sections = sections


def _is_caption_start(text: str, prev=None) -> bool:
    """True when this line opens a real table/figure caption.

    Three conditions, each earned from a real misclassification: the line must
    look like a caption, must not be a sentence *about* the table, and must not
    continue a sentence from the previous line.
    """
    raw = text.strip()
    if not CAPTION.match(raw):
        return False
    if CAPTION_REPORTING.match(raw):
        return False
    if len(raw) > CAPTION_MAX_CHARS:
        return False
    if prev is not None and prev.text.strip():
        tail = prev.text.strip()[-1:]
        if tail not in ".!?:;\u201d)\"":
            return False            # the previous line ran on: this is mid-paragraph
    return True


def _column_lefts(doc: Doc) -> dict[tuple[int, int], float]:
    """Left edge of the text column each line belongs to: {(page, idx): x}."""
    per_page: dict[int, list[float]] = {}
    for ln in doc.lines:
        if ln.width > 0:
            per_page.setdefault(ln.page, []).append(round(ln.x0, 1))
    centres: dict[int, list[float]] = {}
    for page, xs in per_page.items():
        xs = sorted(xs)
        groups = [[xs[0]]]
        for x in xs[1:]:
            if x - groups[-1][-1] <= 4.0:
                groups[-1].append(x)
            else:
                groups.append([x])
        centres[page] = [g[0] for g in groups if len(g) >= 3] or [xs[0]]
    out: dict[tuple[int, int], float] = {}
    for ln in doc.lines:
        cands = [c for c in centres.get(ln.page, [ln.x0]) if c <= ln.x0 + 1.5]
        out[(ln.page, ln.idx)] = max(cands) if cands else min(centres.get(ln.page, [ln.x0]))
    return out


def build_paragraphs(doc: Doc) -> None:
    """Split each section into paragraphs, using geometry where available."""
    caps = []
    col_left = _column_lefts(doc)
    body = doc.meta.get("body_font_size") or 10.0
    indent = max(0.5 * body, 3.0)
    for sec in doc.sections:
        if sec.kind == "references":
            continue
        first = max(sec.line_start, sec.head_line_end + 1)
        lines = [l for l in doc.lines if first <= l.idx <= sec.line_end]
        if not lines:
            continue

        buckets = []
        cur = []
        for i, ln in enumerate(lines):
            prev = lines[i - 1] if i else None
            if _is_caption_start(ln.text, prev):
                if cur:
                    buckets.append(cur)
                    cur = []
                cap = [ln]
                for nxt in lines[i + 1:]:
                    if nxt.page != ln.page or nxt.block != ln.block:
                        break
                    if len(cap) >= CAPTION_MAX_LINES:
                        break
                    if _is_caption_start(nxt.text, cap[-1]):
                        break
                    cap.append(nxt)
                buckets.append(cap)
                continue
            new_para = False
            if prev is not None:
                if ln.page != prev.page:
                    new_para = True
                elif ln.x0 > col_left.get((ln.page, ln.idx), ln.x0) + indent:
                    new_para = True
                elif _gap(prev, ln) >= 0.9:
                    new_para = True
            if new_para and cur:
                buckets.append(cur)
                cur = []
            cur.append(ln)
        if cur:
            buckets.append(cur)

        merged = []
        for bucket in buckets:
            is_cap = _is_caption_start(bucket[0].text, None)
            prev_is_cap = bool(merged) and _is_caption_start(merged[-1][0].text, None)
            if (merged and not is_cap and not prev_is_cap
                    and len(bucket) == 1 and len(bucket[0].text.strip()) < 30):
                merged[-1] = merged[-1] + bucket
            else:
                merged.append(bucket)
        buckets = merged

        n = 0
        for bucket in buckets:
            text = " ".join(l.text.strip() for l in bucket)
            text = re.sub(r"\s+", " ", text).strip()
            if not text:
                continue
            if _is_caption_start(text, None):
                m = CAPTION.match(text)
                kind = "table" if m.group(1).lower().startswith("tab") else "figure"
                label = ("Table " if kind == "table" else "Figure ") + m.group(2)
                caps.append(Caption(kind=kind, label=label, text=text[:600],
                                    page=bucket[0].page,
                                    line_start=bucket[0].idx, line_end=bucket[-1].idx,
                                    section_id=sec.sid))
                continue
            n += 1
            pid = sec.sid + ".P" + str(n)
            sec.paragraphs.append(pid)
            doc.paragraphs.append(Paragraph(
                pid=pid, section_id=sec.sid,
                page_start=bucket[0].page, page_end=bucket[-1].page,
                line_start=bucket[0].idx, line_end=bucket[-1].idx, text=text,
            ))
    doc.captions = caps


STAMP = re.compile(r"^\s*(arxiv:|doi:|https?://|www\.)", re.I)


def pick_title(doc: Doc) -> str:
    """Title = the largest-font run of lines near the top of the first page."""
    front = [l for l in doc.lines[: max(40, len(doc.lines) // 12)] if l.text.strip()]
    if not front:
        return ""
    max_w = max((l.width for l in front), default=0.0)
    front = [l for l in front
             if not STAMP.match(l.text.strip())
             and (max_w == 0 or l.width >= 0.25 * max_w)]
    if not front:
        return ""
    big = max(l.size for l in front)
    cands = [l for l in front if l.size >= big - 0.6 and len(l.text.strip()) > 8]
    if not cands:
        return front[0].text.strip()
    runs = []
    for ln in cands:
        if runs and abs(runs[-1][-1].idx - ln.idx) <= 3:
            runs[-1].append(ln)
        else:
            runs.append([ln])
    runs = [r for r in runs if r[0].y0 < 340 or len(r) > 1] or runs
    best = max(runs, key=lambda r: (sum(len(l.text.strip()) for l in r), -r[0].idx))
    return re.sub(r"\s+", " ", " ".join(l.text.strip() for l in best)).strip()


def build(doc: Doc) -> Doc:
    doc.title = pick_title(doc)
    build_skeleton(doc)
    build_paragraphs(doc)
    return doc
