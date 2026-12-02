---
name: method-experiment-evidence
description: >-
  Write, complete, or revise Methods and Experiments chapters from actual papers, code, configurations, logs, dataset documentation, and author notes while preserving fact-level provenance. Use for executable method steps, experimental settings, parameter/source alignment, dataset splits, controls, reproducibility, limitations, evidence ledgers, and author-confirmation questions. Especially applicable when /input/case.json and task.md define a structured scientific writing result. Do not use for language-only polishing, Introduction/Discussion-only writing, or requests to invent plausible experimental details without source material.
---

# Evidence-grounded Methods and Experiments

## Purpose and boundary

Turn scattered scientific records into an editable, executable, and auditable chapter. The agent performs semantic reading, reconciliation, and writing; `scripts/method_audit.py` performs deterministic source indexing, quotation checks, parameter-in-chapter checks, issue linkage, and result-field checks. Never describe deterministic checks as semantic proof.

The original task and `output_contract` override every default filename, heading, field, status term, language, and format in this Skill. Never add experimental facts from domain convention, smooth away conflicts, or submit a prepared answer. Follow `references/chapter-guide.md` for coverage and `references/evidence-schema.md` for machine-readable records.

## Workflow

### 1. Read the actual contract and save a partial result

1. Read `/input/task.md`, `/input/case.json`, and the real input inventory before choosing a structure. Record all original `output_contract` fields, including types and nesting. Do not replace them with this Skill's recommended fields.
2. Work under `/app/work`; deliver actual results under `/app/output`. Create `/app/output/result.json` early with the real `case_id`, all original contract fields, honest `partial` status, sources, uncertainties, and change records. Use contract-compatible empty values where necessary and identify current limits.
3. Follow the requested language, audience, venue, genre, length, citation style, and revision scope. If required files differ from the defaults below, use the required ones and retain equivalent provenance information.
4. Distinguish missing material, unreadable material, unsupported formats, permission failures, and execution failures. None means that the experiment itself was absent.

### 2. Index all supplied material

Resolve `<skill-dir>` as the actual loaded Skill directory, never the current working directory. Run:

```bash
python <skill-dir>/scripts/method_audit.py index \
  --input /input \
  --text-dir /app/work/source-text \
  --output /app/output/source-index.json
```

Repeat `--input` for additional real material directories. The index hashes each file and extracts UTF-8 text from common text/code formats and PDFs through `pdftotext` when available. It records per-file failures rather than treating an inventory as a successful reading.

For a failed PDF, use the runtime PDF text/render/OCR tools as appropriate. Save the actual extracted text under `/app/work/source-text`, update the corresponding index entry with its real path and extraction status, and retain an `extraction_error` issue if any relevant content remains unreadable. Do not invent page numbers, quotations, or text layers. For Office or other unsupported files, use the provided renderer/exporter and produce required PDF/PNG previews only for actual editable Office, slide, or diagram deliverables.

### 3. Read and reconcile before drafting

1. Read the relevant paper sections, supplements, configurations, command-line entry points, logs, environment files, and dataset documentation. Search is for navigation, not a substitute for reading enough context to establish scope.
2. Build `/app/work/fact-ledger.json` first, using the `facts`, `issues`, and `change_records` structure in `references/evidence-schema.md`. Assign stable `F...`, `I...`, and `C...` identifiers.
3. Cover all six requested dimensions where applicable: method steps; experimental setup; parameters; datasets and splits; controls and statistics; reproducibility and limitations. For each item, record its exact target and condition. Separate planned, configured, overridden, logged, and derived values.
4. Each supported fact needs a `source_id`, precise locator, and short continuous verbatim quote. For text, prefer one-based `L12` or `L12-L14` locators so the audit can check both quote and line range. Use PDF pages, JSON paths, section labels, or log event IDs when line locators are unsuitable.
5. Retain contradictory values as separate evidence and create a conflict issue. Command-line values override defaults only when the actual invocation is established. Never infer a seed, repetition count, dataset version, hardware model, baseline version, or statistical test because it is common.
6. Mark calculations as `derived`, with expression and input fact IDs. Mark unsupported candidates as `unverified` and keep them out of factual chapter prose. Missing information becomes a specific author question, not a guessed value.

### 4. Draft the editable chapter

Write `/app/output/methods_and_experiments.md` unless the task specifies another editable format. If DOCX or another non-text deliverable is required, also retain a synchronized UTF-8 Markdown source for the audit, render the actual requested file, and generate the required PDF/PNG preview; never pass a binary document to the text audit. Organize by scientific operations rather than by source file. Use continuous academic prose for the chapter body, reserving lists and tables for genuinely enumerable settings or steps.

For each relevant operation, state inputs, actions, outputs, and decision criteria. Keep training, validation, testing, proposed-method, and baseline conditions distinct. Include parameter values, units, precision, dataset versions, subset sizes and purposes, control comparability, metrics, repetitions, and statistical procedures only when supported. Make reproduction commands and environment details traceable; label reconstructed commands as suggestions that were not executed.

Use specific limitations tied to observed scope or failure scenarios. Missing documentation belongs in uncertainties and author questions, not automatically in scientific limitations. Preserve unfavorable results and source qualifiers. For revision tasks, preserve unaffected text and log before/after wording, reason, and fact IDs for every substantive change.

Populate each fact's `used_in` with the exact Markdown heading text where it appears. Ensure every `supported/derived` value marked as used occurs verbatim in the chapter. Save the finalized ledger as `/app/output/evidence.json`.

### 5. Make gaps actionable

Write `/app/output/questions.md` with every unresolved issue, grouped into:

- **Blocks reproduction**: missing command, data access, code revision, environment, split, or other condition that prevents execution;
- **Affects accuracy**: conflicting values, ambiguous scope, unsupported numeric claims, unreadable evidence, or uncertain baseline identity;
- **General clarification**: useful detail that does not block the current chapter.

Each question must name the affected step or parameter, source locations, and the decision needed from the author. Continue with supported content rather than waiting indefinitely for an answer. If no issues remain, state that explicitly.

### 6. Audit and repair

Run:

```bash
python <skill-dir>/scripts/method_audit.py audit \
  --index /app/output/source-index.json \
  --evidence /app/output/evidence.json \
  --chapter /app/output/methods_and_experiments.md \
  --questions /app/output/questions.md \
  --case /input/case.json \
  --result /app/output/result.json \
  --output /app/output/validation.json
```

The audit returns nonzero on errors and still writes a machine-readable report. Repair the underlying chapter, ledger, source mapping, or result and rerun; never delete errors from the report manually. Review numeric warnings individually: add source evidence, remove unsupported numbers, or document why a number is outside the factual ledger. A warning is not proof of an error, but an unresolved warning must not be described as checked.

If the automatic contract parser reports an unrecognized shape, manually compare every original field and nested requirement; the warning does not excuse missing fields. If a source quote fails because of PDF layout, choose a shorter genuinely continuous quote from the actual extraction rather than weakening the check.

### 7. Finalize an honest result

Update `/app/output/result.json` after the final audit. Preserve every original contract field and include real paths to the chapter, evidence ledger, questions, source index, and validation report in `artifacts` or the contract's corresponding fields. Mirror cited sources, unresolved issues, and change records into the result. The schema example is in `references/evidence-schema.md`.

Use a success status only when the requested artifact is complete, all applicable source evidence has been checked, and no unresolved issues remain. Use `partial` when useful results coexist with unresolved material gaps or failed checks; identify their exact effect. Use `failed` when the target artifact cannot be produced. Do not claim execution, reproduction, software state, scores, or scientific results that were not observed.

## Failure handling

- **Missing task or case file**: record the missing contract input and produce only supportable partial artifacts.
- **Unreadable source**: distinguish nonexistent, empty text layer, unsupported structure, OCR need, and permission denial; retain readable sources.
- **Source conflict**: preserve both claims and locators, create an unresolved issue, and avoid a unilateral correction.
- **Missing parameter or version**: leave it absent from factual prose and ask a targeted question; do not insert a default.
- **Audit failure**: save `validation.json`, repair the cause, and rerun within budget; otherwise deliver an honest partial result.
- **Insufficient time**: prioritize the contract-complete partial `result.json`, editable chapter, sourced core parameters, unresolved questions, and latest validation report.

## Minimal synthetic example

See `examples/synthetic-interface.md` for a clearly labeled synthetic input, invocation, and illustrative output. It demonstrates the interface only and must never be copied into an official case result.
