# Evidence and writing method

## 1. Evidence model

Use separate records for source findings and writing decisions. A citation proves neither a gap nor a contribution by itself.

| Record | Required basis | Permitted wording |
| --- | --- | --- |
| Direct prior-work finding | Verbatim evidence from that work, at the access level actually read | State the reported result with its population, task, data, or experimental conditions |
| Target-paper result | Target-paper text, table, figure/caption, or supplied result artifact | Preserve the reported comparator, metric, conditions, qualifiers, and unfavorable outcomes |
| Cross-study comparison | Two or more source records sharing a comparison dimension | Compare only dimensions actually documented; avoid rankings based on incompatible evaluations |
| Research gap | Explicit premise claims plus a documented shared limitation, uncovered condition, or conflict | Mark the synthesis as the authors' inference when no source states the gap directly |
| Proposed contribution | Target-paper method or proposed-work evidence | Use `propose`, `develop`, `aim to`, or the appropriate Chinese proposed-work verb |
| Established contribution | Completed target-paper method/results evidence | State the result at the demonstrated scope, without extrapolation |
| Author judgment | Explicit reasoning and premises | Signal it as interpretation rather than source fact |
| Uncertainty | Named missing, conflicting, or inaccessible evidence | Identify the affected claim and the human decision required |

Full text, abstract, metadata, and figure/caption evidence are not interchangeable. Abstract-only support can establish what the abstract reports, not details that appear only in an unseen method or limitation section.

## 2. Reading and source records

Assign short stable identifiers such as `T01` for the target paper and `S01`, `S02`, and so on for other works. A source record should include:

- `source_id`, original file path or retrieved URL, title if known, and `access` (`full_text`, `abstract`, `metadata`, or `figure_caption`);
- the extracted-text path entered in `source_texts`;
- section, page, table, or figure locators used in evidence items;
- any extraction limitations, including unread pages or unresolved OCR.

Read the target paper's abstract, introduction, method, results, conclusion, and relevant figure/table captions before finalizing contributions. A contribution list based only on the abstract is incomplete when the full paper is available.

Read each prior work deeply enough to support the exact sentence being written. Do not copy the target paper's characterization of a third work as though the third work had been checked directly. If only that secondary characterization is available, either attribute it explicitly as secondary evidence or omit the detailed claim and disclose the coverage limit.

## 3. Comparison and gap derivation

Choose one primary grouping principle from the research problem: method route, problem setting, data regime, supervision, optimization strategy, evaluation protocol, or another dimension supported by the sources. Use secondary dimensions within a group only when they clarify a tradeoff.

A useful comparison matrix contains:

| Group | Shared problem/setting | Method route | Data and evaluation | Supported finding | Source-stated limitation | Inference/uncertainty | Citations and locators |
| --- | --- | --- | --- | --- | --- | --- | --- |

Do not manufacture missing cells with plausible details. Use an em dash in the displayed matrix for unavailable information and explain material omissions in the ledger.

Construct a gap as a short chain:

1. Identify two or more relevant premise claims, or justify a single-source gap.
2. State the shared boundary or tension without generalizing beyond the evidence.
3. Explain why that boundary matters for the target research question.
4. Link only the contribution that addresses that boundary. Do not claim that one experiment closes every aspect of a broad gap.

Absence from the supplied bibliography is not evidence of absence from the literature. Unless comprehensive-search evidence is supplied, write a bounded gap such as `the supplied studies do not evaluate ...` only if the output explicitly needs a corpus-bound statement; otherwise frame the synthesis as a motivation for the present study rather than a universal novelty claim.

## 4. Contribution alignment

For each contribution, record:

- a concise manuscript statement;
- type (`method`, `experiment`, `result`, `resource`, or `analysis`);
- strength (`proposed`, `established`, or `preliminary`);
- exact target-paper locators and evidence quotes;
- linked gap identifiers;
- the actual scope and comparator, where relevant.

Check both directions: every contribution has evidence, and every major claimed innovation is represented in the contribution set. Do not turn routine implementation details into separate headline contributions, and do not omit a negative or qualified result that changes the strength of a contribution.

## 5. Writing rules

For a full draft, the argument should progress from the specific problem and its technical stakes, through organized comparisons and their unresolved boundary, to the present study's response and evidence-aligned contributions. Related-work paragraphs should synthesize studies within each group and then distinguish groups; a sequence of unrelated paper summaries is insufficient.

Citations belong after the clauses they support. One citation at the end of a multi-claim paragraph is ambiguous when those claims come from different works. Use each reference for claims it actually supports. A reference list is not evidence that the corresponding in-text citation is accurate.

For Chinese formal academic prose, use the impersonal voice (`本文`, `本研究`, `本工作`) and full-width punctuation. Use `表明` or `证实` only for established results, `初步表明` for preliminary evidence, and `有望` for prospects. Use connectives such as `然而`、`为此`、`此外` and `因此` to expose the reasoning, while avoiding formulaic repetition. For English prose, use equivalent calibrated verbs and avoid promotional language.

Preserve exact numerical values and units from the sources. Do not silently reconcile different tasks, datasets, populations, or metrics. Translation must preserve hedges, negation, comparator direction, and citation placement.

## 6. Ledger schema

Save UTF-8 JSON. The following is a structural example with synthetic values, not scientific content to reuse:

```json
{
  "schema_version": "1.0",
  "mode": "full",
  "source_texts": {
    "T01": "/app/work/source_text/T01.txt",
    "S01": "/app/work/source_text/S01.txt"
  },
  "sources": [
    {
      "source_id": "T01",
      "origin": "/input/target.pdf",
      "access": "full_text",
      "title": "Synthetic target title"
    }
  ],
  "references": [
    {
      "cite_key": "example2024route",
      "authors": ["A. Example", "B. Example"],
      "year": "2024",
      "title": "Synthetic prior-work title",
      "venue": "Synthetic Journal",
      "doi": null,
      "url": null,
      "metadata_source_id": "S01",
      "metadata_basis": "full_text"
    }
  ],
  "claims": [
    {
      "claim_id": "C01",
      "text": "Exact manuscript sentence including its citation.",
      "kind": "related_work",
      "support": "direct",
      "citation_keys": ["example2024route"],
      "evidence": [
        {
          "source_id": "S01",
          "locator": "p. 2, Section 2",
          "quote": "Verbatim contiguous evidence from S01."
        }
      ],
      "note": ""
    }
  ],
  "groups": [
    {
      "group_id": "G01",
      "name": "Synthetic route A",
      "axis": "method route",
      "citation_keys": ["example2024route"],
      "comparison_dimensions": ["problem setting", "evaluation"],
      "claim_ids": ["C01"],
      "singleton_reason": "Only one supplied work uses this route."
    }
  ],
  "gaps": [
    {
      "gap_id": "GAP01",
      "statement": "Exact gap sentence from the manuscript.",
      "premise_claim_ids": ["C01"],
      "contribution_ids": ["CON01"],
      "status": "inferred",
      "rationale": "Explain the bounded synthesis from the premises."
    }
  ],
  "contributions": [
    {
      "contribution_id": "CON01",
      "text": "Exact contribution sentence or list item from the manuscript.",
      "kind": "method",
      "strength": "proposed",
      "evidence": [
        {
          "source_id": "T01",
          "locator": "Section 3, Figure 1",
          "quote": "Verbatim target-paper evidence."
        }
      ],
      "gap_ids": ["GAP01"]
    }
  ],
  "uncertainties": [],
  "change_records": []
}
```

Allowed claim kinds are `background`, `related_work`, `gap`, `own_method`, `own_result`, and `contribution`. Allowed support labels are `direct`, `inferred`, and `author_judgment`. A direct or inferred external claim requires evidence; an inferred claim also requires a note explaining the inference. Background and related-work claims require citations unless explicitly labeled `author_judgment`. Gap claims may inherit citations through their premise records, but the logical links must be explicit.

Paths in `source_texts` may be absolute runtime paths or relative to the ledger file. Evidence quotes are checked against those texts after Unicode compatibility and whitespace normalization. This check establishes textual presence, not the adequacy of a paraphrase.

Use `mode: full` for a complete introduction/related-work draft; the checker then requires at least one group, gap, and contribution. Use `mode: scoped` for a revision, translation, citation-only, or other deliberately limited operation.

For a scoped task, retain the ledger fields relevant to that operation. For example, a translation audit can map translated claims to the same evidence and record language-specific changes; a citation-only task can omit contribution objects when they were outside scope.

## 7. Result and change records

`result.json` must begin with the actual `case_id` and retain all fields from the case's `output_contract`, including nested structures where specified. Populate contract-defined types exactly. Add generic provenance fields only when doing so does not replace a contract-defined field of another type.

Recommended provenance values are:

- `status`: `complete`, `partial`, or `failed` (unless the case specifies another vocabulary);
- `sources`: source IDs, original paths/URLs, and access levels;
- `uncertainty`: objects with `item`, `affected_output`, `reason`, and `required_action` where possible;
- `change_records`: objects identifying the operation, location, reason, and supporting source for substantive changes;
- `artifacts`: relative paths to the manuscript, comparison matrix, ledger, audit report, and any requested rendered previews.

For a new draft, a change record can identify drafting and audit decisions. For a revision, preserve the original wording or an exact locator, the replacement, reason, and source. Do not log trivial stylistic noise at the expense of substantive provenance.
