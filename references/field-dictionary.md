# Field dictionary

This is the contract a consumer codes against. Every key below is produced by
every successful run; nothing here is optional. `scripts/pn/contract.py` validates
a run against this dictionary before it is written, and the violations list is
embedded in `notes.json` under `contract`.

## result.json

| key | type | meaning |
|-|-|-|
| schema | string | always `paper-notes-result/v1` |
| case_id | string | from `case.json` (`case_id` or `id`); empty if none supplied |
| input_identifiers | object | case_id, pdf_path, task -- what this run was asked to read |
| status | enum | `success` / `partial` / `refused` / `failed` |
| reason | string | machine-readable cause: `ok`, `low_confidence`, `no_pdf_found`, `unreadable_pdf`, `internal_error` |
| detail | string | one line a human can act on |
| remedy | string | what to do about a refusal; empty on success |
| checked | string[] | on `no_pdf_found`: every location that was searched |
| outputs | string[] | files written by this run |
| generated_at | ISO-8601 | UTC |
| wall_time_s | number | seconds spent |
| environment | object | python version, implementation version |
| sources | object | primary file plus the method used to read it |
| paper | object | title, pages |
| coverage | object | sections, sections_with_text, fields_quoted, fields_total, knowledge_points, captions |
| evidence | object | anchor_total, anchor_verified, anchor_page_mismatch, anchor_line_mismatch, anchor_failed, verified_ratio, anchor_format |
| uncertainty | string[] | everything a reader must know before quoting these notes |
| change_log | string[] | when the run started |

`status` semantics:

- `success` -- notes written and every anchor verified: zero failed, zero
  page/line mismatches. `detail` is then a plain count.
- `partial` -- notes written, but at least one anchor failed or resolved to a
  different page/line range, or the verified ratio is below 0.9, or fewer than
  three sections carry text. `detail` names each trigger explicitly, so a caller
  never has to guess which one fired.
- `refused` -- no notes were written. Deliberate: an unreadable input is reported,
  never summarized from its filename or metadata.
- `failed` -- internal error. `run.log` holds the traceback.

## notes.json

| key | type | meaning |
|-|-|-|
| schema | string | always `paper-notes/v1` |
| generator | object | name, version |
| source | object | path, title, pages, backend (`pymupdf` or `pdftotext`), body_font_size, case_id |
| source.toc_entries | int | number of sections the PDF declares in its own bookmark tree (0 when it ships none) |
| sections | Section[] | the paper's own sections, in reading order |
| brief | object | fields[] and captions[] |
| knowledge_points | Point[] | extractable claims with labels |
| anchors | Anchor[] | every quotable location referenced by the notes |
| verification | object | anchors_total, by_status, verified_ratio |
| uncertainty | string[] | same list as result.json |
| contract | object | ok, violations[] -- self-check against this dictionary |

### Section

| key | meaning |
|-|-|
| section_id | stable id: `S1`, `S2.1`, `S_abstract`, `S0` for front matter |
| number | the paper's own section number, empty string when unnumbered |
| title | the paper's own heading text |
| level | 1 for a top-level heading, 2 for a subsection, 0 for front matter |
| page_start / page_end | inclusive page range |
| kind | `body` / `abstract` / `appendix` / `front` |
| parent / children | section tree by section_id |
| paragraph_count / word_count | size of the section body |
| slots | object keyed by `purpose`, `method`, `result`, `conclusion`, plus an optional `topic` |

### Slot

| key | meaning |
|-|-|
| status | `quoted` / `topic_sentence` / `not_reported` |
| value | the sentence, verbatim except collapsed whitespace |
| anchor | anchor id, present only when a quote backs the slot |
| paragraph / page | where the sentence starts |
| note | present on `topic_sentence`: says this is the section's opening claim, not a slot |

`topic_sentence` is deliberately a different status from `quoted`. It marks a
section that states no separate purpose/method/result/conclusion, so a consumer
comparing slot fill rates is not misled into counting it as one.

### Field card (`brief.fields[]`)

| key | meaning |
|-|-|
| key | `research_question` / `data` / `method` / `findings` / `limitations` |
| label | display name |
| status | `quoted` / `not_reported` |
| value | the supporting sentence when `quoted` |
| section / page / anchor | where it came from |
| note | the field's own definition; on `not_reported`, why it is empty |

### Anchor

| key | meaning |
|-|-|
| id | `A0001`, unique within a run, stable for the same paper and version |
| kind | `field` / `section_slot` / `knowledge` / `caption` |
| section | owning section_id |
| page | 1-based page the quote starts on |
| lines | `[first_line, last_line]`, global reading-order indices |
| quote | verbatim text, whitespace collapsed, nothing else changed |
| quote_sha256 | first 16 hex chars of the normalised quote; detects edits |
| label | for knowledge points, the extracted term; for captions, the label |

### Point (`knowledge_points[]`)

| key | meaning |
|-|-|
| id | `K001` |
| label | the named term or quantity the point is about |
| text | the claim, verbatim |
| section / page / anchor | provenance |
| has_quantity | true when the claim carries a number |

## The anchor format

An anchor is written as `<id>` in the notes and resolved through `anchors.json`.
Read it as: file, page, line range, quote. To re-check one by hand:

    python3 scripts/paper_notes.py --pdf PAPER.pdf --out OUTPUT_DIR --verify-only

Verification re-extracts the PDF and confirms the quote is present on the claimed
page inside the claimed line range. Status is `verified` when it is, `page_mismatch`
or `line_mismatch` when it moved, `failed` when the text is gone.

## Anchor kinds, and why they are separate

`field` backs one of the five required fields; `section_slot` backs a per-section
slot; `knowledge` backs an extractable claim; `caption` backs a table or figure
label. Keeping them apart means a consumer can report field coverage, slot
coverage and point coverage without parsing labels, and a caption never gets
counted as evidence for a field.
