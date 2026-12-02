# Method, boundaries, and audit model

## 1. Responsibility boundary

Citation Ledger manages the citation graph of an existing manuscript and bibliography. It is not a literature-search recommender, a scientific fact checker, or a general manuscript rewriter. Three identifiers have different roles:

- **UID** identifies a supplied record, including source filename and original key; aliases remain traceable after merging.
- **RID** identifies the deduplicated record entity and is independent of its displayed number.
- **C####/N####** identifies a citation occurrence in the inspected/modified manuscript, not merely a reference number.
- **Q####/EXT…** identifies an actual online query or registered quote-bearing source record.

Changes bind these identifiers to an exact anchor, before/after values and evidence. Final numbering is a presentation layer, not the only identity of a work.

## 2. Deterministic and semantic division

The scripts parse libraries and manuscripts, resolve supplied mappings, copy input snapshots, apply non-overlapping edits, compute first-appearance order, regenerate reference lists, serialize formats and test evidence substrings. They deliberately do **not** infer scientific support from keywords or write a fictional “verified” result.

The Agent must decide which proposition needs support, which supplied work is topically and evidentially appropriate, whether two versions represent the same scientific work, and whether a source directly supports each atomic claim. These decisions are supplied in `plan.json`, so they can be inspected before application and audited afterward.

## 3. Safe duplicate rules

DOI normalization removes a DOI URL/`doi:` prefix, normalizes Unicode, ignores letter case and strips common external field punctuation. It does not strip legal internal DOI characters.

A same-normalized-DOI pair is automatically merged only when title and first-author evidence are compatible and year differences do not exceed the online/print tolerance (one year). Missing titles are not treated as conflicting. Extremely divergent titles, different first authors or large year conflicts reject the automatic merge, even when the DOI strings agree.

For records without DOI, automatic merge requires an exact normalized title plus either:

1. matching first author and year without conflicting journal/booktitle/publisher; or
2. matching journal, volume and pages.

Different DOI values never merge because of title similarity alone. A candidate keyed by title alone remains a candidate. A preprint/formal-version or conference/journal relationship is not automatically considered an identical manifestation; it needs publisher/repository evidence, an explicit version/link decision and renewed claim review. Field unions retain the canonical value and record conflicting alternates in `merge-log.json`; later values do not silently overwrite earlier ones. Alternate version DOIs are stored in `x_alternate_doi` when a version merge is explicitly authorized.

This conservative strategy may leave true duplicates unmerged when metadata are sparse. That limitation is preferable to merging different studies.

## 4. Citation recognition and numbering at insertion positions

Recognized explicit forms include `[[cite:key]]`, Pandoc `[@key; @other]` and LaTeX `\cite{key,other}`. Numeric forms include brackets, comma/semicolon groups and ranges, plus HTML `<sup>` groups. Old reference numbers are linked to UIDs from an exact DOI in each listed entry or a unique title-in-entry match; otherwise `number_map` must supply the relationship.

Code fences, inline code, inline/display math and the bibliography region are protected. Numeric spans containing zero or lacking any bibliography-linked number remain ordinary text and are listed as ambiguous candidates. `[1,2]` can still be genuinely ambiguous when both are valid reference numbers; inspect its context and use `ignore_citation_ids` only after review. Never transform arbitrary numbered lists or intervals with global replacement. Duplicate old bibliography numbers are rejected. When an original entry contains a DOI, only an exact DOI match is accepted automatically—title fallback is disabled. Unnumbered author–date entries are matched independently; unique entries can be preserved with `original_plus_cited`, while unresolved entries require `reference_entry_bindings` by original line or an explicit `cited`/`all` scope. Preservation mode stops rather than silently dropping an unresolved original entry.

All citation edits are based on original occurrence IDs or exact anchors. Duplicate anchors without an explicit occurrence are rejected. Edits must not overlap. Repeating an insertion already satisfied at the same anchor is a recorded no-op instead of a duplicate citation.

After modifications, the engine traverses prefix and suffix in final document order, assigns each distinct UID its first-appearance number, sorts multi-record groups numerically, optionally compresses runs of three or more, and uses the same order for body and bibliography. Author–date lists are alphabetized instead. Ranges wider than 500 elements are refused as a parsing safety limit.

## 5. Manuscript scope and editability

UTF-8/GB18030 text decoding supports Markdown, plain text, HTML and common LaTeX citation commands. GB18030 is an input compatibility fallback; generated text is UTF-8. Unsupported structural features are reported rather than normalized away invisibly.

The DOCX adapter reads `word/document.xml`, changes visible `w:t` nodes with run-preserving diff edits and regenerates a top-level bibliography. Other ZIP members—including media, relationships, headers, footnotes and custom parts—are copied unchanged. The following require manual review:

- a bibliography inside a table or text box;
- citations only in footnotes/endnotes/comments or field instructions;
- cached Word fields that must be refreshed;
- exact superscript run styling;
- unusual revisions or visible content not represented by `w:t`;
- any citation edit in a paragraph containing `w:tab`, which is refused because text-node offsets would be unsafe.

`manuscript.txt` is an audit copy, not a replacement for an Office deliverable. PDF/PNG previews are generated only by an actual local renderer; a false rendering-success state is never emitted.

## 6. Format conversion and field preservation

| Input | Common mappings |
|---|---|
| BibTeX | entry type/key, balanced-brace fields, nested title braces, arbitrary field retention |
| RIS | `TY`, `TI/T1`, `AU`, `ED`, `PY/Y1`, `JO/JF`, `VL/IS`, `SP/EP`, `DO`, `UR`, `AB`, `KW`, publisher/language fields |
| EndNote tagged | `%0`, `%A`, `%E`, `%T`, `%J`, `%D`, `%V/%N/%P`, `%R`, `%U`, `%X`, `%K`, publisher/language fields |
| CNKI/RefWorks text | common Chinese labelled metadata and RefWorks-style tags; format is explicitly detected rather than inferred from topic |

Unrecognized RIS/EndNote tags are preserved in `x_ris_*`/`x_endnote_*` fields; CNKI/RefWorks extensions remain identifiable. When serializing to a format without a native equivalent, extensions are recorded in a note field. BibTeX and `records.json` are the least-loss normalized representations. Unknown extension semantics are not invented.

GB/T 7714 output covers `[J]`, `[M]`, `[C]`, `[D]`, `[R]`, `[EB/OL]` and fallback `[Z]`; it preserves available authors, title, year, venue, volume/issue, pages/article number, publisher, DOI and URL. APA 7-style output covers common author/title/year/journal/volume/issue/page and DOI/URL patterns. These are deterministic common-case formatters, not claims of complete institution-specific typography. Missing fields remain missing rather than being fabricated.

## 7. Metadata and claim evidence

Online verification uses actual `api.crossref.org/works` DOI queries, with optional bibliographic title queries, bounded response size and explicit HTTP/error state. Raw JSON responses are saved under the run work directory with SHA-256 values. DOI/title mismatch and metadata conflicts are differentiated from no result, no identifier and request failure. A ±1-year print/online difference is tolerated only for the metadata comparison; no other conflict is silently accepted.

A title query returns candidates, not verified identity. Agent confirmation is required; multiple compatible candidates additionally require the selected DOI by query `source_id`.

Registry-driven metadata updates must match concrete returned fields for the same UID and query. Arbitrary values attached to a successful query are rejected as a whole update. Other source-derived updates use `external_sources` records, whose continuous quote must occur in the supplied actual evidence text.

Claim assessment is a separate epistemic operation. A substantive verdict requires:

1. an exact original-manuscript claim anchor and occurrence;
2. the citation occurrence/UID relationship;
3. an atomic claim description;
4. source text whose normalized quote is actually present;
5. a page/paragraph/section locator where available;
6. a calibrated verdict and reason.

Topic similarity alone does not support a result. Population/material/task/method/perturbation/outcome/direction/unit/limit/causal-strength mismatches can make support partial or contradictory. A review article may support a broad background claim while not proving a cited primary numerical result. `not_verifiable` distinguishes missing evidence from contrary evidence. `fail_on_unsupported_claims` may be enabled when the task requires a fully supported edited manuscript; otherwise a contradictory finding is a completed audit result plus explicit uncertainty.

## 8. Output-contract and status model

`case_id` is copied without type coercion and `output_contract` is retained as the original JSON value. For simple field dictionaries, every declared field is populated from actual results. For schemas containing `fields` or `required`, those declarations determine the expected output fields; the schema container itself is not emitted as a fake answer. Case-specific values are supplied through `finalize --overrides` and remain subject to hard-error checks.

`success` requires no hard error and no unmapped required output field. Non-blocking limitations may still be listed in `uncertainty`. `partial` is used for incomplete required actions, unresolved citation identity, rejected evidence/updates/merges, mapping errors or contract omissions. An internal invocation error returns nonzero and attempts to preserve a small partial result.

## 9. Reuse, comparison and regression evidence

The included synthetic tests exercise BibTeX/RIS/EndNote semantic round-trips, safe merge and non-merge behavior, insertion and continuous renumbering, mathematical-span preservation, duplicate anchors, fabricated quote rejection, input immutability, idempotency and DOCX package reopening/preservation. They do not establish hidden-case scores or online coverage.

For a user-requested comparison with a baseline, run both approaches on the same manuscript/library snapshot and target style. Report measured dangling citations, numbering mismatches, unsafe merges, record-field losses, unverifiable evidence records, manual corrections, elapsed time and model/tool usage. Do not assert improvement from the design alone or manufacture a whiteboard. Existing-tool citations must correspond to the exact version actually compared.
