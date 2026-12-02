# Claim decomposition and evidence-binding rules

## 1. Establish scope before extraction

Read `case.json` and `task.md` first. Apply the requested paper, section, question, population, intervention, outcome, figure, and time limits literally. Complete the requested answer, translation, extraction, or verification as the primary task; nanopublication is the evidence-bearing representation of that result, not a replacement for it. Extract only key conclusions within scope unless the task requests exhaustive coverage. Distinguish the paper's own findings from claims it attributes to prior work: for the latter, the immediate source supports only “paper X reports …” unless the cited original is also supplied and read.

## 2. Make each assertion independently truth-evaluable

An assertion must have one explicit subject, one directed relation, and one object or value. A reader must be able to judge that assertion true or false without accepting another assertion bundled with it. Split coordinated outcomes, parallel interventions, independent comparisons, and cause–effect chains into separate assertions. For example, a sentence stating that an intervention increased A, decreased B, and had no detected association with C yields three assertions. A causal statement “X activates Y, thereby increasing Z” normally yields `X activates Y` and `X increases Z`; if the mechanism linking the two is itself reported, add `Y contributes_to Z` only when the text supports it.

Do not split merely because a sentence contains “and.” Compound subjects (“the X and Y subunits”), fixed names, a single joint condition, or one inseparable comparison remain one assertion. Conversely, do not preserve a long sentence as one claim simply to avoid conjunction warnings. The operational test is whether one component could be false while another remains true.

Comparisons must name the comparator. Use `greater_than` or `less_than` for between-group magnitude/order, and `increases` or `decreases` for intervention- or time-related change when the source supports that direction. Do not turn “correlated with,” “associated with,” or “predicts” into `causes`. Do not turn “no significant difference detected” into universal equivalence or proof of no effect; use `no_association_with` only for an actual association result and retain the study's statistical scope, or record `not_reported`/`undetermined` when the source does not support a structured assertion.

## 3. Preserve conditions and claim strength

Carry population, species, material composition, sample group, dose, temperature, pressure, time point, follow-up, assay, model version, dataset, comparator, and other conditions whenever changing or removing them would change the claim's truth. Retain negation explicitly in `qualifiers.negation` and in human-readable `text`. Keep “in vitro,” “in mice,” “exploratory analysis,” and similar scope restrictions visible rather than hiding them in general notes.

Mirror the source's epistemic wording. “Demonstrated” or an unqualified reported result can use `established` within its stated study scope; “may,” “suggests,” and “was associated with” normally use `hedged`; a proposed mechanism uses `hypothesized`. “Established” does not mean universal truth beyond the reported experiment. A source conflict or absent support cannot be represented as established fact.

For translation tasks, preserve numbers, units, polarity, modality, comparison direction, and qualifiers. Record the original passage as evidence and place the requested translation in the original result field; `assertion.text` may remain in the source language unless the task requires otherwise.

## 4. Bind the smallest sufficient evidence

A supporting span must contain every claim-determining element: subject, relation or comparison, object/value, and essential qualifiers. Include the containing clause or adjacent sentence when needed to resolve a pronoun, comparator, condition, or unit. Include the table heading and relevant cell/row context when an isolated number is ambiguous. A caption supports only what the caption states; a visual trend read from a figure is `visual` evidence and requires a figure/panel locator and a manual verification note.

Minimality does not mean the shortest matching string. Exclude unrelated background and additional outcomes, but do not omit a condition needed to support the claim. If two noncontiguous passages jointly support an inference, create separate evidence objects and use `evidence_mode: inferred`. Never join noncontiguous passages with ellipses or rewrite a quotation so that it matches the assertion.

Text evidence is automatically checkable only when its quotation occurs uniquely in the supplied source index at the declared locator. Repeated short quotations require a page or paragraph locator. OCR and visual evidence remain explicitly marked for manual review even when a model can read them. If no genuine supporting span exists, mark the candidate unsupported or undetermined; do not substitute a merely related sentence.

## 5. Separate direct evidence from inference

Use `direct` when the source states the claim, including its essential qualifiers, in the supporting evidence. Use `inferred` when the Agent calculates, converts units, combines source values, resolves coreference across passages, or synthesizes multiple results. The derivation must identify the operation and its evidence/source inputs. Do not hide subtraction, percentage calculation, normalization, or unit conversion in a “direct” assertion.

Retain source precision unless the task requests rounding. Preserve `%`, `percentage points`, fold changes, concentrations, and uncertainty intervals as distinct quantities. A direct numerical object value must appear in the supporting quotation; converted or calculated values are inferred. Statistical significance, effect size, uncertainty interval, and sample size are different assertions or qualifier fields and must not be interchanged.

## 6. Control relation type and direction

Use the narrowest relation in `references/relations.json`. Subject and object must follow the source direction: “A inhibits B” is not “B inhibits A.” Symmetric relations such as `associated_with` may be reversed textually without changing the graph, but retaining source order improves auditability. For a measured property, the measured entity is the subject and the value/property is the object. For a method claim, the study/system performing the method is the subject of `uses`, not the material being studied.

If no vocabulary item fits, do not force a misleading relation. Create a small case-specific extension JSON with the same `relations` structure, define the new identifier and direction, pass it with `--relations`, and record the extension in `changes`. The extension changes the allowed vocabulary, not the evidence standard.

## 7. Deduplicate without erasing provenance

Within one source version, merge candidate assertions only when subject, relation, object/value, qualifiers, epistemic status, and evidence meaning are identical. Retain one canonical assertion and all necessary evidence links; remove duplicate evidence objects only when source, quotation, locator, and extraction method match. Similar statements with different populations, doses, endpoints, time points, or comparators remain distinct.

Do not merge the same claim across papers merely because its text is identical. Each source gets its own evidence chain. A cross-paper agreement or disagreement is a separate synthesis assertion marked `inferred`, or an uncertainty/conflict record when no synthesis is justified. Distinct preprint and published versions also retain separate source identifiers and file hashes.

## 8. Handle missing, conflicting, and unreadable material explicitly

`not_reported` means the supplied source was read and the requested information is absent within the inspected scope. `missing_material` means a required file, page, appendix, or cited source was not supplied or accessible. `undetermined` means available evidence is insufficient or ambiguous. These states are not interchangeable.

When sources disagree, retain both source-specific assertions with their own evidence. Link contradicting evidence where appropriate, add a `conflict` uncertainty naming affected assertions, and avoid selecting a preferred result without a stated methodological basis. When PDF text is absent or garbled, render and inspect the affected pages and use the available OCR tool; if the content remains unreadable, return a partial result and name the page/figure requiring human review. A failed tool is a `tool_failure`, not evidence that the paper lacks a result.

## 9. Assign auditable confidence

Confidence describes support for the recorded extraction, not probability that the scientific phenomenon is universally true. `high` is appropriate for a direct, uniquely located, sufficiently qualified claim with verified text evidence. `moderate` is appropriate when direct support exists but locator/metadata or minor interpretation limitations remain. `low` is appropriate for a qualified inference or substantially ambiguous mapping. `not_assessable` applies to absent support or unreadable evidence. Every level needs a specific basis. Do not convert these categories into invented percentages.

## 10. Final semantic audit

Before export, inspect every assertion and warning. Confirm that each claim is atomic; every qualifier needed for truth is retained; relation direction and comparison target match the source; each supporting quote is minimal and sufficient; direct versus inferred mode is correct; numbers and units match; duplicates have not erased scope or provenance; all conflicts and unreported items are explicit; and all bibliographic metadata comes from the actual material. Deterministic validation establishes structural and quotation consistency, not semantic completeness or scientific truth. Record unresolved limits and keep `status: partial` when they affect requested results.
