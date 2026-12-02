#!/usr/bin/env python3
"""Source indexing and evidence audits for methods/experiments writing.

The agent performs semantic extraction and writing. This tool only performs
repeatable file, quotation, coverage, and result-contract checks.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = "1.0"
TEXT_SUFFIXES = {
    ".bib", ".c", ".cc", ".cfg", ".conf", ".cpp", ".csv", ".h",
    ".hpp", ".htm", ".html", ".ini", ".ipynb", ".java", ".js",
    ".json", ".jsonl", ".log", ".md", ".properties", ".ps1", ".py",
    ".r", ".rb", ".rs", ".sh", ".sql", ".tex", ".toml", ".ts",
    ".tsv", ".txt", ".xml", ".yaml", ".yml",
}
CATEGORIES = {
    "step", "setup", "parameter", "dataset", "control",
    "reproducibility", "limitation", "citation", "other",
}
STATUSES = {"supported", "derived", "conflicted", "unverified"}
ISSUE_KINDS = {
    "missing", "conflict", "ambiguous", "extraction_error",
    "permission", "unsupported", "validation",
}
NUMBER_RE = re.compile(r"(?<![A-Za-z_])[-+]?(?:\d+\.\d+|\d+)(?:[eE][-+]?\d+)?%?")
LINE_LOCATOR_RE = re.compile(r"^L(\d+)(?:-L?(\d+))?$", re.IGNORECASE)


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def normalized(value: Any) -> str:
    text = str(value)
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def iter_input_files(inputs: Iterable[str]) -> tuple[list[tuple[Path, Path]], list[str]]:
    found: dict[str, tuple[Path, Path]] = {}
    warnings: list[str] = []
    for raw in inputs:
        root = Path(raw).expanduser().resolve()
        if not root.exists():
            raise FileNotFoundError(f"input does not exist: {root}")
        if root.is_file():
            if root.is_symlink():
                warnings.append(f"skipped symlink: {root}")
            else:
                found[str(root)] = (root, root.parent)
            continue
        for path in sorted(root.rglob("*"), key=lambda item: str(item).lower()):
            if path.is_symlink():
                if path.is_file() or path.is_dir():
                    warnings.append(f"skipped symlink: {path}")
                continue
            if path.is_file():
                resolved = path.resolve()
                found[str(resolved)] = (resolved, root)
    return sorted(found.values(), key=lambda pair: str(pair[0]).lower()), warnings


def decode_text(data: bytes) -> tuple[str, str]:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16"), "utf-16"
    try:
        return data.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("gb18030"), "gb18030"


def index_command(args: argparse.Namespace) -> int:
    files, warnings = iter_input_files(args.input)
    if not files:
        raise ValueError("no regular input files found")
    text_dir = Path(args.text_dir).expanduser().resolve()
    text_dir.mkdir(parents=True, exist_ok=True)
    pdftotext = shutil.which("pdftotext")
    sources: list[dict[str, Any]] = []

    for number, (path, root) in enumerate(files, start=1):
        source_id = f"S{number:03d}"
        suffix = path.suffix.lower()
        try:
            relative = str(path.relative_to(root)).replace("\\", "/")
        except ValueError:
            relative = path.name
        record: dict[str, Any] = {
            "source_id": source_id,
            "path": str(path),
            "relative_path": relative,
            "sha256": None,
            "size_bytes": None,
            "suffix": suffix,
            "text_path": None,
            "encoding": None,
            "line_count": 0,
            "extraction_status": "unsupported",
            "error": None,
        }
        text_path = text_dir / f"{source_id}.txt"
        try:
            data = path.read_bytes()
            record["sha256"] = hashlib.sha256(data).hexdigest()
            record["size_bytes"] = len(data)
            if suffix in TEXT_SUFFIXES:
                text, encoding = decode_text(data)
                text_path.write_text(text, encoding="utf-8", newline="\n")
                record.update(
                    extraction_status="ok",
                    text_path=str(text_path),
                    encoding=encoding,
                    line_count=len(text.splitlines()),
                )
            elif suffix == ".pdf":
                if not pdftotext:
                    raise RuntimeError("pdftotext is unavailable; extract the PDF with the runtime PDF tool")
                completed = subprocess.run(
                    [pdftotext, "-layout", "-enc", "UTF-8", str(path), str(text_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=120,
                    check=False,
                )
                if completed.returncode != 0 or not text_path.exists():
                    raise RuntimeError(f"pdftotext exited with code {completed.returncode}")
                text = text_path.read_text(encoding="utf-8-sig")
                if not text.strip():
                    raise RuntimeError("PDF produced an empty text layer; OCR or visual reading is required")
                record.update(
                    extraction_status="ok",
                    text_path=str(text_path),
                    encoding="utf-8",
                    line_count=len(text.splitlines()),
                )
            elif suffix in {".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"}:
                record["error"] = "Office file requires the runtime document renderer or exporter"
            else:
                record["error"] = "no text extractor configured for this file type"
        except Exception as exc:  # preserve a usable partial inventory
            record["extraction_status"] = "failed"
            record["error"] = str(exc)
        sources.append(record)

    report = {
        "schema_version": SCHEMA_VERSION,
        "sources": sources,
        "warnings": warnings,
        "summary": {
            "files": len(sources),
            "text_ready": sum(item["extraction_status"] == "ok" for item in sources),
            "failed": sum(item["extraction_status"] == "failed" for item in sources),
            "unsupported": sum(item["extraction_status"] == "unsupported" for item in sources),
        },
    }
    write_json(Path(args.output), report)
    print(json.dumps({"ok": True, "output": str(Path(args.output).resolve()), **report["summary"]}, ensure_ascii=False))
    return 0


def flatten_scalars(value: Any) -> Iterable[str]:
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, (str, int, float)):
        yield str(value)
    elif isinstance(value, list):
        for item in value:
            yield from flatten_scalars(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from flatten_scalars(item)


def contract_fields(case: dict[str, Any]) -> tuple[list[str], bool]:
    contract = case.get("output_contract")
    if contract is None:
        return [], False
    if isinstance(contract, list):
        fields: list[str] = []
        for item in contract:
            if isinstance(item, str):
                fields.append(item)
            elif isinstance(item, dict):
                name = item.get("name", item.get("key", item.get("field")))
                if isinstance(name, str):
                    fields.append(name)
        return fields, True
    if not isinstance(contract, dict):
        return [], False
    if isinstance(contract.get("properties"), dict):
        return list(contract["properties"]), True
    if isinstance(contract.get("required"), list) and all(isinstance(item, str) for item in contract["required"]):
        return list(contract["required"]), True
    fields_spec = contract.get("fields")
    if isinstance(fields_spec, dict):
        return list(fields_spec), True
    if isinstance(fields_spec, list):
        return contract_fields({"output_contract": fields_spec})
    reserved = {"title", "description", "type", "required", "additionalProperties"}
    fields = [key for key in contract if key not in reserved and not key.startswith("$")]
    return fields, bool(fields)


def nested_field(result: dict[str, Any], path: str) -> tuple[bool, Any]:
    if path in result:
        return True, result[path]
    current: Any = result
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return False, None
        current = current[part]
    return True, current


def artifact_paths(value: Any, prefix: str = "artifacts") -> Iterable[tuple[str, str]]:
    if isinstance(value, dict):
        for key, item in value.items():
            yield from artifact_paths(item, f"{prefix}.{key}")
    elif isinstance(value, list):
        for position, item in enumerate(value):
            yield from artifact_paths(item, f"{prefix}[{position}]")
    elif isinstance(value, str) and value.strip():
        yield prefix, value


def matches_json_type(value: Any, expected: str) -> bool:
    checks = {
        "object": lambda item: isinstance(item, dict),
        "array": lambda item: isinstance(item, list),
        "string": lambda item: isinstance(item, str),
        "number": lambda item: isinstance(item, (int, float)) and not isinstance(item, bool),
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
        "boolean": lambda item: isinstance(item, bool),
        "null": lambda item: item is None,
    }
    return checks.get(expected, lambda item: True)(value)


def contract_type_errors(case: dict[str, Any], result: dict[str, Any]) -> list[dict[str, Any]]:
    contract = case.get("output_contract")
    if not isinstance(contract, dict) or not isinstance(contract.get("properties"), dict):
        return []
    errors: list[dict[str, Any]] = []
    for field, schema in contract["properties"].items():
        present, value = nested_field(result, field)
        if not present or not isinstance(schema, dict) or "type" not in schema:
            continue
        expected = schema["type"]
        expected_types = expected if isinstance(expected, list) else [expected]
        if not any(isinstance(item, str) and matches_json_type(value, item) for item in expected_types):
            errors.append({"code": "contract_type_mismatch", "field": field, "expected": expected})
    return errors


def quote_in_source(quote: str, locator: str, text: str) -> tuple[bool, str]:
    match = LINE_LOCATOR_RE.match(locator.strip())
    target = text
    match_kind = "exact"
    if match:
        start = int(match.group(1))
        end = int(match.group(2) or start)
        lines = text.splitlines()
        if start < 1 or end < start or end > len(lines):
            return False, "line locator is outside the extracted source"
        target = "\n".join(lines[start - 1:end])
    if quote in target:
        return True, match_kind + (";line-scoped" if match else "")
    if normalized(quote) and normalized(quote) in normalized(target):
        return True, "whitespace-normalized" + (";line-scoped" if match else "")
    return False, "quote is not a continuous substring of the located source"


def chapter_headings(text: str) -> set[str]:
    headings: set[str] = set()
    for line in text.splitlines():
        match = re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line)
        if match:
            headings.add(normalized(match.group(1)))
    return headings


def numeric_warnings(chapter: str, facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lines = []
    for line in chapter.splitlines():
        if re.match(r"^#{1,6}\s+", line) or line.lstrip().startswith("<!--"):
            continue
        line = re.sub(r"\[(?:\d+[-,– ]*)+\]", "", line)
        line = re.sub(r"https?://\S+", "", line)
        lines.append(line)
    prose = "\n".join(lines)
    supported_numbers: set[str] = set()
    for fact in facts:
        if fact.get("status") not in {"supported", "derived"} or not fact.get("used_in"):
            continue
        for value in flatten_scalars(fact.get("value")):
            supported_numbers.update(NUMBER_RE.findall(value))
        for item in fact.get("evidence", []):
            if isinstance(item, dict):
                supported_numbers.update(NUMBER_RE.findall(str(item.get("quote", ""))))
    warnings = []
    for token in sorted(set(NUMBER_RE.findall(prose))):
        if token not in supported_numbers:
            warnings.append({"number": token, "message": "number is not covered by a used, sourced fact; verify or explain it"})
    return warnings


def audit_command(args: argparse.Namespace) -> int:
    output = Path(args.output).expanduser().resolve()
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    matches: list[dict[str, str]] = []
    try:
        index = read_json(Path(args.index))
        evidence = read_json(Path(args.evidence))
        result = read_json(Path(args.result))
        case = read_json(Path(args.case))
        chapter = Path(args.chapter).read_text(encoding="utf-8-sig")
        questions = Path(args.questions).read_text(encoding="utf-8-sig")
        if not isinstance(index, dict) or not isinstance(index.get("sources"), list):
            raise ValueError("source index must contain a sources array")
        if not isinstance(evidence, dict) or not isinstance(evidence.get("facts"), list):
            raise ValueError("evidence file must contain a facts array")
        if not isinstance(result, dict) or not isinstance(case, dict):
            raise ValueError("result and case must be JSON objects")

        source_map = {item.get("source_id"): item for item in index["sources"] if isinstance(item, dict)}
        facts = evidence["facts"]
        issues = evidence.get("issues", [])
        changes = evidence.get("change_records", [])
        if not isinstance(issues, list) or not isinstance(changes, list):
            raise ValueError("issues and change_records must be arrays")
        headings = chapter_headings(chapter)
        cited_source_ids: set[str] = set()
        verified_source_hashes: set[str] = set()

        expected_case_id = case.get("case_id", case.get("id"))
        if expected_case_id is not None and result.get("case_id") != expected_case_id:
            errors.append({"code": "case_id_mismatch", "expected": expected_case_id, "actual": result.get("case_id")})
        if expected_case_id is not None and evidence.get("case_id") != expected_case_id:
            errors.append({"code": "evidence_case_id_mismatch", "expected": expected_case_id, "actual": evidence.get("case_id")})
        for field in ("case_id", "status", "sources", "uncertainties", "change_records"):
            if field not in result:
                errors.append({"code": "missing_base_result_field", "field": field})
        fields, recognized = contract_fields(case)
        if case.get("output_contract") is not None and not recognized:
            warnings.append({"code": "contract_not_recognized", "message": "manually verify every original output_contract field"})
        for field in fields:
            present, _ = nested_field(result, field)
            if not present:
                errors.append({"code": "missing_contract_field", "field": field})
        errors.extend(contract_type_errors(case, result))

        fact_ids: set[str] = set()
        unresolved_from_conflicts: set[str] = set()
        for position, fact in enumerate(facts):
            fact_id = fact.get("fact_id") if isinstance(fact, dict) else None
            label = fact_id or f"facts[{position}]"
            if not isinstance(fact, dict):
                errors.append({"code": "invalid_fact", "fact": label})
                continue
            if not fact_id or not isinstance(fact_id, str):
                errors.append({"code": "missing_fact_id", "fact": label})
                continue
            if fact_id in fact_ids:
                errors.append({"code": "duplicate_fact_id", "fact": fact_id})
            fact_ids.add(fact_id)
            if fact.get("category") not in CATEGORIES:
                errors.append({"code": "invalid_category", "fact": fact_id, "actual": fact.get("category")})
            if not normalized(fact.get("claim", "")):
                errors.append({"code": "missing_claim", "fact": fact_id})
            status = fact.get("status")
            if status not in STATUSES:
                errors.append({"code": "invalid_fact_status", "fact": fact_id, "actual": status})
            used_in = fact.get("used_in")
            if not isinstance(used_in, list):
                errors.append({"code": "used_in_must_be_array", "fact": fact_id})
                used_in = []
            for heading in used_in:
                if normalized(heading) not in headings:
                    errors.append({"code": "missing_chapter_heading", "fact": fact_id, "heading": heading})
            if status == "unverified" and used_in:
                errors.append({"code": "unverified_fact_used", "fact": fact_id})
            if status == "conflicted":
                unresolved_from_conflicts.add(fact_id)
            items = fact.get("evidence")
            if not isinstance(items, list):
                errors.append({"code": "evidence_must_be_array", "fact": fact_id})
                items = []
            if status in {"supported", "derived", "conflicted"} and not items:
                errors.append({"code": "missing_evidence", "fact": fact_id})
            if status == "conflicted" and len(items) < 2:
                errors.append({"code": "conflict_needs_two_evidence_items", "fact": fact_id})
            if status == "derived":
                derivation = fact.get("derivation")
                if not isinstance(derivation, dict) or not derivation.get("expression") or not derivation.get("input_fact_ids"):
                    errors.append({"code": "invalid_derivation", "fact": fact_id})
            if used_in and status in {"supported", "derived"}:
                for value in flatten_scalars(fact.get("value")):
                    if normalized(value) and normalized(value) not in normalized(chapter):
                        errors.append({"code": "fact_value_absent_from_chapter", "fact": fact_id, "value": value})
            for item_position, item in enumerate(items):
                if not isinstance(item, dict):
                    errors.append({"code": "invalid_evidence_item", "fact": fact_id, "evidence": item_position})
                    continue
                source_id = item.get("source_id")
                quote = item.get("quote")
                locator = item.get("locator")
                if source_id not in source_map:
                    errors.append({"code": "unknown_source", "fact": fact_id, "source_id": source_id})
                    continue
                cited_source_ids.add(source_id)
                source = source_map[source_id]
                if source_id not in verified_source_hashes:
                    source_path = Path(source.get("path", ""))
                    if not source_path.is_file():
                        errors.append({"code": "source_file_missing", "fact": fact_id, "source_id": source_id})
                        continue
                    actual_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
                    if source.get("sha256") != actual_hash:
                        errors.append({"code": "source_hash_mismatch", "fact": fact_id, "source_id": source_id})
                        continue
                    verified_source_hashes.add(source_id)
                if source.get("extraction_status") != "ok" or not source.get("text_path"):
                    errors.append({"code": "source_text_unavailable", "fact": fact_id, "source_id": source_id})
                    continue
                if not isinstance(quote, str) or not quote.strip():
                    errors.append({"code": "empty_quote", "fact": fact_id, "source_id": source_id})
                    continue
                if not isinstance(locator, str) or not locator.strip():
                    errors.append({"code": "empty_locator", "fact": fact_id, "source_id": source_id})
                    continue
                source_text = Path(source["text_path"]).read_text(encoding="utf-8-sig")
                matched, detail = quote_in_source(quote, locator, source_text)
                if not matched:
                    errors.append({"code": "quote_mismatch", "fact": fact_id, "source_id": source_id, "locator": locator})
                else:
                    matches.append({"fact_id": fact_id, "source_id": source_id, "match": detail})

        unresolved: list[dict[str, Any]] = []
        issue_ids: set[str] = set()
        for position, issue in enumerate(issues):
            if not isinstance(issue, dict):
                errors.append({"code": "invalid_issue", "issue": position})
                continue
            issue_id = issue.get("issue_id", f"issues[{position}]")
            if issue_id in issue_ids:
                errors.append({"code": "duplicate_issue_id", "issue": issue_id})
            issue_ids.add(issue_id)
            if issue.get("kind") not in ISSUE_KINDS:
                errors.append({"code": "invalid_issue_kind", "issue": issue_id})
            for key in ("description", "question"):
                if not normalized(issue.get(key, "")):
                    errors.append({"code": "incomplete_issue", "issue": issue_id, "field": key})
            if not isinstance(issue.get("resolved"), bool):
                errors.append({"code": "issue_resolved_must_be_boolean", "issue": issue_id})
            elif not issue["resolved"]:
                unresolved.append(issue)
            for fact_id in issue.get("related_fact_ids", []):
                if fact_id not in fact_ids:
                    errors.append({"code": "issue_unknown_fact", "issue": issue_id, "fact": fact_id})
        for fact_id in sorted(unresolved_from_conflicts):
            if not any(fact_id in issue.get("related_fact_ids", []) for issue in issues if isinstance(issue, dict)):
                errors.append({"code": "conflict_without_issue", "fact": fact_id})

        result_sources = json.dumps(result.get("sources", []), ensure_ascii=False)
        for source_id in sorted(cited_source_ids):
            source = source_map[source_id]
            if source_id not in result_sources and source.get("path", "") not in result_sources:
                errors.append({"code": "cited_source_absent_from_result", "source_id": source_id})
        result_uncertainties = json.dumps(result.get("uncertainties", []), ensure_ascii=False)
        for issue in unresolved:
            issue_id = str(issue.get("issue_id"))
            description = str(issue.get("description"))
            if issue_id not in result_uncertainties and description not in result_uncertainties:
                errors.append({"code": "unresolved_issue_absent_from_result", "issue": issue.get("issue_id")})
            if issue_id not in questions and description not in questions:
                errors.append({"code": "unresolved_issue_absent_from_questions", "issue": issue.get("issue_id")})
        artifacts = result.get("artifacts")
        if artifacts is not None and not isinstance(artifacts, (dict, list)):
            errors.append({"code": "invalid_artifacts", "message": "artifacts must be an object or array when present"})
        elif artifacts is not None:
            for field, raw_path in artifact_paths(artifacts):
                candidate = Path(raw_path).expanduser()
                if not candidate.is_absolute():
                    candidate = Path(args.result).resolve().parent / candidate
                if candidate.resolve() == output:
                    continue
                if not candidate.exists():
                    errors.append({"code": "artifact_missing", "field": field, "path": raw_path})
        result_changes = json.dumps(result.get("change_records", []), ensure_ascii=False)
        for position, change in enumerate(changes):
            if not isinstance(change, dict):
                errors.append({"code": "invalid_change_record", "change": position})
                continue
            change_id = change.get("change_id", f"change_records[{position}]")
            for key in ("target", "after", "reason"):
                if key not in change:
                    errors.append({"code": "incomplete_change_record", "change": change_id, "field": key})
            if change.get("change_id") and str(change["change_id"]) not in result_changes:
                errors.append({"code": "change_absent_from_result", "change": change_id})
        status = str(result.get("status", "")).lower()
        if unresolved and status in {"success", "complete", "completed", "ok"}:
            errors.append({"code": "success_with_unresolved_issues", "issues": [item.get("issue_id") for item in unresolved]})

        warnings.extend(numeric_warnings(chapter, facts))
        report = {
            "ok": not errors,
            "case_id": result.get("case_id"),
            "result_status": result.get("status"),
            "checked_facts": len(facts),
            "matched_evidence_items": len(matches),
            "unresolved_issues": len(unresolved),
            "contract_fields_checked": fields,
            "matches": matches,
            "errors": errors,
            "warnings": warnings,
        }
    except Exception as exc:
        report = {
            "ok": False,
            "errors": [{"code": "audit_runtime_error", "message": str(exc)}],
            "warnings": warnings,
        }
    write_json(output, report)
    print(json.dumps({
        "ok": report["ok"],
        "output": str(output),
        "errors": len(report.get("errors", [])),
        "warnings": len(report.get("warnings", [])),
    }, ensure_ascii=False))
    return 0 if report["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    index_parser = subparsers.add_parser("index", help="hash inputs and extract auditable UTF-8 text")
    index_parser.add_argument("--input", action="append", required=True, help="input file or directory; repeat as needed")
    index_parser.add_argument("--text-dir", required=True, help="directory for extracted source text")
    index_parser.add_argument("--output", required=True, help="source-index JSON path")
    index_parser.set_defaults(func=index_command)

    audit_parser = subparsers.add_parser("audit", help="verify evidence quotes, chapter coverage and result fields")
    audit_parser.add_argument("--index", required=True)
    audit_parser.add_argument("--evidence", required=True)
    audit_parser.add_argument("--chapter", required=True)
    audit_parser.add_argument("--questions", required=True)
    audit_parser.add_argument("--case", required=True)
    audit_parser.add_argument("--result", required=True)
    audit_parser.add_argument("--output", required=True)
    audit_parser.set_defaults(func=audit_command)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.func(args)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
