#!/usr/bin/env python3
"""Deterministic safeguards for evidence-locked academic language polishing.

The Agent performs semantic editing. This program prepares lossless source spans,
reassembles the revised text, audits protected tokens and change evidence, and
checks common output_contract representations. It uses only the Python standard
library and never claims to prove semantic equivalence.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterable


SCHEMA_VERSION = "1.0"
CHANGE_TYPES = {
    "grammar", "syntax", "collocation", "terminology", "register",
    "concision", "logic", "punctuation", "format", "translation",
}
NUMBER_BODY = r"(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?"
NUMBER_PREFIX = r"(?:±|\+/-|≤|≥|<|>|≈|~)?\s*[-+−]?"
NUMBER_TOKEN = NUMBER_PREFIX + NUMBER_BODY
NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_])" + NUMBER_TOKEN +
    r"(?:\s*[–—]\s*" + NUMBER_TOKEN + r")?(?:\s?(?:%|‰))?"
)
UNITS = [
    "wt%", "vol%", "mol%", "at%", "°C", "℃", "μM", "µM", "mM",
    "mmol", "mol", "kmol", "kHz", "MHz", "GHz", "Hz", "MPa", "GPa",
    "kPa", "Pa", "kW", "MW", "W", "kJ", "MJ", "J", "keV", "MeV",
    "GeV", "eV", "rpm", "min", "ms", "μs", "µs", "ns", "ps", "s",
    "kg", "mg", "ng", "μg", "µg", "pg", "g", "mL", "μL", "µL",
    "nL", "L", "km", "cm", "mm", "μm", "µm", "nm", "pm", "m",
    "mV", "kV", "V", "mA", "kA", "A", "dB", "bar", "mbar", "K", "T",
]
UNIT_PATTERN = "|".join(re.escape(unit) for unit in sorted(UNITS, key=len, reverse=True))
MEASUREMENT_RE = re.compile(
    r"(?<![A-Za-z0-9_])" + NUMBER_TOKEN + r"\s*(?:" + UNIT_PATTERN + r")(?![A-Za-z])"
)
PROTECTED_PATTERNS = {
    "math": [
        re.compile(r"\$\$.*?\$\$", re.DOTALL),
        re.compile(r"(?<!\\)\$(?!\$).*?(?<!\\)\$(?!\$)", re.DOTALL),
        re.compile(r"\\\(.*?\\\)", re.DOTALL),
        re.compile(r"\\\[.*?\\\]", re.DOTALL),
        re.compile(r"\\begin\{(?:equation\*?|align\*?|gather\*?|eqnarray\*?)\}.*?\\end\{(?:equation\*?|align\*?|gather\*?|eqnarray\*?)\}", re.DOTALL),
    ],
    "code": [re.compile(r"`[^`\n]+`"), re.compile(r"```.*?```", re.DOTALL)],
    "citation": [
        re.compile(r"\[\[cite:[^\]]+\]\]"),
        re.compile(r"\\(?:cite|citep|citet|autocite)(?:\[[^\]]*\])?\{[^}]+\}"),
        re.compile(r"\[(?:\d+|[A-Za-z]+\d+)(?:\s*[-–,;]\s*(?:\d+|[A-Za-z]+\d+))*\]"),
    ],
    "cross_reference": [
        re.compile(r"\\(?:ref|eqref|autoref|cref|Cref)\{[^}]+\}"),
        re.compile(r"\b(?:Fig(?:ure)?s?\.?|Tables?|Schemes?|Equations?|Eqs?\.?)\s*(?:S)?\d+(?:\.\d+)?", re.IGNORECASE),
        re.compile(r"(?:图|表|式)\s*(?:S)?\d+(?:\.\d+)?"),
    ],
    "link_or_doi": [
        re.compile(r"https?://[^\s<>\]]+"),
        re.compile(r"\b10\.\d{4,9}/[^\s<>\]]+", re.IGNORECASE),
    ],
    "label": [re.compile(r"\\label\{[^}]+\}")],
}
SEMANTIC_PATTERNS = {
    "hedged_evidence": [
        r"\b(?:may|might|could|possibly|potentially|suggests?|appears?|seems?)\b",
        r"可能|有望|初步表明|似乎|提示",
    ],
    "strong_evidence": [
        r"\b(?:proves?|demonstrates?|confirms?|establishes?|shows?)\b",
        r"证实|证明|表明|明确表明",
    ],
    "causal": [
        r"\b(?:causes?|caused|leads?\s+to|led\s+to|results?\s+in|drives?|induces?)\b",
        r"导致|引起|造成|促使|驱动",
    ],
    "correlational": [
        r"\b(?:associated\s+with|correlat(?:e|es|ed|ion)|related\s+to)\b",
        r"相关|关联|伴随",
    ],
    "negation": [
        r"\b(?:not|no|never|neither|nor|without|none|cannot|can't)\b",
        r"并非|并不|不能|不再|不是|未|没有|无(?!论|关|需)",
    ],
    "conditional": [
        r"\b(?:if|unless|provided\s+that|depending\s+on|conditional)\b",
        r"如果|除非|条件下|若",
    ],
    "universal_scope": [
        r"\b(?:all|every|always|entirely|completely|any)\b",
        r"所有|全部|总是|完全|任何|均",
    ],
    "bounded_scope": [
        r"\b(?:some|several|few|partially|at\s+least|at\s+most|most)\b",
        r"部分|一些|某些|至少|至多|大多数|少数",
    ],
    "comparison": [
        r"\b(?:higher|lower|more|less|better|worse|increases?|increased|decreases?|decreased|improves?|improved)\b",
        r"更高|更低|优于|劣于|增加|降低|提高|减少|改善",
    ],
}
COMPILED_SEMANTIC = {
    category: [re.compile(pattern, re.IGNORECASE) for pattern in patterns]
    for category, patterns in SEMANTIC_PATTERNS.items()
}
ABBREVIATION_RE = re.compile(
    r"(?:\b(?:Fig|Figs|Eq|Eqs|Dr|Prof|Mr|Ms|Mrs|St|vs|etc|ca|cf|al|"
    r"e\.g|i\.e|et\s+al)\.)$", re.IGNORECASE
)


def read_utf8(path: str | Path) -> str:
    file_path = Path(path)
    try:
        data = file_path.read_bytes()
    except OSError as exc:
        raise ValueError(f"Cannot read {file_path}: {exc}") from exc
    if b"\x00" in data:
        raise ValueError(f"NUL byte found in text input: {file_path}")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Input is not valid UTF-8: {file_path}: {exc}") from exc


def load_json(path: str | Path) -> Any:
    try:
        return json.loads(read_utf8(path))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path}: {exc}") from exc


def write_utf8(path: str | Path, text: str, *, refuse_existing: bool = False) -> None:
    file_path = Path(path)
    if refuse_existing and file_path.exists():
        raise ValueError(f"Refusing to overwrite existing file: {file_path}")
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(text, encoding="utf-8", newline="")


def dump_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def line_locator(text: str, start: int, end: int) -> str:
    start_line = text.count("\n", 0, start) + 1
    end_line = text.count("\n", 0, max(start, end)) + 1
    if end > start and text[end - 1] == "\n":
        end_line -= 1
    return f"lines {start_line}-{max(start_line, end_line)}"


def quote_matches_line_locator(text: str, quote: str, locator: str) -> bool:
    match = re.search(r"\blines\s+(\d+)-(\d+)\b", locator)
    if not match:
        return False
    start_line, end_line = int(match.group(1)), int(match.group(2))
    lines = text.splitlines(keepends=True)
    if start_line < 1 or end_line < start_line or end_line > len(lines):
        return False
    return quote in "".join(lines[start_line - 1:end_line])


def locator_within_segment(segment_locator: Any, evidence_locator: str) -> bool:
    if not isinstance(segment_locator, str):
        return False
    segment_match = re.search(r"\blines\s+(\d+)-(\d+)\b", segment_locator)
    evidence_match = re.search(r"\blines\s+(\d+)-(\d+)\b", evidence_locator)
    if not segment_match or not evidence_match:
        return False
    segment_start, segment_end = map(int, segment_match.groups())
    evidence_start, evidence_end = map(int, evidence_match.groups())
    return segment_start <= evidence_start and evidence_end <= segment_end


def merged_ranges(ranges: Iterable[tuple[int, int]], length: int) -> list[tuple[int, int]]:
    valid = sorted((max(0, start), min(length, end)) for start, end in ranges if start < end)
    merged: list[tuple[int, int]] = []
    for start, end in valid:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def protected_block_ranges(text: str) -> list[tuple[int, int]]:
    patterns = [
        re.compile(r"^[ \t]*```.*?^[ \t]*```[ \t]*(?:\r?\n|$)", re.MULTILINE | re.DOTALL),
        re.compile(r"^[ \t]*~~~.*?^[ \t]*~~~[ \t]*(?:\r?\n|$)", re.MULTILINE | re.DOTALL),
        re.compile(r"\$\$.*?\$\$(?:[ \t]*\r?\n|$)?", re.DOTALL),
        re.compile(
            r"\\begin\{(?:equation\*?|align\*?|gather\*?|eqnarray\*?)\}.*?"
            r"\\end\{(?:equation\*?|align\*?|gather\*?|eqnarray\*?)\}(?:[ \t]*\r?\n|$)?",
            re.DOTALL,
        ),
    ]
    ranges = []
    for pattern in patterns:
        ranges.extend((match.start(), match.end()) for match in pattern.finditer(text))
    return merged_ranges(ranges, len(text))


def sentence_spans(line: str, offset: int) -> list[tuple[int, int, str]]:
    """Split one line while leaving all whitespace in the following span."""
    if not line:
        return []
    boundaries = []
    boundary_re = re.compile(r"[.!?。！？](?:[\"'”’)\]]+)?")
    for match in boundary_re.finditer(line):
        end = match.end()
        if end < len(line) and not line[end].isspace():
            continue
        prefix = line[:match.start() + 1]
        if match.group(0).startswith(".") and ABBREVIATION_RE.search(prefix):
            continue
        if match.group(0).startswith(".") and match.start() > 0 and end < len(line):
            if line[match.start() - 1].isdigit() and line[end].isdigit():
                continue
        boundaries.append(end)
    spans = []
    start = 0
    for end in boundaries:
        if end > start:
            spans.append((offset + start, offset + end, "text"))
        start = end
    if start < len(line):
        spans.append((offset + start, offset + len(line), "text"))
    return spans


def raw_spans(text: str) -> list[tuple[int, int, str]]:
    if not text:
        return []
    protected = protected_block_ranges(text)
    spans: list[tuple[int, int, str]] = []
    cursor = 0
    for block_start, block_end in protected + [(len(text), len(text))]:
        gap = text[cursor:block_start]
        gap_offset = cursor
        for line_match in re.finditer(r".*(?:\r\n|\n|\r|$)", gap):
            line = line_match.group(0)
            if not line:
                continue
            line_start = gap_offset + line_match.start()
            content = line.rstrip("\r\n")
            newline = line[len(content):]
            if content:
                spans.extend(sentence_spans(content, line_start))
            if newline:
                spans.append((line_start + len(content), line_start + len(line), "formatting"))
        if block_start < block_end:
            spans.append((block_start, block_end, "protected"))
        cursor = block_end
    return sorted(spans)


def make_segment(text: str, index: int, start: int, end: int, kind: str, source_id: str) -> dict[str, Any]:
    original = text[start:end]
    return {
        "segment_id": f"S{index:04d}",
        "start": start,
        "end": end,
        "locator": line_locator(text, start, end),
        "source_id": source_id,
        "segment_kind": kind,
        "original": original,
        "revised": original,
        "change_types": [],
        "reason": "未修改。",
        "evidence": [],
        "semantic_review": None,
        "uncertainty": None,
    }


def prepare(source: str, source_id: str) -> dict[str, Any]:
    spans = raw_spans(source)
    segments = [
        make_segment(source, index, start, end, kind, source_id)
        for index, (start, end, kind) in enumerate(spans, start=1)
    ]
    return {
        "schema_version": SCHEMA_VERSION,
        "source_id": source_id,
        "source_sha256": text_sha256(source),
        "source_length": len(source),
        "segments": segments,
        "instructions": "Edit only revised, change_types, reason, evidence, semantic_review and uncertainty. Preserve all source spans.",
    }


def issue(severity: str, code: str, message: str, segment: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    record: dict[str, Any] = {"severity": severity, "code": code, "message": message}
    if segment is not None:
        record.update({
            "segment_id": segment.get("segment_id"),
            "locator": segment.get("locator"),
            "original": segment.get("original"),
            "revised": segment.get("revised"),
        })
    record.update(extra)
    return record


def compact_counter(values: Iterable[str]) -> dict[str, int]:
    return dict(sorted(collections.Counter(values).items()))


def protected_tokens(text: str, kind: str) -> list[str]:
    if kind == "number":
        return [re.sub(r"\s+", "", match.group(0)) for match in NUMBER_RE.finditer(text)]
    if kind == "measurement":
        return [re.sub(r"\s+", "", match.group(0)) for match in MEASUREMENT_RE.finditer(text)]
    values = []
    for pattern in PROTECTED_PATTERNS[kind]:
        values.extend(match.group(0) for match in pattern.finditer(text))
    return values


def semantic_features(text: str) -> tuple[dict[str, list[str]], dict[str, int]]:
    terms: dict[str, list[str]] = {}
    counts: dict[str, int] = {}
    for category, patterns in COMPILED_SEMANTIC.items():
        found = []
        for pattern in patterns:
            found.extend(match.group(0) for match in pattern.finditer(text))
        if found:
            terms[category] = found
            counts[category] = len(found)
    return terms, counts


def contains(text: str, needle: str, case_sensitive: bool) -> bool:
    if not needle:
        return False
    if case_sensitive:
        return needle in text
    return needle.casefold() in text.casefold()


def check_glossary(original: str, revised: str, rules: list[dict[str, Any]], segment: dict[str, Any]) -> list[dict[str, Any]]:
    issues = []
    for rule_index, rule in enumerate(rules):
        if not isinstance(rule, dict):
            issues.append(issue("error", "glossary_schema", "Each glossary rule must be an object.", segment, rule_index=rule_index))
            continue
        sensitive = bool(rule.get("case_sensitive", False))
        concept = str(rule.get("concept") or rule.get("preferred") or rule.get("target") or f"rule {rule_index + 1}")
        forbidden = rule.get("forbidden", [])
        if isinstance(forbidden, str):
            forbidden = [forbidden]
        elif not isinstance(forbidden, list):
            issues.append(issue("error", "glossary_schema", "Glossary forbidden must be a string or an array of strings.", segment, rule_index=rule_index))
            continue
        if any(not isinstance(variant, str) for variant in forbidden):
            issues.append(issue("error", "glossary_schema", "Every forbidden terminology variant must be a string.", segment, rule_index=rule_index))
            continue
        for variant in forbidden:
            if contains(str(revised), variant, sensitive):
                issues.append(issue(
                    "error", "forbidden_term", f"Forbidden terminology variant remains for {concept}: {variant}",
                    segment, rule_index=rule_index, variant=variant,
                ))
        source_term = str(rule.get("source", ""))
        target_term = str(rule.get("target", ""))
        if source_term and target_term and contains(original, source_term, sensitive):
            source_retained = contains(revised, source_term, sensitive)
            target_present = contains(revised, target_term, sensitive)
            if not source_retained and not target_present:
                issues.append(issue(
                    "error", "terminology_alignment", f"Source term {source_term} was removed but required target {target_term} is absent.",
                    segment, rule_index=rule_index, source_term=source_term, target_term=target_term,
                ))
    return issues


def validate_segments(source: str, edits: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    issues = []
    if edits.get("schema_version") != SCHEMA_VERSION:
        issues.append(issue("error", "schema_version", f"Expected editing schema {SCHEMA_VERSION}."))
    if edits.get("source_sha256") != text_sha256(source):
        issues.append(issue("error", "source_hash", "Source hash differs from the prepared source; regenerate or restore the correct source."))
    segments = edits.get("segments")
    if not isinstance(segments, list) or (not segments and source):
        return [], issues + [issue("error", "segments", "segments must be a nonempty array for nonempty source text.")]
    expected_start = 0
    seen_ids = set()
    for index, segment in enumerate(segments, start=1):
        if not isinstance(segment, dict):
            issues.append(issue("error", "segment_schema", f"Segment {index} is not an object."))
            continue
        segment_id = segment.get("segment_id")
        if not isinstance(segment_id, str) or not segment_id:
            issues.append(issue("error", "segment_id", f"Missing or non-string segment_id at position {index}.", segment))
        elif segment_id in seen_ids:
            issues.append(issue("error", "segment_id", f"Duplicate segment_id at position {index}.", segment))
        else:
            seen_ids.add(segment_id)
        start, end = segment.get("start"), segment.get("end")
        if not isinstance(start, int) or not isinstance(end, int) or start != expected_start or end <= start:
            issues.append(issue("error", "coverage", f"Noncontiguous or invalid span at position {index}; expected start {expected_start}.", segment))
            if isinstance(end, int) and end > expected_start:
                expected_start = end
            continue
        original = segment.get("original")
        if original != source[start:end]:
            issues.append(issue("error", "original_mismatch", "Protected original text does not match the source span.", segment))
        if not isinstance(segment.get("revised"), str):
            issues.append(issue("error", "revised_type", "revised must be a string.", segment))
        expected_start = end
    if segments and expected_start != len(source):
        issues.append(issue("error", "coverage", f"Spans end at {expected_start}, but source length is {len(source)}."))
    return segments, issues


def audit_segments(source: str, edits: dict[str, Any], glossary: dict[str, Any] | None) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    segments, issues = validate_segments(source, edits)
    if any(item["code"] in {"source_hash", "segments"} for item in issues):
        return "", [], issues
    records = []
    source_id = edits.get("source_id")
    rules = glossary.get("terms", []) if isinstance(glossary, dict) else []
    if glossary is not None and not isinstance(rules, list):
        issues.append(issue("error", "glossary_schema", "Glossary terms must be an array."))
        rules = []
    for segment in segments:
        if not isinstance(segment.get("revised"), str) or not isinstance(segment.get("original"), str):
            continue
        original = segment["original"]
        revised = segment["revised"]
        changed = original != revised
        change_types = segment.get("change_types")
        reason = segment.get("reason")
        evidence = segment.get("evidence")
        if changed:
            if not isinstance(change_types, list) or not change_types:
                issues.append(issue("error", "change_type_missing", "A changed segment needs at least one change type.", segment))
            elif any(not isinstance(change_type, str) for change_type in change_types):
                issues.append(issue("error", "change_type_schema", "Every change type must be a string.", segment))
            else:
                unknown = sorted(set(change_types) - CHANGE_TYPES)
                if unknown:
                    issues.append(issue("error", "change_type_unknown", f"Unknown change types: {unknown}", segment))
            if not isinstance(reason, str) or not reason.strip() or reason.strip() == "未修改。":
                issues.append(issue("error", "reason_missing", "A changed segment needs a specific editing reason.", segment))
            current_anchor = False
            if not isinstance(evidence, list) or not evidence:
                issues.append(issue("error", "evidence_missing", "A changed segment needs source evidence.", segment))
            else:
                for evidence_index, item in enumerate(evidence):
                    if not isinstance(item, dict) or any(
                        not isinstance(item.get(key), str) or item.get(key) == ""
                        for key in ("source_id", "locator", "quote")
                    ):
                        issues.append(issue("error", "evidence_schema", "Evidence needs string source_id, locator and quote; quotes must be nonempty.", segment, evidence_index=evidence_index))
                        continue
                    if item["source_id"] == source_id:
                        quote_in_source = item["quote"] in source
                        locator_valid = quote_matches_line_locator(source, item["quote"], item["locator"])
                        locator_in_segment = locator_within_segment(segment.get("locator"), item["locator"])
                        if not quote_in_source:
                            issues.append(issue("error", "evidence_quote", "Evidence quote is not a continuous substring of the declared manuscript source.", segment, evidence_index=evidence_index))
                        if not locator_valid:
                            issues.append(issue("error", "evidence_locator", "Evidence locator must contain a valid lines N-M range covering the quote.", segment, evidence_index=evidence_index))
                        mentioned_ids = re.findall(r"\bS\d{4}\b", item["locator"])
                        if mentioned_ids and segment.get("segment_id") not in mentioned_ids:
                            issues.append(issue("error", "evidence_segment", "Evidence locator names a different segment_id.", segment, evidence_index=evidence_index))
                        if item["quote"] in original and locator_valid and not locator_in_segment:
                            issues.append(issue("error", "evidence_locator_segment", "Evidence line range is outside the current segment even though the repeated quote also occurs there.", segment, evidence_index=evidence_index))
                        if (
                            item["quote"] in original and quote_in_source and locator_valid and locator_in_segment
                            and (not mentioned_ids or segment.get("segment_id") in mentioned_ids)
                        ):
                            current_anchor = True
                if not current_anchor:
                    issues.append(issue("error", "evidence_anchor", "A changed segment needs at least one quote from its own original span with a valid matching locator.", segment))
            record = dict(segment)
            record.pop("start", None)
            record.pop("end", None)
            record["change_summary"] = {
                "protected_tokens_preserved": True,
                "semantic_review": segment.get("semantic_review"),
            }
            records.append(record)
        elif change_types:
            issues.append(issue("error", "unchanged_mislabeled", "Unchanged text cannot have change types.", segment))

        review = segment.get("semantic_review")
        review_valid = isinstance(review, str) and review in {"preserved", "task_authorized_change"}
        if review is not None and not review_valid:
            issues.append(issue("error", "semantic_review_schema", "semantic_review must be null, preserved or task_authorized_change.", segment))
        protected_preserved = True
        for kind in ("number", "measurement", "math", "code", "citation", "cross_reference", "link_or_doi", "label"):
            before_tokens = protected_tokens(original, kind)
            after_tokens = protected_tokens(revised, kind)
            if before_tokens != after_tokens:
                protected_preserved = False
                before = compact_counter(before_tokens)
                after = compact_counter(after_tokens)
                if before != after:
                    authorized = review == "task_authorized_change"
                    issues.append(issue(
                        "warning" if authorized else "error", "protected_token_drift" if not authorized else "authorized_protected_change",
                        f"Protected {kind} tokens differ; ordinary polishing must preserve them unless the task explicitly authorizes a factual change.",
                        segment, token_kind=kind, before=before, after=after,
                    ))
                elif review_valid:
                    issues.append(issue(
                        "warning", "protected_token_order_reviewed",
                        f"Protected {kind} tokens were reordered and explicitly reviewed as {review}; verify that entity-value and claim-citation associations remain correct.",
                        segment, token_kind=kind, before=before_tokens, after=after_tokens,
                    ))
                else:
                    issues.append(issue(
                        "error", "protected_token_order",
                        f"Protected {kind} tokens were reordered; set semantic_review only after verifying entity-value and claim-citation associations.",
                        segment, token_kind=kind, before=before_tokens, after=after_tokens,
                    ))
        if changed and records:
            records[-1]["change_summary"]["protected_tokens_preserved"] = protected_preserved

        before_terms, before_counts = semantic_features(original)
        after_terms, after_counts = semantic_features(revised)
        if before_counts != after_counts:
            if not review_valid:
                issues.append(issue(
                    "error", "semantic_review_required",
                    "Hedge, evidence, causal, negation, condition, scope or comparison features changed; set semantic_review only after bilingual semantic rereading.",
                    segment, before=before_counts, after=after_counts, before_terms=before_terms, after_terms=after_terms,
                ))
            else:
                issues.append(issue(
                    "warning", "semantic_feature_change_reviewed",
                    f"Semantic feature counts differ and were explicitly reviewed as {review}; this remains a risk flag, not a proof of equivalence.",
                    segment, before=before_counts, after=after_counts, before_terms=before_terms, after_terms=after_terms,
                ))
        if isinstance(rules, list):
            issues.extend(check_glossary(original, revised, rules, segment))
        uncertainty = segment.get("uncertainty")
        if uncertainty is not None and not isinstance(uncertainty, str):
            issues.append(issue("error", "uncertainty_type", "uncertainty must be null or a string.", segment))
    polished = "".join(segment.get("revised", "") for segment in segments if isinstance(segment, dict))
    return polished, records, issues


def case_identifier(case: Any) -> Any:
    if not isinstance(case, dict):
        return None
    for key in ("case_id", "id"):
        if key in case:
            return case[key]
    input_block = case.get("input")
    if isinstance(input_block, dict):
        for key in ("case_id", "id"):
            if key in input_block:
                return input_block[key]
    return None


def case_output_contract(case: Any) -> Any:
    if not isinstance(case, dict):
        return None
    if "output_contract" in case:
        return case["output_contract"]
    input_block = case.get("input")
    if isinstance(input_block, dict) and "output_contract" in input_block:
        return input_block["output_contract"]
    return None


def contract_schema(contract: Any) -> tuple[dict[str, Any], list[str], bool]:
    """Return properties, required names, and whether the contract was recognized."""
    if isinstance(contract, list):
        names = [item for item in contract if isinstance(item, str)]
        return {name: {} for name in names}, names, bool(names) or not contract
    if not isinstance(contract, dict):
        return {}, [], False
    if isinstance(contract.get("output_contract"), (dict, list)):
        return contract_schema(contract["output_contract"])
    if "fields" in contract and isinstance(contract["fields"], (dict, list)):
        return contract_schema(contract["fields"])
    if "required_fields" in contract and isinstance(contract["required_fields"], list):
        names = [item for item in contract["required_fields"] if isinstance(item, str)]
        properties = contract.get("properties") if isinstance(contract.get("properties"), dict) else {name: {} for name in names}
        return properties, sorted(set(names) | set(properties)), True
    schema_markers = {"type", "properties", "required", "$schema", "additionalProperties"}
    if schema_markers.intersection(contract):
        properties = contract.get("properties") if isinstance(contract.get("properties"), dict) else {}
        required = [item for item in contract.get("required", []) if isinstance(item, str)] if isinstance(contract.get("required", []), list) else []
        return properties, sorted(set(required) | set(properties)), True
    metadata_keys = {"description", "title", "version", "notes"}
    field_keys = [key for key in contract if key not in metadata_keys]
    if field_keys and all(isinstance(contract[key], (str, dict, list)) for key in field_keys):
        return {key: contract[key] if isinstance(contract[key], dict) else {} for key in field_keys}, field_keys, True
    return {}, [], False


def default_for_schema(schema: Any) -> Any:
    if not isinstance(schema, dict):
        return None
    if "default" in schema:
        return schema["default"]
    schema_type = schema.get("type")
    if schema_type == "object" or "properties" in schema:
        properties = schema.get("properties", {})
        return {key: default_for_schema(value) for key, value in properties.items()} if isinstance(properties, dict) else {}
    if schema_type == "array":
        return []
    if schema_type == "string":
        return ""
    if schema_type == "boolean":
        return False
    return None


def validate_value_against_schema(value: Any, schema: Any, path: str) -> list[str]:
    if not isinstance(schema, dict):
        return []
    errors = []
    expected = schema.get("type")
    type_checks = {
        "object": dict, "array": list, "string": str, "boolean": bool,
        "number": (int, float), "integer": int, "null": type(None),
    }
    if expected in type_checks and not isinstance(value, type_checks[expected]):
        if not (expected in {"number", "integer"} and isinstance(value, bool)):
            errors.append(f"{path} should be {expected}, got {type(value).__name__}")
            return errors
    if expected in {"number", "integer"} and isinstance(value, bool):
        errors.append(f"{path} should be {expected}, got bool")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        if isinstance(required, list):
            for key in required:
                if key not in value:
                    errors.append(f"{path}.{key} is required by the nested output contract")
        if isinstance(properties, dict):
            for key, subschema in properties.items():
                if key in value:
                    errors.extend(validate_value_against_schema(value[key], subschema, f"{path}.{key}"))
    return errors


def validate_result(
    case: Any,
    result: Any,
    base_dir: Path,
    *,
    changed_segment_count: int | None = None,
    polished: str | None = None,
) -> list[dict[str, Any]]:
    issues = []
    if not isinstance(result, dict):
        return [issue("error", "result_schema", "result.json must contain a JSON object.")]
    expected_id = case_identifier(case)
    if "case_id" not in result:
        issues.append(issue("error", "case_id_missing", "result.json lacks case_id."))
    elif expected_id is not None and result.get("case_id") != expected_id:
        issues.append(issue("error", "case_id_mismatch", "result case_id does not match the input case.", expected=expected_id, actual=result.get("case_id")))
    elif expected_id is None and result.get("case_id") is not None:
        issues.append(issue("error", "case_id_invented", "The input case has no identifiable case_id; do not invent one."))
    status = result.get("status")
    if status not in {"completed", "partial", "failed"}:
        issues.append(issue("error", "status", "status must be completed, partial or failed."))
    for key in ("sources", "uncertainties", "change_records"):
        if key not in result:
            issues.append(issue("error", "result_field_missing", f"result.json lacks required traceability field {key}."))
    sources = result.get("sources")
    if sources is not None and not isinstance(sources, list):
        issues.append(issue("error", "sources_type", "sources must be an array of actual input records."))
    elif status == "completed" and not sources:
        issues.append(issue("error", "sources_empty", "A completed result must identify at least one actual input source."))
    if isinstance(sources, list):
        for source_index, source_record in enumerate(sources):
            if not isinstance(source_record, dict):
                issues.append(issue("error", "source_schema", "Each source must be an object.", source_index=source_index))
                continue
            if not isinstance(source_record.get("source_id"), str) or not source_record.get("source_id").strip():
                issues.append(issue("error", "source_schema", "Each source needs a nonempty source_id.", source_index=source_index))
            if not isinstance(source_record.get("role"), str) or not source_record.get("role").strip():
                issues.append(issue("error", "source_schema", "Each source needs a role describing its actual use.", source_index=source_index))
            if not any(isinstance(source_record.get(key), str) and source_record.get(key).strip() for key in ("path", "locator", "input_id")):
                issues.append(issue("error", "source_schema", "Each source needs a path, locator or input_id.", source_index=source_index))
    uncertainties = result.get("uncertainties")
    if uncertainties is not None and not isinstance(uncertainties, (list, str)):
        issues.append(issue("error", "uncertainties_type", "uncertainties must be an array or a string."))
    if status == "completed" and isinstance(uncertainties, list) and any(
        isinstance(item, str) and item.startswith("Initial scaffold only") for item in uncertainties
    ):
        issues.append(issue("error", "stale_scaffold", "A completed result still contains the initial scaffold uncertainty."))

    polished_text = result.get("polished_text")
    if status == "completed" and "polished_text" in result and (
        not isinstance(polished_text, str) or not polished_text.strip()
    ):
        issues.append(issue("error", "polished_text_empty", "A completed result cannot contain empty or non-string polished_text."))
    if status == "completed" and polished == "":
        issues.append(issue("error", "polished_output_empty", "A completed result cannot have an empty generated polished artifact."))
    if isinstance(polished_text, str):
        looks_like_path = "\n" not in polished_text and bool(
            polished_text.startswith(("/", "./", "../"))
            or re.match(r"^[A-Za-z]:[\\/]", polished_text)
            or re.search(r"\.(?:md|txt|tex|docx|json|html)$", polished_text, re.IGNORECASE)
        )
        if looks_like_path:
            candidate = Path(polished_text)
            if not candidate.is_absolute():
                candidate = base_dir / candidate
            if not candidate.exists():
                issues.append(issue("error", "polished_artifact_missing", f"Declared polished_text path does not exist: {polished_text}"))
            elif status == "completed" and candidate.is_file() and candidate.stat().st_size == 0:
                issues.append(issue("error", "polished_artifact_empty", f"Declared polished_text path is empty: {polished_text}"))
            elif polished is not None and candidate.suffix.lower() in {".md", ".txt", ".tex", ".json", ".html"}:
                try:
                    declared_text = read_utf8(candidate)
                    if declared_text.rstrip("\r\n") != polished.rstrip("\r\n"):
                        issues.append(issue("error", "polished_text_mismatch", "The text at polished_text differs from the generated polished artifact."))
                except ValueError as exc:
                    issues.append(issue("error", "polished_artifact_read", str(exc)))
        elif polished is not None and polished_text.rstrip("\r\n") != polished.rstrip("\r\n"):
            issues.append(issue("error", "polished_text_mismatch", "Inline polished_text differs from the generated polished artifact."))

    changes = result.get("change_records")
    if changes is not None and not isinstance(changes, (list, str)):
        issues.append(issue("error", "change_records_type", "change_records must be an array or a path string."))
    if changed_segment_count and status == "completed" and not changes:
        issues.append(issue("error", "change_records_empty", "Changed segments exist but completed change_records is empty."))
    change_paths = []
    if isinstance(changes, str) and changes.strip():
        change_paths.append((changes, None))
    elif isinstance(changes, list):
        for change_index, change_record in enumerate(changes):
            if not isinstance(change_record, dict):
                issues.append(issue("error", "change_record_schema", "Each change_records item must be an object.", change_index=change_index))
                continue
            path_value = change_record.get("path", change_record.get("record_path"))
            if path_value is not None:
                if not isinstance(path_value, str) or not path_value.strip():
                    issues.append(issue("error", "change_record_schema", "A change-record path must be a nonempty string.", change_index=change_index))
                else:
                    change_paths.append((path_value, change_index))
            else:
                required_record_fields = {"segment_id", "original", "revised", "change_types", "reason", "evidence"}
                missing_record_fields = sorted(required_record_fields - set(change_record))
                if missing_record_fields:
                    issues.append(issue("error", "change_record_schema", f"Inline change record lacks fields or a path: {missing_record_fields}", change_index=change_index))
    for change_path, change_index in change_paths:
        candidate = Path(change_path)
        if not candidate.is_absolute():
            candidate = base_dir / candidate
        if not candidate.exists():
            issues.append(issue("error", "change_records_missing", f"Declared change_records path does not exist: {change_path}", change_index=change_index))
        elif changed_segment_count and status == "completed" and candidate.is_file() and candidate.stat().st_size == 0:
            issues.append(issue("error", "change_records_empty", f"Declared change_records path is empty: {change_path}", change_index=change_index))

    artifacts = result.get("artifacts")
    if artifacts is not None and not isinstance(artifacts, list):
        issues.append(issue("error", "artifacts_type", "artifacts must be an array when present."))
    elif isinstance(artifacts, list):
        if status == "completed" and not artifacts and "polished_text" not in result:
            issues.append(issue("error", "editable_output_missing", "A completed result needs an editable polished_text field or artifact paths."))
        for artifact_index, artifact in enumerate(artifacts):
            if not isinstance(artifact, str) or not artifact.strip():
                issues.append(issue("error", "artifact_schema", "Every artifact must be a nonempty path string.", artifact_index=artifact_index))
                continue
            candidate = Path(artifact)
            if not candidate.is_absolute():
                candidate = base_dir / candidate
            if not candidate.exists():
                issues.append(issue("error", "artifact_missing", f"Declared artifact does not exist: {artifact}"))
    elif status == "completed" and "polished_text" not in result:
        issues.append(issue("error", "editable_output_missing", "A completed result needs an editable polished_text field or artifacts array."))

    contract = case_output_contract(case)
    properties, required, recognized = contract_schema(contract)
    if contract is not None and not recognized:
        issues.append(issue("warning", "contract_unrecognized", "output_contract format was not recognized; Agent must verify every original field manually."))
    for key in required:
        if key not in result:
            issues.append(issue("error", "contract_field_missing", f"Missing original output_contract field: {key}."))
        elif key in properties:
            for message in validate_value_against_schema(result[key], properties[key], key):
                issues.append(issue("error", "contract_field_type", message))
    return issues


def command_scaffold(args: argparse.Namespace) -> int:
    case = load_json(args.case)
    if not isinstance(case, dict):
        raise ValueError("case.json must contain an object")
    output_dir = Path(args.output_dir)
    result_path = output_dir / "result.json"
    if result_path.exists():
        print(dump_json({"ok": True, "created": False, "reason": "Existing result.json was not overwritten.", "path": str(result_path)}), end="")
        return 0
    result = {
        "case_id": case_identifier(case),
        "status": "partial",
        "polished_text": "",
        "artifacts": [],
        "sources": [],
        "uncertainties": ["Initial scaffold only; source reading and polishing have not yet been completed."],
        "change_records": [],
    }
    contract = case_output_contract(case)
    properties, required, recognized = contract_schema(contract)
    for key in required:
        if key not in result:
            result[key] = default_for_schema(properties.get(key))
    if contract is not None and not recognized:
        result["uncertainties"].append("The output_contract requires manual interpretation; scaffold field completion is not guaranteed.")
    write_utf8(result_path, dump_json(result))
    print(dump_json({"ok": True, "created": True, "status": "partial", "path": str(result_path), "contract_recognized": recognized}), end="")
    return 0


def command_prepare(args: argparse.Namespace) -> int:
    source = read_utf8(args.source)
    edits = prepare(source, args.source_id)
    write_utf8(args.edits, dump_json(edits), refuse_existing=True)
    print(dump_json({"ok": True, "edits": str(args.edits), "segments": len(edits["segments"]), "source_sha256": edits["source_sha256"]}), end="")
    return 0


def command_finalize(args: argparse.Namespace) -> int:
    if bool(args.result) != bool(args.case):
        raise ValueError("--result and --case must be supplied together")
    source = read_utf8(args.source)
    edits = load_json(args.edits)
    if not isinstance(edits, dict):
        raise ValueError("Editing file must contain a JSON object")
    glossary = load_json(args.glossary) if args.glossary else None
    polished, records, issues = audit_segments(source, edits, glossary)
    structural_codes = {"source_hash", "segments", "segment_schema", "coverage", "original_mismatch", "revised_type"}
    can_render = not any(item["code"] in structural_codes for item in issues)
    alignment_path = Path(args.alignment) if args.alignment else Path(args.changes).with_name("sentence_alignment.jsonl")
    if can_render:
        write_utf8(args.polished, polished)
        change_text = "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records)
        write_utf8(args.changes, change_text)
        alignment_records = []
        for segment in edits["segments"]:
            alignment_record = dict(segment)
            alignment_record["changed"] = segment["original"] != segment["revised"]
            alignment_records.append(alignment_record)
        alignment_text = "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in alignment_records)
        write_utf8(alignment_path, alignment_text)
    else:
        issues.append(issue(
            "error", "render_suppressed",
            "Source integrity or coverage failed; existing polished, change-record and sentence-alignment files were not overwritten.",
        ))
    # Establish an honest in-progress audit before checking declared artifacts.
    write_utf8(args.audit, dump_json({
        "schema_version": SCHEMA_VERSION,
        "ok": False,
        "status": "validating",
        "message": "Audit is in progress; this file is replaced by the final report before the command returns.",
    }))
    result = None
    if args.result:
        if not Path(args.result).exists():
            issues.append(issue("error", "result_missing", f"Result file does not exist: {args.result}"))
        else:
            result = load_json(args.result)
            case = load_json(args.case)
            issues.extend(validate_result(
                case, result, Path(args.result).parent,
                changed_segment_count=len(records), polished=polished,
            ))
    if isinstance(result, dict) and result.get("status") == "completed" and any(item["severity"] == "error" for item in issues):
        issues.append(issue("error", "completed_with_errors", "A result with audit or contract errors cannot remain completed; fix them or use partial/failed."))
    errors = [item for item in issues if item["severity"] == "error"]
    warnings = [item for item in issues if item["severity"] == "warning"]
    artifacts = {"audit": str(args.audit)}
    if can_render:
        artifacts.update({"polished": str(args.polished), "change_records": str(args.changes), "sentence_alignment": str(alignment_path)})
    audit = {
        "schema_version": SCHEMA_VERSION,
        "ok": not errors,
        "status": "passed" if not errors else "failed",
        "source_id": edits.get("source_id"),
        "source_sha256": text_sha256(source),
        "source_length": len(source),
        "segment_count": len(edits.get("segments", [])),
        "changed_segment_count": len(records),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "issues": issues,
        "scope": [
            "Lossless source spans and revised-text reconstruction",
            "Change type, reason and evidence presence",
            "Deterministic number, measurement, math, code, citation, cross-reference, link, DOI and label comparison",
            "Rule-based semantic feature and glossary risk checks",
            "Common output_contract and result.json checks when supplied",
        ],
        "limitations": [
            "String and category checks do not prove scientific or bilingual semantic equivalence.",
            "External evidence quotes are checked for fields but not against unavailable external full texts.",
            "Complex Office objects and unprovided source materials require separate inspection.",
        ],
        "artifacts": artifacts,
    }
    write_utf8(args.audit, dump_json(audit))
    print(dump_json({"ok": not errors, "audit": str(args.audit), "polished": str(args.polished) if can_render else None, "changes": str(args.changes) if can_render else None, "sentence_alignment": str(alignment_path) if can_render else None, "changed_segments": len(records), "errors": len(errors), "warnings": len(warnings)}), end="")
    return 0 if not errors else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    scaffold_parser = subparsers.add_parser("scaffold", help="Create an honest partial result.json without overwriting")
    scaffold_parser.add_argument("--case", required=True)
    scaffold_parser.add_argument("--output-dir", required=True)
    scaffold_parser.set_defaults(func=command_scaffold)
    prepare_parser = subparsers.add_parser("prepare", help="Prepare lossless source spans for Agent editing")
    prepare_parser.add_argument("--source", required=True)
    prepare_parser.add_argument("--source-id", required=True)
    prepare_parser.add_argument("--edits", required=True)
    prepare_parser.set_defaults(func=command_prepare)
    finalize_parser = subparsers.add_parser("finalize", help="Reassemble, audit and write final editable text artifacts")
    finalize_parser.add_argument("--source", required=True)
    finalize_parser.add_argument("--edits", required=True)
    finalize_parser.add_argument("--polished", required=True)
    finalize_parser.add_argument("--changes", required=True)
    finalize_parser.add_argument("--audit", required=True)
    finalize_parser.add_argument("--alignment", help="All-segment JSONL; defaults to sentence_alignment.jsonl beside --changes")
    finalize_parser.add_argument("--glossary")
    finalize_parser.add_argument("--case")
    finalize_parser.add_argument("--result")
    finalize_parser.set_defaults(func=command_finalize)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ValueError, OSError) as exc:
        print(dump_json({"ok": False, "error": str(exc)}), end="", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
