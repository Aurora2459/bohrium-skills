"""A baseline summarizer, held to the same input and the same budget.

This exists so the improvement can be measured rather than asserted. It is a
faithful stand-in for what a general agent does when asked to "summarize this
paper": read the text, emit the conventional template headings, write fluent
sentences, cite nothing in particular. It is deliberately competent at prose and
deliberately blind to structure and provenance.
"""

from __future__ import annotations

import re
import sys

from .anchors import sentences
from .extract import extract
from .outline import build as build_outline

TEMPLATE = [
    ("Abstract", ["abstract", "we propose", "this paper", "we present"]),
    ("Introduction", ["introduction", "recent", "in this work", "motivat"]),
    ("Method", ["method", "model", "architecture", "we train", "approach"]),
    ("Results", ["result", "achiev", "improv", "outperform", "accuracy", "bleu"]),
    ("Conclusion", ["conclusion", "conclud", "future work", "summar"]),
]


def build_baseline(pdf: str) -> dict:
    doc = extract(pdf)
    build_outline(doc)
    text_pool = [p for p in doc.paragraphs if p.section_id != "S0" and len(p.text) > 60]

    sections = []
    for name, cues in TEMPLATE:
        picked = []
        for p in text_pool:
            for sent in sentences(p.text):
                low = sent.lower()
                if any(c in low for c in cues) and 50 <= len(sent) <= 260:
                    picked.append(sent)
                    break
            if len(picked) >= 3:
                break
        sections.append({
            "section_id": "",
            "number": "",
            "title": name,
            "level": 1,
            "slots": {n: {"status": "prose", "value": picked[i] if i < len(picked) else "",
                          "anchor": None}
                      for i, n in enumerate(("purpose", "method", "result", "conclusion"))},
            "paragraph_count": len(picked),
        })

    return {
        "source": {"path": pdf, "title": doc.title, "pages": len(doc.pages)},
        "sections": sections,
        "brief": {"fields": [], "captions": []},
        "knowledge_points": [],
        "anchors": [],
        "verification": {"anchors_total": 0, "by_status": {}, "verified_ratio": 0.0},
        "uncertainty": ["baseline emits no anchors and no page numbers"],
        "_doc": doc,
    }
