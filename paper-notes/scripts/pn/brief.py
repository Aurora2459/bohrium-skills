"""Fields and section summaries, each backed by a verbatim quote or marked absent.

The rule this module enforces: a field is never filled from a template. It is
filled from a sentence that the paper actually contains, and if no sentence
matches the field's cues the field reports status "not_reported" instead of
inventing prose. A reader can therefore trust that a filled field is quotable and
an empty one was looked for.
"""

from __future__ import annotations

import re

from .anchors import AnchorBook, best_sentence, clip, pretty, sentences
from .model import Doc, Paragraph, Section

# ---------------------------------------------------------------- definitions

FIELDS = [
    {
        "key": "research_question",
        "label": "Research question / objective",
        "hint": "What the paper sets out to establish, in the paper's own words.",
        "strong": ["we propose", "we present", "we introduce", "in this work", "in this paper",
                   "we aim", "we study", "we address", "our goal"],
        "weak": ["this paper", "this work", "we show"],
        "pattern": re.compile(r"\b(we (propose|present|introduce|study|address)|"
                              r"in this (paper|work)|aim|goal)\b", re.I),
        "sections": ["abstract", "introduction"],
    },
    {
        "key": "data",
        "label": "Data / materials",
        "hint": "Corpora, datasets, samples or inputs, with their sizes where stated.",
        "strong": ["dataset", "data set", "corpus", "benchmark", "training set", "test set",
                   "we collect", "annotators", "consists of", "images collected"],
        "weak": ["we use", "images", "samples", "split", "collected", "annotation"],
        "pattern": re.compile(r"\b(dataset|data set|corpus|benchmark|training set|test set|"
                              r"\d[\d,.]*\s*(k|m|images|samples|sentences|pairs|anthropomorph))\b",
                              re.I),
        "sections": ["abstract", "method", "experiments", "data", "collecting"],
    },
    {
        "key": "method",
        "label": "Method and conditions",
        "hint": "The mechanism plus the setting it was run under: hardware, schedule, hyper-parameters.",
        "strong": ["we train", "optimizer", "learning rate", "batch size", "architecture",
                   "we adopt", "we fine-tune", "we finetune", "gpus", "steps"],
        "weak": ["we use", "model", "layers", "heads", "loss"],
        "pattern": re.compile(r"\b(we train|we (adopt|use|fine-?tune)|architectur\w*|optimizer|"
                              r"learning rate|batch size|\d+\s*(gpus?|layers?|heads?|steps))\b",
                              re.I),
        "sections": ["method", "model", "approach", "training", "experiments", "predicting"],
    },
    {
        "key": "findings",
        "label": "Main findings",
        "hint": "The headline result with its number, since a result without its value is not checkable.",
        "strong": ["we achieve", "achieves", "outperforms", "outperform", "state-of-the-art",
                   "we find", "improves over", "surpasses", "we show that"],
        "weak": ["improve", "results show", "accuracy", "bleu"],
        "pattern": re.compile(r"\b(\d+\.\d+\s*(bleu|%|points?)|state[- ]of[- ]the[- ]art|"
                              r"outperform\w*|surpass\w*|we (find|show) that)\b", re.I),
        "sections": ["abstract", "results", "experiments", "conclusion"],
    },
    {
        "key": "limitations",
        "label": "Limitations and scope conditions",
        "hint": "What the claim does not cover, or the precondition that makes it hold.",
        "strong": ["limitation", "future work", "we leave", "remains an open",
                   "restricted to", "does not", "fail to", "we do not"],
        "weak": ["however", "only", "cannot", "assume", "unclear"],
        "pattern": re.compile(r"\b(limitation\w*|future work|we leave|remains? (an )?open|"
                              r"restricted to|we do not|fail(s|ed)? to)\b", re.I),
        "sections": ["limitations", "conclusion", "discussion", "conclusions"],
    },
]

MIN_SENT = 30
MAX_SENT = 460          # clip() shortens the quote; selection must not hide it
CONTRAST = re.compile(r"\b(yet|however|worse|fails?|struggl\w*|although|despite)\b", re.I)
LEAD_CONTRAST = re.compile(r"^\s*(yet|however|although|despite|but|while|whereas)\b", re.I)
TRAILING_NUMBER = re.compile(r"\s\d{1,2}\.?$")
CITATION_LEAD = re.compile(r"^\s*(\[\d|\d+\]|\d{4}\b|[A-Z][a-z]+ et al\.)")

SUMMARY_FIELDS = [
    ("purpose", ["we propose", "we present", "this paper", "we introduce", "aim", "goal",
                 "we study", "in this work"],
     re.compile(r"\b(we (propose|present|introduce|study|address)|this (paper|work)|"
                r"aim|goal)\b", re.I)),
    ("method", ["we use", "we train", "model", "architecture", "approach", "method",
                "we apply", "consists"],
     re.compile(r"\b(we (use|train|apply)|architectur\w*|method|model|approach)\b", re.I)),
    ("result", ["achieve", "improve", "outperform", "results", "show", "bleu", "accuracy",
                "state-of-the-art"],
     re.compile(r"\b(achiev\w+|improv\w+|outperform\w*|results?|show\w*|bleu|accuracy)\b", re.I)),
    ("conclusion", ["we conclude", "conclude", "in conclusion", "suggest", "demonstrate",
                    "show that", "therefore"],
     re.compile(r"\b(conclud\w+|suggest\w*|demonstrat\w+|show\w* that|therefore)\b", re.I)),
]


PRIOR_WORK = ("related", "prior work", "background", "literature review")


def _section_kind_match(section: Section, wanted: list[str]) -> int:
    """Rank a section for a field. Prior-work sections are demoted, not trusted.

    A subsection titled "Transfer Learning from Supervised Data" is *about*
    other people's data; matching it on the word "data" is how a field ends up
    quoting a citation instead of the paper's own materials.
    """
    low = (section.title or "").lower()
    demote = 12 if any(p in low for p in PRIOR_WORK) else 0
    for rank, key in enumerate(wanted):
        if key and key in low:
            return 100 - rank - demote
    if section.kind == "abstract":
        return 90 - demote      # the abstract states the headline result
    return 0


def _in_prior_work(doc: Doc, section: Section) -> bool:
    """True when this section or any ancestor is a related-work/background section."""
    seen = set()
    cur = section
    while cur is not None and cur.sid not in seen:
        seen.add(cur.sid)
        if any(p in (cur.title or "").lower() for p in PRIOR_WORK):
            return True
        cur = doc.section(cur.parent) if cur.parent else None
    return False


FALLBACK_RANK = 10


def _candidate_paragraphs(doc: Doc, wanted: list[str]) -> list[Paragraph]:
    """Body paragraphs, best-matching section first, prior work demoted.

    A section whose title does not name the field still gets a low rank: the
    paper's own method chapter may just be called "BERT" or "The Model".
    """
    scored = []
    for sec in doc.sections:
        if sec.kind in ("references", "front") or not sec.paragraphs:
            continue
        rank = _section_kind_match(sec, wanted) or FALLBACK_RANK
        if _in_prior_work(doc, sec):
            rank -= 60
        for pid in sec.paragraphs:
            p = doc.paragraph(pid)
            if p is not None and len(p.text) >= 40:
                scored.append((rank, p.line_start, p))
    scored.sort(key=lambda t: (-t[0], t[1]))       # best section first, then reading order
    return [p for _, _, p in scored]


def _fill_field(doc: Doc, book: AnchorBook, spec: dict) -> dict:
    paras = _candidate_paragraphs(doc, spec["sections"])
    if not paras:
        paras = [p for p in doc.paragraphs if p.section_id != "S0" and len(p.text) >= 40]

    best = None
    for index, p in enumerate(paras):
        for sent in sentences(p.text):
            if not (MIN_SENT <= len(sent) <= MAX_SENT):
                continue
            low = sent.lower()
            strong = sum(1 for c in spec["strong"] if c in low)
            weak = sum(1 for c in spec["weak"] if c in low)
            m = spec["pattern"].search(sent)
            if strong == 0 and (weak < 2 or m is None):
                continue                      # no strong cue: do not fill this field
            score = 3.0 * strong + 1.0 * weak + (2.0 + len(m.group(0)) / 40.0 if m else 0.0)
            if re.search(r"\d", sent):
                score += 0.8
            if 40 <= len(sent) <= 260:
                score += 0.6
            if CITATION_LEAD.match(sent):
                score -= 2.5      # "[52, 53] collected a dataset" describes prior work
            if re.search(r"(et al\.|\[\d+\]|arXiv:)", sent):
                score -= 0.4
            if spec["key"] == "findings":
                if LEAD_CONTRAST.match(sent):
                    score -= 5.0  # a sentence that opens with "Yet" is a caveat
                elif CONTRAST.search(sent):
                    score -= 2.0
                if TRAILING_NUMBER.search(sent):
                    score -= 3.0  # the sentence swallowed a section number
            score += 1.0 / (1.0 + 0.02 * index)   # earlier paragraphs read as more central
            if best is None or score > best[0]:
                best = (score, p, sent)

    if best is None:
        return {
            "key": spec["key"], "label": spec["label"], "status": "not_reported",
            "value": "",
            "note": "no sentence in the paper states this explicitly; left empty "
                    "rather than filled from a template",
            "anchor": None,
        }

    _, para, sent = best
    anchor = book.add(sent, para, kind="field")
    return {
        "key": spec["key"], "label": spec["label"], "status": "quoted",
        "value": pretty(clip(sent)),
        "section": para.section_id,
        "page": para.page_start,
        "anchor": anchor["id"],
        "note": spec["hint"],
    }


def build_brief(doc: Doc, book: AnchorBook) -> dict:
    fields = [_fill_field(doc, book, spec) for spec in FIELDS]
    filled = sum(1 for f in fields if f["status"] == "quoted")
    return {
        "title": doc.title,
        "fields": fields,
        "coverage": {
            "fields_total": len(fields),
            "fields_quoted": filled,
            "fields_not_reported": len(fields) - filled,
        },
        "captions": [_caption_note(book, c) for c in doc.captions],
    }


def _caption_note(book: AnchorBook, cap) -> dict:
    """A caption carries its own anchor: label, page and the first sentence."""
    text = clip(cap.text, 400)
    anchor = book.add(text, section=cap.section_id, page=cap.page,
                      lines=(cap.line_start, cap.line_end),
                      kind="caption", label=cap.label)
    return {
        "label": cap.label,
        "kind": cap.kind,
        "page": cap.page,
        "section": cap.section_id,
        "text": text,
        "anchor": anchor["id"],
    }


def build_section_notes(doc: Doc, book: AnchorBook) -> list[dict]:
    """One note per section, in the paper's order, with its own summary slots."""
    notes = []
    for sec in doc.sections:
        paras = [doc.paragraph(p) for p in sec.paragraphs]
        paras = [p for p in paras if p is not None]
        note = {
            "section_id": sec.sid,
            "number": sec.number,
            "title": sec.title,
            "level": sec.level,
            "page_start": sec.page,
            "page_end": (paras[-1].page_end if paras else sec.page),
            "kind": sec.kind,
            "parent": sec.parent if sec.parent != "S0" else "",
            "children": list(sec.children),
            "paragraph_count": len(paras),
            "word_count": sum(len(p.text.split()) for p in paras),
            "slots": {},
        }
        for name, cues, pattern in SUMMARY_FIELDS:
            if not paras or sec.kind in ("front", "references"):
                note["slots"][name] = {"status": "not_reported", "value": "", "anchor": None}
                continue
            best = None
            for p in paras:
                sent = best_sentence(p.text, cues, pattern)
                low = sent.lower()
                score = 2.0 * sum(1 for c in cues if c in low)
                if pattern.search(sent):
                    score += 3.0
                if 40 <= len(sent) <= 260:
                    score += 0.5
                if best is None or score > best[0]:
                    best = (score, p, sent)
            if best is None or best[0] < 2.0:
                note["slots"][name] = {"status": "not_reported", "value": "", "anchor": None}
                continue
            _, para, sent = best
            anchor = book.add(sent, para, kind="section_slot", label=name)
            note["slots"][name] = {
                "status": "quoted",
                "value": pretty(clip(sent)),
                "paragraph": para.pid,
                "page": para.page_start,
                "anchor": anchor["id"],
            }
        if all(s.get("status") != "quoted" for s in note["slots"].values()) and paras:
            lead = sentences(paras[0].text)
            if lead and 30 <= len(lead[0]) <= 460:
                anchor = book.add(lead[0], paras[0], kind="section_slot", label="topic")
                note["slots"]["topic"] = {
                    "status": "topic_sentence",
                    "note": "opening sentence of the section: its stated topic, not a "
                            "purpose/method/result/conclusion slot",
                    "value": pretty(clip(lead[0])),
                    "paragraph": paras[0].pid,
                    "page": paras[0].page_start,
                    "anchor": anchor["id"],
                }
        notes.append(note)
    return notes


STOP_LABELS = {
    "the", "this", "that", "these", "those", "however", "because", "although", "while",
    "results", "result", "table", "figure", "fig", "our", "we", "in", "to", "for", "and",
    "first", "second", "third", "finally", "moreover", "furthermore", "therefore", "thus",
    "note", "since", "given", "using", "here", "there", "it", "they", "both", "such",
}


def _point_label(sent, terms, quantity):
    # Prefer a term the sentence is about over the word it happens to start with.
    # terms[0] is nearly always the first word (However / Results / Our), and
    # labelling with it keys the whole index on discourse markers. Choose instead:
    # an abbreviation or a compound term, else the most-mentioned term, else the
    # quantity the sentence carries.
    first = sent.strip().split(" ")[0].strip(",.()")
    body = [t for t in terms if t.strip(",.()").lower() not in STOP_LABELS]

    def score(t):
        clean = t.strip(",.()")
        is_abbrev = clean.isupper() and len(clean) >= 2
        has_inner_cap = any(ch.isupper() for ch in clean[1:])
        return (1 if is_abbrev else 0,
                1 if (has_inner_cap or "-" in clean) else 0,
                sent.count(clean),
                1 if clean != first else 0,
                len(clean))

    if body:
        return max(body, key=score).strip(",.()")
    if quantity is not None:
        return quantity.group(0).strip()
    return first


def build_points(doc: Doc, book: AnchorBook, per_section: int = 3) -> list[dict]:
    """Knowledge points: named terms defined in the paper, plus quantified claims."""
    term_re = re.compile(r"\b[A-Z][A-Za-z0-9-]*(?:[ -][A-Z][A-Za-z0-9-]*){0,3}\b")
    quantity = re.compile(r"\d+(?:\.\d+)?\s*(?:%|BLEU|points?|times|x|k|M|GB|hours?|days?|"
                          r"steps?|layers?|heads?|GPU)", re.I)
    seen: dict[str, str] = {}
    points = []
    for sec in doc.sections:
        if sec.kind in ("references", "front"):
            continue
        taken = 0
        for pid in sec.paragraphs:
            if taken >= per_section:
                break
            p = doc.paragraph(pid)
            if p is None:
                continue
            for sent in sentences(p.text):
                if not (24 <= len(sent) <= 320):
                    continue
                terms = [t for t in term_re.findall(sent) if len(t) > 2]
                q = quantity.search(sent)
                if not (terms or q):
                    continue
                label = _point_label(sent, terms, q)
                if not label or label.lower() in STOP_LABELS or label.lower() in seen:
                    continue
                seen[label.lower()] = p.pid
                anchor = book.add(sent, p, kind="knowledge", label=label)
                points.append({
                    "id": "K" + str(len(points) + 1).zfill(3),
                    "label": label,
                    "text": pretty(clip(sent)),
                    "section": sec.sid,
                    "page": p.page_start,
                    "anchor": anchor["id"],
                    "has_quantity": bool(quantity.search(sent)),
                })
                taken += 1
                break
    return points
