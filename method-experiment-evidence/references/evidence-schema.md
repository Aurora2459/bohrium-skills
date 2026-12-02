# Evidence and result schema

This internal schema supports verification; the original case `output_contract` always takes precedence. Use UTF-8 for every JSON file. All identifiers and values below are synthetic interface examples, not answers to an official case.

## 1. Source index

Generate `source-index.json` with `scripts/method_audit.py index`. Each `sources[]` item contains:

- `source_id`: stable run-local identifier, such as `S001`;
- `path` and `relative_path`: actual input path and relative path;
- `sha256` and `size_bytes`: source-version checks;
- `extraction_status`: `ok`, `failed`, or `unsupported`;
- `text_path`, `line_count`, and `encoding`: available text-layer metadata;
- `error`: the specific extraction failure or required fallback tool.

A successful inventory does not imply that every source was read. Cite only sources actually inspected and relevant to the claim.

## 2. evidence.json

Top-level structure:

```json
{
  "schema_version": "1.0",
  "case_id": "synthetic-demo",
  "facts": [],
  "issues": [],
  "change_records": []
}
```

### 2.1 facts[]

Example item:

```json
{
  "fact_id": "F001",
  "category": "parameter",
  "claim": "The initial training learning rate is 0.001.",
  "value": "0.001",
  "unit": null,
  "scope": "training",
  "status": "supported",
  "evidence": [
    {
      "source_id": "S002",
      "locator": "L4",
      "quote": "learning_rate: 0.001"
    }
  ],
  "used_in": ["Experimental setup"]
}
```

Rules:

1. `category` is one of `step`, `setup`, `parameter`, `dataset`, `control`, `reproducibility`, `limitation`, `citation`, or `other`.
2. `status=supported` means directly supported by the source. Supply at least one `evidence` item whose quote is a continuous verbatim substring of the extracted source. Never substitute a paraphrase, concatenation, or cross-paragraph quotation.
3. Use `status=derived` only for reproducible calculations. Add `derivation: {"expression": "...", "input_fact_ids": ["F..."]}` and retain direct evidence for each input fact. Do not present a derived value as originally reported.
4. `status=conflicted` records incompatible sources. Supply at least two evidence items and link a corresponding `issues[]` record. Never collapse an unresolved conflict into one value.
5. `status=unverified` is reserved for candidates awaiting confirmation. Its `used_in` must be empty; do not include it as a factual statement in the chapter.
6. `value` may be a string, number, array, or `null`. When a `supported/derived` fact has `used_in`, every scalar in `value` must occur verbatim in the chapter. Preserve source precision rather than rounding for convenience.
7. Preserve the semantics of `unit` and `scope`. Create separate facts when the same number applies to training, validation, a baseline, or the proposed method.
8. Each `used_in` value is the exact text of a Markdown heading in the chapter, without leading `#`, such as `Experimental setup`. Use an empty array for facts not included in the chapter.
9. Prefer `L12` or `L12-L14` locators for one-based lines in extracted text. PDF pages, JSON paths, section labels, or log event IDs are also allowed. The script checks line ranges only for `L...` locators; every other locator must still support manual lookup.
10. One evidence item supports only what its quote covers. Split a sentence containing several independent parameters into separate facts rather than extending one quote beyond its evidence.

### 2.2 issues[]

Example item:

```json
{
  "issue_id": "I001",
  "kind": "missing",
  "description": "The materials do not report a random seed.",
  "related_fact_ids": [],
  "source_ids": ["S002"],
  "affected_sections": ["Experimental setup"],
  "question": "Confirm the random seed and the number of independent runs.",
  "resolved": false,
  "resolution": null
}
```

`kind` is one of `missing`, `conflict`, `ambiguous`, `extraction_error`, `permission`, `unsupported`, or `validation`. `description` identifies the affected fact, while `question` must be answerable by the author. Set `resolved=true` only when supported by case material or explicit author confirmation, and record the basis in `resolution`; never resolve a conflict by preference.

### 2.3 change_records[]

Retain records for both new writing and revision:

```json
{
  "change_id": "C001",
  "target": "Experimental setup/learning rate",
  "before": "0.01",
  "after": "0.001",
  "reason": "Aligned with the training configuration",
  "fact_ids": ["F001"]
}
```

For new content, use an empty string or `null` for `before`. Record removal of unfavorable results, numeric changes, terminology normalization, separation of experimental conditions, and substantive language edits. Do not retain only final prose while hiding material changes.

## 3. Chapter and question list

Write the default editable chapter to `methods_and_experiments.md`, following the task's required language, genre, structure, and length. Use ordinary Markdown headings. Bind facts to headings with `used_in`; retain full source evidence in `evidence.json`.

Copy every unresolved issue into `questions.md`, grouped by `blocks reproduction`, `affects accuracy`, or `general clarification`. If none remain, explicitly state that no confirmation is required rather than omitting the file.

## 4. result.json

Preserve every original `output_contract` field and include at least:

```json
{
  "case_id": "synthetic-demo",
  "status": "partial",
  "artifacts": {
    "chapter": "/app/output/methods_and_experiments.md",
    "evidence": "/app/output/evidence.json",
    "questions": "/app/output/questions.md",
    "source_index": "/app/output/source-index.json",
    "validation": "/app/output/validation.json"
  },
  "sources": [
    {
      "source_id": "S002",
      "path": "/input/train.yaml",
      "sha256": "the actual hash generated for this synthetic example"
    }
  ],
  "uncertainties": [
    {
      "issue_id": "I001",
      "description": "The materials do not report a random seed."
    }
  ],
  "change_records": ["full records identical to evidence.json"]
}
```

`status` must reflect the actual run. Use the contract's success value only when all requirements and checks pass; use `partial` when unresolved gaps remain but a useful artifact exists; use `failed` when the target artifact cannot be produced. If the original contract defines different status terms, retain those terms and explain them in the uncertainty and validation records.

Every cited source must be discoverable in `result.sources` by `source_id` or original path. Mirror all unresolved issues and change records in `result.json`; do not leave them only in the working directory.
