---
name: evidence-led-writing
description: Draft, revise, translate, or audit scholarly introductions and related-work sections with claim-level citations, method-route comparisons, evidence-derived research gaps, and contribution-to-results alignment. Use for requests such as 写引言、整理相关工作、补引用、核对贡献、write an introduction, organize related work, verify citations, or align contributions with figures and experiments.
---

# Evidence-led introduction and related-work writing

Produce writing that can enter a manuscript and an audit trail that lets another researcher check it. The fixed case inputs, not this Skill, determine the topic, facts, requested sections, language, length, citation style, and output fields.

This Skill is discipline-independent and supports the requested output language and citation style; it includes explicit formal-writing rules for Chinese and English. Do not trigger it for whole-manuscript peer review, figure reproduction, or data analysis unless the requested deliverable includes introduction/related-work writing or its evidence audit.

## Non-negotiable rules

1. Read the actual `/input/case.json`, `/input/task.md`, and supplied materials. Never infer scientific content from a label, filename, or this documentation.
2. Preserve every original `output_contract` field and the actual `case_id` in `/app/output/result.json`. A generic schema is not a substitute for the case contract.
3. Do not invent references, metadata, findings, numbers, limitations, contributions, quotations, experiments, or completed checks. Unknown metadata stays absent or null and is disclosed when material.
4. Distinguish direct source findings, the author's inference, and unresolved uncertainty. A related-work limitation may be stated as a source finding only when that source supports it.
5. Derive each research gap from cited premises and align each contribution with target-paper methods, results, figures, tables, or explicitly proposed work. Do not convert a proposed method into an established result.
6. Follow the requested operation. A revision, translation, or structured-output task does not authorize an unrequested full-paper rewrite. Preserve source qualifiers, unfavorable results, and key numbers.

## Runtime workflow

Work under `/app/work`; place final editable artifacts and `result.json` under `/app/output`. Save an honest partial result early, then improve it in place.

### 1. Read the contract and initialize outputs

Read the case and task first. Identify the requested operation, audience, language, length, citation style, required sections, source files, and all output fields. Read `references/method.md` before drafting.

Initialize a contract-preserving partial result:

```bash
python /skills/weekly-skill/scripts/writing_audit.py init \
  --case /input/case.json \
  --work-dir /app/work \
  --output-dir /app/output
```

The command writes `/app/work/contract.json` and a new `/app/output/result.json`. To protect saved progress, it refuses to run if that result file already exists. It does not supply scientific content. If initialization fails, record the concrete error and create the required files with the available file tools rather than silently changing the contract.

### 2. Establish the evidence base

Inventory the supplied files and map each source to a stable `source_id`. Use the target paper for the present study's methods and contributions; use each cited work for claims about that work whenever its text is available.

For PDFs, prefer the provided parsed representation if one genuinely exists. Otherwise extract the actual PDF with `pdftotext -layout` into `/app/work/source_text/<source_id>.txt`, retaining page breaks. If extraction is empty or garbled, render only the necessary pages and use the available OCR route. Do not claim to have read inaccessible full text.

Record whether each source was read as full text, an abstract, metadata only, or a figure/caption. Save any externally retrieved text used as evidence as a UTF-8 text file under `/app/work/source_text/`; keep its URL and access level in the ledger. Do not treat search snippets as full-text verification.

Extract the target paper's actual research question, method, study scope, principal results, and figure/table locations before writing contributions. For prior work, capture the problem setting, method route, data/evaluation conditions, supported conclusion, and stated limitations. Short evidence quotes must be verbatim and contiguous in the extracted text, apart from whitespace normalization.

### 3. Build the analysis before prose

Create `/app/output/evidence_ledger.json` using the schema in `references/method.md`.

- **Background:** identify the concrete research trajectory, technical constraint, and unresolved problem. Avoid unsupported importance claims and chronological filler.
- **Related work:** group studies by problem setting, method route, or evaluation strategy. Compare at least two works on shared dimensions where possible; do not paste one summary per paper. A singleton group requires a stated reason.
- **Research gaps:** make premises explicit. Use a shared limitation, uncovered condition, or substantiated conflict; distinguish a demonstrated gap from the author's inference. Never infer that no prior work exists merely because it is absent from the supplied library.
- **Contributions:** write a small set of falsifiable statements linked to target-paper evidence. Match claim strength to the evidence: established results, preliminary findings, and proposed capabilities are different categories.

Every manuscript claim entered in the ledger must use an exact contiguous substring of the manuscript. Link citations by stable `cite_key`; link evidence by `source_id`, locator, and verbatim quote. Include comparison groups, gap-to-premise links, and contribution-to-evidence links.

### 4. Draft the requested editable artifact

Unless the task specifies another editable format, write `/app/output/manuscript.md` and `/app/output/comparison_matrix.md`.

For a full introduction/related-work request, integrate four connected components: research background, organized related work, research gap, and contributions. Use paragraphs for the scholarly argument; reserve lists for genuinely enumerable contributions or structured outputs. Put citations immediately after the specific claims they support. Include a consistent reference list with confirmed authors, year, title, and venue/source; include DOI or URL only when confirmed.

Follow the requested language and style. For Chinese academic prose, use impersonal constructions such as `本文` or `本研究`, full-width punctuation, precise disciplinary terminology, and restrained claim verbs. For English, use the target venue's conventions and avoid generic intensifiers. Preserve established symbols and abbreviations, defining them on first use.

For revision tasks, preserve unaffected text and record substantive changes. For bilingual tasks, keep numbers, citations, qualifiers, and contribution strength aligned across versions. For structured tasks, populate the requested structure without adding a surrogate manuscript that ignores it.

### 5. Audit separately from drafting

Run:

```bash
python /skills/weekly-skill/scripts/writing_audit.py audit \
  --manuscript /app/output/manuscript.md \
  --ledger /app/output/evidence_ledger.json \
  --report /app/output/audit_report.json
```

The checker verifies ledger structure, exact manuscript substrings, citation keys, core metadata, quote-to-source-text correspondence, group/gap/contribution links, and unresolved placeholders. It cannot judge whether a paraphrase is scientifically fair; perform that semantic review separately.

Revise unsupported or overstated prose and rerun the audit. Do not weaken a firm source result merely to make checking easier. If a quotation fails because extraction omitted text, return to the source; never edit the quote into a fabricated match.

### 6. Finalize the case-specific result

Populate every original contract field with the requested manuscript/content, paths, mappings, or structured data. Also retain honest `status`, `sources`, `uncertainty`, and `change_records` fields unless the original contract already provides exact equivalents; do not replace differently typed contract fields.

Use `status: complete` only when required writing and checks are complete. Use `partial` when usable material exists but evidence, metadata, rendering, or contract requirements remain unresolved. Use `failed` when no useful requested artifact could be produced. List material gaps and human-confirmation items under `uncertainty`; do not hide them in prose.

Declare final artifact paths relative to `/app/output`, then run:

```bash
python /skills/weekly-skill/scripts/writing_audit.py check-result \
  --case /input/case.json \
  --result /app/output/result.json \
  --output-dir /app/output
```

If Office, slide, or diagram output is requested, also create a real PDF or PNG preview with the available renderer. A Markdown manuscript and JSON tables do not require an artificial preview. Keep all declared artifacts editable where the format permits.

## Failure handling

- **Missing materials:** produce what the available evidence supports, identify the missing source and affected claims, and mark the result partial.
- **Empty reference library:** do not manufacture related work. Provide the target-paper-grounded parts if requested and state that external coverage could not be established.
- **Unavailable original text:** restrict claims to the evidence actually read; label abstract-only or metadata-only support. Do not attribute detailed limitations to unseen work.
- **Conflicting sources:** report the conflict with both locators; do not silently select the convenient version.
- **Unknown journal format:** use one consistent style permitted by the task and record the assumption. Do not ask format questions when a usable deliverable can be saved.
- **Unsupported gap or contribution:** remove or relabel it, then disclose the limitation if it prevents completion.
- **Tool failure:** preserve partial artifacts, record the failed operation, and continue independent checks that remain possible.

## Final semantic self-check

Before completion, confirm that the prose answers the case request; comparisons use common dimensions; each gap follows from its premises; each contribution corresponds to actual target-paper evidence; citations sit on the relevant sentence; metadata and numbers match the sources; scope qualifiers survive; and the final status reflects any unresolved items. Run both script checks on the final files, not on an earlier draft.

## Dependencies, portability, and maintenance

Version 1.0.0 requires Python 3 with the standard library only; no package installation or network access is needed by the checker. PDF extraction/rendering and OCR use tools supplied by the runtime, with honest fallback when unavailable. All text inputs and outputs are UTF-8. The documented `/skills/weekly-skill` path is the challenge installation location; in another host, resolve `scripts/writing_audit.py` and `references/method.md` relative to the actual loaded Skill directory rather than the process working directory.

When maintaining the Skill, change the workflow, ledger schema, and example together, keep `schema_version` explicit, and rerun a realistic positive fixture plus malformed-quote, missing-artifact, and contract-mismatch failure cases. Do not add prepared scientific answers or host-specific credentials as resources.
