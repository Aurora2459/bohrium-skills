#!/usr/bin/env python3
"""Deterministic evidence indexing, validation, and nanopublication-style export.

Standard library only. Semantic claim decomposition remains an Agent responsibility;
this tool verifies structure, exact/normalized quotations, links, and serializations.
"""

from __future__ import annotations

import argparse
import copy
import csv
import decimal
import hashlib
import json
import re
import shutil
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = "1.0.0"
STATUSES = {"success", "partial", "undetermined", "refused"}
EVIDENCE_MODES = {"direct", "inferred", "none"}
CERTAINTIES = {"established", "hedged", "hypothesized", "not_assessable"}
CONFIDENCE_LEVELS = {"high", "moderate", "low", "not_assessable"}
EVIDENCE_ROLES = {"supports", "contradicts", "context"}
EXTRACTION_METHODS = {"text", "ocr", "visual"}
EVIDENCE_KINDS = {"paragraph", "caption", "table", "figure", "equation", "quotation"}
ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]*$")
NUMBER_RE = re.compile(r"(?<![\w.])[-+]?(?:(?:\d+(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")
ATOMICITY_RE = re.compile(
    r"\b(?:and|but|whereas|while|because|therefore|however|moreover)\b|"
    r"[；;]|，(?:并且|同时|因此|然而)|以及",
    re.IGNORECASE,
)


class NanoError(RuntimeError):
    pass


def reject_json_constant(value: str) -> None:
    raise NanoError(f"Non-standard JSON numeric constant is not allowed: {value}")


def read_json(path: str | Path) -> Any:
    try:
        with Path(path).open("r", encoding="utf-8-sig") as handle:
            return json.load(handle, parse_constant=reject_json_constant)
    except FileNotFoundError as exc:
        raise NanoError(f"File not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise NanoError(f"Invalid JSON in {path}: line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc


def write_json(path: str | Path, value: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).replace("\u00ad", "")
    value = value.replace("\u2010", "-").replace("\u2011", "-")
    return re.sub(r"\s+", " ", value).strip()


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def text_lines_location(full_text: str, start: int, end: int) -> dict[str, int]:
    return {
        "line_start": full_text.count("\n", 0, start) + 1,
        "line_end": full_text.count("\n", 0, end) + 1,
    }


def blocks_from_text(
    text: str,
    *,
    page: int | None,
    source_id: str,
) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    pattern = re.compile(r"(?:\r?\n)[ \t]*(?:\r?\n)+")
    cursor = 0
    ordinal = 0
    for match in list(pattern.finditer(text)) + [None]:
        end = match.start() if match else len(text)
        raw = text[cursor:end]
        stripped = raw.strip()
        if stripped:
            ordinal += 1
            leading = len(raw) - len(raw.lstrip())
            trailing = len(raw) - len(raw.rstrip())
            start = cursor + leading
            stop = end - trailing
            if page is None:
                block_id = f"{source_id}:p{ordinal:06d}"
            else:
                block_id = f"{source_id}:p{page:04d}-b{ordinal:03d}"
            locator = text_lines_location(text, start, stop)
            blocks.append(
                {
                    "block_id": block_id,
                    "paragraph_id": block_id,
                    "page": page,
                    "section": None,
                    "kind": "paragraph",
                    "text": stripped,
                    **locator,
                }
            )
        if match:
            cursor = match.end()
    return blocks


def index_pdf(path: Path, source_id: str, layout: bool = False) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    executable = shutil.which("pdftotext")
    if not executable:
        raise NanoError(
            "pdftotext is unavailable. Use the platform PDF text/OCR tool to create a UTF-8 text file, "
            "then index that file; do not invent a text layer."
        )
    command = [executable, "-enc", "UTF-8"]
    if layout:
        command.append("-layout")
    command.extend([str(path), "-"])
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if completed.returncode != 0:
        raise NanoError(f"pdftotext failed for {path}: {completed.stderr.strip()}")
    pages = completed.stdout.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    blocks: list[dict[str, Any]] = []
    sparse_pages: list[int] = []
    for page_number, page_text in enumerate(pages, start=1):
        if len(normalize_text(page_text)) < 20:
            sparse_pages.append(page_number)
        blocks.extend(blocks_from_text(page_text, page=page_number, source_id=source_id))
    text_status = "ok" if blocks and not sparse_pages else "insufficient"
    extraction = {
        "method": "pdftotext",
        "layout": layout,
        "page_count": len(pages),
        "text_status": text_status,
        "sparse_pages": sparse_pages,
        "warnings": [],
    }
    if not blocks:
        extraction["warnings"].append("No text blocks extracted; the PDF may be scanned or inaccessible.")
    elif sparse_pages:
        extraction["warnings"].append(
            "One or more pages have little or no extracted text; render/OCR those pages before using their content."
        )
    return blocks, extraction


def index_plain_text(path: Path, source_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    text = path.read_text(encoding="utf-8-sig")
    blocks = blocks_from_text(text, page=None, source_id=source_id)
    extraction = {"method": "utf8-text", "page_count": None, "text_status": "ok" if blocks else "insufficient", "warnings": []}
    if not blocks:
        extraction["warnings"].append("No non-empty paragraphs found.")
    return blocks, extraction


def nearest_section(element: ET.Element, parent_map: dict[ET.Element, ET.Element]) -> str | None:
    current = parent_map.get(element)
    while current is not None:
        if local_name(current.tag) == "sec":
            for child in current:
                if local_name(child.tag) == "title":
                    value = " ".join("".join(child.itertext()).split())
                    if value:
                        return value
        current = parent_map.get(current)
    return None


def index_xml(path: Path, source_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise NanoError(f"Invalid XML in {path}: {exc}") from exc
    parent_map = {child: parent for parent in root.iter() for child in parent}
    blocks: list[dict[str, Any]] = []
    selected = {"p", "caption", "table", "disp-formula", "disp-quote"}
    for element in root.iter():
        tag = local_name(element.tag)
        if tag not in selected:
            continue
        text = " ".join("".join(element.itertext()).split())
        if not text:
            continue
        original_id = element.attrib.get("id")
        block_id = f"{source_id}:{original_id}" if original_id else f"{source_id}:xml-{len(blocks) + 1:06d}"
        blocks.append(
            {
                "block_id": block_id,
                "paragraph_id": block_id,
                "page": None,
                "section": nearest_section(element, parent_map),
                "kind": {"p": "paragraph", "caption": "caption", "table": "table", "disp-formula": "equation", "disp-quote": "quotation"}[tag],
                "text": text,
                "line_start": None,
                "line_end": None,
            }
        )
    extraction = {"method": "xml-itertext", "page_count": None, "text_status": "ok" if blocks else "insufficient", "warnings": []}
    if not blocks:
        extraction["warnings"].append("No supported JATS/XML text elements found.")
    return blocks, extraction


def index_json_text(path: Path, source_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    value = read_json(path)
    blocks: list[dict[str, Any]] = []

    def visit(node: Any, pointer: str) -> None:
        if isinstance(node, dict):
            for key, child in node.items():
                child_pointer = f"{pointer}/{key}"
                if key.lower() in {"text", "content", "paragraph", "quote", "caption"} and isinstance(child, str) and child.strip():
                    block_id = f"{source_id}:json-{len(blocks) + 1:06d}"
                    blocks.append(
                        {
                            "block_id": block_id,
                            "paragraph_id": block_id,
                            "page": None,
                            "section": pointer or None,
                            "kind": "paragraph",
                            "text": child.strip(),
                            "line_start": None,
                            "line_end": None,
                            "json_pointer": child_pointer,
                        }
                    )
                else:
                    visit(child, child_pointer)
        elif isinstance(node, list):
            for index, child in enumerate(node):
                visit(child, f"{pointer}/{index}")

    visit(value, "")
    extraction = {"method": "json-text-fields", "page_count": None, "text_status": "ok" if blocks else "insufficient", "warnings": []}
    if not blocks:
        extraction["warnings"].append("No text/content/paragraph/quote/caption string fields found.")
    return blocks, extraction


def source_template(source_id: str, path: Path, metadata: dict[str, Any]) -> dict[str, Any]:
    result = {
        "source_id": source_id,
        "title": None,
        "authors": [],
        "year": None,
        "version": None,
        "identifiers": {},
        "file_name": path.name,
        "sha256": sha256_file(path),
        "metadata_notes": "Populate bibliographic fields from the actual document; null or empty values mean not reported or not yet supplied.",
    }
    result.update(metadata)
    result["source_id"] = source_id
    result["file_name"] = metadata.get("file_name", path.name)
    result["sha256"] = sha256_file(path)
    return result


def command_index(args: argparse.Namespace) -> int:
    path = Path(args.input).resolve()
    if not path.is_file():
        raise NanoError(f"Input is not a file: {path}")
    metadata = read_json(args.metadata) if args.metadata else {}
    if not isinstance(metadata, dict):
        raise NanoError("--metadata must contain a JSON object")
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        blocks, extraction = index_pdf(path, args.source_id, args.layout)
    elif suffix in {".txt", ".md"}:
        blocks, extraction = index_plain_text(path, args.source_id)
    elif suffix in {".xml", ".jats", ".nxml"}:
        blocks, extraction = index_xml(path, args.source_id)
    elif suffix == ".json":
        blocks, extraction = index_json_text(path, args.source_id)
    else:
        raise NanoError(f"Unsupported input type {suffix}; convert to PDF, UTF-8 text/Markdown, JATS/XML, or JSON first")
    index = {
        "index_version": SCHEMA_VERSION,
        "source": source_template(args.source_id, path, metadata),
        "extraction": extraction,
        "blocks": blocks,
    }
    write_json(args.output, index)
    print(canonical_json({"output": str(args.output), "source_id": args.source_id, "blocks": len(blocks), "extraction": extraction}))
    return 0


def load_indexes(paths: Iterable[str]) -> dict[str, dict[str, Any]]:
    indexes: dict[str, dict[str, Any]] = {}
    for path in paths:
        index = read_json(path)
        source_id = index.get("source", {}).get("source_id")
        if not source_id:
            raise NanoError(f"Index has no source.source_id: {path}")
        if source_id in indexes:
            raise NanoError(f"Duplicate index for source_id {source_id}")
        indexes[source_id] = index
    return indexes


def quote_matches(quote: str, block: dict[str, Any]) -> list[dict[str, Any]]:
    text = block.get("text", "")
    matches: list[dict[str, Any]] = []
    start = text.find(quote)
    if start >= 0:
        matches.append(
            {
                "block": block,
                "match_type": "exact",
                "char_start": start,
                "char_end": start + len(quote),
            }
        )
        return matches
    normalized_quote = normalize_text(quote)
    if normalized_quote and normalized_quote in normalize_text(text):
        matches.append({"block": block, "match_type": "normalized_whitespace", "char_start": None, "char_end": None})
    return matches


def matching_blocks(evidence: dict[str, Any], index: dict[str, Any]) -> list[dict[str, Any]]:
    quote = evidence.get("quote", "")
    if not isinstance(quote, str) or not quote.strip():
        return []
    matches: list[dict[str, Any]] = []
    for block in index.get("blocks", []):
        matches.extend(quote_matches(quote, block))
    locator = evidence.get("locator") or {}
    if not isinstance(locator, dict):
        locator = {}
    paragraph_id = locator.get("paragraph_id")
    page = locator.get("page")
    if paragraph_id:
        located = [match for match in matches if match["block"].get("paragraph_id") == paragraph_id]
        if located:
            matches = located
    if page is not None:
        located = [match for match in matches if match["block"].get("page") == page]
        if located:
            matches = located
    return matches


def command_resolve(args: argparse.Namespace) -> int:
    document = read_json(args.input)
    if not isinstance(document, dict):
        raise NanoError("Nanopublication input must be a JSON object")
    result = copy.deepcopy(document)
    indexes = load_indexes(args.index)
    sources = result.get("sources", [])
    for source in sources:
        source_id = source.get("source_id")
        if source_id in indexes:
            indexed_source = indexes[source_id]["source"]
            source["sha256"] = indexed_source["sha256"]
            source["file_name"] = indexed_source["file_name"]
    report: list[dict[str, Any]] = []
    for evidence in result.get("evidence", []):
        evidence_id = evidence.get("evidence_id")
        source_id = evidence.get("source_id")
        method = evidence.get("extraction_method", "text")
        if method != "text":
            report.append({"evidence_id": evidence_id, "status": "manual_verification_required", "reason": f"extraction_method={method}"})
            continue
        index = indexes.get(source_id)
        if not index:
            report.append({"evidence_id": evidence_id, "status": "unresolved", "reason": "source index not supplied"})
            continue
        matches = matching_blocks(evidence, index)
        if len(matches) != 1:
            report.append({"evidence_id": evidence_id, "status": "unresolved", "match_count": len(matches)})
            continue
        match = matches[0]
        block = match["block"]
        locator = evidence.setdefault("locator", {})
        for key in ("page", "paragraph_id", "section", "line_start", "line_end"):
            if block.get(key) is not None:
                locator[key] = block[key]
        if match["char_start"] is not None:
            locator["char_start"] = match["char_start"]
            locator["char_end"] = match["char_end"]
        evidence["resolution"] = {"status": "resolved", "match_type": match["match_type"], "block_id": block["block_id"]}
        report.append({"evidence_id": evidence_id, "status": "resolved", "match_type": match["match_type"], "block_id": block["block_id"]})
    write_json(args.output, result)
    summary = {
        "output": str(args.output),
        "resolved": sum(item["status"] == "resolved" for item in report),
        "manual_verification_required": sum(item["status"] == "manual_verification_required" for item in report),
        "unresolved": sum(item["status"] == "unresolved" for item in report),
        "items": report,
    }
    if args.report:
        write_json(args.report, summary)
    print(canonical_json({key: value for key, value in summary.items() if key != "items"}))
    return 0


def relation_ids(path: str | None) -> set[str]:
    default = Path(__file__).resolve().parents[1] / "references" / "relations.json"
    if not default.is_file():
        raise NanoError(f"Controlled relation vocabulary not found: {default}")

    def load_ids(resource_path: str | Path) -> set[str]:
        resource = read_json(resource_path)
        values = resource.get("relations", []) if isinstance(resource, dict) else resource
        if not isinstance(values, list):
            raise NanoError(f"Relation vocabulary must contain a relations array: {resource_path}")
        try:
            return {item["id"] if isinstance(item, dict) else str(item) for item in values}
        except KeyError as exc:
            raise NanoError(f"Every relation object needs an id: {resource_path}") from exc

    ids = load_ids(default)
    if path:
        ids.update(load_ids(path))
    if not ids:
        raise NanoError("Controlled relation vocabulary is empty")
    return ids


def numeric_values(text: str) -> set[decimal.Decimal]:
    values: set[decimal.Decimal] = set()
    numeric_text = unicodedata.normalize("NFKC", text).replace("\u2212", "-")
    for token in NUMBER_RE.findall(numeric_text):
        try:
            values.add(decimal.Decimal(token.replace(",", "")))
        except decimal.InvalidOperation:
            continue
    return values


def issue(severity: str, code: str, message: str, **context: Any) -> dict[str, Any]:
    return {"severity": severity, "code": code, "message": message, **context}


def require_keys(value: dict[str, Any], keys: Iterable[str], prefix: str, issues: list[dict[str, Any]], **context: Any) -> None:
    for key in keys:
        if key not in value:
            issues.append(issue("error", "missing_field", f"{prefix} is missing required field '{key}'", **context))


def validate_document(document: dict[str, Any], indexes: dict[str, dict[str, Any]], relations: set[str]) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    require_keys(document, ["schema_version", "case_id", "status", "sources", "evidence", "assertions", "uncertainties", "changes"], "document", issues)
    if document.get("schema_version") != SCHEMA_VERSION:
        issues.append(issue("error", "schema_version", f"schema_version must be {SCHEMA_VERSION}"))
    if not isinstance(document.get("case_id"), (str, int)) or isinstance(document.get("case_id"), bool):
        issues.append(issue("error", "case_id", "case_id must be a string or integer copied from the actual case"))
    if document.get("status") not in STATUSES:
        issues.append(issue("error", "status", f"status must be one of {sorted(STATUSES)}"))
    for field in ("sources", "evidence", "assertions", "uncertainties", "changes"):
        if field in document and not isinstance(document[field], list):
            issues.append(issue("error", "field_type", f"{field} must be an array"))

    sources = document.get("sources", []) if isinstance(document.get("sources", []), list) else []
    evidence = document.get("evidence", []) if isinstance(document.get("evidence", []), list) else []
    assertions = document.get("assertions", []) if isinstance(document.get("assertions", []), list) else []
    uncertainties = document.get("uncertainties", []) if isinstance(document.get("uncertainties", []), list) else []
    changes = document.get("changes", []) if isinstance(document.get("changes", []), list) else []

    source_map: dict[str, dict[str, Any]] = {}
    for position, source in enumerate(sources):
        context = {"source_id": source.get("source_id") if isinstance(source, dict) else None}
        if not isinstance(source, dict):
            issues.append(issue("error", "field_type", f"sources[{position}] must be an object", **context))
            continue
        require_keys(source, ["source_id", "title", "authors", "year", "version", "identifiers", "file_name", "sha256"], "source", issues, **context)
        source_id = source.get("source_id")
        if not isinstance(source_id, str) or not ID_RE.match(source_id):
            issues.append(issue("error", "identifier", "source_id must be a non-empty portable identifier", **context))
            continue
        if source_id in source_map:
            issues.append(issue("error", "duplicate_identifier", f"Duplicate source_id {source_id}", **context))
        source_map[source_id] = source
        if not source.get("title"):
            issues.append(issue("error", "source_metadata", "Source title must come from the actual document", **context))
        if not source.get("file_name") or not re.fullmatch(r"[0-9a-fA-F]{64}", str(source.get("sha256", ""))):
            issues.append(issue("error", "source_metadata", "file_name and a SHA-256 digest are required", **context))
        if source_id in indexes:
            indexed = indexes[source_id]["source"]
            if source.get("sha256") != indexed.get("sha256"):
                issues.append(issue("error", "source_hash_mismatch", "Source SHA-256 differs from its index", **context))
        missing_metadata = not source.get("authors") or source.get("year") is None or source.get("version") is None or not source.get("identifiers")
        if missing_metadata and not source.get("metadata_notes"):
            issues.append(issue("warning", "metadata_note", "Explain unreported/absent authors, year, version, or identifiers in metadata_notes", **context))

    evidence_map: dict[str, dict[str, Any]] = {}
    evidence_audit: list[dict[str, Any]] = []
    for position, item in enumerate(evidence):
        evidence_id = item.get("evidence_id") if isinstance(item, dict) else None
        context = {"evidence_id": evidence_id}
        if not isinstance(item, dict):
            issues.append(issue("error", "field_type", f"evidence[{position}] must be an object", **context))
            continue
        require_keys(item, ["evidence_id", "source_id", "quote", "locator", "kind", "extraction_method"], "evidence", issues, **context)
        if item.get("kind") not in EVIDENCE_KINDS:
            issues.append(issue("error", "evidence_kind", f"Evidence kind must be one of {sorted(EVIDENCE_KINDS)}", **context))
        if not isinstance(evidence_id, str) or not ID_RE.match(evidence_id):
            issues.append(issue("error", "identifier", "evidence_id must be a portable identifier", **context))
            continue
        if evidence_id in evidence_map:
            issues.append(issue("error", "duplicate_identifier", f"Duplicate evidence_id {evidence_id}", **context))
        evidence_map[evidence_id] = item
        source_id = item.get("source_id")
        if source_id not in source_map:
            issues.append(issue("error", "missing_source", f"Evidence references unknown source_id {source_id}", **context))
        quote = item.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            issues.append(issue("error", "empty_quote", "Evidence quote must be a non-empty verbatim string", **context))
            continue
        if len(normalize_text(quote)) < 12:
            issues.append(issue("warning", "short_quote", "Very short evidence may not be minimally sufficient; include the containing clause or table context", **context))
        if len(quote) > 1500:
            issues.append(issue("warning", "overbroad_quote", "Evidence exceeds 1500 characters; verify that every part is necessary", **context))
        locator = item.get("locator")
        if not isinstance(locator, dict) or not any(locator.get(key) is not None for key in ("page", "paragraph_id", "section", "figure", "table", "equation", "field", "json_pointer")):
            issues.append(issue("error", "locator", "Evidence needs at least one page, paragraph, section, figure, table, equation, field, or JSON pointer locator", **context))
        method = item.get("extraction_method", "text")
        if method not in EXTRACTION_METHODS:
            issues.append(issue("error", "extraction_method", f"extraction_method must be one of {sorted(EXTRACTION_METHODS)}", **context))
            continue
        if method != "text":
            if not item.get("verification_note"):
                issues.append(issue("error", "manual_evidence_note", "OCR/visual evidence requires verification_note describing how a human can check it", **context))
            issues.append(issue("warning", "manual_verification_required", "OCR/visual evidence is not certified by text-index matching", **context))
            evidence_audit.append({"evidence_id": evidence_id, "verified": False, "reason": f"{method} requires manual verification"})
            continue
        index = indexes.get(source_id)
        if index is None:
            issues.append(issue("warning", "index_not_supplied", "Text quotation could not be checked because its source index was not supplied", **context))
            evidence_audit.append({"evidence_id": evidence_id, "verified": False, "reason": "index not supplied"})
            continue
        matches = matching_blocks(item, index)
        if not matches:
            issues.append(issue("error", "quote_not_found", "Quotation is not present in the indexed source at the declared locator", **context))
            evidence_audit.append({"evidence_id": evidence_id, "verified": False, "match_count": 0})
        elif len(matches) > 1:
            issues.append(issue("error", "ambiguous_quote", "Quotation occurs multiple times; add a page or paragraph locator", **context))
            evidence_audit.append({"evidence_id": evidence_id, "verified": False, "match_count": len(matches)})
        else:
            match = matches[0]
            block = match["block"]
            evidence_audit.append(
                {
                    "evidence_id": evidence_id,
                    "verified": True,
                    "match_type": match["match_type"],
                    "block_id": block["block_id"],
                    "page": block.get("page"),
                    "paragraph_id": block.get("paragraph_id"),
                }
            )
            declared = item.get("locator") or {}
            for key in ("page", "paragraph_id"):
                if declared.get(key) is not None and declared.get(key) != block.get(key):
                    issues.append(issue("error", "locator_mismatch", f"Declared {key} differs from the matched source block", **context))

    unresolved_by_assertion: dict[str, set[str]] = {}
    uncertainty_ids: set[str] = set()
    for uncertainty in uncertainties:
        if not isinstance(uncertainty, dict):
            issues.append(issue("error", "field_type", "Each uncertainty must be an object"))
            continue
        require_keys(uncertainty, ["id", "type", "description", "affected_assertions", "resolution"], "uncertainty", issues)
        uncertainty_id = uncertainty.get("id")
        if uncertainty_id in uncertainty_ids:
            issues.append(issue("error", "duplicate_identifier", f"Duplicate uncertainty id {uncertainty_id}"))
        if isinstance(uncertainty_id, str):
            uncertainty_ids.add(uncertainty_id)
        affected = uncertainty.get("affected_assertions", [])
        if not isinstance(affected, list):
            issues.append(issue("error", "field_type", "uncertainty.affected_assertions must be an array"))
            continue
        for assertion_id in affected:
            unresolved_by_assertion.setdefault(assertion_id, set()).add(str(uncertainty.get("type")))

    for change in changes:
        if not isinstance(change, dict):
            issues.append(issue("error", "field_type", "Each change record must be an object"))
            continue
        require_keys(change, ["action", "detail", "artifact"], "change", issues)

    signatures: dict[str, str] = {}
    assertion_ids: set[str] = set()
    direct_count = 0
    inferred_count = 0
    for position, assertion in enumerate(assertions):
        assertion_id = assertion.get("assertion_id") if isinstance(assertion, dict) else None
        context = {"assertion_id": assertion_id}
        if not isinstance(assertion, dict):
            issues.append(issue("error", "field_type", f"assertions[{position}] must be an object", **context))
            continue
        require_keys(
            assertion,
            ["assertion_id", "text", "subject", "relation", "object", "qualifiers", "certainty", "evidence_mode", "evidence_links", "confidence", "derivation"],
            "assertion",
            issues,
            **context,
        )
        if not isinstance(assertion_id, str) or not ID_RE.match(assertion_id):
            issues.append(issue("error", "identifier", "assertion_id must be a portable identifier", **context))
            continue
        if assertion_id in assertion_ids:
            issues.append(issue("error", "duplicate_identifier", f"Duplicate assertion_id {assertion_id}", **context))
        assertion_ids.add(assertion_id)
        text = assertion.get("text", "")
        if not isinstance(text, str) or len(text.strip()) < 5:
            issues.append(issue("error", "assertion_text", "Assertion text must be a self-contained statement", **context))
        else:
            sentence_count = len(re.findall(r"[.!?。！？](?:\s|$)", text.strip()))
            if sentence_count > 1 or len(text) > 450 or ATOMICITY_RE.search(text):
                issues.append(issue("warning", "atomicity_review", "Check that the assertion expresses one truth-evaluable claim rather than coordinated claims or a paragraph summary", **context))
        subject = assertion.get("subject")
        obj = assertion.get("object")
        if not isinstance(subject, dict) or not subject.get("label"):
            issues.append(issue("error", "subject", "Assertion subject must be an object with a non-empty label", **context))
        if not isinstance(obj, dict) or not (obj.get("label") or obj.get("value") is not None):
            issues.append(issue("error", "object", "Assertion object must be an object with a label and/or value", **context))
        relation = assertion.get("relation")
        if relation not in relations:
            issues.append(issue("error", "relation_vocabulary", f"Unknown relation '{relation}'; map it to the controlled vocabulary or supply an explicit extension", **context))
        if not isinstance(assertion.get("qualifiers"), dict):
            issues.append(issue("error", "qualifiers", "qualifiers must be an object; use an empty object only when no qualifier is reported", **context))
        if assertion.get("certainty") not in CERTAINTIES:
            issues.append(issue("error", "certainty", f"certainty must be one of {sorted(CERTAINTIES)}", **context))
        mode = assertion.get("evidence_mode")
        if mode not in EVIDENCE_MODES:
            issues.append(issue("error", "evidence_mode", f"evidence_mode must be one of {sorted(EVIDENCE_MODES)}", **context))
        if mode == "direct":
            direct_count += 1
        elif mode == "inferred":
            inferred_count += 1
        confidence = assertion.get("confidence")
        if not isinstance(confidence, dict) or confidence.get("level") not in CONFIDENCE_LEVELS or not confidence.get("basis"):
            issues.append(issue("error", "confidence", "confidence requires a controlled level and a textual basis grounded in the evidence", **context))
        links = assertion.get("evidence_links")
        if not isinstance(links, list):
            issues.append(issue("error", "evidence_links", "evidence_links must be an array", **context))
            links = []
        supporting_quotes: list[str] = []
        support_count = 0
        contradiction_count = 0
        linked_sources: set[str] = set()
        for link in links:
            if not isinstance(link, dict) or link.get("role") not in EVIDENCE_ROLES:
                issues.append(issue("error", "evidence_link", "Each evidence link requires role supports, contradicts, or context", **context))
                continue
            linked = evidence_map.get(link.get("evidence_id"))
            if linked is None:
                issues.append(issue("error", "missing_evidence", f"Unknown evidence_id {link.get('evidence_id')}", **context))
                continue
            linked_sources.add(str(linked.get("source_id")))
            if link["role"] == "supports":
                support_count += 1
                supporting_quotes.append(linked.get("quote", ""))
            elif link["role"] == "contradicts":
                contradiction_count += 1
        if mode in {"direct", "inferred"} and support_count == 0:
            issues.append(issue("error", "unsupported_assertion", "Direct/inferred assertions need at least one supporting evidence link", **context))
        if mode == "none" and assertion.get("certainty") != "not_assessable":
            issues.append(issue("error", "unsupported_certainty", "Assertions without evidence must use certainty=not_assessable", **context))
        if mode == "none" and support_count:
            issues.append(issue("error", "evidence_mode_conflict", "An assertion with supporting evidence cannot use evidence_mode=none", **context))
        derivation = assertion.get("derivation")
        if mode == "inferred":
            if not isinstance(derivation, dict) or not derivation.get("method") or not derivation.get("inputs"):
                issues.append(issue("error", "derivation", "Inferred assertions require derivation.method and derivation.inputs", **context))
        if mode == "direct" and derivation:
            issues.append(issue("warning", "direct_derivation", "A transformed or calculated assertion normally uses evidence_mode=inferred", **context))
        if contradiction_count:
            if "conflict" not in unresolved_by_assertion.get(assertion_id, set()):
                issues.append(issue("error", "unrecorded_conflict", "Contradicting evidence must be accompanied by a conflict uncertainty naming this assertion", **context))
            if assertion.get("certainty") == "established":
                issues.append(issue("error", "conflict_certainty", "An established certainty cannot coexist with unresolved contradicting evidence", **context))
        if mode == "none" and assertion_id not in unresolved_by_assertion:
            issues.append(issue("warning", "unsupported_uncertainty", "Record why no supporting evidence is available in uncertainties", **context))
        if isinstance(obj, dict) and isinstance(obj.get("value"), (int, float)) and not isinstance(obj.get("value"), bool) and mode == "direct" and supporting_quotes:
            expected = decimal.Decimal(str(obj["value"]))
            observed = set().union(*(numeric_values(quote) for quote in supporting_quotes))
            if expected not in observed:
                issues.append(issue("error", "numeric_value_not_found", "Direct numeric object value does not occur in supporting quotations; use inferred mode for conversions/calculations", **context))
        if mode == "inferred" and isinstance(confidence, dict) and confidence.get("level") == "high":
            issues.append(issue("warning", "inferred_confidence", "Confirm that high confidence is justified for an inferred rather than directly reported claim", **context))
        if isinstance(subject, dict) and isinstance(obj, dict):
            signature = canonical_json(
                {
                    "subject": normalize_text(str(subject.get("label", ""))).lower(),
                    "relation": relation,
                    "object": obj,
                    "qualifiers": assertion.get("qualifiers"),
                    "sources": sorted(linked_sources),
                }
            )
            if signature in signatures:
                issues.append(issue("warning", "duplicate_assertion", f"Potential duplicate of assertion {signatures[signature]}; merge only if scope and provenance are identical", **context))
            else:
                signatures[signature] = assertion_id

    if document.get("status") == "success" and not sources:
        issues.append(issue("error", "success_without_source", "A successful evidence-grounded result needs at least one source"))
    if document.get("status") == "success" and not assertions:
        issues.append(issue("warning", "success_without_assertions", "Confirm that the requested task genuinely yields no scientific assertions"))
    if not changes:
        issues.append(issue("error", "change_records", "At least one honest change/creation record is required"))
    error_count = sum(item["severity"] == "error" for item in issues)
    warning_count = sum(item["severity"] == "warning" for item in issues)
    return {
        "validation_version": SCHEMA_VERSION,
        "valid": error_count == 0,
        "status": "failed" if error_count else ("passed_with_warnings" if warning_count else "passed"),
        "summary": {
            "errors": error_count,
            "warnings": warning_count,
            "sources": len(sources),
            "evidence": len(evidence),
            "assertions": len(assertions),
            "direct_assertions": direct_count,
            "inferred_assertions": inferred_count,
            "uncertainties": len(uncertainties),
        },
        "issues": issues,
        "evidence_audit": evidence_audit,
        "semantic_review_note": "Passing deterministic checks does not prove semantic completeness, minimality, relation direction, or scientific truth; the Agent must document those checks.",
    }


def command_validate(args: argparse.Namespace) -> int:
    document = read_json(args.input)
    if not isinstance(document, dict):
        raise NanoError("Nanopublication input must be a JSON object")
    indexes = load_indexes(args.index)
    report = validate_document(document, indexes, relation_ids(args.relations))
    write_json(args.output, report)
    print(canonical_json({"output": str(args.output), "valid": report["valid"], **report["summary"]}))
    return 0 if report["valid"] else 1


def find_case_id(case: dict[str, Any]) -> Any:
    for key in ("case_id", "id"):
        if key in case:
            return case[key]
    return None


def find_output_contract(case: dict[str, Any]) -> Any:
    if "output_contract" in case:
        return case["output_contract"]
    for value in case.values():
        if isinstance(value, dict) and "output_contract" in value:
            return value["output_contract"]
    return None


def contract_fields(contract: Any) -> list[dict[str, Any]]:
    fields: list[dict[str, Any]] = []

    def add(path: str, spec: Any = None, required: bool = True) -> None:
        if path and path != "case_id" and not any(item["path"] == path for item in fields):
            fields.append({"path": path, "required": required, "spec": spec})

    def schema_walk(schema: dict[str, Any], prefix: str = "") -> None:
        properties = schema.get("properties", {})
        required_names = set(schema.get("required", []))
        for name, spec in properties.items():
            path = f"{prefix}.{name}" if prefix else name
            add(path, spec, name in required_names)
            if isinstance(spec, dict) and spec.get("type") == "object" and "properties" in spec:
                schema_walk(spec, path)

    if isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                add(item)
            elif isinstance(item, dict):
                path = item.get("path") or item.get("name") or item.get("field")
                if path:
                    add(str(path), item, bool(item.get("required", True)))
    elif isinstance(contract, dict):
        if "properties" in contract:
            schema_walk(contract)
        elif isinstance(contract.get("fields"), (list, dict)):
            nested = contract["fields"]
            if isinstance(nested, list):
                return contract_fields(nested)
            for name, spec in nested.items():
                add(str(name), spec, bool(spec.get("required", True)) if isinstance(spec, dict) else True)
        else:
            metadata_keys = {"description", "instructions", "notes", "format", "type", "version"}
            for name, spec in contract.items():
                if name not in metadata_keys:
                    add(str(name), spec, bool(spec.get("required", True)) if isinstance(spec, dict) else True)
    return fields


def value_at_path(document: dict[str, Any], path: str) -> tuple[bool, Any]:
    current: Any = document
    for component in path.split("."):
        if not isinstance(current, dict) or component not in current:
            return False, None
        current = current[component]
    return True, current


def empty_value(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def referenced_files(case: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []

    def visit(node: Any, pointer: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                visit(value, f"{pointer}/{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                visit(value, f"{pointer}/{index}")
        elif isinstance(node, str) and (
            node.startswith(("/input/", "./", "../")) or re.search(r"\.(?:pdf|xml|nxml|jats|json|csv|txt|md)$", node, re.IGNORECASE)
        ):
            found.append({"json_pointer": pointer, "value": node, "exists": Path(node).exists()})

    visit(case, "")
    unique = {(item["json_pointer"], item["value"]): item for item in found}
    return list(unique.values())


def command_case(args: argparse.Namespace) -> int:
    case = read_json(args.case)
    if not isinstance(case, dict):
        raise NanoError("case.json must contain an object")
    contract = find_output_contract(case)
    fields = contract_fields(contract)
    report = {
        "case_id": find_case_id(case),
        "output_contract_found": contract is not None,
        "output_contract": contract,
        "contract_fields": fields,
        "referenced_files": referenced_files(case),
        "task_file": str(args.task) if args.task else None,
        "task_file_exists": Path(args.task).is_file() if args.task else None,
        "note": "Read the actual task and source files. This report discovers structure; it does not infer scientific content from labels.",
    }
    write_json(args.output, report)
    print(canonical_json({"output": str(args.output), "case_id": report["case_id"], "contract_fields": len(fields), "referenced_files": len(report["referenced_files"])}))
    return 0


def command_check_result(args: argparse.Namespace) -> int:
    case = read_json(args.case)
    result = read_json(args.result)
    if not isinstance(case, dict) or not isinstance(result, dict):
        raise NanoError("case.json and result.json must contain objects")
    issues: list[dict[str, Any]] = []
    case_id = find_case_id(case)
    if case_id is None:
        issues.append(issue("error", "case_id", "Original case has no top-level case_id or id"))
    if result.get("case_id") != case_id:
        issues.append(issue("error", "case_id_mismatch", f"result.case_id must equal original case identifier {case_id!r}"))
    for item in contract_fields(find_output_contract(case)):
        present, value = value_at_path(result, item["path"])
        if item["required"] and (not present or empty_value(value)):
            issues.append(issue("error", "missing_contract_field", f"Required original output_contract field is absent or empty: {item['path']}"))
    for key in ("status", "sources", "uncertainties", "changes"):
        if key not in result:
            issues.append(issue("error", "runtime_field", f"result.json lacks required runtime field {key}"))
    if result.get("status") not in STATUSES:
        issues.append(issue("error", "status", f"result.status must be one of {sorted(STATUSES)}"))
    if not isinstance(result.get("sources"), list):
        issues.append(issue("error", "sources", "result.sources must be an array"))
    if result.get("status") == "success" and not result.get("sources"):
        issues.append(issue("error", "sources", "A successful evidence-grounded result needs at least one source"))
    if result.get("status") == "partial" and not result.get("uncertainties"):
        issues.append(issue("error", "partial_limits", "A partial result must identify its limits in uncertainties"))
    report = {"valid": not any(item["severity"] == "error" for item in issues), "case_id": case_id, "issues": issues}
    write_json(args.output, report)
    print(canonical_json(report))
    return 0 if report["valid"] else 1


def turtle_literal(value: Any) -> str:
    if isinstance(value, bool):
        return '"true"^^<http://www.w3.org/2001/XMLSchema#boolean>' if value else '"false"^^<http://www.w3.org/2001/XMLSchema#boolean>'
    if isinstance(value, int):
        return f'"{value}"^^<http://www.w3.org/2001/XMLSchema#integer>'
    if isinstance(value, float):
        return f'"{value}"^^<http://www.w3.org/2001/XMLSchema#double>'
    text = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    return f'"{text}"'


def turtle_iri(value: str) -> str:
    return "<" + value.replace("\\", "%5C").replace(">", "%3E").replace("<", "%3C").replace(" ", "%20") + ">"


def entity_uri(base: str, kind: str, label: str) -> str:
    digest = hashlib.sha256(normalize_text(label).lower().encode("utf-8")).hexdigest()[:20]
    return f"{base}:{kind}:{digest}"


def export_trig(document: dict[str, Any], base: str) -> str:
    np_ns = "http://www.nanopub.org/nschema#"
    prov_ns = "http://www.w3.org/ns/prov#"
    dct_ns = "http://purl.org/dc/terms/"
    schema_ns = "https://schema.org/"
    local = "urn:nanopub-evidence:"
    head = f"{base}:head"
    assertion_graph = f"{base}:assertion"
    provenance_graph = f"{base}:provenance"
    pubinfo_graph = f"{base}:publication-info"
    evidence_map = {item["evidence_id"]: item for item in document.get("evidence", [])}
    source_map = {item["source_id"]: item for item in document.get("sources", [])}

    lines = [
        f"@prefix np: <{np_ns}> .",
        f"@prefix prov: <{prov_ns}> .",
        f"@prefix dct: <{dct_ns}> .",
        f"@prefix schema: <{schema_ns}> .",
        f"@prefix npe: <{local}> .",
        "",
        f"{turtle_iri(head)} {{",
        f"  {turtle_iri(base)} a np:Nanopublication ;",
        f"    np:hasAssertion {turtle_iri(assertion_graph)} ;",
        f"    np:hasProvenance {turtle_iri(provenance_graph)} ;",
        f"    np:hasPublicationInfo {turtle_iri(pubinfo_graph)} .",
        "}",
        "",
        f"{turtle_iri(assertion_graph)} {{",
    ]
    for assertion in document.get("assertions", []):
        claim_uri = f"{base}:claim:{assertion['assertion_id']}"
        subject_label = str(assertion.get("subject", {}).get("label", "unspecified"))
        subject_uri = entity_uri(base, "entity", subject_label)
        relation = assertion["relation"]
        relation_uri = f"{base}:relation:{relation}"
        obj = assertion.get("object", {})
        if obj.get("value") is not None and not obj.get("label"):
            object_term = turtle_literal(obj["value"])
        else:
            object_term = turtle_iri(entity_uri(base, "entity", str(obj.get("label", obj.get("value", "unspecified")))))
        lines.extend(
            [
                f"  {turtle_iri(claim_uri)} a schema:Claim ;",
                f"    schema:text {turtle_literal(assertion['text'])} ;",
                f"    npe:relation {turtle_literal(relation)} ;",
                f"    npe:certainty {turtle_literal(assertion['certainty'])} ;",
                f"    npe:evidenceMode {turtle_literal(assertion['evidence_mode'])} ;",
                f"    npe:subjectRecord {turtle_literal(canonical_json(assertion.get('subject', {})))} ;",
                f"    npe:objectRecord {turtle_literal(canonical_json(obj))} ;",
                f"    npe:qualifiers {turtle_literal(canonical_json(assertion.get('qualifiers', {})))} ;",
                f"    npe:confidenceBasis {turtle_literal(assertion.get('confidence', {}).get('basis', ''))} .",
                f"  {turtle_iri(subject_uri)} a schema:Thing ; schema:name {turtle_literal(subject_label)} .",
                f"  {turtle_iri(subject_uri)} {turtle_iri(relation_uri)} {object_term} .",
            ]
        )
        if obj.get("label"):
            lines.append(f"  {object_term} a schema:Thing ; schema:name {turtle_literal(str(obj['label']))} .")
        if obj.get("value") is not None and obj.get("label"):
            lines.append(f"  {object_term} schema:value {turtle_literal(obj['value'])} .")
        if obj.get("unit") and obj.get("label"):
            lines.append(f"  {object_term} schema:unitCode {turtle_literal(str(obj['unit']))} .")
    lines.extend(["}", "", f"{turtle_iri(provenance_graph)} {{"])
    for assertion in document.get("assertions", []):
        claim_uri = f"{base}:claim:{assertion['assertion_id']}"
        for link in assertion.get("evidence_links", []):
            evidence_id = link["evidence_id"]
            evidence_uri = f"{base}:evidence:{evidence_id}"
            lines.append(f"  {turtle_iri(claim_uri)} prov:wasDerivedFrom {turtle_iri(evidence_uri)} .")
            lines.append(f"  {turtle_iri(evidence_uri)} npe:evidenceRole {turtle_literal(link['role'])} .")
    for evidence_id, item in evidence_map.items():
        evidence_uri = f"{base}:evidence:{evidence_id}"
        source_uri = f"{base}:source:{item['source_id']}"
        lines.extend(
            [
                f"  {turtle_iri(evidence_uri)} a prov:Entity ;",
                f"    schema:text {turtle_literal(item['quote'])} ;",
                f"    npe:locator {turtle_literal(canonical_json(item.get('locator', {})))} ;",
                f"    prov:hadPrimarySource {turtle_iri(source_uri)} .",
            ]
        )
    for source_id, source in source_map.items():
        source_uri = f"{base}:source:{source_id}"
        lines.extend(
            [
                f"  {turtle_iri(source_uri)} a prov:Entity ;",
                f"    dct:title {turtle_literal(source.get('title', ''))} ;",
                f"    npe:sha256 {turtle_literal(source.get('sha256', ''))} .",
            ]
        )
        doi = source.get("identifiers", {}).get("doi") if isinstance(source.get("identifiers"), dict) else None
        if doi:
            lines.append(f"  {turtle_iri(source_uri)} dct:identifier {turtle_literal(str(doi))} .")
    lines.extend(
        [
            "}",
            "",
            f"{turtle_iri(pubinfo_graph)} {{",
            f"  {turtle_iri(base)} a np:Nanopublication ;",
            f"    npe:schemaVersion {turtle_literal(document.get('schema_version', SCHEMA_VERSION))} ;",
            f"    dct:identifier {turtle_literal(base)} ;",
            f"    npe:caseId {turtle_literal(str(document.get('case_id', '')))} .",
            "}",
            "",
            "# Four-graph nanopublication-style export. No digital signature, trusty URI, registration, or external persistence is asserted.",
        ]
    )
    return "\n".join(lines) + "\n"


def command_export(args: argparse.Namespace) -> int:
    document = read_json(args.input)
    if not isinstance(document, dict):
        raise NanoError("Nanopublication input must be a JSON object")
    validation = read_json(args.validation)
    if not validation.get("valid"):
        raise NanoError("Refusing to export: validation report is not valid")
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()
    base = f"urn:sha256:{digest}"
    jsonld = {
        "@context": {
            "@vocab": "urn:nanopub-evidence:",
            "np": "http://www.nanopub.org/nschema#",
            "prov": "http://www.w3.org/ns/prov#",
            "dct": "http://purl.org/dc/terms/",
            "schema": "https://schema.org/",
        },
        "@id": base,
        "@type": "np:Nanopublication",
        "np:hasAssertion": {"@id": f"{base}:assertion"},
        "np:hasProvenance": {"@id": f"{base}:provenance"},
        "np:hasPublicationInfo": {"@id": f"{base}:publication-info"},
        "payload": document,
        "export_note": "Deterministic four-graph nanopublication-style serialization; not signed, registered, or assigned a trusty URI.",
    }
    write_json(output_dir / "nanopublication.json", document)
    write_json(output_dir / "nanopublication.jsonld", jsonld)
    (output_dir / "nanopublication.trig").write_text(export_trig(document, base), encoding="utf-8", newline="\n")
    with (output_dir / "claims.csv").open("w", encoding="utf-8", newline="") as handle:
        columns = ["assertion_id", "case_id", "subject", "relation", "object", "qualifiers", "certainty", "evidence_mode", "confidence_level", "evidence_ids", "text"]
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for assertion in document.get("assertions", []):
            writer.writerow(
                {
                    "assertion_id": assertion["assertion_id"],
                    "case_id": document.get("case_id"),
                    "subject": canonical_json(assertion.get("subject", {})),
                    "relation": assertion.get("relation"),
                    "object": canonical_json(assertion.get("object", {})),
                    "qualifiers": canonical_json(assertion.get("qualifiers", {})),
                    "certainty": assertion.get("certainty"),
                    "evidence_mode": assertion.get("evidence_mode"),
                    "confidence_level": assertion.get("confidence", {}).get("level"),
                    "evidence_ids": ";".join(link.get("evidence_id", "") for link in assertion.get("evidence_links", [])),
                    "text": assertion.get("text"),
                }
            )
    manifest = {
        "base_iri": base,
        "files": ["nanopublication.json", "nanopublication.jsonld", "nanopublication.trig", "claims.csv"],
        "assertions": len(document.get("assertions", [])),
        "signed": False,
        "registered": False,
        "trusty_uri": False,
    }
    write_json(output_dir / "export-manifest.json", manifest)
    print(canonical_json(manifest))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"nanopub-evidence {SCHEMA_VERSION}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    case_parser = subparsers.add_parser("case", help="Inspect actual case/output_contract and referenced files")
    case_parser.add_argument("--case", required=True)
    case_parser.add_argument("--task")
    case_parser.add_argument("--output", required=True)
    case_parser.set_defaults(func=command_case)

    index_parser = subparsers.add_parser("index", help="Index a PDF, UTF-8 text/Markdown, JATS/XML, or JSON source")
    index_parser.add_argument("--input", required=True)
    index_parser.add_argument("--source-id", required=True)
    index_parser.add_argument("--metadata", help="Optional JSON object containing bibliographic metadata read from the source")
    index_parser.add_argument("--layout", action="store_true", help="Preserve PDF physical layout when paragraph flow is less important")
    index_parser.add_argument("--output", required=True)
    index_parser.set_defaults(func=command_index)

    resolve_parser = subparsers.add_parser("resolve", help="Resolve verbatim evidence quotes to unique source blocks")
    resolve_parser.add_argument("--input", required=True)
    resolve_parser.add_argument("--index", action="append", required=True, help="Source index JSON; repeat for multiple sources")
    resolve_parser.add_argument("--output", required=True)
    resolve_parser.add_argument("--report")
    resolve_parser.set_defaults(func=command_resolve)

    validate_parser = subparsers.add_parser("validate", help="Validate schema, evidence, relations, numbers, conflicts, and provenance")
    validate_parser.add_argument("--input", required=True)
    validate_parser.add_argument("--index", action="append", default=[], help="Source index JSON; repeat for multiple sources")
    validate_parser.add_argument("--relations", help="Optional extended controlled vocabulary JSON")
    validate_parser.add_argument("--output", required=True)
    validate_parser.set_defaults(func=command_validate)

    check_parser = subparsers.add_parser("check-result", help="Check result.json against original case output_contract")
    check_parser.add_argument("--case", required=True)
    check_parser.add_argument("--result", required=True)
    check_parser.add_argument("--output", required=True)
    check_parser.set_defaults(func=command_check_result)

    export_parser = subparsers.add_parser("export", help="Export validated JSON, JSON-LD, TriG, and claims CSV")
    export_parser.add_argument("--input", required=True)
    export_parser.add_argument("--validation", required=True)
    export_parser.add_argument("--output-dir", required=True)
    export_parser.set_defaults(func=command_export)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (NanoError, OSError, ET.ParseError) as exc:
        print(canonical_json({"error": type(exc).__name__, "message": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
