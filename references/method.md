# How it works, and how each claim about it is checked

Two things are being claimed here. First, the notes are aligned, complete and
traceable. Second, they are better than what a general agent produces on the same
paper under the same conditions. Neither claim is worth much as prose, so this
file records the mechanism and, for each property, the check that fails when the
mechanism breaks.

## 1. Reading the page

`scripts/pn/extract.py` takes text, geometry and font signal from the PDF text
layer, through PyMuPDF, with a `pdftotext` fallback that records the loss of font
signal in `uncertainty[]`.

Two-column reordering matters more than it looks. A two-column page is not read
left-to-right across the whole width: it is read down the left column, then down
the right one. Interleaving the two produces fluent-looking text made of
half-sentences from unrelated paragraphs, and such notes can still look correct.
So blocks are first separated into full-width spanning blocks and column blocks;
the spanning blocks cut the page into horizontal bands, and inside each band the
left column is read before the right. A page is called two-column only when at
least two blocks sit on each side of its midpoint, which keeps a single-column
page with an indented quotation from being split by mistake.

## 2. Finding the sections

`scripts/pn/outline.py` detects headings per text block, not per line. LaTeX
commonly emits the number and the title as separate lines (`3` / `Model
Architecture`), so a line-level detector sees a bare digit and discards it --
which is exactly how a paper ends up with three sections instead of twenty-four.

A block is a heading when it is bold or oversize, short, and either starts with a
section number in the paper's own scheme or matches an unnumbered heading word.
The id is then the paper's own number: a note can be checked against the printed
table of contents, which a synthetic id could not.

Paragraph splitting uses the left margin of the line's own column. Using a
page-wide margin breaks on two-column pages, where the right column starts near
the middle of the page and every line looks indented.

## 3. Filling the five fields without inventing anything

`scripts/pn/brief.py` fills a field only from a sentence containing one of that
field's **strong** cues. Weak cues alone are not enough. This is the rule that
stops the failure mode that matters most here: a paper that never discusses its
limitations must produce an empty `limitations` field, not a plausible sentence
about future work.

Three specific traps, each found by running the pipeline on a real paper:

1. **Prior work is not this paper's data.** A subsection titled "Transfer Learning
   from Supervised Data" matched the word `data` and supplied a sentence about
   *other people's* datasets. Sections whose title, or any ancestor's title,
   contains related/prior/background/literature are now demoted below the body text.
2. **A caveat is not the headline finding.** A sentence opening with "Yet," scored
   highest on result cues because it contained the most numbers. Caveat-led
   sentences are now penalised, and the abstract is preferred for the headline.
3. **A split sentence is not a quote.** "Vaswani et al. (2017) as well as guides."
   was cut after "al.", producing a quote that cannot be checked in context.
   Sentence splitting now holds together across abbreviations and citation years.

## 4. Anchors that a stranger can re-check

`scripts/pn/anchors.py`. An anchor is a page, a line range, and a verbatim quote.
The paragraph id is deliberately *not* the anchor: paragraph boundaries are our
segmentation guess, and a reader cannot verify a guess. A quote is source text.

After the quote is chosen, it is located again inside its paragraph to find the
minimal line window that contains it, so the recorded range is the quote's own
range rather than the whole paragraph's. That distinction is the difference
between `verified` and `page_mismatch` for a sentence in the middle of a
paragraph that spans a page break.

Normalisation folds typography only -- ligatures, curly quotes, dashes, runs of
spaces. It does not repair line-break hyphenation, because guessing whether
"fine- tuned" was "finetuned" would change the paper's characters and make the
quote un-checkable against the page.

## 5. Measuring the improvement instead of asserting it

`scripts/pn/baseline.py` is a competent template summarizer: it reads the same
PDF with the same extractor and writes the conventional Abstract / Introduction /
Method / Results / Conclusion prose. `scripts/pn/evaluate.py` scores any note set
on five mechanical checks -- alignment, fields, slots, traceability, reuse -- and
`scripts/compare.py` runs both conditions on the same papers.

The baseline is not a strawman dressed up to lose. It produces readable,
topically correct prose; what it cannot do is put a page number on a claim, keep
the paper's own section numbering, or say "the paper does not report this".
That is the whole measured difference, and it is the difference the course asks
about.

## 6. What the alignment score is measured against

The first version of this scorer compared the notes' section titles with the
sections this pipeline had detected -- the same list, twice. That is a
consistency check, and presenting it as evidence of alignment was wrong. It now
uses the only section list in the file that this tool did *not* infer: the PDF's
own bookmark tree (`doc.meta["toc"]`), read with `get_toc()`.

- `alignment.basis == "pdf_toc"` -- the ground truth is the paper's declared
  outline. Independent evidence.
- `alignment.basis == "detected_headings"` -- the file ships no bookmarks, so the
  fallback is our own detection and the component is a self-check. `score.py`
  prints which one applies, and `eval-comparison.json` records it per paper.

On the three corpus papers, two embed bookmarks and one (BERT) does not, so the
reported alignment improves are independent on two and a self-check on the third.
The traceability check keeps the same shape: the quote is taken from the PDF text
and then searched for in the same text. It proves the anchor resolves to a real
location; it cannot prove the quote is the *best* sentence.

## What the checks cannot see

These scores are mechanical, so they measure structure and provenance, not
understanding. A note set can score 0.9 while choosing a less central sentence
than a careful human reader would. The honest reading of a 0.80 gap is: the skill
makes provenance and completeness structural rather than lucky, and does not
claim to out-reason a human on which sentence matters most.
