# Minimal synthetic example

This example explains the interface. It is **not** an official case, a fetched source, or a benchmark result. The records and manuscript below are synthetic.

## Input

`manuscript.md`:

```markdown
# Synthetic study

The first observation was replicated [2]. A later observation [1] needs review.

## References

[1] B. Example. Later synthetic observation[J]. Synthetic Journal, 2024.
[2] A. Example. First synthetic observation[J]. Synthetic Journal, 2023. DOI: 10.0000/synthetic-a.
```

`library.bib`:

```bibtex
@article{later,
  title = {Later synthetic observation},
  author = {B. Example},
  journal = {Synthetic Journal},
  year = {2024},
  doi = {10.0000/synthetic-b}
}
@article{first,
  title = {First synthetic observation},
  author = {A. Example},
  journal = {Synthetic Journal},
  year = {2023},
  doi = {10.0000/synthetic-a}
}
@misc{context,
  title = {Synthetic background record},
  author = {C. Example},
  year = {2025},
  note = {SYNTHETIC EXAMPLE; not a real publication}
}
```

The DOI strings use a deliberately non-real prefix and must not be sent out as a verification assertion.

## Invocation and plan

Resolve `SKILL_DIR` to the loaded Skill directory, then inspect:

```bash
python "$SKILL_DIR/scripts/citation_ledger.py" inspect \
  --manuscript manuscript.md --library library.bib --input-dir . \
  --out out --work work-inspect
```

Suppose inspection maps the old entries to UIDs `library.bib::later` and `library.bib::first`. The following plan adds the third supplied record to the exact second-sentence anchor and requests a cited-only numeric bibliography:

`plan.json`:

```json
{
  "citation_style": "numeric",
  "reference_style": "gbt7714",
  "bibliography_scope": "cited",
  "citation_actions": [
    {"action": "add", "citation_id": "C0002",
     "uids": ["library.bib::context"]}
  ],
  "required_actions": ["renumber", "dedupe", "format"]
}
```

Apply offline because the synthetic identifiers are intentionally not real sources:

```bash
python "$SKILL_DIR/scripts/citation_ledger.py" run \
  --manuscript manuscript.md --library library.bib --input-dir . \
  --plan plan.json --out out --work work-run
```

## Illustrative output only

The following excerpt illustrates the expected interface semantics; inspect actual generated files rather than treating this block as a successful run log:

```markdown
The first observation was replicated [1]. A later observation [2, 3] needs review.

## References
[1] A. Example. First synthetic observation[J]. Synthetic Journal, 2023. DOI: 10.0000/synthetic-a.
[2] B. Example. Later synthetic observation[J]. Synthetic Journal, 2024. DOI: 10.0000/synthetic-b.
[3] C. Example. Synthetic background record[Z], 2025.
```

`citation-map.json` retains original numbers and new numbers by occurrence UID, while `result.json` retains input sources, uncertainty, errors and changes. For a case with `case.json`, always include `--case /input/case.json` and finish with the contract-materialisation step described in `SKILL.md`.
