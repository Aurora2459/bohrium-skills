"""PDF -> Doc: text, geometry and font signal, in reading order.

Backends are tried in order of fidelity. Whichever one answers is recorded on the
Doc, because a degraded backend changes what the notes may honestly claim.
"""

from __future__ import annotations

import os
import re
import statistics

from .model import Block, Doc, Page, Line

MIN_CHARS_PER_PAGE = 40


class ExtractError(Exception):
    """Raised when no backend can turn the file into text."""


def _load_pymupdf(path: str):
    """Return (pages, backend_name) using PyMuPDF, or raise ImportError."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz  # type: ignore
    doc = fitz.open(path)
    if doc.needs_pass:
        raise ExtractError(
            "PDF is encrypted and needs a password; text cannot be read."
        )
    pages: list[Page] = []
    for pno in range(doc.page_count):
        page = doc[pno]
        raw = page.get_text("dict")
        blocks: list[Block] = []
        for bi, b in enumerate(raw.get("blocks", [])):
            if b.get("type") != 0:
                continue
            bl = Block(page=pno + 1, x0=b["bbox"][0], y0=b["bbox"][1],
                       x1=b["bbox"][2], y1=b["bbox"][3])
            for ln in b.get("lines", []):
                spans = [s for s in ln.get("spans", []) if s.get("text")]
                if not spans:
                    continue
                text = "".join(s["text"] for s in spans)
                if not text.strip():
                    continue
                sizes = []
                for s in spans:
                    sizes.extend([round(float(s.get("size", 0)), 1)] * len(s["text"]))
                size = statistics.mode(sizes) if sizes else 0.0
                bold = any(
                    ("bold" in str(s.get("font", "")).lower())
                    or (int(s.get("flags", 0)) & 16)
                    for s in spans
                )
                bl.lines.append(Line(
                    text=text, page=pno + 1,
                    x0=ln["bbox"][0], y0=ln["bbox"][1],
                    x1=ln["bbox"][2], y1=ln["bbox"][3],
                    size=size, bold=bold, block=bi,
                ))
            if bl.lines:
                bl.x0 = min(l.x0 for l in bl.lines)
                bl.x1 = max(l.x1 for l in bl.lines)
                blocks.append(bl)
        pages.append(Page(number=pno + 1, width=page.rect.width,
                          height=page.rect.height, columns=1, blocks=blocks))
    toc = _load_toc(doc)
    doc.close()
    return pages, "pymupdf", toc


def _load_toc(doc) -> list[dict]:
    """The PDF's own bookmark tree, if the producer embedded one.

    This is the only section list in the file that our heading detector did not
    infer, so it is the one thing we can check our sections against instead of
    against ourselves.
    """
    try:
        raw = doc.get_toc(simple=True)
    except Exception:                                    # noqa: BLE001
        return []
    out = []
    for level, title, page in raw or []:
        title = (title or "").strip()
        if title:
            out.append({"level": int(level), "title": title, "page": int(page)})
    return out


def _load_pdftotext(path: str):
    """Fallback via a poppler pdftotext binary: text only, no font signal."""
    import shutil
    import subprocess
    import tempfile

    exe = shutil.which("pdftotext")
    if not exe:
        raise ImportError("pdftotext not on PATH")
    with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as tf:
        out = tf.name
    try:
        subprocess.run([exe, "-layout", path, out], check=True,
                       capture_output=True, timeout=180)
        with open(out, "r", encoding="utf-8", errors="replace") as fh:
            raw = fh.read()
    finally:
        os.unlink(out)
    pages: list[Page] = []
    for i, chunk in enumerate(raw.split("\f")):
        if not chunk.strip():
            continue
        bl = Block(page=len(pages) + 1, x0=0, y0=0, x1=0, y1=0)
        for li, text in enumerate(chunk.splitlines()):
            if not text.strip():
                continue
            bl.lines.append(Line(text=text, page=len(pages) + 1, x0=0.0,
                                 y0=float(li), x1=float(len(text)), y1=float(li + 1),
                                 size=0.0, bold=False, block=0))
        if bl.lines:
            pages.append(Page(number=len(pages) + 1, width=0, height=0,
                              columns=1, blocks=[bl]))
    return pages, "pdftotext"


def _split_columns(page: Page) -> list[Block]:
    """Order a page's blocks into reading order, honouring a two-column gutter.

    Full-width blocks (a section heading, a spanning table) bound the page into
    bands; inside each band the left column is read before the right one.
    """
    blocks = [b for b in page.blocks if b.lines]
    if not blocks:
        return []
    text_left = min(b.x0 for b in blocks)
    text_right = max(b.x1 for b in blocks)
    text_width = max(text_right - text_left, 1.0)

    is_spanner = [b.width > 0.62 * text_width for b in blocks]
    mid = (text_left + text_right) / 2.0
    left = [b for b, sp in zip(blocks, is_spanner) if not sp and b.x1 <= mid * 1.02]
    right = [b for b, sp in zip(blocks, is_spanner) if not sp and b.x0 >= mid * 0.98]
    page.columns = 2 if (len(left) >= 2 and len(right) >= 2) else 1

    ordered: list[Block] = []
    band: list[Block] = []

    def flush() -> None:
        if not band:
            return
        if page.columns == 1:
            ordered.extend(sorted(band, key=lambda b: (b.y0, b.x0)))
        else:
            lc = [b for b in band if b.x0 < mid]
            rc = [b for b in band if b.x0 >= mid]
            ordered.extend(sorted(lc, key=lambda b: (b.y0, b.x0)))
            ordered.extend(sorted(rc, key=lambda b: (b.y0, b.x0)))
        band.clear()

    for blk, sp in zip(blocks, is_spanner):
        if sp:
            flush()
            ordered.append(blk)
        else:
            band.append(blk)
    flush()
    return ordered


_REFERENCES_HEAD = re.compile(r"^\s*(references|bibliography|works cited)\s*$", re.I)


def _truncate_at_references(doc: Doc) -> None:
    """Drop the reference list; the notes cite the paper, not its bibliography."""
    for i, ln in enumerate(doc.lines):
        if _REFERENCES_HEAD.match(ln.text.strip()) and ln.idx > len(doc.lines) * 0.4:
            doc.meta["references_start_page"] = ln.page
            doc.lines = doc.lines[:i]
            return


def extract(path: str) -> Doc:
    errors: list[str] = []
    pages: list[Page] = []
    backend = ""
    toc: list[dict] = []
    for loader, name in ((_load_pymupdf, "pymupdf"), (_load_pdftotext, "pdftotext")):
        try:
            loaded = loader(path)
            if len(loaded) == 3:
                pages, backend, toc = loaded
            else:
                pages, backend = loaded
            break
        except ImportError as exc:
            errors.append(f"{name}: unavailable ({exc})")
        except ExtractError:
            raise
        except Exception as exc:                       # noqa: BLE001
            errors.append(f"{name}: failed ({type(exc).__name__}: {exc})")
    if not pages:
        raise ExtractError("no PDF text backend could read this file: " + "; ".join(errors))

    doc = Doc(path=path, backend=backend, pages=pages)
    doc.meta["toc"] = toc
    for page in pages:
        for blk in _split_columns(page):
            doc.lines.extend(blk.lines)
    for i, ln in enumerate(doc.lines):
        ln.idx = i

    total = sum(len(l.text.strip()) for l in doc.lines)
    if total < MIN_CHARS_PER_PAGE * max(len(pages), 1):
        raise ExtractError(
            f"no usable text layer: {total} characters over {len(pages)} pages. "
            "This looks like a scanned PDF; run OCR first, then retry."
        )
    if backend != "pymupdf":
        doc.warnings.append(
            f"backend={backend}: no font signal, so heading detection falls back to "
            "numbered-heading patterns only; section anchoring is lower confidence."
        )
    if any(p.columns == 2 for p in pages):
        doc.warnings.append("two-column layout detected; reading order rebuilt by gutter.")
    _truncate_at_references(doc)
    return doc
