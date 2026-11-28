"""Data model for the paper-notes pipeline.

Everything a note can cite is addressable: a Line keeps the page it came from and
its position on that page, so a later verifier can walk the same document model and
confirm that a quoted span really sits where the anchor claims.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Line:
    text: str
    page: int          # 1-based
    x0: float
    y0: float
    x1: float
    y1: float
    size: float        # dominant font size on the line
    bold: bool
    block: int         # block index inside the page
    idx: int = -1      # global reading-order index, filled by outline

    @property
    def width(self) -> float:
        return self.x1 - self.x0


@dataclass
class Block:
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    lines: list[Line] = field(default_factory=list)

    @property
    def width(self) -> float:
        return self.x1 - self.x0


@dataclass
class Page:
    number: int
    width: float
    height: float
    columns: int
    blocks: list[Block] = field(default_factory=list)


@dataclass
class Paragraph:
    pid: str               # P<section_id>.<n>
    section_id: str
    page_start: int
    page_end: int
    line_start: int        # global line index range, inclusive
    line_end: int
    text: str


@dataclass
class Section:
    sid: str               # S0, S1, S1.1, ...
    number: str            # '1', '1.1', '' when unnumbered
    title: str
    level: int
    page: int
    line_start: int
    line_end: int = -1
    head_line_end: int = -1   # last line of the heading itself (excluded from body)
    parent: str = ""
    children: list[str] = field(default_factory=list)
    paragraphs: list[str] = field(default_factory=list)   # paragraph ids
    kind: str = "body"    # body | abstract | references | appendix | front


@dataclass
class Caption:
    kind: str              # table | figure
    label: str             # 'Table 1', 'Figure 2'
    text: str
    page: int
    line_start: int
    line_end: int
    section_id: str


@dataclass
class Doc:
    path: str
    backend: str
    pages: list[Page]
    lines: list[Line] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    paragraphs: list[Paragraph] = field(default_factory=list)
    captions: list[Caption] = field(default_factory=list)
    title: str = ""
    meta: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def section(self, sid: str) -> Section | None:
        for s in self.sections:
            if s.sid == sid:
                return s
        return None

    def paragraph(self, pid: str) -> Paragraph | None:
        for p in self.paragraphs:
            if p.pid == pid:
                return p
        return None

    def lines_of(self, start: int, end: int) -> list[Line]:
        return [l for l in self.lines if start <= l.idx <= end]
