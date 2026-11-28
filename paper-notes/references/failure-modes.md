# Failure modes and the empirical envelope

Recorded from real runs, not from reasoning about what might go wrong. Each row
names the input, what the tool does, and how a caller should react.

## Refusals (no notes written, exit code 1)

| input | status / reason | what the run reports | caller should |
|-|-|-|-|
| 3-page PDF with no text layer (rendered images) | `refused` / `unreadable_pdf` | `0 characters over 3 pages` plus the OCR remedy | run `ocrmypdf`, then retry |
| PDF with AES-256 user password | `refused` / `unreadable_pdf` | `PDF is encrypted and needs a password` | supply an unlocked copy |
| file that is not a PDF (26 bytes of junk) | `refused` / `unreadable_pdf` | both backends' errors, named | re-download |
| no PDF anywhere on the search path | `refused` / `no_pdf_found` | `remedy` plus `checked[]`, every location searched | pass `--pdf` explicitly |
| several PDFs in one input dir | runs, but reads the alphabetically first | `uncertainty[]` and `run.log` name the file read and the ones ignored | pass `--pdf` to choose |

Each of these was produced by building the bad input and running the pipeline on
it, so the strings above are observed output rather than intended output.

## Degraded runs (notes written, `status: partial`, warnings in `uncertainty[]`)

| condition | what degrades | what still holds |
|-|-|-|
| two-column layout | paragraph breaks can interleave where a block spans the gutter | every quote still resolves to a page and a line range; the warning names the cause |
| no font signal (pdftotext fallback) | headings are found by numbered patterns only | anchor verification is unaffected; the warning says section anchoring is lower confidence |
| no detected headings | one section; every paragraph still parsed, anchored and quotable, but the five fields are usually `not_reported` because the section is not a chapter | measured on a synthetic 12-line page: 1 section, 1 paragraph, 1 verified anchor, `partial` because one section carries text |
| field with no matching sentence | that field is `not_reported`, notes are otherwise complete | the other fields stay quoted; `not_reported` alone does not force `partial` |

## Envelope

Tested on papers of 15, 16 and 19 pages, single-column and two-column, from
NeurIPS, CVPR-style and ACL-style templates, 0.8-16 MB, with and without arXiv
stamps on the first page.

| parameter | tested range | observed effect |
|-|-|-|
| page count | 15 to 19 | linear; about 1 s per paper, no memory growth |
| columns | 1 and 2 | two-column needs the gutter pass, otherwise order breaks |
| body font size | 10.0 to 10.9 pt | heading detection adapts; no fixed threshold in points |
| file size | 0.8 to 16 MB | no effect on extraction time beyond PDF parsing |
| quoted-sentence length | 30 to 460 chars | above 460 the quote is clipped at a sentence end |

## What is not covered

- Scanned papers. The tool refuses; it does not OCR. `ocrmypdf` is the named remedy.
- Handwriting and photographed pages.
- Non-English papers: they run, but the field cue phrases are English, so field
  coverage drops and is reported honestly as `not_reported`.
- Claims that exist only inside a figure image. There is no text to quote, so they
  do not appear. Captions are captured and anchored; the figure content is not.
- Table contents are not parsed into cells. The caption is anchored; the numbers
  inside the table are not extracted, so a table cannot be quoted as evidence.
- Correctness, novelty and importance of the paper. Out of scope by design.

## A note on the anchor ratio

`verified_ratio` is 1.0 on all three corpus papers. That is not a claim that the
quotes are the *best* sentences -- only that each one is present in the paper, on
the page and lines it claims. If a future edit breaks the quote, location or
page, the ratio drops and the failing anchor ids are printed in `run.log`.
