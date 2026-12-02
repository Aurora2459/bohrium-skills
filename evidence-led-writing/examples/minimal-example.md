# Minimal synthetic invocation example

**This example is synthetic documentation, not a formal test case or a prepared scientific answer.** Replace every value with content from the actual case.

## Input

`/input/case.json`:

```json
{
  "case_id": "synthetic-demo-001",
  "output_contract": {
    "manuscript": {"type": "string", "description": "Path to the editable draft"},
    "source_mapping": {"type": "array", "description": "Claim-level evidence records"}
  }
}
```

`/input/task.md`:

```text
Using the supplied target paper and prior-work texts, write a brief introduction and related-work section in English. Use author-year citations.
```

Supplied material in this hypothetical invocation consists of a target paper and two prior-work texts. An actual run must inspect those files rather than assume their content.

## Invocation

```bash
python /skills/weekly-skill/scripts/writing_audit.py init --case /input/case.json --work-dir /app/work --output-dir /app/output
```

After reading the sources, create `manuscript.md`, `comparison_matrix.md`, and `evidence_ledger.json` under `/app/output`, following `references/method.md`. Then run:

```bash
python /skills/weekly-skill/scripts/writing_audit.py audit --manuscript /app/output/manuscript.md --ledger /app/output/evidence_ledger.json --report /app/output/audit_report.json
python /skills/weekly-skill/scripts/writing_audit.py check-result --case /input/case.json --result /app/output/result.json --output-dir /app/output
```

## Schematic output

The following is deliberately abbreviated and contains no real scientific claims:

```text
/app/output/
  manuscript.md           # Editable requested writing with placed citations
  comparison_matrix.md    # Route-level comparison with source locators
  evidence_ledger.json    # Claims, quotes, gaps, contributions, and changes
  audit_report.json       # Actual checker result; failures must be resolved
  result.json             # case_id + manuscript + source_mapping + provenance
```

A schematic `result.json` shape is:

```json
{
  "case_id": "synthetic-demo-001",
  "manuscript": "manuscript.md",
  "source_mapping": [
    {
      "claim_id": "C01",
      "source_id": "S01",
      "locator": "actual source locator in a real run"
    }
  ],
  "status": "partial",
  "sources": [],
  "uncertainty": ["Synthetic illustration only; no sources were read."],
  "change_records": ["Illustrative schema, not an executed result."],
  "artifacts": {
    "manuscript": "manuscript.md",
    "evidence_ledger": "evidence_ledger.json"
  }
}
```

The schematic status remains `partial`; documentation does not constitute execution or evidence.
