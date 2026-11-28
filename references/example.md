# Minimal call example

**Everything below is excerpted from a real run, not a case result.** It exists
to show the interface end to end: what goes in, how it is called, what comes
back. `examples/example-notes.json` is a trimmed, renumbered slice of the same
run and carries an `example_notice` field saying so.

## Input

    corpus/attention.pdf      the paper the user supplied (arXiv:1706.03762)
    case.json                 optional

`case.json` is optional, and may carry more than this skill reads:

    {
      "case_id": "demo-attention",
      "pdf_path": "corpus/attention.pdf",
      "task": "summarize with section alignment and page anchors",
      "anything_else": "ignored"
    }

## Call

    python3 scripts/paper_notes.py \
        --pdf corpus/attention.pdf \
        --out out/attention \
        --case case.json

Exit code 0 means `success`; 1 means the run finished and wrote `partial` or
`refused`; 2 means an internal error. In all three cases
`out/attention/result.json` exists, so a caller can branch on the file rather
than on the exit code.

## Output, abridged

`out/attention/result.json`:

    {
      "schema": "paper-notes-result/v1",
      "case_id": "demo-attention",
      "status": "success",
      "reason": "ok",
      "paper": { "title": "Attention Is All You Need", "pages": 15 },
      "coverage": { "sections": 24, "sections_with_text": 23,
                    "fields_quoted": 5, "fields_total": 5,
                    "knowledge_points": 41, "captions": 7 },
      "evidence": { "anchor_total": 98, "anchor_verified": 98,
                    "anchor_failed": 0, "verified_ratio": 1.0,
                    "anchor_format": "p<page>:A#### -> verbatim quote, re-checked every run" },
      "uncertainty": [
        "two-column layout detected; reading order rebuilt by gutter.",
        "two-column pages: reading order was rebuilt from the gutter, so a few paragraphs may interleave; anchors stay checkable because they quote verbatim text"
      ]
    }

`out/attention/notes.md`, the field card:

| field | value | page | anchor |
|-|-|-|-|
| Research question / objective | In this work we propose the Transformer, a model architecture eschewing recurrence and instead relying entirely on an attention mechanism to draw global dependencies between input and output. | p2 | A0001 |
| Data / materials | For English-French, we used the significantly larger WMT 2014 English-French dataset consisting of 36M sentences and split tokens into a 32000 word-piece vocabulary [38]. | p7 | A0002 |
| Method and conditions | We trained the base models for a total of 100,000 steps or 12 hours. | p7 | A0003 |
| Main findings | On the WMT 2014 English-to-French translation task, our big model achieves a BLEU score of 41.0, outperforming all of the previously published single models, at less than 1/4 the training cost of the previous state-of-the-art model. | p8 | A0004 |
| Limitations and scope conditions | To improve computational performance for tasks involving very long sequences, self-attention could be restricted to considering only a neighborhood of size r in the input sequence centered around the respective output position. | p7 | A0005 |

Anchor A0004, resolved through `anchors.json`:

    {
      "id": "A0004",
      "kind": "field",
      "section": "S6.1",
      "paragraph": "S6.1.P1",
      "page": 8,
      "lines": [418, 420],
      "quote": "On the WMT 2014 English-to-French translation task, our big model achieves a BLEU score of 41.0, outperforming all of the previously published single models, at less than 1/4 the training cost of the previous state-of-the-art model.",
      "quote_sha256": "0ccf948634412a9b"
    }

Checking it by hand: `python3 scripts/paper_notes.py --pdf corpus/attention.pdf --out out/attention --verify-only`
re-extracts the PDF and confirms the quote sits on page 8 inside lines 418-420.
Change one word of the quote and the verdict becomes `failed`; keep the
quote and move the anchor to page 9 and it becomes `page_mismatch`. Both are
visible without reading the notes at all.

## Output when the input cannot be read

    {
      "schema": "paper-notes-result/v1",
      "status": "refused",
      "reason": "unreadable_pdf",
      "detail": "no usable text layer: 0 characters over 3 pages. This looks
                 like a scanned PDF; run OCR first, then retry.",
      "remedy": "if this is a scan, OCR it first (ocrmypdf in.pdf out.pdf) and
                 re-run; if it is encrypted, supply an unlocked copy",
      "outputs": []
    }

No notes file is written in that case, and the exit code is 1. That refusal is
the intended behaviour, and the reason `refused` is a distinct status
rather than an empty success.
