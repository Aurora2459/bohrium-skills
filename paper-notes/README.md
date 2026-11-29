# README

`paper-notes` is a skill for turning a real research paper PDF into structured
notes that follow the paper's own sections, carry the five research fields, and
anchor every claim to a page and a verbatim quote that can be re-checked.

## Install

Python 3.10 or newer, plus PyMuPDF:

    pip install pymupdf

Verified on Python 3.12 with pymupdf 2.2. Nothing else is required; no network
access, no API key, no model call.

Optional: `pdftotext` (poppler) on PATH as a second backend. Without it, a PDF
PyMuPDF cannot open is reported as unreadable rather than silently half-read.

## Run

    python3 scripts/paper_notes.py --pdf PAPER.pdf --out OUT_DIR [--case case.json]

Writes `notes.md`, `notes.json`, `anchors.json`, `audit.json`, `result.json`,
`run.log` into OUT_DIR. Read `OUT_DIR/result.json` first: `status` is `success`, `partial`,
`refused` or `failed`, and `uncertainty[]` lists everything you must know before
quoting the notes.

## Files

| path | what it is |
|-|-|
| SKILL.md | the skill definition: when to use it, how, and its limits |
| scripts/paper_notes.py | command line entry point |
| scripts/score.py | score a notes file against the paper |
| scripts/compare.py | run baseline and skill on the same papers, print the gap |
| scripts/pn/ | the pipeline: extract, outline, brief, anchors, render, contract |
| environment/resources.yaml | the runtime contract: inputs, outputs, entrypoint, limits |
| references/field-dictionary.md | every output key, with its meaning |
| references/method.md | how each property is enforced, and how it is checked |
| references/example.md | one worked call, input to output |
| references/eval-comparison.json | the measured baseline-vs-skill comparison |
| examples/example-notes.json | trimmed excerpt of a real run, labelled as such |

## What "verified" means

Every anchor stores a page, a line range and the verbatim quote. Verification
re-extracts the PDF and confirms the quote is present on that page inside that
line range. Re-check a finished run without rebuilding it:

    python3 scripts/paper_notes.py --pdf PAPER.pdf --out OUT_DIR --verify-only

## Measured behaviour

On three real arXiv papers (a two-column NIPS paper, a two-column CVPR-style
paper, and a single-column ACL-style paper), scored by the same mechanical
scorer under the same extractor:

| paper | baseline | paper-notes | delta | alignment ground truth |
|-|-|-|-|-|
| attention (arXiv:1706.03762) | 0.0896 | 0.8885 | +0.7989 | PDF's own bookmarks |
| richhf (arXiv:2312.10240) | 0.0720 | 0.8589 | +0.7869 | PDF's own bookmarks |
| bert (arXiv:1810.04805) | 0.0918 | 0.9075 | +0.8157 | detected headings (self-check) |

Mean delta +0.80. The baseline is a template summarizer that reads the same PDF
with the same extractor and writes readable prose; rerun `scripts/compare.py` to
reproduce the table.

**What these numbers do and do not prove.** Read the last column. On two of the
three papers the file embeds its own bookmark tree, so the alignment score is
measured against a section list this tool did not produce -- that part is
independent evidence. On the third (BERT ships no bookmarks) the ground truth
falls back to our own heading detection, so its alignment component is a
consistency check, not independent. `compare.json` records this per paper under
`alignment.basis`, and `score.py` prints it, so the claim is checkable rather
than trustworthy.

The comparison measures structure, fields, provenance and reuse. It does not
measure whether the best sentence was chosen -- see `references/method.md`.

## Licence and maintenance

MIT. The pipeline is deterministic: the same PDF produces byte-identical
`notes.json` and `notes.md` on repeated runs, apart from timestamps in
`result.json`. Every refusal produces a `result.json` with a `reason` and a
`remedy`, so a caller never has to parse prose to find out what went wrong.
