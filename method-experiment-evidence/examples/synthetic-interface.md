# Synthetic interface example

This example is synthetic and demonstrates only the interface. It is not an official case, formal test output, or scientific result.

## Input

`/input/case.json`:

```json
{
  "case_id": "synthetic-demo",
  "output_contract": {
    "fields": ["chapter", "status", "sources", "uncertainties", "change_records"]
  }
}
```

`/input/task.md`:

```text
Write an English Methods and Experiments chapter from the supplied configuration. Identify missing reproduction settings.
```

`/input/train.yaml`:

```yaml
optimizer: Adam
learning_rate: 0.001
epochs: 20
dataset: DemoVision-v1
train_samples: 800
validation_samples: 100
test_samples: 100
```

No random seed or independent-run count is supplied.

## Invocation

```bash
python <skill-dir>/scripts/method_audit.py index \
  --input /input \
  --text-dir /app/work/source-text \
  --output /app/output/source-index.json
```

After reading the actual indexed files, create the chapter, evidence ledger, questions, and contract-complete partial result. Then run:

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

## Illustrative output

Chapter excerpt:

```markdown
# Methods and Experiments

## Experimental setup

The configuration specifies Adam with an initial learning rate of 0.001 for 20 epochs.

## Dataset and splits

DemoVision-v1 contains 800 training, 100 validation, and 100 test samples in the supplied configuration.

## Reproducibility and limitations

The random seed and number of independent runs require author confirmation; no values are inferred here.
```

Evidence excerpt (the real `source_id` and line locator must come from the generated index):

```json
{
  "schema_version": "1.0",
  "case_id": "synthetic-demo",
  "facts": [
    {
      "fact_id": "F001",
      "category": "parameter",
      "claim": "The initial learning rate is 0.001.",
      "value": "0.001",
      "unit": null,
      "scope": "training configuration",
      "status": "supported",
      "evidence": [
        {"source_id": "S003", "locator": "L2", "quote": "learning_rate: 0.001"}
      ],
      "used_in": ["Experimental setup"]
    }
  ],
  "issues": [
    {
      "issue_id": "I001",
      "kind": "missing",
      "description": "The materials do not report a random seed or independent-run count.",
      "related_fact_ids": [],
      "source_ids": ["S003"],
      "affected_sections": ["Reproducibility and limitations"],
      "question": "Confirm the random seed and number of independent runs.",
      "resolved": false,
      "resolution": null
    }
  ],
  "change_records": []
}
```

Result excerpt:

```json
{
  "case_id": "synthetic-demo",
  "chapter": "/app/output/methods_and_experiments.md",
  "status": "partial",
  "artifacts": {
    "chapter": "/app/output/methods_and_experiments.md",
    "evidence": "/app/output/evidence.json",
    "questions": "/app/output/questions.md",
    "source_index": "/app/output/source-index.json",
    "validation": "/app/output/validation.json"
  },
  "sources": [{"source_id": "S003", "path": "/input/train.yaml"}],
  "uncertainties": [{"issue_id": "I001", "description": "The materials do not report a random seed or independent-run count."}],
  "change_records": []
}
```

The illustrative status is `partial` because two reproduction settings remain unconfirmed. A real run must include all contract fields, all cited sources, all applicable facts, actual hashes, and the actual validation outcome.
