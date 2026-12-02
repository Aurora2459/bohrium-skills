#!/usr/bin/env python3
"""Deterministic scaffolding and audits for evidence-led scholarly writing.

Standard library only. The semantic accuracy of a paraphrase still requires
source review; this tool checks structure, textual presence, and file integrity.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Iterable

SCHEMA_TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "number": (int, float),
    "integer": int,
    "null": type(None),
}
ALLOWED_STATUS = {"complete", "partial", "failed", "success"}
ALLOWED_ACCESS = {"full_text", "abstract", "metadata", "figure_caption"}
ALLOWED_CLAIM_KINDS = {
    "background",
    "related_work",
    "gap",
    "own_method",
    "own_result",
    "contribution",
}
ALLOWED_SUPPORT = {"direct", "inferred", "author_judgment"}
PLACEHOLDER_RE = re.compile(
    r"\b(?:TODO|TBD|FIXME)\b|\[(?:CITATION|SOURCE)\s+NEEDED\]|\{\{[^{}]+\}\}",
    re.IGNORECASE,
)
ARTIFACT_EXTENSIONS = {
    ".md",
    ".txt",
    ".json",
    ".bib",
    ".tex",
    ".docx",
    ".odt",
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".svg",
    ".html",
    ".csv",
    ".tsv",
}


def load_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError as exc:
        raise ValueError(f"JSON file not found: {path}") from exc
    except UnicodeDecodeError as exc:
        raise ValueError(f"JSON is not valid UTF-8: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path}: line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc


def write_json(path: Path, value: Any, *, refuse_existing: bool = False) -> None:
    if refuse_existing and path.exists():
        raise ValueError(f"Refusing to overwrite existing file: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def emit(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def is_schema(value: Any) -> bool:
    return isinstance(value, dict) and (
        "properties" in value
        or value.get("type") in SCHEMA_TYPES
        or "items" in value
    )


def default_for_type(type_name: Any) -> Any:
    if isinstance(type_name, list):
        return default_for_type(type_name[0]) if type_name else None
    return {
        "object": {},
        "array": [],
        "string": "",
        "boolean": False,
        "number": None,
        "integer": None,
        "null": None,
    }.get(type_name, None)


def schema_template(schema: Any) -> Any:
    if not isinstance(schema, dict):
        return None
    if "default" in schema:
        return schema["default"]
    if "example" in schema:
        return schema["example"]
    if "const" in schema:
        return schema["const"]
    if isinstance(schema.get("enum"), list) and schema["enum"]:
        return schema["enum"][0]
    type_name = schema.get("type")
    if type_name == "object" or "properties" in schema:
        properties = schema.get("properties", {})
        if isinstance(properties, dict):
            return {key: schema_template(value) for key, value in properties.items()}
        return {}
    if type_name == "array" or "items" in schema:
        return []
    if type_name in SCHEMA_TYPES or isinstance(type_name, list):
        return default_for_type(type_name)
    descriptor_keys = {"description", "required", "title", "format"}
    if descriptor_keys.intersection(schema):
        return None
    return {key: schema_template(value) for key, value in schema.items()}


def descriptor_template(descriptor: Any) -> Any:
    if is_schema(descriptor):
        return schema_template(descriptor)
    if isinstance(descriptor, dict):
        if "default" in descriptor:
            return descriptor["default"]
        if "example" in descriptor:
            return descriptor["example"]
        if "description" in descriptor or "required" in descriptor:
            declared = descriptor.get("kind") or descriptor.get("value_type")
            return default_for_type(declared)
        return {key: descriptor_template(value) for key, value in descriptor.items()}
    if isinstance(descriptor, str):
        lowered = descriptor.strip().lower()
        if lowered in SCHEMA_TYPES:
            return default_for_type(lowered)
        return ""
    if isinstance(descriptor, list):
        return []
    if isinstance(descriptor, (bool, int, float)) or descriptor is None:
        return descriptor
    return None


def fields_template(fields: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}
    if isinstance(fields, dict):
        for key, descriptor in fields.items():
            result[str(key)] = descriptor_template(descriptor)
    elif isinstance(fields, list):
        for item in fields:
            if isinstance(item, str):
                result[item] = ""
            elif isinstance(item, dict):
                name = item.get("name") or item.get("key") or item.get("field")
                if isinstance(name, str) and name:
                    result[name] = descriptor_template(item)
    return result


def contract_template(contract: Any) -> dict[str, Any]:
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            value = schema_template(contract)
            return value if isinstance(value, dict) else {}
        if "fields" in contract:
            return fields_template(contract["fields"])
        ignored = {"$schema", "description", "title"}
        return {
            str(key): descriptor_template(value)
            for key, value in contract.items()
            if key not in ignored
        }
    if isinstance(contract, list):
        return fields_template(contract)
    return {}


def case_identifier(case: dict[str, Any]) -> Any:
    if "case_id" in case:
        return case["case_id"]
    return case.get("id")


def command_init(args: argparse.Namespace) -> int:
    case_path = Path(args.case)
    output_dir = Path(args.output_dir)
    work_dir = Path(args.work_dir)
    result_path = output_dir / "result.json"
    contract_path = work_dir / "contract.json"
    case = load_json(case_path)
    if not isinstance(case, dict):
        raise ValueError("case.json must contain a JSON object")
    if result_path.exists():
        raise ValueError(f"Refusing to overwrite existing partial result: {result_path}")
    if "output_contract" not in case:
        raise ValueError("case.json has no output_contract; inspect the actual input before proceeding")

    contract = case["output_contract"]
    result = contract_template(contract)
    result["case_id"] = case_identifier(case)
    defaults = {
        "status": "partial",
        "sources": [],
        "uncertainty": [],
        "change_records": [
            {
                "operation": "initialize",
                "reason": "Created a partial result from the actual output_contract; scientific fields remain unpopulated.",
            }
        ],
        "artifacts": {
            "manuscript": "manuscript.md",
            "comparison_matrix": "comparison_matrix.md",
            "evidence_ledger": "evidence_ledger.json",
            "audit_report": "audit_report.json",
        },
    }
    for key, value in defaults.items():
        if key not in result:
            result[key] = value
        elif key == "status" and result[key] == "":
            result[key] = value
    if result.get("case_id") is None:
        uncertainty = result.get("uncertainty")
        if isinstance(uncertainty, list):
            uncertainty.append({"item": "case_id", "reason": "No case_id or id was present in case.json."})

    output_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    write_json(contract_path, {"case_id": result["case_id"], "output_contract": contract})
    write_json(result_path, result)
    emit(
        {
            "ok": True,
            "case_id": result["case_id"],
            "contract": str(contract_path),
            "result": str(result_path),
            "contract_fields": list(contract_template(contract)),
            "status": "partial",
        }
    )
    return 0


def normalized_text(value: str) -> str:
    value = value.replace("\u00ad", "")
    value = unicodedata.normalize("NFKC", value)
    return re.sub(r"\s+", " ", value).strip()


def resolve_text_path(raw_path: str, ledger_path: Path) -> Path:
    path = Path(raw_path)
    return path if path.is_absolute() else ledger_path.parent / path


def load_source_texts(ledger: dict[str, Any], ledger_path: Path, errors: list[str]) -> dict[str, str]:
    raw_sources = ledger.get("source_texts", {})
    if not isinstance(raw_sources, dict):
        errors.append("source_texts must be an object mapping source_id to extracted text paths")
        return {}
    texts: dict[str, str] = {}
    for source_id, raw_path in raw_sources.items():
        if not isinstance(raw_path, str) or not raw_path.strip():
            errors.append(f"source_texts.{source_id} must be a non-empty path")
            continue
        path = resolve_text_path(raw_path, ledger_path)
        try:
            texts[str(source_id)] = normalized_text(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            errors.append(f"Extracted source text not found for {source_id}: {path}")
        except UnicodeDecodeError:
            errors.append(f"Extracted source text is not UTF-8 for {source_id}: {path}")
        except OSError as exc:
            errors.append(f"Cannot read extracted source text for {source_id}: {exc}")
    return texts


def require_list(parent: dict[str, Any], key: str, errors: list[str]) -> list[Any]:
    value = parent.get(key, [])
    if not isinstance(value, list):
        errors.append(f"{key} must be an array")
        return []
    return value


def unique_ids(items: Iterable[Any], key: str, label: str, errors: list[str]) -> set[str]:
    found: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"{label}[{index}] must be an object")
            continue
        value = item.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{label}[{index}].{key} must be a non-empty string")
        elif value in found:
            errors.append(f"Duplicate {label} {key}: {value}")
        else:
            found.add(value)
    return found


def check_evidence(
    evidence_items: Any,
    owner: str,
    source_texts: dict[str, str],
    errors: list[str],
) -> None:
    if not isinstance(evidence_items, list) or not evidence_items:
        errors.append(f"{owner}.evidence must contain at least one evidence object")
        return
    for index, evidence in enumerate(evidence_items):
        location = f"{owner}.evidence[{index}]"
        if not isinstance(evidence, dict):
            errors.append(f"{location} must be an object")
            continue
        source_id = evidence.get("source_id")
        locator = evidence.get("locator")
        quote = evidence.get("quote")
        if not isinstance(source_id, str) or not source_id:
            errors.append(f"{location}.source_id must be a non-empty string")
        elif source_id not in source_texts:
            errors.append(f"{location} has no readable source_texts entry for {source_id}")
        if not isinstance(locator, str) or not locator.strip():
            errors.append(f"{location}.locator must identify a page, section, figure, table, or equivalent")
        if not isinstance(quote, str) or not quote.strip():
            errors.append(f"{location}.quote must be a non-empty verbatim excerpt")
        elif isinstance(source_id, str) and source_id in source_texts:
            if normalized_text(quote) not in source_texts[source_id]:
                errors.append(f"{location}.quote was not found in extracted text for {source_id}")


def authors_present(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return any(isinstance(item, str) and item.strip() for item in value)
    return False


def command_audit(args: argparse.Namespace) -> int:
    manuscript_path = Path(args.manuscript)
    ledger_path = Path(args.ledger)
    report_path = Path(args.report)
    errors: list[str] = []
    warnings: list[str] = []
    try:
        manuscript = manuscript_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ValueError(f"Manuscript not found: {manuscript_path}")
    except UnicodeDecodeError:
        raise ValueError(f"Manuscript is not UTF-8: {manuscript_path}")
    ledger = load_json(ledger_path)
    if not isinstance(ledger, dict):
        raise ValueError("Evidence ledger must contain a JSON object")
    if not manuscript.strip():
        errors.append("Manuscript is empty")
    for match in PLACEHOLDER_RE.finditer(manuscript):
        errors.append(f"Unresolved manuscript placeholder: {match.group(0)}")

    source_texts = load_source_texts(ledger, ledger_path, errors)
    sources = require_list(ledger, "sources", errors)
    source_ids = unique_ids(sources, "source_id", "sources", errors)
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            continue
        source_id = source.get("source_id", f"sources[{index}]")
        if source.get("access") not in ALLOWED_ACCESS:
            errors.append(f"{source_id}.access must be one of {sorted(ALLOWED_ACCESS)}")
        if not isinstance(source.get("origin"), str) or not source.get("origin", "").strip():
            errors.append(f"{source_id}.origin must retain the original file path or URL")
        if source_id not in source_texts:
            warnings.append(f"{source_id} has no extracted text mapped; its evidence cannot be quote-checked")

    references = require_list(ledger, "references", errors)
    reference_keys = unique_ids(references, "cite_key", "references", errors)
    reference_map = {item.get("cite_key"): item for item in references if isinstance(item, dict)}
    claims = require_list(ledger, "claims", errors)
    claim_ids = unique_ids(claims, "claim_id", "claims", errors)
    used_reference_keys: set[str] = set()

    for index, claim in enumerate(claims):
        if not isinstance(claim, dict):
            continue
        claim_id = claim.get("claim_id", f"claims[{index}]")
        text = claim.get("text")
        if not isinstance(text, str) or not text.strip():
            errors.append(f"{claim_id}.text must be an exact manuscript substring")
        elif text not in manuscript:
            errors.append(f"{claim_id}.text is not an exact substring of the manuscript")
        kind = claim.get("kind")
        support = claim.get("support")
        if kind not in ALLOWED_CLAIM_KINDS:
            errors.append(f"{claim_id}.kind must be one of {sorted(ALLOWED_CLAIM_KINDS)}")
        if support not in ALLOWED_SUPPORT:
            errors.append(f"{claim_id}.support must be one of {sorted(ALLOWED_SUPPORT)}")
        citation_keys = claim.get("citation_keys", [])
        if not isinstance(citation_keys, list):
            errors.append(f"{claim_id}.citation_keys must be an array")
            citation_keys = []
        for key in citation_keys:
            if key not in reference_keys:
                errors.append(f"{claim_id} cites undefined reference key: {key}")
            else:
                used_reference_keys.add(key)
        if kind in {"background", "related_work"} and support != "author_judgment" and not citation_keys:
            errors.append(f"{claim_id} requires at least one citation for an external {kind} claim")
        if support in {"direct", "inferred"}:
            check_evidence(claim.get("evidence"), claim_id, source_texts, errors)
        if support == "inferred" and not str(claim.get("note", "")).strip():
            errors.append(f"{claim_id}.note must explain an inferred claim")

    for key in sorted(used_reference_keys):
        reference = reference_map.get(key, {})
        for field in ("title", "year", "venue"):
            value = reference.get(field)
            if not isinstance(value, (str, int)) or not str(value).strip():
                errors.append(f"Cited reference {key} lacks confirmed {field}")
        if not authors_present(reference.get("authors")):
            errors.append(f"Cited reference {key} lacks confirmed authors")
        metadata_source = reference.get("metadata_source_id")
        if metadata_source not in source_ids:
            errors.append(f"Cited reference {key} has invalid metadata_source_id: {metadata_source}")
        if not str(reference.get("metadata_basis", "")).strip():
            errors.append(f"Cited reference {key} lacks metadata_basis")

    groups = require_list(ledger, "groups", errors)
    unique_ids(groups, "group_id", "groups", errors)
    for index, group in enumerate(groups):
        if not isinstance(group, dict):
            continue
        group_id = group.get("group_id", f"groups[{index}]")
        keys = group.get("citation_keys", [])
        if not isinstance(keys, list) or not keys:
            errors.append(f"{group_id}.citation_keys must not be empty")
            keys = []
        for key in keys:
            if key not in reference_keys:
                errors.append(f"{group_id} contains undefined reference key: {key}")
        if len(set(keys)) < 2 and not str(group.get("singleton_reason", "")).strip():
            errors.append(f"{group_id} needs at least two works or a singleton_reason")
        if not str(group.get("axis", "")).strip():
            errors.append(f"{group_id}.axis must state the grouping principle")
        dimensions = group.get("comparison_dimensions")
        if not isinstance(dimensions, list) or not dimensions:
            errors.append(f"{group_id}.comparison_dimensions must not be empty")
        linked_claims = group.get("claim_ids", [])
        if not isinstance(linked_claims, list) or not linked_claims:
            errors.append(f"{group_id}.claim_ids must link comparison prose")
        else:
            for claim_id in linked_claims:
                if claim_id not in claim_ids:
                    errors.append(f"{group_id} links undefined claim: {claim_id}")

    contributions = require_list(ledger, "contributions", errors)
    contribution_ids = unique_ids(contributions, "contribution_id", "contributions", errors)
    for index, contribution in enumerate(contributions):
        if not isinstance(contribution, dict):
            continue
        contribution_id = contribution.get("contribution_id", f"contributions[{index}]")
        text = contribution.get("text")
        if not isinstance(text, str) or not text.strip():
            errors.append(f"{contribution_id}.text must be an exact manuscript substring")
        elif text not in manuscript:
            errors.append(f"{contribution_id}.text is not an exact substring of the manuscript")
        if contribution.get("strength") not in {"proposed", "established", "preliminary"}:
            errors.append(f"{contribution_id}.strength must be proposed, established, or preliminary")
        check_evidence(contribution.get("evidence"), contribution_id, source_texts, errors)

    gaps = require_list(ledger, "gaps", errors)
    unique_ids(gaps, "gap_id", "gaps", errors)
    gap_ids = {gap.get("gap_id") for gap in gaps if isinstance(gap, dict)}
    for index, gap in enumerate(gaps):
        if not isinstance(gap, dict):
            continue
        gap_id = gap.get("gap_id", f"gaps[{index}]")
        statement = gap.get("statement")
        if not isinstance(statement, str) or not statement.strip():
            errors.append(f"{gap_id}.statement must be an exact manuscript substring")
        elif statement not in manuscript:
            errors.append(f"{gap_id}.statement is not an exact substring of the manuscript")
        if gap.get("status") not in {"supported", "inferred", "unsupported"}:
            errors.append(f"{gap_id}.status must be supported, inferred, or unsupported")
        premises = gap.get("premise_claim_ids", [])
        if not isinstance(premises, list) or not premises:
            errors.append(f"{gap_id}.premise_claim_ids must not be empty")
        else:
            for claim_id in premises:
                if claim_id not in claim_ids:
                    errors.append(f"{gap_id} links undefined premise claim: {claim_id}")
        linked_contributions = gap.get("contribution_ids", [])
        if not isinstance(linked_contributions, list):
            errors.append(f"{gap_id}.contribution_ids must be an array")
        else:
            for contribution_id in linked_contributions:
                if contribution_id not in contribution_ids:
                    errors.append(f"{gap_id} links undefined contribution: {contribution_id}")
        if gap.get("status") == "inferred" and not str(gap.get("rationale", "")).strip():
            errors.append(f"{gap_id}.rationale must explain an inferred gap")
        if gap.get("status") == "unsupported":
            errors.append(f"{gap_id} remains unsupported and cannot be presented as a completed gap")

    for index, contribution in enumerate(contributions):
        if not isinstance(contribution, dict):
            continue
        contribution_id = contribution.get("contribution_id", f"contributions[{index}]")
        linked_gaps = contribution.get("gap_ids", [])
        if not isinstance(linked_gaps, list):
            errors.append(f"{contribution_id}.gap_ids must be an array")
        else:
            for gap_id in linked_gaps:
                if gap_id not in gap_ids:
                    errors.append(f"{contribution_id} links undefined gap: {gap_id}")

    if ledger.get("mode", "full") == "full":
        if not groups:
            errors.append("Full mode requires at least one related-work comparison group")
        if not gaps:
            errors.append("Full mode requires at least one research gap")
        if not contributions:
            errors.append("Full mode requires at least one aligned contribution")
    elif ledger.get("mode") != "scoped":
        errors.append("mode must be full or scoped")

    unused = reference_keys - used_reference_keys
    if unused:
        warnings.append(f"References not attached to any claim: {sorted(unused)}")
    report = {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "counts": {
            "sources": len(sources),
            "references": len(references),
            "claims": len(claims),
            "groups": len(groups),
            "gaps": len(gaps),
            "contributions": len(contributions),
        },
        "semantic_review_required": True,
        "semantic_review_note": "Quote presence and structure do not establish paraphrase fidelity or scientific adequacy.",
    }
    write_json(report_path, report)
    emit(report)
    return 0 if not errors else 1


def expected_type_matches(value: Any, type_name: Any) -> bool:
    if isinstance(type_name, list):
        return any(expected_type_matches(value, item) for item in type_name)
    if type_name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if type_name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    expected = SCHEMA_TYPES.get(type_name)
    return isinstance(value, expected) if expected is not None else True


def validate_schema(value: Any, schema: Any, location: str, errors: list[str]) -> None:
    if not isinstance(schema, dict):
        return
    type_name = schema.get("type")
    if type_name is not None and not expected_type_matches(value, type_name):
        errors.append(f"{location} must have type {type_name}")
        return
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        if isinstance(properties, dict):
            for key, child_schema in properties.items():
                if key not in value:
                    errors.append(f"Missing contract field: {location}.{key}")
                else:
                    validate_schema(value[key], child_schema, f"{location}.{key}", errors)
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            validate_schema(item, schema["items"], f"{location}[{index}]", errors)


def descriptor_type(descriptor: Any) -> Any:
    if isinstance(descriptor, dict):
        if "type" in descriptor:
            return descriptor["type"]
        return descriptor.get("kind") or descriptor.get("value_type")
    if isinstance(descriptor, str) and descriptor.strip().lower() in SCHEMA_TYPES:
        return descriptor.strip().lower()
    return None


def validate_contract(result: dict[str, Any], contract: Any, errors: list[str]) -> None:
    if isinstance(contract, dict) and isinstance(contract.get("properties"), dict):
        validate_schema(result, contract, "result", errors)
        return
    fields = contract.get("fields") if isinstance(contract, dict) and "fields" in contract else contract
    if isinstance(fields, dict):
        ignored = {"$schema", "description", "title"}
        for key, descriptor in fields.items():
            if key in ignored:
                continue
            if key not in result:
                errors.append(f"Missing contract field: result.{key}")
                continue
            type_name = descriptor_type(descriptor)
            if type_name is not None and not expected_type_matches(result[key], type_name):
                errors.append(f"result.{key} must have type {type_name}")
            if isinstance(descriptor, dict) and isinstance(descriptor.get("properties"), dict):
                validate_schema(result[key], descriptor, f"result.{key}", errors)
    elif isinstance(fields, list):
        for item in fields:
            if isinstance(item, str):
                key, descriptor = item, None
            elif isinstance(item, dict):
                key = item.get("name") or item.get("key") or item.get("field")
                descriptor = item
            else:
                continue
            if not isinstance(key, str) or not key:
                continue
            if key not in result:
                errors.append(f"Missing contract field: result.{key}")
            else:
                type_name = descriptor_type(descriptor)
                if type_name is not None and not expected_type_matches(result[key], type_name):
                    errors.append(f"result.{key} must have type {type_name}")


def collect_artifact_paths(value: Any, location: str = "artifacts") -> Iterable[tuple[str, str]]:
    if isinstance(value, dict):
        for key, child in value.items():
            yield from collect_artifact_paths(child, f"{location}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from collect_artifact_paths(child, f"{location}[{index}]")
    elif isinstance(value, str) and value.strip():
        candidate = value.strip()
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", candidate):
            if Path(candidate).suffix.lower() in ARTIFACT_EXTENSIONS:
                yield location, candidate


def command_check_result(args: argparse.Namespace) -> int:
    case = load_json(Path(args.case))
    result = load_json(Path(args.result))
    output_dir = Path(args.output_dir)
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(case, dict) or not isinstance(result, dict):
        raise ValueError("case.json and result.json must contain JSON objects")
    if "output_contract" not in case:
        errors.append("case.json has no output_contract")
    else:
        validate_contract(result, case["output_contract"], errors)
    actual_case_id = case_identifier(case)
    if actual_case_id is None:
        errors.append("case.json has no case_id or id")
    if result.get("case_id") != actual_case_id:
        errors.append(f"result.case_id does not match the case: expected {actual_case_id!r}")

    status = result.get("status")
    if status not in ALLOWED_STATUS:
        errors.append(f"status must be one of {sorted(ALLOWED_STATUS)} or the case-specific equivalent")
    for key in ("sources", "uncertainty", "change_records"):
        if key not in result:
            errors.append(f"Missing provenance field: {key}")
    if status in {"complete", "success"}:
        if not result.get("sources"):
            errors.append("A complete result must identify its sources")
        if result.get("uncertainty"):
            warnings.append("Complete result contains uncertainty entries; confirm that none invalidates completion")
    if not result.get("change_records"):
        warnings.append("change_records is empty; retain substantive drafting or modification decisions")

    artifacts = result.get("artifacts")
    if artifacts is None:
        warnings.append("No artifacts object was declared")
    else:
        paths = list(collect_artifact_paths(artifacts))
        if not paths:
            warnings.append("No artifact file paths were detected")
        for location, raw_path in paths:
            path = Path(raw_path)
            resolved = path if path.is_absolute() else output_dir / path
            if not resolved.is_file():
                errors.append(f"Declared artifact missing at {location}: {resolved}")
    report = {
        "ok": not errors,
        "case_id": actual_case_id,
        "status": status,
        "errors": errors,
        "warnings": warnings,
    }
    emit(report)
    return 0 if not errors else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init", help="Create a partial result from the actual output contract")
    init_parser.add_argument("--case", required=True)
    init_parser.add_argument("--work-dir", required=True)
    init_parser.add_argument("--output-dir", required=True)
    init_parser.set_defaults(func=command_init)

    audit_parser = subparsers.add_parser("audit", help="Audit manuscript and evidence ledger consistency")
    audit_parser.add_argument("--manuscript", required=True)
    audit_parser.add_argument("--ledger", required=True)
    audit_parser.add_argument("--report", required=True)
    audit_parser.set_defaults(func=command_audit)

    result_parser = subparsers.add_parser("check-result", help="Validate result contract, provenance, and artifacts")
    result_parser.add_argument("--case", required=True)
    result_parser.add_argument("--result", required=True)
    result_parser.add_argument("--output-dir", required=True)
    result_parser.set_defaults(func=command_check_result)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return int(args.func(args))
    except ValueError as exc:
        emit({"ok": False, "errors": [str(exc)]})
        return 2
    except OSError as exc:
        emit({"ok": False, "errors": [f"File operation failed: {exc}"]})
        return 2


if __name__ == "__main__":
    sys.exit(main())
