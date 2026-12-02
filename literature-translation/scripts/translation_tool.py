#!/usr/bin/env python3
"""Deterministic preparation and QA for evidence-linked literature translation.

Python 3.9+ standard library only. The model translates masked text; this tool
never infers a scientific translation or invents missing source content.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

VERSION = "1.0.0"
PLACEHOLDER_RE = re.compile(r"\[\[U\d{4,}:P\d{3}\]\]")
NUMBER_CORE = r"(?:\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?|\.\d+)(?:[eE][+\-−]?\d+)?"
NUMBER_SIGNED = rf"(?:[+\-−±]\s*)?{NUMBER_CORE}"
NUMBER_RANGE = rf"{NUMBER_SIGNED}(?:\s*(?:–|—|(?<=\d)-(?=\d))\s*{NUMBER_SIGNED})?"
UNIT_BASE = (
    r"(?:%|‰|°\s*[CFK]|µmol|μmol|nmol|mmol|mol|µM|μM|nM|mM|M|"
    r"µg|μg|ng|mg|kg|g|µL|μL|nL|mL|L|µm|μm|nm|mm|cm|km|m|"
    r"kHz|MHz|GHz|Hz|kPa|MPa|GPa|Pa|mbar|bar|kV|mV|V|mA|A|"
    r"kW|W|kJ|J|keV|MeV|GeV|eV|kDa|Da|rpm|min|ms|s|h|K)"
)
UNIT_SUFFIX = r"(?:\s*(?:\^\s*[+\-−]?\d+|[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+))?"
UNIT = rf"{UNIT_BASE}{UNIT_SUFFIX}(?:\s*/\s*{UNIT_BASE}{UNIT_SUFFIX})?(?![A-Za-z])"
MATH_LEFT = r"(?:[Δδ]?[A-Za-zΑ-ω](?:[_^][A-Za-z0-9]+|[₀-₉²³])?)?"
MATH_RIGHT_ATOM = rf"(?:[+\-−±]?(?:{NUMBER_CORE}|[A-Za-zΑ-ω][A-Za-z0-9Α-ω_{{}}^'²³⁴⁵⁶⁷⁸⁹⁰⁻]*))"
MATH_RELATION = rf"(?<![A-Za-z0-9]){MATH_LEFT}\s*(?:=|<|>|≤|≥|≈|≠)\s*{MATH_RIGHT_ATOM}(?:\s*[+\-−*/]\s*{MATH_RIGHT_ATOM})*"
PROTECTION_PATTERNS: Sequence[Tuple[str, re.Pattern[str]]] = (
    ("display_math", re.compile(r"\$\$.*?\$\$|\\\[.*?\\\]|\\begin\{[^}]+\}.*?\\end\{[^}]+\}", re.DOTALL)),
    ("inline_math", re.compile(r"\$[^$\n]+\$|\\\(.+?\\\)", re.DOTALL)),
    ("math_relation", re.compile(MATH_RELATION)),
    ("url", re.compile(r"https?://[^\s<>]*[A-Za-z0-9/#)]", re.IGNORECASE)),
    ("doi", re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Z0-9]*[A-Z0-9)]", re.IGNORECASE)),
    ("bracket_citation", re.compile(r"\[(?:\s*[A-Za-z]{0,4}\s*\d+(?:\s*[-–—,;]\s*[A-Za-z]{0,4}\s*\d+)*\s*)\]")),
    ("number_unit", re.compile(rf"(?<![A-Za-z0-9_.]){NUMBER_RANGE}\s*{UNIT}")),
    ("number", re.compile(rf"(?<![A-Za-z0-9_.]){NUMBER_RANGE}(?![A-Za-z0-9_])")),
    ("greek_symbol", re.compile(r"[Α-Ωα-ω](?:\^\d+|[₀-₉²³])?")),
    ("chemical_or_acronym", re.compile(r"(?<![A-Za-z0-9])(?:[A-Z][a-z]?\d*){2,}(?![A-Za-z0-9])")),
)
ADDED_NUMBER_RE = re.compile(rf"(?<![A-Za-z0-9_.]){NUMBER_CORE}(?![A-Za-z0-9_])")
REFERENCE_HEADING_RE = re.compile(r"^(?:references|bibliography|reference list|literature cited)\.?$", re.IGNORECASE)
NON_REFERENCE_HEADING_RE = re.compile(r"^(?:appendix|appendices|supplementary|supporting information|acknowledg?e?ments?)\b", re.IGNORECASE)
CAPTION_RE = re.compile(r"^(?:(?:supplementary\s+)?(?:fig(?:ure)?|table|scheme|chart)\.?)\s*[A-Z]?\d+", re.IGNORECASE)
HEADING_RE = re.compile(
    r"^(?:(?:\d+(?:\.\d+)*[.)]?\s+)?(?:abstract|keywords?|introduction|background|"
    r"methods?|methodology|materials? and methods?|experimental(?: section)?|"
    r"results?(?: and discussion)?|discussion|conclusions?|summary|references|"
    r"bibliography|acknowledg?e?ments?|funding|data availability|"
    r"author contributions?|conflicts? of interest|appendix|supplementary information))\.?$",
    re.IGNORECASE,
)
NUMBERED_HEADING_RE = re.compile(r"^\d+(?:\.\d+)*[.)]?\s+\S.{0,140}$")
LOGIC_MARKERS = (
    "not", "no", "never", "neither", "nor", "without", "cannot", "can't",
    "only", "solely", "unless", "except", "although", "though", "however",
    "but", "despite", "rather than", "instead of", "may", "might", "could",
    "approximately", "about", "at least", "at most", "up to", "less than",
    "more than", "respectively", "because", "due to", "therefore", "whereas",
)
ABBREVIATIONS = {
    "al", "cf", "dr", "eq", "etc", "fig", "figs", "i.e", "e.g", "mr", "mrs",
    "ms", "prof", "ref", "refs", "sec", "secs", "st", "vs", "ca", "approx",
}


class ToolError(Exception):
    pass


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError as exc:
        raise ToolError(f"file_not_found: {path}") from exc
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ToolError(f"invalid_utf8_or_json: {path}: {exc}") from exc


def read_jsonl(path: Path) -> List[Any]:
    records: List[Any] = []
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            for line_number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ToolError(f"invalid_jsonl: {path}:{line_number}: {exc}") from exc
    except FileNotFoundError as exc:
        raise ToolError(f"file_not_found: {path}") from exc
    except UnicodeError as exc:
        raise ToolError(f"invalid_utf8: {path}: {exc}") from exc
    return records


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def write_jsonl(path: Path, records: Iterable[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def emit(command: str, **values: Any) -> None:
    print(json.dumps({"command": command, "tool_version": VERSION, **values}, ensure_ascii=False, indent=2))


def is_structured_block(raw: str) -> bool:
    lines = [line for line in raw.splitlines() if line.strip()]
    if len(lines) < 2:
        return False
    if "\t" in raw:
        return True
    pipe_lines = sum(line.lstrip().startswith("|") for line in lines)
    math_lines = sum("\\[" in line or "$$" in line or "\\begin{" in line for line in lines)
    return pipe_lines >= 2 or math_lines >= 2


def normalize_block(raw: str) -> Tuple[str, bool, List[str]]:
    structured = is_structured_block(raw)
    lines = [line.strip() for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n") if line.strip()]
    if not lines:
        return "", structured, []
    if structured:
        return "\n".join(lines), structured, []
    flags: List[str] = []
    text = lines[0]
    for next_line in lines[1:]:
        if text.endswith("-") and next_line[:1].islower():
            flags.append("possible_line_end_hyphenation")
            text += next_line
        else:
            text += " " + next_line
    text = re.sub(r"[\t ]+", " ", text).strip()
    return text, structured, sorted(set(flags))


def classify_source(source: str, structured: bool, in_references: bool) -> str:
    stripped = source.strip()
    if re.fullmatch(r"(?:page\s+)?\d{1,4}", stripped, re.IGNORECASE):
        return "page_number"
    if REFERENCE_HEADING_RE.fullmatch(stripped):
        return "heading"
    if in_references and NON_REFERENCE_HEADING_RE.match(stripped):
        return "heading"
    if in_references:
        return "reference"
    if REFERENCE_HEADING_RE.match(stripped) or HEADING_RE.match(stripped):
        return "heading"
    if NUMBERED_HEADING_RE.match(stripped) and len(stripped) <= 180 and not stripped.endswith((".", "?", "!")):
        return "heading"
    if CAPTION_RE.match(stripped):
        return "caption"
    if structured:
        return "table"
    if stripped.startswith(("$$", "\\[", "\\begin{equation", "\\begin{align")):
        return "formula"
    return "paragraph"


def find_logic_markers(source: str) -> List[str]:
    found: List[str] = []
    for marker in LOGIC_MARKERS:
        pattern = r"(?<![A-Za-z])" + re.escape(marker) + r"(?![A-Za-z])"
        if re.search(pattern, source, re.IGNORECASE):
            found.append(marker)
    return found


def terminal_for_join(source: str) -> bool:
    return bool(re.search(r"[.!?。！？](?:[\"')\]]+)?$", source.strip()))


def can_join_across_page(previous: Dict[str, Any], current: Dict[str, Any]) -> bool:
    if previous["kind"] != "paragraph" or current["kind"] != "paragraph":
        return False
    if current["page"] != previous["pages"][-1] + 1:
        return False
    source = previous["source"].rstrip()
    if terminal_for_join(source):
        return False
    first = current["source"].lstrip()[:1]
    continuation_word = re.search(r"([A-Za-z]+)$", source)
    conjunction = bool(continuation_word and continuation_word.group(1).lower() in {
        "and", "or", "but", "while", "although", "because", "which", "that", "with", "for", "to", "of", "in", "by",
    })
    return bool(first and (first.islower() or source.endswith(("-", ",", ";", ":", "(")) or conjunction))


def split_sentences(text: str, structured: bool = False) -> List[str]:
    if structured or not text:
        return [text]
    boundaries: List[int] = []
    for match in re.finditer(r"([.!?。！？])(?:[\"')\]]*)\s+", text):
        punctuation_position = match.start(1)
        next_text = text[match.end():]
        if next_text[:1].islower():
            continue
        prefix = text[:punctuation_position]
        word_match = re.search(r"([A-Za-z]+(?:\.[A-Za-z]+)?)$", prefix)
        if word_match:
            word = word_match.group(1).lower()
            if word in ABBREVIATIONS or (len(word) == 1 and word.isalpha()):
                continue
        boundaries.append(match.end())
    sentences: List[str] = []
    start = 0
    for boundary in boundaries:
        sentence = text[start:boundary].strip()
        if sentence:
            sentences.append(sentence)
        start = boundary
    remaining = text[start:].strip()
    if remaining:
        sentences.append(remaining)
    return sentences or [text]


def mask_text(text: str, unit_id: str, start_counter: int = 1) -> Tuple[str, Dict[str, str], int]:
    output: List[str] = []
    protected: Dict[str, str] = {}
    position = 0
    counter = start_counter
    while position < len(text):
        best: Optional[Tuple[int, int, int, str, re.Match[str]]] = None
        for priority, (kind, pattern) in enumerate(PROTECTION_PATTERNS):
            match = pattern.search(text, position)
            if match is None or match.end() == match.start():
                continue
            candidate = (match.start(), priority, match.end(), kind, match)
            if best is None or (candidate[0], candidate[1]) < (best[0], best[1]):
                best = candidate
        if best is None:
            output.append(text[position:])
            break
        start, _, end, kind, match = best
        output.append(text[position:start])
        original = match.group(0)
        token = f"[[{unit_id}:P{counter:03d}]]"
        protected[token] = original
        output.append(token)
        counter += 1
        position = end
    return "".join(output), protected, counter


def command_prepare(args: argparse.Namespace) -> int:
    source_path = Path(args.source)
    try:
        raw = source_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError as exc:
        raise ToolError(f"file_not_found: {source_path}") from exc
    except UnicodeError as exc:
        raise ToolError(f"invalid_utf8: {source_path}: {exc}") from exc
    if not raw.strip():
        raise ToolError("empty_source_text: extraction yielded no text; render or OCR the PDF instead of inventing content")
    document_hash = file_sha256(source_path)
    pages = raw.split("\f")
    candidates: List[Dict[str, Any]] = []
    edge_occurrences: Dict[str, set] = {}
    order = 0
    in_references = False
    section = "Front matter"
    for page_number, page_text in enumerate(pages, 1):
        if not page_text.strip():
            continue
        blocks = re.split(r"\n\s*\n", page_text.strip())
        nonempty_indices = [index for index, block in enumerate(blocks) if block.strip()]
        for block_index, block in enumerate(blocks):
            source, structured, flags = normalize_block(block)
            if not source:
                continue
            kind = classify_source(source, structured, in_references)
            if kind == "page_number" and block_index not in {nonempty_indices[0], nonempty_indices[-1]}:
                kind = "paragraph"
            if REFERENCE_HEADING_RE.fullmatch(source.strip()):
                section = "References"
                in_references = True
            elif kind == "heading" and NON_REFERENCE_HEADING_RE.match(source.strip()):
                in_references = False
                section = re.sub(r"^\d+(?:\.\d+)*[.)]?\s+", "", source).strip()
            elif kind == "heading":
                section = re.sub(r"^\d+(?:\.\d+)*[.)]?\s+", "", source).strip()
            candidate = {
                "order": order,
                "page": page_number,
                "pages": [page_number],
                "source": source,
                "structured": structured,
                "kind": kind,
                "section": section,
                "flags": flags,
                "translatable": kind != "page_number",
                "exclusion_reason": "page number" if kind == "page_number" else "",
                "join_method": "none",
            }
            order += 1
            if block_index == nonempty_indices[0] or block_index == nonempty_indices[-1]:
                if len(source) <= 200 and len(source.split()) <= 30:
                    edge_occurrences.setdefault(source.casefold(), set()).add(page_number)
            candidates.append(candidate)
    if not candidates:
        raise ToolError("no_source_blocks: no nonempty blocks were found")
    for candidate in candidates:
        key = candidate["source"].casefold()
        pages_with_edge = edge_occurrences.get(key, set())
        if candidate["page"] > 1 and candidate["page"] in pages_with_edge and len(pages_with_edge) >= 2:
            candidate["translatable"] = False
            candidate["exclusion_reason"] = "repeated running header/footer"
            candidate["flags"] = sorted(set(candidate["flags"] + ["repeated_running_text"]))
    included = [candidate for candidate in candidates if candidate["translatable"]]
    excluded = [candidate for candidate in candidates if not candidate["translatable"]]
    merged: List[Dict[str, Any]] = []
    for candidate in included:
        if merged and can_join_across_page(merged[-1], candidate):
            previous = merged[-1]
            separator = "" if previous["source"].endswith("-") else " "
            previous["source"] += separator + candidate["source"]
            previous["pages"] = sorted(set(previous["pages"] + candidate["pages"]))
            previous["structured"] = previous["structured"] or candidate["structured"]
            previous["flags"] = sorted(set(previous["flags"] + candidate["flags"] + ["cross_page_join_review"]))
            previous["join_method"] = "cross_page_syntax"
        else:
            merged.append(candidate)
    final_candidates = sorted(merged + excluded, key=lambda item: item["order"])
    units: List[Dict[str, Any]] = []
    for number, candidate in enumerate(final_candidates, 1):
        unit_id = f"U{number:04d}"
        source_sentences = split_sentences(candidate["source"], candidate["structured"])
        sentence_records: List[Dict[str, Any]] = []
        masked_sentences: List[str] = []
        counter = 1
        for sentence_number, sentence in enumerate(source_sentences, 1):
            masked, protected, counter = mask_text(sentence, unit_id, counter)
            sentence_records.append({
                "id": f"{unit_id}-S{sentence_number:02d}",
                "source": sentence,
                "masked_source": masked,
                "protected": protected,
            })
            masked_sentences.append(masked)
        unit = {
            "id": unit_id,
            "kind": candidate["kind"],
            "section": candidate["section"],
            "pages": candidate["pages"],
            "source": candidate["source"],
            "masked_source": " ".join(masked_sentences),
            "sentences": sentence_records,
            "logic_markers": find_logic_markers(candidate["source"]),
            "flags": candidate["flags"],
            "translatable": candidate["translatable"],
            "exclusion_reason": candidate["exclusion_reason"],
            "join_method": candidate["join_method"],
            "document_sha256": document_hash,
            "source_file_name": source_path.name,
        }
        units.append(unit)
    output_path = Path(args.out)
    write_jsonl(output_path, units)
    flagged = [unit["id"] for unit in units if unit["flags"]]
    emit(
        "prepare",
        status="prepared",
        out=str(output_path),
        source_sha256=document_hash,
        pages_with_text=sum(bool(page.strip()) for page in pages),
        units=len(units),
        translatable_units=sum(bool(unit["translatable"]) for unit in units),
        excluded_units=sum(not bool(unit["translatable"]) for unit in units),
        cross_page_joins=sum(unit["join_method"] != "none" for unit in units),
        flagged_units=flagged,
    )
    return 0


def issue(code: str, message: str, unit_id: Optional[str] = None, **details: Any) -> Dict[str, Any]:
    value: Dict[str, Any] = {"code": code, "message": message}
    if unit_id is not None:
        value["unit_id"] = unit_id
    value.update(details)
    return value


def latin_literal_pattern(value: str) -> re.Pattern[str]:
    escaped = re.escape(value)
    prefix = r"(?<![A-Za-z0-9])" if value[:1].isascii() and value[:1].isalnum() else ""
    suffix = r"(?![A-Za-z0-9])" if value[-1:].isascii() and value[-1:].isalnum() else ""
    return re.compile(prefix + escaped + suffix, re.IGNORECASE)


def contains_literal(text: str, value: str) -> bool:
    return bool(value) and bool(latin_literal_pattern(value).search(text))


def replace_literal(text: str, old: str, new: str) -> Tuple[str, int]:
    if not old:
        return text, 0
    return latin_literal_pattern(old).subn(lambda _: new, text)


def load_glossary(path: Optional[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    if not path:
        return [], []
    root = read_json(Path(path))
    entries = root.get("entries") if isinstance(root, dict) else None
    if not isinstance(entries, list):
        raise ToolError("invalid_glossary: root must be an object with an entries array")
    errors: List[Dict[str, Any]] = []
    cleaned: List[Dict[str, Any]] = []
    seen: set = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            errors.append(issue("glossary_entry_type", f"entries[{index}] must be an object"))
            continue
        entry_id = entry.get("id")
        source = entry.get("source")
        target = entry.get("target")
        if not all(isinstance(value, str) and value.strip() for value in (entry_id, source, target)):
            errors.append(issue("glossary_required_fields", f"entries[{index}] requires nonempty id, source and target"))
            continue
        if entry_id in seen:
            errors.append(issue("glossary_duplicate_id", entry_id))
            continue
        seen.add(entry_id)
        for field in ("variants", "forbidden", "backfill_from"):
            if field in entry and (not isinstance(entry[field], list) or not all(isinstance(item, str) and item for item in entry[field])):
                errors.append(issue("glossary_field_type", f"{entry_id}.{field} must be an array of nonempty strings"))
        cleaned.append(entry)
    return cleaned, errors


def restore_masked_text(masked: str, protected: Dict[str, str], unit_id: str, errors: List[Dict[str, Any]]) -> str:
    actual_tokens = [match.group(0) for match in PLACEHOLDER_RE.finditer(masked)]
    expected_tokens = list(protected)
    missing = list((Counter(expected_tokens) - Counter(actual_tokens)).elements())
    unexpected = list((Counter(actual_tokens) - Counter(expected_tokens)).elements())
    if missing:
        errors.append(issue("protected_token_missing", "protected placeholders are missing or duplicated incorrectly", unit_id, tokens=missing))
    if unexpected:
        errors.append(issue("protected_token_unexpected", "unknown or duplicated protected placeholders", unit_id, tokens=unexpected))
    # Detect damaged placeholders rather than silently leaving them in a deliverable.
    residue = PLACEHOLDER_RE.sub("", masked)
    if "[[" in residue or "]]" in residue:
        bracket_count = residue.count("[[") + residue.count("]]")
        if bracket_count:
            errors.append(issue("protected_token_malformed", "malformed double-bracket placeholder residue", unit_id))
    restored = masked
    for token in sorted(protected, key=len, reverse=True):
        restored = restored.replace(token, protected[token])
    return restored


def join_targets(parts: List[str], target_language: str) -> str:
    if target_language.lower().startswith(("zh", "ja")):
        joined = ""
        for part in parts:
            if joined and re.search(r"[.!?][\"')\]]?$", joined) and re.match(r"[A-Za-z0-9(\[]", part):
                joined += " "
            joined += part
        return joined
    return " ".join(parts)


def load_translation_records(directory: Path, errors: List[Dict[str, Any]]) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, str]]:
    if not directory.is_dir():
        raise ToolError(f"translations_directory_not_found: {directory}")
    records: Dict[str, Dict[str, Any]] = {}
    hashes: Dict[str, str] = {}
    files = sorted(directory.glob("*.jsonl"))
    if not files:
        errors.append(issue("no_translation_batches", f"no JSONL batches in {directory}"))
    for path in files:
        hashes[path.name] = file_sha256(path)
        for line_number, record in enumerate(read_jsonl(path), 1):
            if not isinstance(record, dict) or not isinstance(record.get("id"), str):
                errors.append(issue("translation_record_type", f"{path.name}:{line_number} requires an object with id"))
                continue
            unit_id = record["id"]
            if unit_id in records:
                errors.append(issue("translation_duplicate_unit", "unit translated in more than one record", unit_id, file=path.name))
                continue
            records[unit_id] = record
    return records, hashes


def compile_translation(args: argparse.Namespace) -> int:
    units_path = Path(args.units)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    units_raw = read_jsonl(units_path)
    units: List[Dict[str, Any]] = []
    unit_by_id: Dict[str, Dict[str, Any]] = {}
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    for index, unit in enumerate(units_raw, 1):
        if not isinstance(unit, dict) or not isinstance(unit.get("id"), str):
            errors.append(issue("unit_record_type", f"units record {index} is invalid"))
            continue
        if unit["id"] in unit_by_id:
            errors.append(issue("unit_duplicate_id", unit["id"]))
            continue
        for field in ("source", "masked_source", "kind", "section", "pages", "sentences", "translatable"):
            if field not in unit:
                errors.append(issue("unit_required_field", f"missing {field}", unit["id"]))
        units.append(unit)
        unit_by_id[unit["id"]] = unit
    glossary, glossary_errors = load_glossary(args.glossary)
    errors.extend(glossary_errors)
    records, batch_hashes = load_translation_records(Path(args.translations_dir), errors)
    for unit_id in sorted(set(records) - set(unit_by_id)):
        errors.append(issue("translation_unknown_unit", "translation record has no source unit", unit_id))
    backfill_records: List[Dict[str, Any]] = []
    output_units: List[Dict[str, Any]] = []
    aggregate_uncertainty: List[Dict[str, Any]] = []
    for unit in units:
        unit_id = unit["id"]
        base_output = {
            "id": unit_id,
            "kind": unit.get("kind"),
            "section": unit.get("section"),
            "pages": unit.get("pages", []),
            "source": unit.get("source", ""),
            "logic_markers": unit.get("logic_markers", []),
            "flags": unit.get("flags", []),
        }
        if not unit.get("translatable", True):
            output_units.append({**base_output, "translation": "", "status": "excluded", "basis": unit.get("exclusion_reason", "excluded"), "uncertainty": [], "sentence_alignment": []})
            continue
        record = records.get(unit_id)
        if record is None:
            errors.append(issue("translation_missing_unit", "no translation record", unit_id))
            uncertainty = ["缺少译文记录。"]
            aggregate_uncertainty.append({"unit_id": unit_id, "items": uncertainty})
            output_units.append({**base_output, "translation": "", "status": "untranslated", "basis": "", "uncertainty": uncertainty, "sentence_alignment": []})
            continue
        status = record.get("status", "translated")
        basis = record.get("basis", "")
        uncertainty = record.get("uncertainty", [])
        if not isinstance(uncertainty, list) or not all(isinstance(item, str) for item in uncertainty):
            errors.append(issue("uncertainty_type", "uncertainty must be an array of strings", unit_id))
            uncertainty = []
        if uncertainty:
            aggregate_uncertainty.append({"unit_id": unit_id, "items": uncertainty})
        if status not in {"translated", "preserved", "unreadable", "untranslated"}:
            errors.append(issue("translation_status", "unsupported status", unit_id, value=status))
            status = "untranslated"
        if status in {"unreadable", "untranslated"}:
            if not uncertainty:
                errors.append(issue("uncertainty_required", "unreadable/untranslated units require an explicit reason", unit_id))
            output_units.append({**base_output, "translation": "", "status": status, "basis": basis if isinstance(basis, str) else "", "uncertainty": uncertainty, "sentence_alignment": []})
            continue
        if not isinstance(basis, str) or not basis.strip():
            errors.append(issue("translation_basis_required", "translated/preserved units require a concise translation basis", unit_id))
            basis = ""
        if unit.get("logic_markers") and record.get("logic_check") != "checked":
            errors.append(issue("logic_check_missing", "unit contains negation, modality, comparison or relation markers; set logic_check to checked only after reviewing them", unit_id, markers=unit.get("logic_markers")))
        sentence_targets = record.get("sentence_targets")
        groups: List[Dict[str, Any]] = []
        source_sentences = unit.get("sentences", [])
        sentence_by_id = {sentence.get("id"): sentence for sentence in source_sentences if isinstance(sentence, dict)}
        if isinstance(sentence_targets, list) and sentence_targets:
            flattened: List[str] = []
            for target_index, group in enumerate(sentence_targets, 1):
                if not isinstance(group, dict) or not isinstance(group.get("source_ids"), list) or not isinstance(group.get("masked_translation"), str):
                    errors.append(issue("sentence_target_type", "each sentence target needs source_ids and masked_translation", unit_id, target_index=target_index))
                    continue
                source_ids = group["source_ids"]
                if not source_ids or not all(isinstance(value, str) and value in sentence_by_id for value in source_ids):
                    errors.append(issue("sentence_target_source_id", "unknown or empty source_ids", unit_id, target_index=target_index, value=source_ids))
                    continue
                flattened.extend(source_ids)
                protected: Dict[str, str] = {}
                for source_id in source_ids:
                    protected.update(sentence_by_id[source_id].get("protected", {}))
                masked = group["masked_translation"]
                if args.backfill:
                    for entry in glossary:
                        for old in entry.get("backfill_from", []):
                            masked, count = replace_literal(masked, old, entry["target"])
                            if count:
                                backfill_records.append({"unit_id": unit_id, "glossary_id": entry["id"], "from": old, "to": entry["target"], "count": count})
                restored = restore_masked_text(masked, protected, unit_id, errors)
                groups.append({"target_index": target_index, "source_sentence_ids": source_ids, "translation": restored})
            counts = Counter(flattened)
            expected_ids = [sentence.get("id") for sentence in source_sentences]
            missing = [value for value in expected_ids if counts[value] == 0]
            duplicated = [value for value, count in counts.items() if count > 1]
            if missing:
                errors.append(issue("sentence_coverage_missing", "source sentences absent from sentence_targets", unit_id, sentence_ids=missing))
            if duplicated:
                errors.append(issue("sentence_coverage_duplicate", "source sentences translated more than once", unit_id, sentence_ids=duplicated))
            unknown = sorted(set(flattened) - set(expected_ids))
            if unknown:
                errors.append(issue("sentence_coverage_unknown", "unknown source sentence ids", unit_id, sentence_ids=unknown))
        elif isinstance(record.get("masked_translation"), str):
            warnings.append(issue("paragraph_fallback", "paragraph-level fallback used; sentence_targets is required for ordinary prose", unit_id))
            protected = {}
            for sentence in source_sentences:
                protected.update(sentence.get("protected", {}))
            masked = record["masked_translation"]
            if args.backfill:
                for entry in glossary:
                    for old in entry.get("backfill_from", []):
                        masked, count = replace_literal(masked, old, entry["target"])
                        if count:
                            backfill_records.append({"unit_id": unit_id, "glossary_id": entry["id"], "from": old, "to": entry["target"], "count": count})
            restored = restore_masked_text(masked, protected, unit_id, errors)
            groups = [{"target_index": 1, "source_sentence_ids": list(sentence_by_id), "translation": restored}]
        else:
            errors.append(issue("translation_text_missing", "provide sentence_targets or an explicit paragraph fallback", unit_id))
        translated_parts = [group["translation"] for group in groups]
        translated = join_targets(translated_parts, args.target_language)
        if not translated.strip():
            errors.append(issue("translation_empty", "translation is empty", unit_id))
        if status == "preserved" and translated != unit.get("source", ""):
            errors.append(issue("preserved_text_changed", "status preserved requires exact source text, including spacing; use translated when changes are intended", unit_id))
        if status == "translated" and unit.get("kind") not in {"formula", "table", "reference"}:
            normalized_source = re.sub(r"\s+", " ", unit.get("source", "")).strip().casefold()
            normalized_target = re.sub(r"\s+", " ", translated).strip().casefold()
            if normalized_source == normalized_target and re.search(r"[A-Za-z]{3}", normalized_source):
                warnings.append(issue("possible_untranslated", "translation is identical to Latin-script source; confirm that preservation is intentional", unit_id))
        source_numbers = Counter(ADDED_NUMBER_RE.findall(unit.get("source", "")))
        target_numbers = Counter(ADDED_NUMBER_RE.findall(translated))
        added_numbers = list((target_numbers - source_numbers).elements())
        if added_numbers:
            warnings.append(issue("additional_numeric_token", "translation adds Arabic numeric tokens not present in the source; verify intentional conversion", unit_id, values=added_numbers))
        output_units.append({
            **base_output,
            "translation": translated,
            "status": status,
            "basis": basis,
            "uncertainty": uncertainty,
            "sentence_alignment": groups,
        })
    # Glossary validation is performed on final, restored text, including optional backfill results.
    entry_usage = {entry["id"]: 0 for entry in glossary}
    for entry in glossary:
        variants = [entry["source"]] + entry.get("variants", [])
        for output_unit in output_units:
            if output_unit["status"] != "translated":
                continue
            original = next((unit["source"] for unit in units if unit["id"] == output_unit["id"]), "")
            if not any(contains_literal(original, variant) for variant in variants):
                continue
            entry_usage[entry["id"]] += 1
            translated = output_unit["translation"]
            if not contains_literal(translated, entry["target"]):
                errors.append(issue("glossary_target_missing", f"glossary {entry['id']} requires {entry['target']!r}", output_unit["id"], glossary_id=entry["id"]))
            for forbidden in entry.get("forbidden", []):
                if contains_literal(translated, forbidden):
                    errors.append(issue("glossary_forbidden_translation", f"glossary {entry['id']} forbids {forbidden!r}", output_unit["id"], glossary_id=entry["id"]))
            if entry["id"] not in output_unit.get("basis", ""):
                warnings.append(issue("glossary_basis_reference_missing", f"basis should cite applied glossary id {entry['id']}", output_unit["id"], glossary_id=entry["id"]))
    for entry_id, count in entry_usage.items():
        if count == 0:
            warnings.append(issue("glossary_entry_unused", "glossary entry has no source-text match", glossary_id=entry_id))
    translatable = [unit for unit in output_units if unit["status"] != "excluded"]
    complete = [unit for unit in translatable if unit["status"] in {"translated", "preserved"}]
    incomplete = [unit for unit in translatable if unit["status"] not in {"translated", "preserved"}]
    if errors:
        run_status = "invalid"
        exit_code = 1
    elif incomplete:
        run_status = "partial"
        exit_code = 2
    else:
        run_status = "verified"
        exit_code = 0
    document_hashes = sorted({unit.get("document_sha256", "") for unit in units if unit.get("document_sha256")})
    change_records: List[Dict[str, Any]] = []
    for unit in units:
        if unit.get("join_method") and unit.get("join_method") != "none":
            change_records.append({"type": unit["join_method"], "unit_id": unit["id"], "pages": unit.get("pages", []), "review_flag": "cross_page_join_review"})
    change_records.extend({"type": "glossary_backfill", **record} for record in backfill_records)
    qa = {
        "schema_version": VERSION,
        "case_id": args.case_id,
        "status": run_status,
        "verification_scope": "deterministic structure and literal preservation only; scientific and semantic review remains required",
        "metrics": {
            "source_units": len(output_units),
            "translatable_units": len(translatable),
            "complete_units": len(complete),
            "incomplete_units": len(incomplete),
            "excluded_units": len(output_units) - len(translatable),
            "coverage_ratio": round(len(complete) / len(translatable), 6) if translatable else 0.0,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "glossary_entries": len(glossary),
            "glossary_backfill_replacements": sum(record["count"] for record in backfill_records),
        },
        "errors": errors,
        "warnings": warnings,
        "unresolved_units": [unit["id"] for unit in incomplete],
    }
    translation_document = {
        "schema_version": VERSION,
        "case_id": args.case_id,
        "document_sha256": document_hashes,
        "target_language": args.target_language,
        "status": run_status,
        "units": output_units,
        "glossary": glossary,
        "uncertainty": aggregate_uncertainty,
        "change_records": change_records,
    }
    processing_record = {
        "schema_version": VERSION,
        "case_id": args.case_id,
        "inputs": {
            "units_file": units_path.name,
            "units_sha256": file_sha256(units_path),
            "glossary_sha256": file_sha256(Path(args.glossary)) if args.glossary else None,
            "translation_batch_sha256": batch_hashes,
        },
        "status": run_status,
        "change_records": change_records,
        "manual_review_required": [unit["id"] for unit in units if unit.get("flags")],
        "semantic_review_completed_by_tool": False,
    }
    write_json(output_dir / "translation.json", translation_document)
    write_json(output_dir / "qa-report.json", qa)
    write_json(output_dir / "run-record.json", processing_record)
    lines = [
        "# 双语对照译文",
        "",
        f"- case_id：`{args.case_id}`",
        f"- 结构核验状态：`{run_status}`",
        "- 说明：段号、页码和句级编号对应提取文本；自动核验不改变原文，也不能替代语义复核。",
        "",
    ]
    for unit in output_units:
        if unit["status"] == "excluded":
            continue
        pages = ", ".join(str(page) for page in unit["pages"])
        lines.extend([
            f"## {unit['id']} · {unit['kind']} · p. {pages}",
            "",
            f"**章节：** {unit['section']}",
            "",
            "**原文**",
            "",
            unit["source"],
            "",
            "**译文**",
            "",
            unit["translation"] or f"［{unit['status']}；见不确定性说明］",
            "",
            "**译法依据**",
            "",
            unit["basis"] or "未提供。",
            "",
            "**句级定位**",
            "",
        ])
        if unit["sentence_alignment"]:
            for group in unit["sentence_alignment"]:
                lines.append(f"- 译文句组 {group['target_index']} ← {', '.join(group['source_sentence_ids'])}")
        else:
            lines.append("- 无可用译文句组。")
        if unit["uncertainty"]:
            lines.extend(["", "**不确定性**", ""] + [f"- {item}" for item in unit["uncertainty"]])
        lines.append("")
    (output_dir / "bilingual.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    emit(
        "compile",
        status=run_status,
        output_dir=str(output_dir),
        metrics=qa["metrics"],
        artifacts=["translation.json", "bilingual.md", "qa-report.json", "run-record.json"],
    )
    return exit_code


def schema_type_matches(value: Any, expected: Any) -> bool:
    if isinstance(expected, list):
        return any(schema_type_matches(value, item) for item in expected)
    return {
        "object": lambda: isinstance(value, dict),
        "array": lambda: isinstance(value, list),
        "string": lambda: isinstance(value, str),
        "number": lambda: isinstance(value, (int, float)) and not isinstance(value, bool),
        "integer": lambda: isinstance(value, int) and not isinstance(value, bool),
        "boolean": lambda: isinstance(value, bool),
        "null": lambda: value is None,
    }.get(expected, lambda: True)()


def validate_schema(value: Any, schema: Dict[str, Any], path: str, errors: List[str], require_all_top_properties: bool = False) -> None:
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: expected const {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: value is not in enum")
    expected_type = schema.get("type")
    if expected_type is not None and not schema_type_matches(value, expected_type):
        errors.append(f"{path}: expected type {expected_type}, got {type(value).__name__}")
        return
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        required = list(schema.get("required", []))
        if require_all_top_properties and isinstance(properties, dict):
            required = sorted(set(required) | set(properties))
        for key in required:
            if key not in value:
                errors.append(f"{path}.{key}: required contract field is missing")
        if isinstance(properties, dict):
            for key, child_schema in properties.items():
                if key in value and isinstance(child_schema, dict):
                    validate_schema(value[key], child_schema, f"{path}.{key}", errors)
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: fewer than minItems {schema['minItems']}")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, item in enumerate(value):
                validate_schema(item, item_schema, f"{path}[{index}]", errors)
    if isinstance(value, str) and "minLength" in schema and len(value) < schema["minLength"]:
        errors.append(f"{path}: shorter than minLength {schema['minLength']}")


def dotted_field_exists(value: Dict[str, Any], field: str) -> bool:
    current: Any = value
    for part in field.split("."):
        if not isinstance(current, dict) or part not in current:
            return False
        current = current[part]
    return True


def command_validate_result(args: argparse.Namespace) -> int:
    case = read_json(Path(args.case))
    result = read_json(Path(args.result))
    errors: List[str] = []
    if not isinstance(case, dict) or not isinstance(result, dict):
        raise ToolError("case_and_result_must_be_objects")
    expected_case_id = case.get("case_id", case.get("id"))
    if expected_case_id is None:
        errors.append("case: no case_id or id found")
    elif result.get("case_id") != expected_case_id:
        errors.append("result.case_id: does not exactly match the input case")
    if "output_contract" not in case:
        errors.append("case: output_contract is missing")
        contract = None
    else:
        contract = case["output_contract"]
    if isinstance(contract, str) and contract.strip().startswith(("{", "[")):
        try:
            contract = json.loads(contract)
        except json.JSONDecodeError:
            errors.append("output_contract: string contains invalid JSON")
    if isinstance(contract, dict) and ("properties" in contract or "type" in contract or "required" in contract):
        validate_schema(result, contract, "result", errors, require_all_top_properties=True)
    elif isinstance(contract, dict) and isinstance(contract.get("fields"), list):
        contract = contract["fields"]
    if isinstance(contract, dict) and not ("properties" in contract or "type" in contract or "required" in contract):
        for field, specification in contract.items():
            if field in {"$schema", "title", "description"}:
                continue
            if not dotted_field_exists(result, field):
                errors.append(f"result.{field}: original output_contract field is missing")
            elif isinstance(specification, dict) and "type" in specification:
                value: Any = result
                for part in field.split("."):
                    value = value[part]
                validate_schema(value, specification, f"result.{field}", errors)
    elif isinstance(contract, list):
        for index, field_spec in enumerate(contract):
            if isinstance(field_spec, str):
                field = field_spec
                required = True
                schema: Dict[str, Any] = {}
            elif isinstance(field_spec, dict):
                candidate = field_spec.get("name", field_spec.get("field", field_spec.get("key")))
                if not isinstance(candidate, str):
                    errors.append(f"output_contract[{index}]: no string name/field/key")
                    continue
                field = candidate
                required = field_spec.get("required", True) is not False
                schema = field_spec
            else:
                errors.append(f"output_contract[{index}]: unsupported item type")
                continue
            if required and not dotted_field_exists(result, field):
                errors.append(f"result.{field}: original output_contract field is missing")
            elif schema and dotted_field_exists(result, field):
                value = result
                for part in field.split("."):
                    value = value[part]
                validate_schema(value, schema, f"result.{field}", errors)
    elif contract is not None and not isinstance(contract, dict):
        errors.append("output_contract: unsupported shape; inspect and satisfy it manually")
    status = "valid" if not errors else "invalid"
    emit("validate-result", status=status, case_id=result.get("case_id"), errors=errors)
    return 0 if not errors else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    subparsers = parser.add_subparsers(dest="command", required=True)
    prepare = subparsers.add_parser("prepare", help="segment UTF-8 text and protect invariant tokens")
    prepare.add_argument("--source", required=True, help="UTF-8 text; form feeds delimit PDF pages")
    prepare.add_argument("--out", required=True, help="output units JSONL")
    prepare.set_defaults(handler=command_prepare)
    compile_parser = subparsers.add_parser("compile", help="validate translated batches and build bilingual artifacts")
    compile_parser.add_argument("--units", required=True)
    compile_parser.add_argument("--translations-dir", required=True)
    compile_parser.add_argument("--glossary", help="glossary JSON with an entries array")
    compile_parser.add_argument("--output-dir", required=True)
    compile_parser.add_argument("--case-id", required=True)
    compile_parser.add_argument("--target-language", default="zh")
    compile_parser.add_argument("--backfill", action="store_true", help="apply reviewed backfill_from replacements in final artifacts")
    compile_parser.set_defaults(handler=compile_translation)
    validate_result = subparsers.add_parser("validate-result", help="check case_id and the original output_contract")
    validate_result.add_argument("--case", required=True)
    validate_result.add_argument("--result", required=True)
    validate_result.set_defaults(handler=command_validate_result)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except ToolError as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    except OSError as exc:
        print(json.dumps({"status": "error", "error": f"os_error: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
