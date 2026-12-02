---
name: nanopublication-evidence
description: Decompose scientific paper findings into atomic, independently verifiable assertions; bind minimal verbatim evidence with page/paragraph/figure locators; preserve source/version provenance, uncertainty, and claim strength; validate and export machine-readable JSON, JSON-LD, TriG, or CSV. Use for Nanopublication generation, evidence-grounded research reading, claim/evidence alignment, scientific conclusion extraction with provenance, or verification of paper-derived claims. Not for unsupported knowledge completion, ordinary summaries that need no evidence, or cross-paper knowledge-graph merging that discards source-specific provenance.
---

# Nanopublication evidence workflow

Create an auditable set of scientific assertions from the actual material and complete the user's original reading task. Semantic decomposition is the Agent's responsibility; the bundled Python tool performs deterministic indexing, quotation resolution, structural checks, contract checks, and exports. Never replace actual reading with filename/domain assumptions, prepared examples, or unsupported external knowledge.

## Runtime and resources

- Set `SKILL_DIR` to the directory containing this `SKILL.md` (the challenge runtime installs it at `/skills/weekly-skill`). Resolve every resource from that directory, not from the current working directory.
- Python 3 and the Python standard library are sufficient for JSON/text/XML processing and export. `pdftotext` is used when available for PDF indexing. If it is absent or a page has no usable text layer, use the platform's PDF render/OCR tools; do not install software merely to conceal a missing input capability.
- Read `references/extraction-rules.md` before drafting assertions, `references/schema.md` when constructing the canonical payload, and `references/relations.json` when assigning relations. `examples/atomic-claims.jsonl` contains 20 explicitly synthetic reusable decomposition tasks; these are illustrations, not official cases or answer templates.

## 1. Discover the actual case and preserve its contract

In the challenge runtime, read `/input/case.json` and the actual `task.md` (normally `/input/task.md`). In other environments, use the paths supplied by the user. Identify the requested paper(s), sections, questions, translation/extraction scope, evidence limits, and **every original `output_contract` field**. Work under `/app/work` and place final artifacts under `/app/output` in the challenge runtime.

Run:

```bash
python "$SKILL_DIR/scripts/nanopub.py" case \
  --case /input/case.json --task /input/task.md \
  --output /app/work/case-report.json
```

Omit `--task` if that file is absent; do not infer its contents. Inspect the case report and the original files themselves. Discover material paths and file types from actual input values and directory contents. If multiple versions of one paper are supplied, treat them as distinct sources.

Create `/app/output/result.json` early with the original `case_id`, all original contract fields in their required nesting, honest `status: partial`, `sources`, `uncertainties`, and `changes`. State any still-unread material or unfinished fields. Improve this file incrementally so a later failure leaves an honest partial result. The original answer/translation/extraction remains primary; the nanopublication supplements it.

## 2. Read and index each source

Inspect bibliographic metadata in the document itself: title, ordered authors, year, version, DOI/PMID/other identifiers. Record only confirmed values and explain unavailable fields in `metadata_notes`. Do not treat a filename or topic label as scientific evidence.

For each supplied source, create an index:

```bash
python "$SKILL_DIR/scripts/nanopub.py" index \
  --input /input/actual-paper.pdf --source-id S1 \
  --metadata /app/work/S1-metadata.json \
  --output /app/work/S1.index.json
```

The metadata file is optional and must contain metadata actually read from the source. Supported direct inputs are PDF, UTF-8 text/Markdown, JATS/XML, and JSON text records. PDF page numbers are one-based physical PDF pages. The index records exact input SHA-256, text blocks, page/paragraph locators, and sparse-page warnings.

Read the full relevant text, including captions, tables, equations, supplements, and referenced definitions needed to interpret the claim. For a scanned or sparse page, render the actual page and use OCR or visual inspection. Set `extraction_method` to `ocr` or `visual`, give a precise figure/page locator and verification note, and retain a manual-review uncertainty. Never relabel OCR/visual content as automatically verified text.

## 3. Complete the requested task and draft atomic assertions

Apply `references/extraction-rules.md` literally:

1. Restrict extraction to the requested scope. Distinguish the paper's own results from prior-work statements it cites.
2. Split coordinated outcomes, independent comparisons, and causal chains until each assertion can be judged true or false independently. Do not split fixed compound names merely because they contain “and.”
3. Give each assertion one subject, one controlled directed relation, and one object/value. Preserve population, conditions, comparator, dose, time, model, assay, statistical scope, and negation whenever they affect truth.
4. Mirror `established`, `hedged`, `hypothesized`, or `not_assessable` source wording. Association is not causation; a non-significant result is not universal absence or equivalence.
5. For every assertion, bind the smallest **sufficient** contiguous quotation containing subject, relation, object/value, and essential qualifiers. Use multiple evidence records for noncontiguous support; never join them with fabricated ellipses.
6. Mark calculations, unit conversions, cross-passage synthesis, and cross-paper conclusions `inferred`, with derivation method and inputs. Direct numerical values must occur in their supporting quotation.
7. Deduplicate only when scope and provenance are identical. Keep same-named claims from different papers or versions source-specific. Record conflicts rather than silently selecting a winner.
8. Put genuinely absent, missing, unreadable, ambiguous, or conflicting information in `uncertainties`, with affected assertions and a human takeover point.

Construct `/app/work/nanopub.draft.json` using `references/schema.md`. Use top-level `sources`, deduplicated `evidence`, `assertions`, `uncertainties`, and `changes`; link assertions to evidence by IDs and roles. Confidence requires a categorical level and an evidence-based textual basis, never an invented percentage.

## 4. Resolve and validate evidence

Resolve verbatim text quotations to unique indexed blocks:

```bash
python "$SKILL_DIR/scripts/nanopub.py" resolve \
  --input /app/work/nanopub.draft.json \
  --index /app/work/S1.index.json \
  --output /app/work/nanopublication.json \
  --report /app/work/resolution-report.json
```

Repeat `--index` for additional sources. If a quotation is unresolved or ambiguous, return to the actual source: correct an inaccurate locator or copy the exact containing span. Do not weaken the quotation check by deleting evidence merely to obtain a passing report.

Then run:

```bash
python "$SKILL_DIR/scripts/nanopub.py" validate \
  --input /app/work/nanopublication.json \
  --index /app/work/S1.index.json \
  --output /app/output/validation.json
```

A nonzero validation exit is a failed result, not a formatting inconvenience. Fix all errors. Review every warning semantically, especially atomicity, short/overbroad evidence, potential duplicates, inferred confidence, and OCR/visual checks. Automated success establishes structural and quotation consistency, not scientific truth or completeness. If a case-specific relation is genuinely necessary, define a small extension vocabulary as specified in the extraction rules and pass `--relations /app/work/relations-extension.json`; record that extension in `changes`.

## 5. Export and check the case-level result

After valid semantic and deterministic review, export:

```bash
python "$SKILL_DIR/scripts/nanopub.py" export \
  --input /app/work/nanopublication.json \
  --validation /app/output/validation.json \
  --output-dir /app/output
```

This creates canonical JSON, JSON-LD, four-graph TriG, `claims.csv`, and an export manifest. The local digest IRI is not a digital signature, registration, or trusty URI.

Finalize `/app/output/result.json` with all original contract fields and the requested answer/translation/extraction. Include source/evidence locators and uncertainties in the fields requested by the case. When compatible, embed the canonical object under `nanopublication`; otherwise retain it as a companion artifact and document the mapping. Record only actual actions in `changes`.

Check the final file:

```bash
python "$SKILL_DIR/scripts/nanopub.py" check-result \
  --case /input/case.json --result /app/output/result.json \
  --output /app/output/contract-validation.json
```

Do not claim success if this check or scientific validation fails. A partial result must name its limits. Return a concise summary of the actual answer, number of assertions/evidence records, validation state, output paths, and unresolved items.

## Failure handling

- **Missing paper/file:** `missing_material`; identify the absent item and affected fields.
- **Read source but requested fact absent:** `not_reported`; identify the inspected scope.
- **Ambiguous or insufficient evidence:** `undetermined` or `partial`; do not force a claim.
- **Source disagreement:** retain both provenance chains and add `conflict`.
- **No text layer/garbled OCR:** render/OCR affected pages; if unresolved, add `unreadable` or `ocr_review` with page/figure.
- **Tool unavailable/failed:** add `tool_failure` with the actual error and manual next step; do not convert it into a scientific absence claim.
- **Contract ambiguity:** preserve original fields, add `contract_issue`, and explain any compatible mapping choice.

## Minimal synthetic invocation example

**Illustrative input only—not an official case:** `synthetic.txt` contains: “In synthetic assay X, Peptide P inhibited enzyme E, with IC50 = 24 nM.” The task asks for the key finding with evidence.

Index `synthetic.txt` as `S1`, then create one direct assertion with subject `Peptide P`, relation `inhibits`, object `enzyme E`, qualifier `conditions: assay X; IC50: 24 nM`, and a verbatim evidence quote containing the full sentence. Run `resolve`, `validate`, and `export` with the commands above, replacing paths with the synthetic fixture paths.

**Illustrative output only:**

```json
{
  "case_id": "SYNTHETIC-001",
  "status": "success",
  "answer": "Peptide P inhibited enzyme E in synthetic assay X (IC50 = 24 nM).",
  "assertion_summary": {
    "subject": "Peptide P",
    "relation": "inhibits",
    "object": "enzyme E",
    "evidence_id": "E001",
    "locator": {"paragraph_id": "S1:p000001"}
  },
  "sources": ["S1"],
  "uncertainties": [],
  "changes": ["Created and validated one synthetic assertion"]
}
```

This abbreviated example demonstrates the interface only. Actual canonical assertions must contain every field in `references/schema.md`, and actual case results must use the original `output_contract` rather than copying this example's fields.
