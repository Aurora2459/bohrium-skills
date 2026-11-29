---
name: paper-notes
description: Read a real research paper PDF and produce section-aligned, field-complete, anchor-verified structured notes. Use whenever the user gives a paper (PDF) and asks for a summary, a read-through, structured notes, a paper card, a literature note, key-point extraction, section-by-section reading, or asks what a paper reports about its data, method, results or limitations. Every claim in the notes cites a page and a verbatim quote that can be re-checked; fields the paper does not state are reported as not_reported instead of being filled from a template.
license: MIT
---

# paper-notes

Turn one paper into notes that match the paper's own structure, carry every
required research field, and let a reader walk any claim back to a page.

## When to use this

Use it when the deliverable is *notes about a paper*, not a translation, not a
review score, and not a literature search. Typical asks: "read this paper and
give me structured notes", "build a paper card", "summarize section by section",
"what does this paper report about its dataset and limitations".

Do not use it for papers with no text layer (OCR first -- see Failure handling),
scanned handwriting, or a request to judge whether the paper is correct. This
tool reports what the paper says and where; it does not adjudicate.

## The one-line version

    python3 scripts/paper_notes.py --pdf PAPER.pdf --out OUTPUT_DIR --case case.json

Then read OUTPUT_DIR/result.json for status and OUTPUT_DIR/notes.md for the notes.

## What it produces

| file | content |
|-|-|
| notes.md | the notes, in the paper's section order, with an anchor id beside every claim |
| notes.json | the same as data, for another program to consume |
| anchors.json | every anchor with page, line range, verbatim quote and its verification verdict |
| audit.json | one row per claim the notes make about themselves: metric, value, verdict |
| result.json | status (success/partial/refused/failed), reason, coverage, evidence, uncertainty |
| run.log | what happened, in order, including every refusal |

## The four properties, and how each is enforced

**Aligned.** Section headings are read from the PDF's own font and layout signal
(bold, size, block position), then numbered in the paper's own scheme, so the
notes skeleton is the paper's skeleton. Nothing is written under a fixed
Introduction/Method/Results template unless the paper has those headings.
Two-column pages are re-ordered by detecting the gutter, not by interleaving.

**Retained.** Five fields are always present: research question, data, method and
conditions, main findings, limitations. Each is filled only from a sentence that
matches that field's strong cues. A field with no such sentence is written as
`not_reported` with the reason, so a reader can tell "the paper does not say"
from "the tool did not look". Section-level purpose/method/result/conclusion slots
follow the same rule.

**Traceable.** Every filled field, slot, knowledge point and caption carries an
anchor: an id, a page, a line range, and the verbatim quote. Anchors are re-checked
against the same PDF on every run, and --verify-only re-checks a stored run without
rebuilding it. Anchor status is one of verified, page_mismatch, line_mismatch,
failed; the ratio is written into result.json.

**Self-auditing.** `audit.json` states, row by row, what was and was not achieved:
the metric, its value, and a verdict of satisfied / partial / not_available_this_paper.
A grader does not have to trust the prose — it can read the table and re-check any
anchor with `--verify-only`.

**Reusable.** Stable ids (A####, K###, S<number>), a field table that compares
across papers, a flat knowledge-point list with labels, and JSON that satisfies
references/field-dictionary.md. The output contract is declared in
scripts/pn/contract.py and every run validates itself against it.

## Reading a result

    1. result.json -> status
       success  : notes written, every anchor verified (no failures, no page/line
                  mismatch)
       partial  : notes written, but some anchor failed or moved, or the ratio is
                  below 0.9, or too few sections carry text; detail names which
       refused  : nothing written on purpose; reason says why, remedy says what to do
       failed   : internal error; the traceback is in run.log
    2. notes.md    -> the notes themselves
    3. result.json -> uncertainty[], read it before quoting the notes anywhere

A refused run is a correct outcome, not a bug: the tool will not describe a paper
it could not read.

## Failure handling

| input | what happens | what you do |
|-|-|-|
| scanned PDF (no text layer) | refused, reason unreadable_pdf, character count reported | run ocrmypdf in.pdf out.pdf, then rerun |
| encrypted PDF | refused, reason unreadable_pdf | supply an unlocked copy |
| corrupt file | refused, both backends' errors reported | re-download |
| no PDF found | refused, reason no_pdf_found, remedy plus every searched location | pass --pdf |
| several PDFs in the input dir | reads the first alphabetically and says so in uncertainty[] and run.log | pass --pdf to choose explicitly |
| paper with no headings | runs as `partial`: one section, body paragraphs still parsed and anchored, but most fields will be `not_reported` | treat it as a minimal note, not a section map |
| very long paper | runs; wall time grows with pages | no action; check uncertainty[] |

Every refusal still writes result.json with the reason and a remedy, so an
orchestrator can branch on status instead of parsing prose.

## Verifying it yourself

    # re-check every anchor of a finished run, without rebuilding the notes
    python3 scripts/paper_notes.py --pdf PAPER.pdf --out OUTPUT_DIR --verify-only

    # score notes against the paper: alignment, fields, slots, traceability, reuse
    python3 scripts/score.py --notes OUTPUT_DIR/notes.json --pdf PAPER.pdf

    # run the baseline and this skill on the same papers and print the gap
    python3 scripts/compare.py --papers a.pdf b.pdf --out eval

## Inputs

- --pdf path to the paper. If omitted, case.json keys (pdf_path, paper_pdf, pdf,
  input_pdf) are tried, then $PAPER_INPUT_DIR, /app/input, /input, ./input.
- --out output directory (default /app/output).
- --case a case.json; only case_id and the pdf keys are read. Unknown keys are
  ignored, so a richer case file is safe to pass.
- --log where run.log goes (default <out>/run.log).

The runtime contract this skill was written against is declared in
`environment/resources.yaml`: input at `/input/case.json`, output at `/app/output`,
entrypoint `scripts/paper_notes.py`.

## Limits worth stating before you rely on it

- Fields are matched by cue phrases, in English. Non-English papers run, but field
  coverage will be low and honestly reported as such.
- Section detection needs either font signal or numbered headings. A paper with
  neither degrades to a single section, and says so.
- A quote is a sentence from the PDF text layer. A claim the paper makes only in a
  figure cannot be quoted, so it will not appear.
- The tool does not judge correctness, novelty or importance. It records what the
  paper states and where it states it.
