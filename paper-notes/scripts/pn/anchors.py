"""Quote-level anchors: the unit a note cites and a reader can re-check."""

from __future__ import annotations

import hashlib
import re
import unicodedata

from .model import Doc, Paragraph

MIN_QUOTE_CHARS = 24
MAX_QUOTE_CHARS = 320
SENT_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\[])")
# Splitting on every full stop cuts "Vaswani et al. (2017)" and "e.g. the" in half,
# and a half sentence is a quote that cannot be checked in context.
ABBREV = re.compile(
    r"(?:\b(?:et al|e\.g|i\.e|cf|vs|resp|approx|Fig|Figs|Eq|Eqs|Sec|Secs|"
    r"Tab|Tabs|No|Dr|Prof|St|al)\.)$", re.I)


def normalise(text: str) -> str:
    """Fold typography only. Nothing here depends on where lines happen to break.

    De-hyphenation is deliberately not done: a word split across a line break
    normalises with its hyphen intact on both sides of the comparison, so a quote
    and the page text agree whether they were read line by line or all at once.
    """
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\u00ad", "")
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2013", "-").replace("\u2014", "-")
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip().lower()


def pretty(text: str) -> str:
    """Display form of a quote: collapse layout whitespace, change nothing else.

    Hyphens left by justification ("re- sults") are kept, because repairing them
    by guesswork can turn "fine- tuned" into "finetuned". A note that quotes the
    paper's own characters stays checkable against the page.
    """
    return re.sub(r"\s+", " ", text).strip()


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def sentences(text: str) -> list[str]:
    """Split into sentences without cutting abbreviations or citation years."""
    out: list[str] = []
    buf = ""
    for chunk in SENT_END.split(text):
        candidate = ((buf + " " + chunk) if buf else chunk).strip()
        if not candidate:
            continue
        if ABBREV.search(candidate) or YEAR_TAIL.search(candidate):
            buf = candidate                       # not a real end: keep accumulating
            continue
        out.append(candidate)
        buf = ""
    if buf.strip():
        out.append(buf.strip())
    return [s for s in out if s and not SENT_BAD_LEAD.match(s)]


YEAR_TAIL = re.compile(r"(\(\d{4}[a-z]?\)|\(\d{4}\)[,;]?)$")
SENT_BAD_LEAD = re.compile(r"^[^\w\"\u201c(]|^[a-z]")


def best_sentence(text: str, must=None, pattern=None) -> str:
    cands = sentences(text) or [text]
    scored = []
    for i, s in enumerate(cands):
        score = 0.0
        if must:
            hits = sum(1 for m in must if m.lower() in s.lower())
            if hits == 0:
                continue
            score += 2.0 * hits
        if pattern is not None and pattern.search(s):
            score += 3.0
        if MIN_QUOTE_CHARS <= len(s) <= MAX_QUOTE_CHARS:
            score += 1.0
        score += min(len(s), 200) / 1000.0
        scored.append((score, -i, s))
    if not scored:
        scored = [(0.0, -i, s) for i, s in enumerate(cands)]
    return max(scored)[2]


def clip(text: str, limit: int = MAX_QUOTE_CHARS) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    m = list(re.finditer(r"[.!?](?=\s|$)", cut))
    if m and len(cut) - m[-1].start() > 80:
        return cut[: m[-1].start() + 1].strip()
    return cut.rsplit(" ", 1)[0].strip()


def _indexed(lines):
    parts = []
    owner = []
    for pos, ln in enumerate(lines):
        piece = normalise(ln.text)
        if not piece:
            continue
        if parts:
            parts.append(" ")
            owner.append(owner[-1] if owner else pos)
        parts.append(piece)
        owner.extend([pos] * len(piece))
    return "".join(parts), owner


def locate(lines, quote: str):
    needle = normalise(quote)
    if not needle or not lines:
        return None
    hay, owner = _indexed(lines)
    at = hay.find(needle)
    if at < 0:
        return None
    start = owner[at]
    end = owner[min(at + len(needle) - 1, len(owner) - 1)]
    window = lines[start:end + 1]
    return (window[0].page, window[0].idx, window[-1].idx,
            sorted({l.page for l in window}))


class AnchorBook:
    """Assigns stable ids and resolves/validates quote anchors."""

    def __init__(self, doc: Doc):
        self.doc = doc
        self.records = {}
        self._n = 0

    def add(self, quote, paragraph=None, *, section="", page=None,
            lines=None, kind="paragraph", label=""):
        quote = clip(quote.strip())
        if not quote:
            raise ValueError("empty quote cannot be anchored")

        if paragraph is not None:
            section = section or paragraph.section_id
            pid = paragraph.pid
            window_lines = [l for l in self.doc.lines
                            if paragraph.line_start <= l.idx <= paragraph.line_end]
            found = locate(window_lines, quote)
            if found is not None:
                page, lo, hi, pages = found
                lines = (lo, hi)
                if len(pages) > 1:
                    page = pages[0]
            else:
                page = page if page is not None else paragraph.page_start
                lines = lines if lines is not None else (
                    paragraph.line_start, paragraph.line_end)
        else:
            pid = ""

        self._n += 1
        aid = "A" + str(self._n).zfill(4)
        rec = {
            "id": aid,
            "kind": kind,
            "section": section,
            "paragraph": pid,
            "page": page,
            "lines": list(lines) if lines else [],
            "quote": quote,
            "quote_sha256": sha(normalise(quote)),
            "label": label,
        }
        self.records[aid] = rec
        return rec

    def verify(self, rec):
        quote = normalise(rec["quote"])
        page = rec.get("page")
        lo, hi = (rec.get("lines") or [None, None])[:2]
        result = {"id": rec["id"], "page": page, "lines": rec.get("lines")}

        if not quote:
            result.update(status="failed", detail="empty quote")
            return result

        span = [l for l in self.doc.lines
                if lo is not None and hi is not None and lo <= l.idx <= hi]
        span_text = normalise(" ".join(l.text for l in span))
        span_pages = sorted({l.page for l in span})
        in_span = bool(span_text) and quote in span_text
        on_page = page in span_pages if page is not None else False

        hay, owner = _indexed(self.doc.lines)
        at = hay.find(quote)
        in_doc = at >= 0

        if in_span and on_page:
            status = "verified"
            detail = "quote sits inside the claimed line range, on the claimed page"
        elif in_span:
            status = "page_mismatch"
            detail = "quote found in the claimed lines but that range is on page(s) " + str(span_pages)
        elif in_doc:
            real_page = self.doc.lines[owner[at]].page if at >= 0 else None
            status = "line_mismatch"
            detail = "quote is on page " + str(real_page) + " but outside the claimed line range"
        else:
            status = "failed"
            detail = "quote not present in the parsed document text"

        result.update(status=status, detail=detail, in_document=in_doc)
        return result

    def verify_all(self):
        items = [self.verify(r) for r in self.records.values()]
        counts = {}
        for it in items:
            counts[it["status"]] = counts.get(it["status"], 0) + 1
        total = len(items)
        ok = counts.get("verified", 0)
        return {
            "anchors_total": total,
            "by_status": counts,
            "verified_ratio": round(ok / total, 4) if total else 0.0,
            "failed": [i for i in items if i["status"] != "verified"],
            "items": items,
        }
