# Methods and experiments writing guide

## 1. Let the task contract determine structure

First satisfy the requested genre, audience, language, length, headings, citations, and file format. The six dimensions below are coverage checks, not six mandatory template headings. When material for a dimension is absent, state the specific gap where relevant and add it to the confirmation list; never invent content to fill a template.

1. **Method steps**: describe inputs, operations, outputs, and decision criteria in execution order. Separate multiple operations compressed into one sentence. State the scope of branches, early stopping, retries, and filtering rules.
2. **Experimental setup**: distinguish training, validation, and testing, and distinguish the proposed method from baselines. Cover hardware, software and versions, runtime environment, random seeds, repetitions, and critical thresholds. Never transfer unverified settings between conditions.
3. **Parameters**: preserve names, values, units, precision, targets, and sources. When configuration defaults, command-line overrides, and logged values differ, retain all three and identify the actual execution value only when the materials establish that relationship; otherwise record a conflict.
4. **Datasets and splits**: report names, versions, sizes, preprocessing, split ratios or counts, randomization, subset purposes, and acquisition. Never rebalance counts silently when totals and splits disagree.
5. **Controls and statistics**: identify baselines and versions, matched and unmatched conditions, budget comparability, metrics and their directions, repetitions, and statistical procedures. Without equal-budget evidence, do not claim a fair comparison; without a statistical test, do not claim statistical significance.
6. **Reproducibility and limitations**: cover code revision, dependencies, data access, executed commands, and model/configuration locations. Label a command reconstructed by the agent as a suggested, unexecuted command. Tie limitations to concrete failure scenarios, data scope, hardware dependencies, external services, or unvalidated conditions. Generic caveats and missing documentation alone are not scientific limitations.

## 2. Source priority and conflicts

Actual inputs, code, configurations, logs, dataset documentation, and original papers are the factual basis. Execution logs are generally closer to the executed experiment than planned configurations, and command-line arguments generally override configuration defaults, but make either inference only when the materials establish the invocation relationship. When prose and configuration disagree, retain both locations rather than silently choosing the more plausible value.

Do not fill in common optimizers, random seeds, hardware, dataset sizes, repetitions, or significance results from domain convention. Do not read precise parameters from low-resolution figures or import conditions from another paper. Use only DOIs, titles, versions, and citations verified in the supplied material.

## 3. Writing register

For Chinese, use formal, impersonal academic prose, with `本文` or `本研究` for the manuscript's own work; avoid conversational phrasing and unsupported inflation. For English, follow the target venue's voice, tense, and section conventions. Keep terminology, abbreviations, symbols, subscripts, superscripts, and units consistent, and define them when required by the task.

State established facts firmly; retain the distinction among preliminary results, author hypotheses, and agent inference. Methods describe only supported procedures. Experimental writing distinguishes planned execution, observed execution, and suggested reproduction. If no run results are supplied, never claim that an experiment or reproduction was completed.

## 4. Revision tasks

Preserve unaffected structure, facts, terminology, and tone. Bind each substantive change to `fact_ids`, with before/after text, reason, and evidence. Do not rewrite correct content merely to increase the number of changes. If the draft conflicts with a configuration and the conflict remains unresolved, use conservative wording or an explicit confirmation marker rather than silently selecting one value.

## 5. Final semantic self-check

1. Does every number have a target, condition, precision, and source, and does it match the chapter?
2. Can each step be executed, with its inputs, outputs, and decision criteria present?
3. Are training, validation, test, and baseline conditions kept separate?
4. Are dataset version and splits sufficient to identify the same data, and is preprocessing order explicit?
5. Do comparison claims stay within the evidence for budgets, metrics, and statistics?
6. Are commands, environment, and code versions identified as observed or suggested?
7. Does every limitation identify a concrete failure scenario, and every gap yield an answerable question?
8. Are unfavorable results, conflicts, and failures preserved, with status consistent with evidence completeness?
