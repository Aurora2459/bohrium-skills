#!/usr/bin/env python3
"""Deterministic indexing, validation, querying, and export for evidence graphs.

Semantic entity/relation extraction is intentionally outside this script. The input
graph must be authored from the actual papers; this tool checks its evidence and
executes the declared queries.
"""

import argparse
import hashlib
import json
import math
import re
import sys
import textwrap
import unicodedata
import xml.etree.ElementTree as ET
from collections import deque
from pathlib import Path


class ToolError(Exception):
    """An input or execution error that should be shown without a traceback."""


def load_json(path):
    source = Path(path)
    if not source.is_file():
        raise ToolError("JSON file does not exist: {0}".format(source))
    try:
        with source.open("r", encoding="utf-8-sig") as handle:
            return json.load(handle)
    except json.JSONDecodeError as exc:
        raise ToolError("Invalid JSON in {0}: {1}".format(source, exc))
    except UnicodeDecodeError as exc:
        raise ToolError("Not a UTF-8 JSON file {0}: {1}".format(source, exc))


def write_json(path, payload):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def normalize_text(value):
    if value is None:
        return ""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(value))).strip()


def normalized_doi(value):
    doi = normalize_text(value).casefold()
    doi = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", doi)
    return doi.rstrip(" .;,")


def coerce_text(value, depth=0):
    """Extract text from common JATS-JSON encodings without inventing content."""
    if value is None or depth > 8:
        return ""
    if isinstance(value, str):
        return normalize_text(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return normalize_text(value)
    if isinstance(value, list):
        return normalize_text(" ".join(filter(None, (coerce_text(item, depth + 1) for item in value))))
    if isinstance(value, dict):
        preferred = ("text", "paragraph_text", "linearized_text", "#text", "value", "content")
        for key in preferred:
            if key in value:
                text = coerce_text(value[key], depth + 1)
                if text:
                    return text
        return normalize_text(" ".join(filter(None, (coerce_text(item, depth + 1) for item in value.values()))))
    return ""


def first_value(mapping, keys):
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def paragraphs_from_json(path, source_id):
    payload = load_json(path)
    paragraphs = []
    text_keys = ("text", "paragraph_text", "linearized_text", "content", "body", "value", "#text")
    paragraph_keys = ("paragraph_id", "paragraphId", "jats_id", "jatsId", "pid")
    section_keys = ("section", "section_title", "sectionTitle", "heading")

    def walk(value, inherited_section=None):
        if isinstance(value, list):
            for item in value:
                walk(item, inherited_section)
            return
        if not isinstance(value, dict):
            return
        section_value = first_value(value, section_keys)
        section = normalize_text(section_value) if isinstance(section_value, (str, int, float)) else inherited_section
        paragraph_id = first_value(value, paragraph_keys)
        has_text_field = any(key in value for key in text_keys)
        if paragraph_id is None and has_text_field:
            paragraph_id = value.get("id")
        if paragraph_id is not None and has_text_field:
            raw_text = first_value(value, text_keys)
            text = coerce_text(raw_text)
            if text:
                paragraphs.append({
                    "source_id": source_id,
                    "paragraph_id": normalize_text(paragraph_id),
                    "section": section,
                    "text": text,
                })
        for key, item in value.items():
            if paragraph_id is not None and key in text_keys:
                continue
            walk(item, section)

    walk(payload)
    return paragraphs


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def paragraphs_from_xml(path, source_id):
    source = Path(path)
    if not source.is_file():
        raise ToolError("XML file does not exist: {0}".format(source))
    try:
        root = ET.parse(str(source)).getroot()
    except ET.ParseError as exc:
        raise ToolError("Invalid XML in {0}: {1}".format(source, exc))
    parent_map = {child: parent for parent in root.iter() for child in parent}
    paragraphs = []
    for element in root.iter():
        if local_name(element.tag) != "p":
            continue
        paragraph_id = element.attrib.get("id") or element.attrib.get("{http://www.w3.org/XML/1998/namespace}id")
        text = normalize_text("".join(element.itertext()))
        if not paragraph_id or not text:
            continue
        section = None
        ancestor = parent_map.get(element)
        while ancestor is not None:
            if local_name(ancestor.tag) == "sec":
                for child in ancestor:
                    if local_name(child.tag) == "title":
                        section = normalize_text("".join(child.itertext()))
                        break
                if section:
                    break
            ancestor = parent_map.get(ancestor)
        paragraphs.append({
            "source_id": source_id,
            "paragraph_id": normalize_text(paragraph_id),
            "section": section,
            "text": text,
        })
    return paragraphs


def command_index(args):
    all_paragraphs = []
    sources = []
    seen_source_ids = set()
    for specification in args.source:
        if "=" not in specification:
            raise ToolError("--source must have the form SOURCE_ID=PATH: {0}".format(specification))
        source_id, raw_path = specification.split("=", 1)
        source_id = normalize_text(source_id)
        path = Path(raw_path)
        if not source_id or not raw_path:
            raise ToolError("--source requires a nonempty SOURCE_ID and PATH")
        if source_id in seen_source_ids:
            raise ToolError("Duplicate index source_id {0}; multiple formats of one paper must not become independent sources".format(source_id))
        seen_source_ids.add(source_id)
        if path.suffix.casefold() in (".xml", ".jats", ".nxml"):
            found = paragraphs_from_xml(path, source_id)
        else:
            found = paragraphs_from_json(path, source_id)
        if not found:
            raise ToolError("No identified paragraphs found for {0} in {1}; inspect the actual paragraph keys or XML IDs".format(source_id, path))
        sources.append({
            "source_id": source_id,
            "path": str(path),
            "paragraph_count": len(found),
        })
        all_paragraphs.extend(found)

    by_location = {}
    deduplicated = []
    for paragraph in all_paragraphs:
        location = (paragraph["source_id"], paragraph["paragraph_id"])
        if not location[1]:
            raise ToolError("Empty paragraph_id for source {0}".format(location[0]))
        if location in by_location:
            if normalize_text(by_location[location]["text"]) != normalize_text(paragraph["text"]):
                raise ToolError("Conflicting text for {0}:{1}".format(*location))
            continue
        by_location[location] = paragraph
        deduplicated.append(paragraph)

    payload = {
        "schema_version": "1.0",
        "sources": sources,
        "paragraphs": deduplicated,
    }
    write_json(args.output, payload)
    print(json.dumps({
        "output": str(args.output),
        "source_count": len(sources),
        "paragraph_count": len(deduplicated),
    }, ensure_ascii=False))
    return 0


def require_list(mapping, key, context, errors):
    value = mapping.get(key)
    if not isinstance(value, list):
        errors.append("{0}.{1} must be an array".format(context, key))
        return []
    return value


def validate_evidence(evidence, context, source_ids, paragraph_map, errors, warnings, stats):
    if not isinstance(evidence, dict):
        errors.append("{0} must be an object".format(context))
        return
    source_id = evidence.get("source_id")
    if source_id not in source_ids:
        errors.append("{0} has unknown source_id {1!r}".format(context, source_id))
    quote = normalize_text(evidence.get("quote"))
    if not quote:
        errors.append("{0}.quote must be nonempty".format(context))
    locator_type = evidence.get("locator_type", "jats_paragraph")
    if locator_type == "jats_paragraph":
        paragraph_id = normalize_text(evidence.get("paragraph_id"))
        if not paragraph_id:
            errors.append("{0}.paragraph_id is required for JATS evidence".format(context))
        if paragraph_map is not None and source_id in source_ids and paragraph_id:
            location = (source_id, paragraph_id)
            if location not in paragraph_map:
                errors.append("{0} location not in source index: {1}:{2}".format(context, source_id, paragraph_id))
            elif quote:
                stats["checked"] += 1
                paragraph_text = normalize_text(paragraph_map[location].get("text"))
                if quote not in paragraph_text:
                    errors.append("{0}.quote is not a contiguous substring of {1}:{2}".format(context, source_id, paragraph_id))
                else:
                    stats["matched"] += 1
    elif locator_type == "metadata_field":
        if not normalize_text(evidence.get("field")):
            errors.append("{0}.field is required for metadata evidence".format(context))
        if evidence.get("paragraph_id") is not None:
            warnings.append("{0} metadata evidence should not claim a JATS paragraph_id".format(context))
    else:
        errors.append("{0} has unsupported locator_type {1!r}".format(context, locator_type))


def validate_queries(payload, node_ids, edge_ids, errors):
    if not isinstance(payload, dict):
        errors.append("queries JSON must be an object")
        return 0
    queries = payload.get("queries")
    if not isinstance(queries, list):
        errors.append("queries.queries must be an array")
        return 0
    if len(queries) < 3:
        errors.append("At least three actually executed queries are required; found {0}".format(len(queries)))
    seen = set()
    for index, query in enumerate(queries):
        context = "queries[{0}]".format(index)
        if not isinstance(query, dict):
            errors.append("{0} must be an object".format(context))
            continue
        query_id = query.get("query_id")
        if not query_id:
            errors.append("{0}.query_id is required".format(context))
        elif query_id in seen:
            errors.append("Duplicate query_id {0}".format(query_id))
        seen.add(query_id)
        if query.get("engine") != "kg_tool.py":
            errors.append("{0} lacks engine=kg_tool.py; planned queries do not count".format(context))
        if query.get("execution_status") not in ("success", "no_results"):
            errors.append("{0} has non-successful or invalid execution_status".format(context))
        if not normalize_text(query.get("question")):
            errors.append("{0}.question is required".format(context))
        if not isinstance(query.get("parameters"), dict):
            errors.append("{0}.parameters must be an object".format(context))
        for key in ("matched_node_ids", "matched_edge_ids"):
            matches = query.get(key)
            if not isinstance(matches, list):
                errors.append("{0}.{1} must be an array".format(context, key))
            elif query.get("execution_status") == "no_results" and matches:
                errors.append("{0} no-results query must have empty {1}".format(context, key))
        subgraph = query.get("subgraph")
        if not isinstance(subgraph, dict):
            errors.append("{0}.subgraph must be an object".format(context))
            continue
        for kind, valid_ids in (("nodes", node_ids), ("edges", edge_ids)):
            records = subgraph.get(kind)
            if not isinstance(records, list):
                errors.append("{0}.subgraph.{1} must be an array".format(context, kind))
                continue
            for record in records:
                if not isinstance(record, dict) or record.get("id") not in valid_ids:
                    errors.append("{0}.subgraph.{1} contains an unknown record".format(context, kind))
                elif not record.get("evidence"):
                    errors.append("{0}.subgraph.{1} record {2} lacks evidence".format(context, kind, record.get("id")))
        if query.get("execution_status") == "no_results" and (subgraph.get("nodes") or subgraph.get("edges")):
            errors.append("{0} no-results query must have an empty subgraph".format(context))
        if not isinstance(query.get("uncertainties"), list):
            errors.append("{0}.uncertainties must be an array".format(context))
    return len(queries)


def command_validate(args):
    graph = load_json(args.graph)
    errors = []
    warnings = []
    stats = {"checked": 0, "matched": 0}
    if not isinstance(graph, dict):
        raise ToolError("Graph root must be a JSON object")

    for key in ("case_id", "schema_version", "status"):
        if not normalize_text(graph.get(key)):
            errors.append("graph.{0} is required".format(key))
    sources = require_list(graph, "sources", "graph", errors)
    nodes = require_list(graph, "nodes", "graph", errors)
    edges = require_list(graph, "edges", "graph", errors)
    resolutions = require_list(graph, "entity_resolution", "graph", errors)
    conflicts = require_list(graph, "conflicts", "graph", errors)
    uncertainties = require_list(graph, "uncertainties", "graph", errors)
    changes = require_list(graph, "change_records", "graph", errors)
    if len(sources) >= 2 and not resolutions:
        errors.append("entity_resolution must record cross-paper merge, rejection, or uncertainty decisions")
    if len(sources) >= 2 and not changes:
        errors.append("change_records must document the incremental update across papers")

    source_ids = set()
    doi_map = {}
    hash_map = {}
    for index, source in enumerate(sources):
        context = "sources[{0}]".format(index)
        if not isinstance(source, dict):
            errors.append("{0} must be an object".format(context))
            continue
        source_id = source.get("source_id")
        if not normalize_text(source_id):
            errors.append("{0}.source_id is required".format(context))
            continue
        if source_id in source_ids:
            errors.append("Duplicate source_id {0}".format(source_id))
        source_ids.add(source_id)
        doi = normalized_doi(source.get("doi"))
        if doi:
            if doi in doi_map:
                errors.append("Sources {0} and {1} share DOI {2}; they are not independent papers".format(doi_map[doi], source_id, doi))
            doi_map[doi] = source_id
        content_hash = normalize_text(source.get("content_hash")).casefold()
        if content_hash:
            if content_hash in hash_map:
                errors.append("Sources {0} and {1} share content_hash; multiple formats are not independent papers".format(hash_map[content_hash], source_id))
            hash_map[content_hash] = source_id
    if len(source_ids) < 2:
        errors.append("At least two independent sources are required")

    paragraph_map = None
    if args.source_index:
        index_payload = load_json(args.source_index)
        paragraphs = index_payload.get("paragraphs", []) if isinstance(index_payload, dict) else []
        paragraph_map = {}
        for paragraph in paragraphs:
            if isinstance(paragraph, dict):
                location = (paragraph.get("source_id"), normalize_text(paragraph.get("paragraph_id")))
                paragraph_map[location] = paragraph
    else:
        warnings.append("No source index supplied; quote substrings were not independently checked")

    def check_evidence_list(owner, context):
        evidence_items = owner.get("evidence")
        if not isinstance(evidence_items, list) or not evidence_items:
            errors.append("{0}.evidence must be a nonempty array".format(context))
            return []
        for evidence_index, evidence in enumerate(evidence_items):
            validate_evidence(
                evidence,
                "{0}.evidence[{1}]".format(context, evidence_index),
                source_ids,
                paragraph_map,
                errors,
                warnings,
                stats,
            )
        return [item.get("source_id") for item in evidence_items if isinstance(item, dict)]

    node_ids = set()
    node_evidence_sources = {}
    represented_sources = set()
    for index, node in enumerate(nodes):
        context = "nodes[{0}]".format(index)
        if not isinstance(node, dict):
            errors.append("{0} must be an object".format(context))
            continue
        node_id = node.get("id")
        if not normalize_text(node_id):
            errors.append("{0}.id is required".format(context))
        elif node_id in node_ids:
            errors.append("Duplicate node ID {0}".format(node_id))
        node_ids.add(node_id)
        for key in ("label", "entity_type", "scope"):
            if not normalize_text(node.get(key)):
                errors.append("{0}.{1} is required".format(context, key))
        if not isinstance(node.get("aliases"), list):
            errors.append("{0}.aliases must be an array".format(context))
        node_evidence_sources[node_id] = set(check_evidence_list(node, context))
        represented_sources.update(node_evidence_sources[node_id])

    edge_ids = set()
    for index, edge in enumerate(edges):
        context = "edges[{0}]".format(index)
        if not isinstance(edge, dict):
            errors.append("{0} must be an object".format(context))
            continue
        edge_id = edge.get("id")
        if not normalize_text(edge_id):
            errors.append("{0}.id is required".format(context))
        elif edge_id in edge_ids:
            errors.append("Duplicate edge ID {0}".format(edge_id))
        edge_ids.add(edge_id)
        if edge.get("subject") not in node_ids:
            errors.append("{0}.subject does not reference a known node".format(context))
        if edge.get("object") not in node_ids:
            errors.append("{0}.object does not reference a known node".format(context))
        for key in ("predicate", "assertion_mode", "evidence_strength"):
            if not normalize_text(edge.get(key)):
                errors.append("{0}.{1} is required".format(context, key))
        if not isinstance(edge.get("context"), dict):
            errors.append("{0}.context must be an object".format(context))
        evidence_sources = set(check_evidence_list(edge, context))
        represented_sources.update(evidence_sources)
        if len(evidence_sources) != 1:
            errors.append("{0} must contain evidence from exactly one paper; split cross-paper assertions".format(context))

    missing_sources = source_ids - represented_sources
    if missing_sources:
        errors.append("Sources without substantive node/edge evidence: {0}".format(", ".join(sorted(missing_sources))))

    candidate_ids = set()
    instance_scopes = {"physical_sample", "model_instance", "dataset_instance", "experimental_condition"}
    for index, candidate in enumerate(resolutions):
        context = "entity_resolution[{0}]".format(index)
        if not isinstance(candidate, dict):
            errors.append("{0} must be an object".format(context))
            continue
        candidate_id = candidate.get("candidate_id")
        if not normalize_text(candidate_id):
            errors.append("{0}.candidate_id is required".format(context))
        elif candidate_id in candidate_ids:
            errors.append("Duplicate candidate_id {0}".format(candidate_id))
        candidate_ids.add(candidate_id)
        left = candidate.get("left")
        right = candidate.get("right")
        if not isinstance(left, dict) or not isinstance(right, dict):
            errors.append("{0}.left and right must be objects".format(context))
            continue
        for side_name, side in (("left", left), ("right", right)):
            if side.get("source_id") not in source_ids:
                errors.append("{0}.{1}.source_id is unknown".format(context, side_name))
            if not normalize_text(side.get("text")):
                errors.append("{0}.{1}.text is required".format(context, side_name))
        decision = candidate.get("decision")
        if decision not in ("merged", "rejected", "uncertain"):
            errors.append("{0}.decision must be merged, rejected, or uncertain".format(context))
        basis = candidate.get("basis")
        if not normalize_text(basis):
            errors.append("{0}.basis is required".format(context))
        if not normalize_text(candidate.get("rationale")):
            errors.append("{0}.rationale is required".format(context))
        check_evidence_list(candidate, context)
        cross_paper = left.get("source_id") != right.get("source_id")
        if decision == "merged":
            if candidate.get("canonical_node_id") not in node_ids:
                errors.append("{0}.canonical_node_id must reference a known node".format(context))
            if cross_paper and candidate.get("canonical_node_id") in node_evidence_sources:
                required_sources = {left.get("source_id"), right.get("source_id")}
                retained_sources = node_evidence_sources[candidate.get("canonical_node_id")]
                if not required_sources.issubset(retained_sources):
                    errors.append("{0}: merged canonical node must retain evidence from both papers".format(context))
            if cross_paper and basis == "normalized_name_only":
                errors.append("{0}: normalized name alone cannot justify a cross-paper merge".format(context))
            if cross_paper and candidate.get("object_scope") in instance_scopes and basis != "explicit_same_instance":
                errors.append("{0}: instance/condition merge requires explicit_same_instance evidence".format(context))

    conflict_ids = set()
    for index, conflict in enumerate(conflicts):
        context = "conflicts[{0}]".format(index)
        if not isinstance(conflict, dict):
            errors.append("{0} must be an object".format(context))
            continue
        conflict_id = conflict.get("conflict_id")
        if conflict_id in conflict_ids:
            errors.append("Duplicate conflict_id {0}".format(conflict_id))
        conflict_ids.add(conflict_id)
        related = conflict.get("edge_ids")
        if not isinstance(related, list) or len(related) < 2:
            errors.append("{0}.edge_ids must contain at least two assertions".format(context))
        elif any(edge_id not in edge_ids for edge_id in related):
            errors.append("{0} references an unknown edge".format(context))
        if not normalize_text(conflict.get("description")) or not normalize_text(conflict.get("resolution")):
            errors.append("{0}.description and resolution are required".format(context))

    uncertainty_ids = set()
    for index, uncertainty in enumerate(uncertainties):
        context = "uncertainties[{0}]".format(index)
        if not isinstance(uncertainty, dict):
            errors.append("{0} must be an object".format(context))
            continue
        uncertainty_id = uncertainty.get("uncertainty_id")
        if uncertainty_id in uncertainty_ids:
            errors.append("Duplicate uncertainty_id {0}".format(uncertainty_id))
        uncertainty_ids.add(uncertainty_id)
        for key in ("kind", "description"):
            if not normalize_text(uncertainty.get(key)):
                errors.append("{0}.{1} is required".format(context, key))
        for key, valid_ids in (("affected_node_ids", node_ids), ("affected_edge_ids", edge_ids)):
            affected = uncertainty.get(key)
            if not isinstance(affected, list):
                errors.append("{0}.{1} must be an array".format(context, key))
            elif any(item not in valid_ids for item in affected):
                errors.append("{0}.{1} references an unknown ID".format(context, key))

    change_ids = set()
    for index, change in enumerate(changes):
        context = "change_records[{0}]".format(index)
        if not isinstance(change, dict):
            errors.append("{0} must be an object".format(context))
            continue
        change_id = change.get("change_id")
        if change_id in change_ids:
            errors.append("Duplicate change_id {0}".format(change_id))
        change_ids.add(change_id)
        if not normalize_text(change.get("action")) or not normalize_text(change.get("reason")):
            errors.append("{0}.action and reason are required".format(context))
        targets = change.get("target_ids")
        if not isinstance(targets, list):
            errors.append("{0}.target_ids must be an array".format(context))
        if change.get("source_id") is not None and change.get("source_id") not in source_ids:
            errors.append("{0}.source_id is unknown".format(context))

    query_count = 0
    if args.queries:
        query_count = validate_queries(load_json(args.queries), node_ids, edge_ids, errors)
    else:
        warnings.append("No queries file supplied; execution count was not checked")

    payload = {
        "case_id": graph.get("case_id"),
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "source_count": len(source_ids),
            "represented_source_count": len(source_ids - missing_sources),
            "node_count": len(nodes),
            "edge_count": len(edges),
            "entity_resolution_count": len(resolutions),
            "conflict_count": len(conflicts),
            "uncertainty_count": len(uncertainties),
            "change_record_count": len(changes),
            "query_count": query_count,
        },
        "quote_check": {
            "performed": paragraph_map is not None,
            "checked": stats["checked"],
            "matched": stats["matched"],
        },
    }
    write_json(args.output, payload)
    print(json.dumps({"output": str(args.output), "valid": payload["valid"], "error_count": len(errors), "warning_count": len(warnings)}, ensure_ascii=False))
    return 0 if not errors else 1


def unique_by_id(records):
    found = {}
    for record in records:
        found[record["id"]] = record
    return list(found.values())


def relevant_uncertainties(graph, node_records, edge_records):
    nodes = {record["id"] for record in node_records}
    edges = {record["id"] for record in edge_records}
    relevant = []
    for item in graph.get("uncertainties", []):
        affected_nodes = set(item.get("affected_node_ids", []))
        affected_edges = set(item.get("affected_edge_ids", []))
        if (not affected_nodes and not affected_edges) or affected_nodes & nodes or affected_edges & edges:
            relevant.append(item)
    return relevant


def execute_query(graph, specification):
    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])
    node_map = {node["id"]: node for node in nodes}
    query_type = specification.get("type")
    parameters = specification.get("parameters", {})
    if not isinstance(parameters, dict):
        raise ToolError("parameters must be an object")
    result_nodes = []
    result_edges = []
    extra_uncertainties = []

    if query_type == "find":
        needle = normalize_text(parameters.get("text")).casefold()
        if not needle:
            raise ToolError("find requires nonempty parameters.text")
        entity_type = parameters.get("entity_type")
        for node in nodes:
            names = [node.get("label", "")] + node.get("aliases", [])
            if any(needle in normalize_text(name).casefold() for name in names):
                if entity_type is None or node.get("entity_type") == entity_type:
                    result_nodes.append(node)
    elif query_type == "neighbors":
        node_id = parameters.get("node_id")
        if node_id not in node_map:
            raise ToolError("neighbors node_id does not exist: {0}".format(node_id))
        direction = parameters.get("direction", "both")
        if direction not in ("in", "out", "both"):
            raise ToolError("neighbors direction must be in, out, or both")
        predicate = parameters.get("predicate")
        for edge in edges:
            direction_match = (
                (direction in ("out", "both") and edge.get("subject") == node_id)
                or (direction in ("in", "both") and edge.get("object") == node_id)
            )
            if direction_match and (predicate is None or edge.get("predicate") == predicate):
                result_edges.append(edge)
        endpoint_ids = {node_id}
        for edge in result_edges:
            endpoint_ids.update((edge["subject"], edge["object"]))
        result_nodes = [node for node in nodes if node["id"] in endpoint_ids]
    elif query_type == "paths":
        start = parameters.get("start_node_id")
        target = parameters.get("end_node_id")
        if start not in node_map or target not in node_map:
            raise ToolError("paths start_node_id and end_node_id must exist")
        max_depth = parameters.get("max_depth", 4)
        max_paths = parameters.get("max_paths", 20)
        directed = parameters.get("directed", True)
        if not isinstance(max_depth, int) or isinstance(max_depth, bool) or max_depth < 0 or max_depth > 10:
            raise ToolError("paths max_depth must be an integer from 0 to 10")
        if not isinstance(max_paths, int) or isinstance(max_paths, bool) or max_paths < 1 or max_paths > 100:
            raise ToolError("paths max_paths must be an integer from 1 to 100")
        queue = deque([(start, [start], [])])
        paths = []
        while queue and len(paths) < max_paths:
            current, path_nodes, path_edges = queue.popleft()
            if current == target:
                paths.append((path_nodes, path_edges))
                continue
            if len(path_edges) >= max_depth:
                continue
            for edge in edges:
                next_nodes = []
                if edge["subject"] == current:
                    next_nodes.append(edge["object"])
                if not directed and edge["object"] == current:
                    next_nodes.append(edge["subject"])
                for next_node in next_nodes:
                    if next_node not in path_nodes:
                        queue.append((next_node, path_nodes + [next_node], path_edges + [edge["id"]]))
        path_node_ids = {item for path, _ in paths for item in path}
        path_edge_ids = {item for _, path in paths for item in path}
        result_nodes = [node for node in nodes if node["id"] in path_node_ids]
        result_edges = [edge for edge in edges if edge["id"] in path_edge_ids]
    elif query_type == "filter_edges":
        allowed = {"subject", "object", "predicate", "source_id", "assertion_mode"}
        if not any(key in parameters for key in allowed):
            raise ToolError("filter_edges requires at least one supported filter")
        unknown = set(parameters) - allowed
        if unknown:
            raise ToolError("filter_edges has unsupported parameters: {0}".format(", ".join(sorted(unknown))))
        for edge in edges:
            if any(key in parameters and edge.get(key) != parameters[key] for key in ("subject", "object", "predicate", "assertion_mode")):
                continue
            if "source_id" in parameters:
                evidence_sources = {item.get("source_id") for item in edge.get("evidence", [])}
                if parameters["source_id"] not in evidence_sources:
                    continue
            result_edges.append(edge)
        endpoint_ids = {endpoint for edge in result_edges for endpoint in (edge["subject"], edge["object"])}
        result_nodes = [node for node in nodes if node["id"] in endpoint_ids]
    elif query_type == "evidence":
        requested_nodes = parameters.get("node_ids", [])
        requested_edges = parameters.get("edge_ids", [])
        if not isinstance(requested_nodes, list) or not isinstance(requested_edges, list) or not (requested_nodes or requested_edges):
            raise ToolError("evidence requires node_ids and/or edge_ids arrays")
        edge_map = {edge["id"]: edge for edge in edges}
        for node_id in requested_nodes:
            if node_id in node_map:
                result_nodes.append(node_map[node_id])
            else:
                extra_uncertainties.append({"kind": "query_no_match", "description": "Node not found: {0}".format(node_id)})
        for edge_id in requested_edges:
            if edge_id in edge_map:
                result_edges.append(edge_map[edge_id])
                result_nodes.extend((node_map[edge_map[edge_id]["subject"]], node_map[edge_map[edge_id]["object"]]))
            else:
                extra_uncertainties.append({"kind": "query_no_match", "description": "Edge not found: {0}".format(edge_id)})
    else:
        raise ToolError("Unsupported query type: {0!r}".format(query_type))

    result_nodes = unique_by_id(result_nodes)
    result_edges = unique_by_id(result_edges)
    status = "success" if result_nodes or result_edges else "no_results"
    if query_type in ("neighbors", "filter_edges", "paths") and not result_edges and not (query_type == "paths" and parameters.get("start_node_id") == parameters.get("end_node_id")):
        status = "no_results"
    uncertainties = relevant_uncertainties(graph, result_nodes, result_edges) + extra_uncertainties
    if status == "no_results":
        result_nodes = []
        result_edges = []
        uncertainties.append({
            "kind": "query_no_results",
            "description": "No matching graph assertion was found. This is not evidence that the papers explicitly negated the proposition.",
        })
    return status, result_nodes, result_edges, uncertainties


def command_query(args):
    graph = load_json(args.graph)
    specification = load_json(args.spec)
    queries = specification.get("queries") if isinstance(specification, dict) else specification
    if not isinstance(queries, list):
        raise ToolError("Query spec must be an array or an object containing a queries array")
    results = []
    error_count = 0
    for index, item in enumerate(queries):
        if not isinstance(item, dict):
            item = {"query_id": "q_{0:04d}".format(index + 1), "type": None, "parameters": {}, "_error": "Query specification must be an object"}
        query_id = item.get("query_id") or "q_{0:04d}".format(index + 1)
        result = {
            "query_id": query_id,
            "question": item.get("question", ""),
            "query_type": item.get("type"),
            "parameters": item.get("parameters", {}),
            "engine": "kg_tool.py",
        }
        try:
            if "_error" in item:
                raise ToolError(item["_error"])
            status, nodes, edges, uncertainties = execute_query(graph, item)
            result.update({
                "execution_status": status,
                "matched_node_ids": [node["id"] for node in nodes],
                "matched_edge_ids": [edge["id"] for edge in edges],
                "subgraph": {"nodes": nodes, "edges": edges},
                "uncertainties": uncertainties,
            })
        except (ToolError, KeyError, TypeError) as exc:
            error_count += 1
            result.update({
                "execution_status": "error",
                "matched_node_ids": [],
                "matched_edge_ids": [],
                "subgraph": {"nodes": [], "edges": []},
                "uncertainties": [{"kind": "query_error", "description": str(exc)}],
            })
        results.append(result)
    payload = {"case_id": graph.get("case_id") if isinstance(graph, dict) else None, "queries": results}
    write_json(args.output, payload)
    print(json.dumps({"output": str(args.output), "query_count": len(results), "error_count": error_count}, ensure_ascii=False))
    return 1 if error_count else 0


def graphml_document(graph):
    namespace = "http://graphml.graphdrawing.org/xmlns"
    ET.register_namespace("", namespace)
    root = ET.Element("{{{0}}}graphml".format(namespace))
    definitions = [
        ("g_schema_version", "graph", "schema_version"), ("g_case_id", "graph", "case_id"),
        ("g_status", "graph", "status"), ("g_sources", "graph", "sources"),
        ("g_entity_resolution", "graph", "entity_resolution"), ("g_conflicts", "graph", "conflicts"),
        ("g_uncertainties", "graph", "uncertainties"), ("g_change_records", "graph", "change_records"),
        ("g_graph_json", "graph", "complete_graph_json"),
        ("n_label", "node", "label"), ("n_type", "node", "entity_type"),
        ("n_scope", "node", "scope"), ("n_aliases", "node", "aliases"),
        ("n_description", "node", "description"), ("n_evidence", "node", "evidence"),
        ("e_predicate", "edge", "predicate"), ("e_assertion", "edge", "assertion_mode"),
        ("e_strength", "edge", "evidence_strength"), ("e_source", "edge", "source_id"),
        ("e_paragraph", "edge", "paragraph_id"), ("e_context", "edge", "context"),
        ("e_evidence", "edge", "evidence"),
    ]
    for key_id, domain, name in definitions:
        ET.SubElement(root, "{{{0}}}key".format(namespace), {"id": key_id, "for": domain, "attr.name": name, "attr.type": "string"})
    graph_element = ET.SubElement(root, "{{{0}}}graph".format(namespace), {"id": normalize_text(graph.get("case_id")) or "evidence_graph", "edgedefault": "directed"})

    def data(parent, key, value):
        element = ET.SubElement(parent, "{{{0}}}data".format(namespace), {"key": key})
        element.text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)

    data(graph_element, "g_schema_version", normalize_text(graph.get("schema_version")))
    data(graph_element, "g_case_id", normalize_text(graph.get("case_id")))
    data(graph_element, "g_status", normalize_text(graph.get("status")))
    data(graph_element, "g_sources", graph.get("sources", []))
    data(graph_element, "g_entity_resolution", graph.get("entity_resolution", []))
    data(graph_element, "g_conflicts", graph.get("conflicts", []))
    data(graph_element, "g_uncertainties", graph.get("uncertainties", []))
    data(graph_element, "g_change_records", graph.get("change_records", []))
    data(graph_element, "g_graph_json", graph)

    for node in graph.get("nodes", []):
        element = ET.SubElement(graph_element, "{{{0}}}node".format(namespace), {"id": str(node["id"])})
        data(element, "n_label", normalize_text(node.get("label")))
        data(element, "n_type", normalize_text(node.get("entity_type")))
        data(element, "n_scope", normalize_text(node.get("scope")))
        data(element, "n_aliases", node.get("aliases", []))
        data(element, "n_description", normalize_text(node.get("description")))
        data(element, "n_evidence", node.get("evidence", []))
    for edge in graph.get("edges", []):
        element = ET.SubElement(graph_element, "{{{0}}}edge".format(namespace), {
            "id": str(edge["id"]), "source": str(edge["subject"]), "target": str(edge["object"]),
        })
        data(element, "e_predicate", normalize_text(edge.get("predicate")))
        data(element, "e_assertion", normalize_text(edge.get("assertion_mode")))
        data(element, "e_strength", normalize_text(edge.get("evidence_strength")))
        evidence = edge.get("evidence", [])
        data(element, "e_source", normalize_text(evidence[0].get("source_id")) if evidence else "")
        data(element, "e_paragraph", normalize_text(evidence[0].get("paragraph_id")) if evidence else "")
        data(element, "e_context", edge.get("context", {}))
        data(element, "e_evidence", evidence)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def write_graphml(path, graph):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(graphml_document(graph))


def render_graph(graph, svg_path, png_path):
    if not graph.get("nodes"):
        raise ToolError("Cannot render a graph with no nodes")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import FancyArrowPatch
    except ImportError as exc:
        raise ToolError("Matplotlib is required only for SVG/PNG preview: {0}".format(exc))

    nodes = graph["nodes"]
    edges = graph.get("edges", [])
    count = len(nodes)
    radius = max(3.0, min(9.0, count * 0.32))
    positions = {}
    for index, node in enumerate(nodes):
        angle = 2.0 * math.pi * index / count + math.pi / 2.0
        positions[node["id"]] = (radius * math.cos(angle), radius * math.sin(angle))
    figure_size = max(11.0, min(20.0, 9.0 + count * 0.22))
    figure, axis = plt.subplots(figsize=(figure_size, figure_size * 0.78))
    axis.set_aspect("equal")
    axis.axis("off")

    palette = ["#4C78A8", "#F58518", "#54A24B", "#E45756", "#72B7B2", "#B279A2", "#FF9DA6", "#9D755D"]
    types = []
    for node in nodes:
        if node.get("entity_type") not in types:
            types.append(node.get("entity_type"))
    colors = {entity_type: palette[int(hashlib.sha256(str(entity_type).encode("utf-8")).hexdigest(), 16) % len(palette)] for entity_type in types}

    edge_groups = {}
    for edge in edges:
        edge_groups.setdefault((edge["subject"], edge["object"]), []).append(edge)
    curvature = {}
    for group in edge_groups.values():
        for index, edge in enumerate(group):
            curvature[edge["id"]] = 0.08 if len(group) == 1 else (index - (len(group) - 1) / 2.0) * 0.18

    label_positions = []
    omitted_edge_labels = 0
    for edge in edges:
        start = positions[edge["subject"]]
        end = positions[edge["object"]]
        if start == end:
            omitted_edge_labels += 1
            continue
        rad = curvature[edge["id"]]
        arrow = FancyArrowPatch(start, end, arrowstyle="-|>", mutation_scale=11, linewidth=0.9, color="#667085", alpha=0.55, connectionstyle="arc3,rad={0}".format(rad), shrinkA=16, shrinkB=16)
        axis.add_patch(arrow)
        if len(edges) <= 35:
            delta_x = end[0] - start[0]
            delta_y = end[1] - start[1]
            control = ((start[0] + end[0]) / 2.0 - rad * delta_y, (start[1] + end[1]) / 2.0 + rad * delta_x)
            label_position = None
            for fraction in (0.5, 0.34, 0.66, 0.22, 0.78):
                inverse = 1.0 - fraction
                candidate = (
                    inverse * inverse * start[0] + 2.0 * inverse * fraction * control[0] + fraction * fraction * end[0],
                    inverse * inverse * start[1] + 2.0 * inverse * fraction * control[1] + fraction * fraction * end[1],
                )
                if all(math.hypot(candidate[0] - item[0], candidate[1] - item[1]) > 0.42 for item in label_positions):
                    label_position = candidate
                    break
            if label_position is None:
                omitted_edge_labels += 1
            else:
                label_positions.append(label_position)
                axis.text(label_position[0], label_position[1], str(edge.get("predicate", "")), fontsize=6, color="#475467", ha="center", va="center", bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.78, "pad": 0.6})
    for node in nodes:
        x_value, y_value = positions[node["id"]]
        axis.scatter([x_value], [y_value], s=520, c=[colors[node.get("entity_type")]], edgecolors="white", linewidths=1.2, zorder=3)
        label = textwrap.fill(normalize_text(node.get("label")), width=18)
        axis.text(x_value, y_value - 0.43, label, fontsize=8, ha="center", va="top", color="#101828", zorder=4, clip_on=False, bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.82, "pad": 0.8})
    limit = radius + 2.0
    axis.set_xlim(-limit, limit)
    axis.set_ylim(-limit, limit)
    axis.set_title("Evidence graph: {0}".format(graph.get("case_id", "unknown")), fontsize=14, pad=14)
    summary = "{0} nodes · {1} directed assertions · {2} sources".format(len(nodes), len(edges), len(graph.get("sources", [])))
    if omitted_edge_labels:
        summary += " · {0} edge labels omitted for legibility".format(omitted_edge_labels)
    axis.text(0.0, -0.035, summary, transform=axis.transAxes, ha="center", fontsize=9, color="#475467")
    figure.tight_layout()
    if svg_path:
        target = Path(svg_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(str(target), format="svg", bbox_inches="tight")
    if png_path:
        target = Path(png_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(str(target), format="png", dpi=180, bbox_inches="tight")
    plt.close(figure)


def command_export(args):
    if args.graphml:
        write_graphml(args.graphml, load_json(args.graph))
    if args.svg or args.png:
        render_graph(load_json(args.graph), args.svg, args.png)
    print(json.dumps({"graphml": args.graphml, "svg": args.svg, "png": args.png}, ensure_ascii=False))
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    index_parser = subparsers.add_parser("index", help="Build a source-specific JATS paragraph index")
    index_parser.add_argument("--source", action="append", required=True, help="SOURCE_ID=MATERIAL_JSON_OR_XML; repeat per independent paper")
    index_parser.add_argument("--output", required=True)
    index_parser.set_defaults(function=command_index)

    validate_parser = subparsers.add_parser("validate", help="Validate graph structure, evidence, merges, and executed queries")
    validate_parser.add_argument("--graph", required=True)
    validate_parser.add_argument("--source-index")
    validate_parser.add_argument("--queries")
    validate_parser.add_argument("--output", required=True)
    validate_parser.set_defaults(function=command_validate)

    query_parser = subparsers.add_parser("query", help="Actually execute find/neighbors/paths/filter/evidence queries")
    query_parser.add_argument("--graph", required=True)
    query_parser.add_argument("--spec", required=True)
    query_parser.add_argument("--output", required=True)
    query_parser.set_defaults(function=command_query)

    export_parser = subparsers.add_parser("export", help="Export GraphML and optional real SVG/PNG previews")
    export_parser.add_argument("--graph", required=True)
    export_parser.add_argument("--graphml")
    export_parser.add_argument("--svg")
    export_parser.add_argument("--png")
    export_parser.set_defaults(function=command_export)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "export" and not (args.graphml or args.svg or args.png):
        parser.error("export requires at least one output path")
    try:
        return args.function(args)
    except (ToolError, OSError) as exc:
        print("error: {0}".format(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
