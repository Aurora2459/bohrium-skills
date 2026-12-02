#!/usr/bin/env python3
"""citation-ledger: evidence-preserving manuscript and bibliography workflow.

Agent semantics live in an explicit JSON plan. This program performs the
mechanical operations and refuses unsupported/ambiguous edits instead of
inventing certainty. It uses only the Python standard library.
"""
from __future__ import annotations

import argparse
import copy
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ledger_docx import DocxDocument
from ledger_formats import (DOI_RE, author_list, clean_tex, decode_text, format_reference,
                            normalise_doi, normalise_text, read_library, split_authors,
                            write_bib, write_endnote, write_ris)

VERSION = "1.0.0"
SENTINEL_RE = re.compile(r"\ue000([CN]\d{4})\ue001")
HEADING_RE = re.compile(r"^\s{0,3}(?:#{1,6}\s+|<h[1-6][^>]*>)(.*?)(?:</h[1-6]>)?\s*$", re.I)
REF_HEADING_RE = re.compile(r"^\s{0,3}(?:#{1,6}\s+|<h[1-6][^>]*>)?\s*"
                            r"(?:references?|bibliography|参考文献|引用文献|参考资料)"
                            r"\s*(?:</h[1-6]>)?\s*#*\s*$", re.I)
REF_ENTRY_RE = re.compile(r"^\s*(?:\[(\d+)\]|(\d+)[.)])\s+(.+?)\s*$")


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def dump_json(path: str | Path, value: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                      encoding="utf-8")


def load_json(path: str | Path, default: Any = None) -> Any:
    source = Path(path)
    if not source.exists():
        return default
    return json.loads(source.read_text(encoding="utf-8-sig"))


def declared_output_names(contract: Any) -> set[str]:
    if not isinstance(contract, dict):
        return set()
    names = set()
    declared = False
    if isinstance(contract.get("fields"), dict):
        names.update(contract["fields"].keys())
        declared = True
    if isinstance(contract.get("required"), list):
        names.update(name for name in contract["required"] if isinstance(name, str))
        declared = True
    if not declared:
        names.update(contract.keys())
    return names


def read_text(path: str | Path) -> str:
    return decode_text(Path(path))[0]


def file_source(path: str | Path, role: str) -> dict:
    source = Path(path).resolve()
    return {"source_id": "IN_" + sha256_file(source)[:12], "role": role,
            "path": str(source), "sha256": sha256_file(source), "bytes": source.stat().st_size}


def whitespace_normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def title_similarity(a: str, b: str) -> float:
    left, right = normalise_text(a), normalise_text(b)
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    return difflib.SequenceMatcher(None, left, right, autojunk=False).ratio()


def first_author(record: dict) -> str:
    authors = split_authors(record.get("fields", {}).get("author", ""))
    return normalise_text(authors[0]) if authors else ""


def stable_rid(aliases: list[str]) -> str:
    return "R" + hashlib.sha256("\n".join(sorted(aliases)).encode("utf-8")).hexdigest()[:12]


class Ledger:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.out = Path(args.out).resolve()
        self.work = Path(args.work).resolve() if args.work else self.out.parent / "work"
        self.out.mkdir(parents=True, exist_ok=True)
        self.work.mkdir(parents=True, exist_ok=True)
        self.case = load_json(args.case, {}) if args.case else {}
        if not isinstance(self.case, dict):
            raise ValueError("case.json must contain a JSON object")
        self.task = read_text(args.task) if args.task and Path(args.task).exists() else ""
        self.plan = load_json(args.plan, {}) if args.plan else {}
        if not isinstance(self.plan, dict):
            raise ValueError("plan JSON must contain an object")
        self.case_id = self.case.get("case_id", self.case.get("id"))
        self.sources: list[dict] = []
        self.uncertainty: list[dict] = []
        self.hard_issues: list[dict] = []
        self.change_records: list[dict] = []
        self.merge_log: list[dict] = []
        self.duplicate_candidates: list[dict] = []
        self.verification: list[dict] = []
        self.numeric_candidates: list[dict] = []
        self.satisfied_inserts: list[dict] = []
        self.inspection_generated = False
        self.coverage: dict[str, dict] = {}
        self.run_started = now_utc()

    def issue(self, code: str, detail: str, hard: bool = False, **extra) -> None:
        row = {"code": code, "detail": detail, **extra}
        (self.hard_issues if hard else self.uncertainty).append(row)

    def resolve_input(self, value: str) -> Path:
        path = Path(value)
        if not path.is_absolute():
            bases = [Path(self.args.case).resolve().parent if self.args.case else Path.cwd(),
                     Path(self.args.input_dir).resolve()]
            candidates = [base / path for base in bases]
            path = next((candidate for candidate in candidates if candidate.exists()), candidates[0])
        return path.resolve()

    def discover(self) -> tuple[Path, list[Path]]:
        manuscript = Path(self.args.manuscript).resolve() if self.args.manuscript else None
        libraries = [Path(x).resolve() for x in self.args.library]
        for key in ("manuscript", "manuscript_path", "draft", "draft_path", "document"):
            if manuscript is None and isinstance(self.case.get(key), str):
                manuscript = self.resolve_input(self.case[key])
        if not libraries:
            for key in ("library", "libraries", "bibliography", "bibliography_path", "references"):
                value = self.case.get(key)
                if isinstance(value, str):
                    libraries = [self.resolve_input(value)]
                    break
                if isinstance(value, list) and all(isinstance(x, str) for x in value):
                    libraries = [self.resolve_input(x) for x in value]
                    break
        root = Path(self.args.input_dir).resolve()
        if manuscript is None:
            candidates = []
            for suffix in ("*.md", "*.markdown", "*.txt", "*.html", "*.tex", "*.docx"):
                candidates.extend(root.rglob(suffix))
            candidates = [p for p in candidates if p.name.lower() not in {"task.md", "readme.md"}
                          and not re.search(r"reference|bibliograph|library|endnote|cnki|文献|参考", p.stem, re.I)]
            preferred = [p for p in candidates if re.search(r"manuscript|draft|paper|稿件|正文|manus", p.stem, re.I)]
            if len(preferred) == 1:
                manuscript = preferred[0]
            elif len(candidates) == 1:
                manuscript = candidates[0]
            else:
                raise ValueError("manuscript is ambiguous or absent; pass --manuscript. Candidates: " +
                                 ", ".join(str(p) for p in candidates[:20]))
        if not libraries:
            for pattern in ("*.bib", "*.ris", "*.enw", "*.endnote"):
                libraries.extend(root.rglob(pattern))
            for path in root.rglob("*.txt"):
                if re.search(r"reference|bibliograph|library|endnote|cnki|refworks|文献|参考", path.stem, re.I):
                    libraries.append(path)
            libraries = sorted(set(p.resolve() for p in libraries if p.resolve() != manuscript))
        if not manuscript.exists():
            raise ValueError(f"manuscript does not exist: {manuscript}")
        if not libraries:
            raise ValueError("no bibliography library found; pass --library. A partial result needs the actual source library")
        for path in libraries:
            if not path.exists():
                raise ValueError(f"library does not exist: {path}")
        return manuscript.resolve(), sorted(set(libraries))

    def snapshot(self, manuscript: Path, libraries: list[Path]) -> None:
        snapshot = self.out / "input_snapshot"
        snapshot.mkdir(exist_ok=True)
        for role, paths in (("manuscript", [manuscript]), ("library", libraries)):
            for path in paths:
                self.sources.append(file_source(path, role))
                target = snapshot / path.name
                if target.exists() and sha256_file(target) != sha256_file(path):
                    target = snapshot / (path.stem + "_" + sha256_file(path)[:8] + path.suffix)
                if not target.exists():
                    shutil.copy2(path, target)
        if self.args.case and Path(self.args.case).exists():
            self.sources.append(file_source(self.args.case, "case_contract"))
        if self.args.task and Path(self.args.task).exists():
            self.sources.append(file_source(self.args.task, "task"))
        for value in self.plan.get("external_sources", []):
            self.register_external_source(value)

    def register_external_source(self, value: dict) -> None:
        required = {"source_id", "text_file", "quote"}
        if not isinstance(value, dict) or not required.issubset(value):
            self.issue("invalid_external_source", "external source requires source_id, text_file and quote", True)
            return
        path = self.resolve_input(value["text_file"])
        try:
            content = whitespace_normalise(read_text(path))
            quote = whitespace_normalise(value["quote"])
            if not quote or quote not in content:
                raise ValueError("quote is absent after whitespace normalisation")
        except (OSError, ValueError) as exc:
            self.issue("invalid_external_source", str(exc), True, source_id=value.get("source_id"))
            return
        row = dict(value)
        row.update({"role": "external_evidence", "text_file": str(path),
                    "text_file_sha256": sha256_file(path),
                    "registered_at": now_utc()})
        self.sources.append(row)

    def load_records(self, libraries: list[Path]) -> list[dict]:
        records, formats = [], []
        for path in libraries:
            try:
                rows, metadata = read_library(path)
                records.extend(rows)
                formats.append(metadata)
            except (OSError, ValueError) as exc:
                self.issue("library_parse_failed", str(exc), True, path=str(path))
        if not records:
            raise ValueError("no usable bibliographic records parsed")
        seen = {}
        for record in records:
            uid = record["uid"]
            if uid in seen:
                raise ValueError(f"duplicate internal record UID: {uid}")
            seen[uid] = True
        self.library_formats = formats
        return records

    def crossref_one(self, record: dict, index: int, by_title: bool = False) -> dict:
        source_id = f"Q{index:04d}"
        fields = record["fields"]
        doi = normalise_doi(fields.get("doi"))
        if not by_title and not doi:
            return {"uid": record["uid"], "source_id": source_id, "status": "no_identifier",
                    "detail": "no DOI; title querying was not requested"}
        if by_title:
            query = fields.get("title", "")
            params = urllib.parse.urlencode({"query.bibliographic": query, "rows": 3})
            url = "https://api.crossref.org/works?" + params
        else:
            url = "https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="")
        row = {"uid": record["uid"], "source_id": source_id, "query_url": url,
               "query_kind": "title" if by_title else "doi", "accessed_at": now_utc(),
               "queried_identifier": fields.get("title", "") if by_title else doi}
        request = urllib.request.Request(url, headers={
            "User-Agent": "citation-ledger/1.0 (metadata verification; no fabricated responses)",
            "Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.args.timeout) as response:
                raw = response.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise ValueError("Crossref response exceeded 2 MB safety limit")
                row["http_status"] = response.status
                payload = json.loads(raw.decode("utf-8"))
            evidence_dir = self.work / "verification_responses"
            evidence_dir.mkdir(parents=True, exist_ok=True)
            evidence_path = evidence_dir / (source_id + ".json")
            dump_json(evidence_path, payload)
            row["evidence_file"] = str(evidence_path)
            row["evidence_sha256"] = sha256_file(evidence_path)
            message = payload.get("message", {})
            items = message.get("items", []) if by_title else [message]
            candidates = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                title = " ".join(item.get("title", []))
                similarity = title_similarity(fields.get("title", ""), title)
                issued = item.get("issued", {}).get("date-parts", [[None]])
                year = str(issued[0][0]) if issued and issued[0] and issued[0][0] else ""
                remote_authors = []
                for author in item.get("author", []):
                    name = author.get("name") or " ".join(x for x in (author.get("given", ""), author.get("family", "")) if x)
                    if name:
                        remote_authors.append(name)
                candidates.append({"doi": normalise_doi(item.get("DOI")), "title": title,
                                   "title_similarity": round(similarity, 6), "year": year,
                                   "author": " and ".join(remote_authors),
                                   "container": " ".join(item.get("container-title", [])),
                                   "volume": item.get("volume", ""), "number": item.get("issue", ""),
                                   "pages": item.get("page", item.get("article-number", "")),
                                   "publisher": item.get("publisher", "")})
            row["returned_records"] = candidates
            if not candidates:
                row["status"] = "no_result"
            elif by_title:
                compatible = [x for x in candidates if x["title_similarity"] >= 0.92 and
                              (not fields.get("year") or not x["year"] or fields["year"] == x["year"])]
                row["status"] = "candidate_match" if compatible else "no_compatible_match"
            else:
                match = next((x for x in candidates if x["doi"] == doi), None)
                if match is None:
                    row["status"] = "identifier_mismatch"
                elif fields.get("title") and match["title_similarity"] < 0.80:
                    row["status"] = "metadata_mismatch"
                else:
                    row["status"] = "verified"
                    row["matched_metadata"] = match
                    mismatches = {}
                    for local_name, remote_name in (("year", "year"), ("journal", "container"),
                                                    ("volume", "volume"), ("number", "number"),
                                                    ("pages", "pages")):
                        local = whitespace_normalise(str(fields.get(local_name, "")))
                        remote = whitespace_normalise(str(match.get(remote_name, "")))
                        if local and remote and normalise_text(local) != normalise_text(remote):
                            online_print_year_difference = (local_name == "year" and local.isdigit() and remote.isdigit()
                                                                 and abs(int(local) - int(remote)) <= 1)
                            if online_print_year_difference:
                                continue
                            mismatches[local_name] = {"input": local, "crossref": remote}
                    if mismatches:
                        row["status"] = "metadata_mismatch"
                        row["mismatches"] = mismatches
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError,
                ValueError, json.JSONDecodeError) as exc:
            row["status"] = "query_failed"
            row["error_type"] = type(exc).__name__
            row["error"] = str(exc)[:500]
        return row

    def verify(self, records: list[dict]) -> None:
        jobs = []
        if self.args.online:
            for record in records:
                has_doi = bool(normalise_doi(record["fields"].get("doi")))
                if has_doi:
                    jobs.append((record, False))
                elif self.args.verify_titles:
                    jobs.append((record, True))
                else:
                    self.verification.append({"uid": record["uid"], "source_id": None,
                                              "status": "no_identifier", "query_kind": "none",
                                              "detail": "no DOI; title querying was not requested"})
        if jobs:
            indexed = [(record, index, by_title)
                       for index, (record, by_title) in enumerate(jobs, 1)]
            with ThreadPoolExecutor(max_workers=min(6, len(indexed))) as pool:
                futures = [pool.submit(self.crossref_one, record, index, by_title)
                           for record, index, by_title in indexed]
                self.verification.extend(future.result() for future in as_completed(futures))
        self.verification.sort(key=lambda x: (x["uid"], x.get("source_id") or ""))
        accepted_title_matches = set(self.plan.get("accepted_title_verification_source_ids", []))
        for row in self.verification:
            if row["status"] == "candidate_match":
                compatible = [item for item in row.get("returned_records", []) if item.get("title_similarity", 0) >= 0.92]
                selected_doi = self.plan.get("title_verification_doi", {}).get(row["source_id"], "")
                selected = next((item for item in compatible if item.get("doi") == normalise_doi(selected_doi)), None)
                if selected is None and len(compatible) == 1:
                    selected = compatible[0]
                if row["source_id"] in accepted_title_matches and selected is not None:
                    row["identity_confirmed_by_agent"] = True
                    row["selected_candidate"] = selected
                else:
                    detail = "title query returned a candidate, not a confirmed identity"
                    if row["source_id"] in accepted_title_matches and len(compatible) > 1:
                        detail += "; set title_verification_doi for this source_id"
                    self.issue("title_candidate_requires_confirmation", detail, False,
                               uid=row["uid"], source_id=row["source_id"])
            if row.get("query_url"):
                self.sources.append({"source_id": row["source_id"], "role": "metadata_query",
                                     "url": row["query_url"], "accessed_at": row["accessed_at"],
                                     "status": row["status"], "http_status": row.get("http_status"),
                                     "evidence_file": row.get("evidence_file"),
                                     "evidence_sha256": row.get("evidence_sha256")})
            if row["status"] in {"query_failed", "no_result", "no_compatible_match", "no_identifier"}:
                self.issue("metadata_not_verified", f"{row['uid']}: {row['status']}", False,
                           uid=row["uid"], source_id=row["source_id"])
            elif row["status"] in {"metadata_mismatch", "identifier_mismatch"}:
                self.issue(row["status"], f"{row['uid']}: source metadata does not match input", True,
                           uid=row["uid"], source_id=row["source_id"],
                           mismatches=row.get("mismatches", row.get("returned_records")))
        self.apply_metadata_updates(records)

    def apply_metadata_updates(self, records: list[dict]) -> None:
        by_uid = {record["uid"]: record for record in records}
        evidence_ids = {source.get("source_id") for source in self.sources
                        if source.get("role") in {"external_evidence", "metadata_query"}}
        good_query_ids = {row["source_id"] for row in self.verification
                          if row["status"] == "verified" or row.get("identity_confirmed_by_agent")}
        for update in self.plan.get("metadata_updates", []):
            uid = update.get("uid")
            if uid not in by_uid:
                self.issue("metadata_update_rejected", f"unknown uid {uid}", True)
                continue
            fields = update.get("fields", {})
            evidence = update.get("evidence_ids", [])
            if not isinstance(fields, dict) or not fields or not evidence or not update.get("reason"):
                self.issue("metadata_update_rejected", f"{uid}: fields, evidence_ids and reason are required", True)
                continue
            if any(event not in evidence_ids for event in evidence):
                self.issue("metadata_update_rejected", f"{uid}: evidence ID was not registered", True)
                continue
            if not any(event in good_query_ids or next((s for s in self.sources if s.get("source_id") == event
                                                       and s.get("role") == "external_evidence"), None)
                       for event in evidence):
                self.issue("metadata_update_rejected", f"{uid}: no successful/source-text evidence supports update", True)
                continue
            invalid_names = [name for name in fields if not re.match(r"^[a-z][a-z0-9_]*$", name)]
            empty_names = [name for name, value in fields.items() if not str(value).strip()]
            if invalid_names or empty_names:
                self.issue("metadata_update_rejected", f"{uid}: invalid field names or empty values; no fields changed", True,
                           invalid_names=invalid_names, empty_fields=empty_names)
                continue
            has_text_evidence = any(next((s for s in self.sources if s.get("source_id") == event
                                          and s.get("role") == "external_evidence"), None) for event in evidence)
            if not has_text_evidence:
                unsupported = []
                for name, proposed in fields.items():
                    remote_name = {"title": "title", "author": "author", "year": "year", "journal": "container",
                                   "volume": "volume", "number": "number", "pages": "pages",
                                   "articlenumber": "pages", "publisher": "publisher", "doi": "doi"}.get(name)
                    supported = False
                    if remote_name:
                        for query in self.verification:
                            if query["source_id"] not in evidence or query["uid"] != uid or query["source_id"] not in good_query_ids:
                                continue
                            candidates = [query["selected_candidate"]] if query.get("selected_candidate") else (
                                [query["matched_metadata"]] if query.get("matched_metadata") else [])
                            for candidate in candidates:
                                remote = str(candidate.get(remote_name, ""))
                                if not remote:
                                    continue
                                if name == "doi" and normalise_doi(remote) == normalise_doi(str(proposed)):
                                    supported = True
                                elif name == "title" and title_similarity(remote, str(proposed)) >= 0.95:
                                    supported = True
                                elif name != "title" and normalise_text(remote) == normalise_text(str(proposed)):
                                    supported = True
                    if not supported:
                        unsupported.append(name)
                if unsupported:
                    self.issue("metadata_update_rejected", f"{uid}: registry response does not contain/match proposed field values; no fields changed",
                               True, unsupported_fields=unsupported)
                    continue
            before = {name: by_uid[uid]["fields"].get(name) for name in fields}
            applied = {}
            for name, value in fields.items():
                applied[name] = normalise_doi(value) if name == "doi" else str(value)
                by_uid[uid]["fields"][name] = applied[name]
            self.change_records.append({"change_id": "CH" + str(len(self.change_records)+1).zfill(4),
                                        "type": "metadata_update", "uid": uid, "before": before,
                                        "after": applied, "evidence_ids": evidence, "reason": update["reason"]})

    @staticmethod
    def compatible_same_doi(a: dict, b: dict) -> tuple[bool, str]:
        similarity = title_similarity(a["fields"].get("title", ""), b["fields"].get("title", ""))
        left, right = normalise_text(a["fields"].get("title")), normalise_text(b["fields"].get("title"))
        original_left, original_right = a["fields"].get("title", ""), b["fields"].get("title", "")
        left_macros = re.findall(r"\\(?:[A-Za-z]+|.)", original_left)
        right_macros = re.findall(r"\\(?:[A-Za-z]+|.)", original_right)
        if left_macros != right_macros:
            return False, "same DOI but TeX/math macro sequences differ"
        if left and right and similarity < 0.90 and left not in right and right not in left:
            return False, f"same DOI but title similarity is only {similarity:.3f}"
        fa, fb = first_author(a), first_author(b)
        if fa and fb and fa != fb:
            return False, "same DOI but first authors differ"
        ya, yb = a["fields"].get("year", ""), b["fields"].get("year", "")
        if ya.isdigit() and yb.isdigit() and abs(int(ya) - int(yb)) > 1:
            return False, "same DOI but publication years differ by more than the online/print tolerance"
        return True, "normalised DOI match with compatible title/first author/year"

    @staticmethod
    def is_preprint(record: dict) -> bool:
        fields = record["fields"]
        text = " ".join(str(fields.get(k, "")) for k in ("journal", "note", "archiveprefix", "publisher"))
        return bool(fields.get("eprint") or re.search(r"arxiv|preprint|biorxiv|medrxiv|ssrn", text, re.I))

    def deduplicate(self, raw_records: list[dict]) -> tuple[list[dict], dict[str, str]]:
        count = len(raw_records)
        parent = list(range(count))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        def union(i: int, j: int) -> None:
            a, b = find(i), find(j)
            if a != b:
                parent[b] = a

        auto_pairs, rejected_pairs, version_candidates = [], [], []
        buckets: dict[str, list[int]] = {}
        for i, record in enumerate(raw_records):
            keys = []
            doi = normalise_doi(record["fields"].get("doi"))
            title = normalise_text(record["fields"].get("title"))
            if doi:
                keys.append("doi:" + doi)
            if title:
                keys.append("title:" + title)
            for key in keys:
                buckets.setdefault(key, []).append(i)
        pairs = set()
        for indices in buckets.values():
            for position, i in enumerate(indices):
                for j in indices[position+1:]:
                    pairs.add((min(i, j), max(i, j)))
        for i, j in sorted(pairs):
            a, b = raw_records[i], raw_records[j]
            da, db = normalise_doi(a["fields"].get("doi")), normalise_doi(b["fields"].get("doi"))
            similarity = title_similarity(a["fields"].get("title", ""), b["fields"].get("title", ""))
            type_a, type_b = a.get("entrytype", "misc").lower(), b.get("entrytype", "misc").lower()
            conference_journal_pair = ((type_a in {"inproceedings", "proceedings", "conference"} and type_b == "article") or
                                       (type_b in {"inproceedings", "proceedings", "conference"} and type_a == "article"))
            preprint_formal_pair = self.is_preprint(a) != self.is_preprint(b)
            if conference_journal_pair or preprint_formal_pair:
                reason = "possible preprint/formal or conference/journal version relation; explicit evidence and claim re-review are required"
                rejected_pairs.append((i, j, reason))
                continue
            if da and da == db:
                compatible, reason = self.compatible_same_doi(a, b)
                if compatible:
                    auto_pairs.append((i, j, reason))
                    union(i, j)
                else:
                    rejected_pairs.append((i, j, reason))
                continue
            same_title = normalise_text(a["fields"].get("title")) == normalise_text(b["fields"].get("title")) and similarity == 1.0
            same_author = first_author(a) and first_author(a) == first_author(b)
            same_year = a["fields"].get("year") and a["fields"].get("year") == b["fields"].get("year")
            strong_locator = all(a["fields"].get(k) and a["fields"].get(k) == b["fields"].get(k)
                                 for k in ("journal", "volume", "pages"))
            venue_conflict = False
            venue_a = a["fields"].get("journal") or a["fields"].get("booktitle")
            venue_b = b["fields"].get("journal") or b["fields"].get("booktitle")
            if venue_a and venue_b and normalise_text(venue_a) != normalise_text(venue_b):
                venue_conflict = True
            publisher_a, publisher_b = a["fields"].get("publisher"), b["fields"].get("publisher")
            if publisher_a and publisher_b and normalise_text(publisher_a) != normalise_text(publisher_b):
                venue_conflict = True
            if not da and not db and same_title and (((same_author and same_year) and not venue_conflict) or strong_locator):
                auto_pairs.append((i, j, "exact normalised title plus compatible author/year/venue or journal/volume/pages"))
                union(i, j)
                reason = "exact title and corroborating metadata"
                continue
            elif da and db and da != db:
                reason = "different DOI values; title similarity alone cannot merge records"
            elif similarity >= 0.90 and (self.is_preprint(a) != self.is_preprint(b)):
                reason = "possible preprint/formal-version relation; requires explicit evidence and re-review of claims"
            else:
                reason = "candidate only: metadata do not satisfy safe automatic-merge rules"
            rejected_pairs.append((i, j, reason))
        # Explicit version/link merges are applied only after compatibility checks.
        raw_by_uid = {record["uid"]: i for i, record in enumerate(raw_records)}
        for decision in self.plan.get("explicit_merges", []):
            uids = decision.get("uids", [])
            if len(uids) < 2 or any(uid not in raw_by_uid for uid in uids):
                self.issue("merge_rejected", "explicit merge needs at least two known input UIDs", True)
                continue
            indices = [raw_by_uid[uid] for uid in uids]
            records = [raw_records[i] for i in indices]
            dois = {normalise_doi(r["fields"].get("doi")) for r in records if normalise_doi(r["fields"].get("doi"))}
            version_relation = len(dois) > 1
            for a_pos, first in enumerate(records):
                for second in records[a_pos+1:]:
                    first_type, second_type = first.get("entrytype", "misc").lower(), second.get("entrytype", "misc").lower()
                    if ((first_type in {"inproceedings", "proceedings", "conference"} and second_type == "article") or
                        (second_type in {"inproceedings", "proceedings", "conference"} and first_type == "article") or
                        self.is_preprint(first) != self.is_preprint(second)):
                        version_relation = True
            if version_relation and not (decision.get("allow_version_merge") and decision.get("evidence_ids") and decision.get("reason")):
                self.issue("merge_rejected", "version/different-identifier merges require allow_version_merge, evidence_ids and reason", True,
                           uids=uids)
                continue
            for a_pos, a in enumerate(records):
                for b in records[a_pos+1:]:
                    if normalise_doi(a["fields"].get("doi")) == normalise_doi(b["fields"].get("doi")):
                        compatible, reason = self.compatible_same_doi(a, b)
                        if not compatible:
                            self.issue("merge_rejected", reason, True, uids=uids)
                            indices = []
                            break
                if not indices:
                    break
            if not indices:
                continue
            if version_relation and not any(s.get("source_id") in set(decision.get("evidence_ids", []))
                                             and s.get("role") == "external_evidence" for s in self.sources):
                self.issue("merge_rejected", "version merge needs registered quote-bearing external evidence", True, uids=uids)
                continue
            for j in indices[1:]:
                union(indices[0], j)
            self.merge_log.append({"type": "explicit_version_or_link_merge", "uids": uids,
                                   "canonical_uid": decision.get("canonical_uid", sorted(uids)[0]),
                                   "evidence_ids": decision.get("evidence_ids", []),
                                   "reason": decision.get("reason", "explicit same-work merge")})

        groups: dict[int, list[int]] = {}
        for i in range(count):
            groups.setdefault(find(i), []).append(i)
        explicit_canonical = {uid: row["canonical_uid"] for row in self.merge_log
                              if row["type"].startswith("explicit") for uid in row["uids"]}
        records, aliases, merge_rows = [], {}, []
        for indices in groups.values():
            members = [raw_records[i] for i in indices]
            candidate_primary = next((m["uid"] for m in members if m["uid"] in explicit_canonical.values()), None)
            primary_uid = candidate_primary or sorted(m["uid"] for m in members)[0]
            primary = next(m for m in members if m["uid"] == primary_uid)
            record = copy.deepcopy(primary)
            record["aliases"] = sorted(m["uid"] for m in members)
            record["rid"] = stable_rid(record["aliases"])
            record["fields"] = copy.deepcopy(primary["fields"])
            conflicts = []
            for member in members:
                aliases[member["uid"]] = primary_uid
                for name, value in member["fields"].items():
                    if name not in record["fields"] or not str(record["fields"][name]).strip():
                        record["fields"][name] = value
                    elif whitespace_normalise(str(record["fields"][name])) != whitespace_normalise(str(value)):
                        conflicts.append({"field": name, "retained": record["fields"][name],
                                          "alternate": value, "alternate_uid": member["uid"]})
                if member["uid"] != primary_uid and normalise_doi(member["fields"].get("doi")) != normalise_doi(primary["fields"].get("doi")):
                    alternate = normalise_doi(member["fields"].get("doi"))
                    if alternate:
                        existing = [x for x in record["fields"].get("x_alternate_doi", "").split(" || ") if x]
                        if alternate not in existing:
                            record["fields"]["x_alternate_doi"] = " || ".join(existing + [alternate])
            if len(members) > 1:
                reasons = [reason for i, j, reason in auto_pairs if find(i) == find(indices[0]) or i in indices or j in indices]
                row = {"type": "automatic_safe_merge", "canonical_uid": primary_uid,
                       "merged_uids": record["aliases"], "rid": record["rid"],
                       "basis": sorted(set(reasons)) or ["explicit merge decision"],
                       "field_conflicts_retained": conflicts}
                merge_rows.append(row)
                self.change_records.append({"change_id": "CH" + str(len(self.change_records)+1).zfill(4),
                                            "type": "deduplicate", "before": record["aliases"], "after": primary_uid,
                                            "reason": row["basis"]})
            records.append(record)
        self.merge_log.extend(merge_rows)
        records.sort(key=lambda r: r["uid"])
        all_candidates = rejected_pairs + version_candidates
        for i, j, reason in all_candidates:
            self.duplicate_candidates.append({"candidate_id": f"D{len(self.duplicate_candidates)+1:04d}",
                                              "uids": [raw_records[i]["uid"], raw_records[j]["uid"]],
                                              "title_similarity": round(title_similarity(
                                                  raw_records[i]["fields"].get("title", ""),
                                                  raw_records[j]["fields"].get("title", "")), 6),
                                              "status": "not_merged", "reason": reason})
        reviewed = set(self.plan.get("reviewed_duplicate_candidate_ids", []))
        for candidate in self.duplicate_candidates:
            if candidate["candidate_id"] in reviewed:
                candidate["status"] = "reviewed_not_merged"
            else:
                self.issue("duplicate_candidate_unreviewed", candidate["reason"], False,
                           candidate_id=candidate["candidate_id"], uids=candidate["uids"])
        return records, aliases

    def resolve_uid(self, value: str, records: list[dict], aliases: dict[str, str],
                    extra_bindings: dict[str, str] | None = None) -> str | None:
        if extra_bindings and value in extra_bindings:
            value = extra_bindings[value]
        if value in aliases:
            return aliases[value]
        matches = [r["uid"] for r in records if r["uid"] == value or value in r.get("aliases", [])]
        if not matches:
            matches = [r["uid"] for r in records if r.get("key") == value]
        if not matches:
            matches = [r["uid"] for r in records for alias in r.get("aliases", [])
                       if alias.split("::", 1)[-1].split("#")[0] == value]
        return matches[0] if len(set(matches)) == 1 else None

    def locate_references(self, text: str) -> tuple[int, int, int, int, list[dict]]:
        lines = text.splitlines(keepends=True)
        offsets, total = [], 0
        for line in lines:
            offsets.append(total)
            total += len(line)
        matches = [i for i, line in enumerate(lines) if REF_HEADING_RE.match(line.strip("\r\n"))]
        requested = self.plan.get("reference_heading_line")
        if requested is not None:
            start_line = int(requested) - 1
            if start_line not in matches:
                raise ValueError("reference_heading_line does not identify a bibliography heading")
        elif len(matches) == 1:
            start_line = matches[0]
        elif not matches:
            start_line = -1
        else:
            self.issue("multiple_bibliographies", "multiple reference headings; pass reference_heading_line", True)
            start_line = -1
        if start_line < 0:
            return len(text), len(text), len(lines), len(lines), []
        end_line = len(lines)
        for i in range(start_line + 1, len(lines)):
            if HEADING_RE.match(lines[i].strip("\r\n")) and not REF_HEADING_RE.match(lines[i].strip("\r\n")):
                end_line = i
                break
        entries = []
        current = None
        for i in range(start_line + 1, end_line):
            line = lines[i].strip("\r\n")
            match = REF_ENTRY_RE.match(line)
            if match:
                if current:
                    entries.append(current)
                current = {"number": int(match.group(1) or match.group(2)), "text": match.group(3),
                           "start_line": i + 1, "end_line": i + 1}
            elif current and line.strip():
                current["text"] += " " + line.strip()
                current["end_line"] = i + 1
        if current:
            entries.append(current)
        if not entries:
            # Author–date and other unnumbered bibliographies commonly have one
            # reference per paragraph/line. Parse those as candidate entries;
            # continuation-like lines that cannot be identified remain a hard
            # preservation error instead of being silently discarded.
            for i in range(start_line + 1, end_line):
                line = lines[i].strip("\r\n")
                if line.strip():
                    entries.append({"number": None, "text": line.strip(),
                                    "start_line": i + 1, "end_line": i + 1})
        return offsets[start_line], offsets[end_line] if end_line < len(offsets) else len(text), start_line, end_line, entries

    def auto_number_map(self, entries: list[dict], records: list[dict]) -> tuple[dict[str, str], list[dict]]:
        number_map, problems, seen_numbers = {}, [], {}
        for entry in entries:
            text, number = entry["text"], entry.get("number")
            if number is not None and str(number) in seen_numbers:
                problems.append({"code": "duplicate_reference_number", "number": number,
                                 "lines": [seen_numbers[str(number)], entry["start_line"]],
                                 "match_count": 0, "text": text[:300]})
                continue
            if number is not None:
                seen_numbers[str(number)] = entry["start_line"]
            doi_match = DOI_RE.search(text)
            matches, match_basis = [], ""
            if doi_match:
                doi = normalise_doi(doi_match.group(0))
                matches = [r["uid"] for r in records if normalise_doi(r["fields"].get("doi")) == doi]
                match_basis = "exact DOI only; title fallback disabled when DOI is present"
            else:
                normal_entry = normalise_text(text)
                matches = [r["uid"] for r in records
                           if len(normalise_text(r["fields"].get("title"))) >= 8 and
                           normalise_text(r["fields"].get("title")) in normal_entry]
                match_basis = "unique normalized title in unnumbered/DOI-free entry"
            matches = sorted(set(matches))
            if len(matches) == 1:
                entry["uid"] = matches[0]
                if number is not None:
                    number_map[str(number)] = matches[0]
            else:
                problem = {"number": number, "line": entry["start_line"], "match_count": len(matches),
                           "text": text[:300], "match_basis": match_basis}
                if doi_match:
                    problem["detected_doi"] = normalise_doi(doi_match.group(0))
                problems.append(problem)
        return number_map, problems

    @staticmethod
    def protected_spans(text: str, excluded: tuple[int, int] | None = None) -> list[tuple[int, int]]:
        spans = []
        for match in re.finditer(r"(?ms)^\s*(```|~~~).*?^\s*\1\s*$", text):
            spans.append(match.span())
        for match in re.finditer(r"(?s)\$\$.*?\$\$|(?<!\\)\$[^\$\n]+?(?<!\\)\$|`[^`\n]*`", text):
            spans.append(match.span())
        if excluded and excluded[0] != excluded[1]:
            spans.append(excluded)
        return spans

    @staticmethod
    def in_spans(position: int, spans: list[tuple[int, int]]) -> bool:
        return any(start <= position < end for start, end in spans)

    def scan_citations(self, text: str, reference_span: tuple[int, int], records: list[dict],
                       aliases: dict[str, str], number_map: dict[str, str]) -> list[dict]:
        protected = self.protected_spans(text, reference_span)
        events, occupied = [], []

        def resolve_many(values: list[str]) -> tuple[list[str], list[str]]:
            resolved, missing = [], []
            for value in values:
                uid = self.resolve_uid(value, records, aliases, self.plan.get("key_bindings", {}))
                (resolved if uid else missing).append(uid or value)
            return list(dict.fromkeys(resolved)), missing

        def add_event(start: int, end: int, raw: str, style: str, keys: list[str], numbers: list[int]) -> None:
            if any(start < other_end and end > other_start for other_start, other_end in occupied):
                return
            occupied.append((start, end))
            if keys:
                uids, missing = resolve_many(keys)
            else:
                uids = [number_map[str(number)] for number in numbers if str(number) in number_map]
                missing = [str(number) for number in numbers if str(number) not in number_map]
                uids = list(dict.fromkeys(uids))
            event = {"citation_id": f"C{len(events)+1:04d}", "start": start, "end": end, "raw": raw,
                     "style": style, "raw_keys": keys, "original_numbers": numbers,
                     "uids": uids, "unresolved": missing,
                     "context": whitespace_normalise(text[max(0, start-80):min(len(text), end+80)])}
            events.append(event)

        explicit_patterns = [
            (re.compile(r"\[\[cite:([A-Za-z0-9_:.+/-]+)\]\]"), "bohr"),
            (re.compile(r"\[((?:@[A-Za-z0-9_:.+/-]+[^\]]*?)(?:;[^\]]*?)?)\]"), "pandoc"),
            (re.compile(r"\\cite\w*(?:\[[^\]]*\])?\{([^}]+)\}"), "latex"),
        ]
        for pattern, style in explicit_patterns:
            for match in pattern.finditer(text):
                if self.in_spans(match.start(), protected):
                    continue
                if style == "pandoc":
                    keys = re.findall(r"@([A-Za-z0-9_:.+/-]+)", match.group(1))
                else:
                    keys = [x.strip() for x in match.group(1).split(",") if x.strip()]
                add_event(match.start(), match.end(), match.group(0), style, keys, [])
        numeric_pattern = re.compile(r"(?<!\[)\[(\d+(?:\s*[-–—,;]\s*\d+)*)\](?!\()")
        sup_pattern = re.compile(r"<sup>\s*\[?(\d+(?:\s*[-–—,;]\s*\d+)*)\]?\s*</sup>", re.I)
        for pattern, style in ((sup_pattern, "numeric-superscript"), (numeric_pattern, "numeric-bracket")):
            for match in pattern.finditer(text):
                if self.in_spans(match.start(), protected) or any(start <= match.start() < end for start, end in occupied):
                    continue
                content = match.group(1)
                numbers = []
                for chunk in re.split(r"\s*[,;]\s*", content):
                    bounds = re.split(r"\s*[-–—]\s*", chunk)
                    if len(bounds) == 1:
                        numbers.append(int(bounds[0]))
                    elif len(bounds) == 2 and int(bounds[1]) >= int(bounds[0]) and int(bounds[1]) - int(bounds[0]) <= 500:
                        numbers.extend(range(int(bounds[0]), int(bounds[1]) + 1))
                    else:
                        numbers = []
                        break
                if numbers:
                    if style == "numeric-bracket" and (0 in numbers or not any(str(number) in number_map for number in numbers)):
                        self.numeric_candidates.append({"text": match.group(0), "offset": match.start(),
                                                        "context": whitespace_normalise(text[max(0, match.start()-60):match.end()+60]),
                                                        "reason": "no number is linked to the bibliography; retained as ordinary text unless number_map explicitly links it"})
                        continue
                    add_event(match.start(), match.end(), match.group(0), style, [], numbers)
        events.sort(key=lambda e: e["start"])
        for index, event in enumerate(events, 1):
            event["citation_id"] = f"C{index:04d}"
        return events

    def insertion_position(self, anchor: str, occurrence: int | None, placement: str, text: str,
                           protected: list[tuple[int, int]], events: list[dict]) -> int:
        locations = [match.start() for match in re.finditer(re.escape(anchor), text)
                     if not self.in_spans(match.start(), protected)]
        modified_anchor_ends = {}
        if not locations and placement == "before_terminal_punctuation" and anchor and anchor[-1] in ".。!！?？":
            core = anchor[:-1]
            for match in re.finditer(re.escape(core), text):
                end = match.end()
                adjacent = next((event for event in events if event["start"] == end), None)
                if adjacent and text[adjacent["end"]:adjacent["end"]+1] == anchor[-1] and not self.in_spans(match.start(), protected):
                    locations.append(match.start())
                    modified_anchor_ends[match.start()] = end
        if occurrence is None and len(locations) > 1:
            raise ValueError(f"anchor is ambiguous ({len(locations)} matches); supply an explicit occurrence")
        occurrence = 1 if occurrence is None else occurrence
        if occurrence < 1 or occurrence > len(locations):
            raise ValueError(f"anchor occurrence {occurrence} not found uniquely outside protected/reference spans; "
                             f"available={len(locations)}; anchor={anchor[:80]!r}")
        start = locations[occurrence - 1]
        end = start + len(anchor)
        if placement == "before_terminal_punctuation" and anchor and anchor[-1] in ".。!！?？":
            end = modified_anchor_ends.get(start, end - 1)
        elif placement != "after_anchor" and not placement.startswith("before_terminal"):
            raise ValueError(f"unsupported insertion placement: {placement}")
        return end

    def process_manuscript(self, text: str, records: list[dict], aliases: dict[str, str],
                           manuscript: Path) -> dict:
        ref_start, ref_end, ref_start_line, ref_end_line, ref_entries = self.locate_references(text)
        auto_map, map_problems = self.auto_number_map(ref_entries, records)
        scope = self.plan.get("bibliography_scope", "original_plus_cited")
        duplicate_problems = [row for row in map_problems if row.get("code") == "duplicate_reference_number"]
        if duplicate_problems:
            raise ValueError("duplicate old reference numbers are structurally ambiguous: " + json.dumps(duplicate_problems, ensure_ascii=False))
        supplied_map = self.plan.get("number_map", {})
        number_map = dict(auto_map)
        for key, value in supplied_map.items():
            uid = self.resolve_uid(str(value), records, aliases)
            if not uid:
                self.issue("number_map_rejected", f"reference number {key} maps to unknown/ambiguous UID {value}", True)
            else:
                number_map[str(key)] = uid
        entry_by_line = {entry["start_line"]: entry for entry in ref_entries}
        for line, value in self.plan.get("reference_entry_bindings", {}).items():
            entry = entry_by_line.get(int(line))
            uid = self.resolve_uid(str(value), records, aliases)
            if entry is None or not uid:
                self.issue("reference_entry_binding_rejected", f"line {line} cannot be bound to {value}", True)
            else:
                entry["uid"] = uid
                if entry.get("number") is not None:
                    number_map[str(entry["number"])] = uid
        for problem in map_problems:
            number = problem.get("number")
            if number is not None and str(number) in number_map:
                continue
            if problem.get("line") in entry_by_line and entry_by_line[problem["line"]].get("uid"):
                continue
            if scope == "original_plus_cited":
                raise ValueError("bibliography preservation is unsafe: an original entry is unresolved; supply number_map/reference_entry_bindings or an explicit cited/all scope. " +
                                 json.dumps(problem, ensure_ascii=False))
            code = "unresolved_bibliography_number" if number is not None else "unmatched_original_bibliography_entry"
            self.issue(code, "original entry could not be matched uniquely to the library",
                       number is not None, **problem)
        events = self.scan_citations(text, (ref_start, ref_end), records, aliases, number_map)
        ignored_citations = set(self.plan.get("ignore_citation_ids", []))
        for event in events:
            if event["citation_id"] in ignored_citations:
                event["ignored_by_plan"] = True
        active_events = [event for event in events if event["citation_id"] not in ignored_citations]
        event_by_id = {event["citation_id"]: event for event in active_events}
        events = active_events
        edits: list[tuple[int, int, str, str]] = []
        protected = self.protected_spans(text, (ref_start, ref_end))
        originals_with_resolution = set()
        for event in events:
            if event["unresolved"]:
                self.issue("unresolved_citation", event["context"], True, citation_id=event["citation_id"],
                           unresolved=event["unresolved"])
                continue
            originals_with_resolution.add(event["citation_id"])
            edits.append((event["start"], event["end"], "\ue000" + event["citation_id"] + "\ue001",
                          event["citation_id"]))

        action_by_id = {}
        for action in self.plan.get("citation_actions", []):
            kind = action.get("action")
            if kind in {"insert", "insert_citation"}:
                anchor = action.get("anchor", "")
                uids = [self.resolve_uid(str(value), records, aliases) for value in action.get("uids", [])]
                if not anchor or not uids or any(uid is None for uid in uids):
                    self.issue("insert_rejected", "insert requires an anchor and known, unambiguous UIDs", True,
                               action=action)
                    continue
                try:
                    requested_occurrence = int(action["occurrence"]) if "occurrence" in action else None
                    position = self.insertion_position(anchor, requested_occurrence,
                                                       action.get("placement", "after_anchor"), text, protected, events)
                except ValueError as exc:
                    self.issue("insert_rejected", str(exc), True)
                    continue
                requested_uids = set(uids)
                adjacent = next((event for event in events if event["start"] == position and
                                 event["citation_id"] in event_by_id and not event.get("unresolved")), None)
                if adjacent and requested_uids.issubset(set(adjacent["uids"])):
                    self.satisfied_inserts.append({"anchor": anchor, "occurrence": int(action.get("occurrence", 1)),
                                                   "citation_id": adjacent["citation_id"],
                                                   "uids": list(dict.fromkeys(uids)), "status": "already_satisfied"})
                    continue
                if any(start < position < end or start == position for start, end, _, _ in edits):
                    self.issue("insert_rejected", "insertion point overlaps an existing citation edit with different content", True,
                               anchor=anchor)
                    continue
                event_id = f"N{len(events)+1:04d}"
                event = {"citation_id": event_id, "start": position, "end": position, "raw": "",
                         "style": "new", "raw_keys": [], "original_numbers": [],
                         "uids": list(dict.fromkeys(uids)), "unresolved": [], "context": anchor,
                         "anchor": anchor, "occurrence": int(action.get("occurrence", 1)),
                         "placement": action.get("placement", "after_anchor"), "inserted": True}
                events.append(event)
                event_by_id[event_id] = event
                edits.append((position, position, "\ue000" + event_id + "\ue001", event_id))
            else:
                citation_id = action.get("citation_id")
                if citation_id not in event_by_id or citation_id not in originals_with_resolution:
                    self.issue("citation_action_rejected", f"unknown or unresolved citation_id {citation_id}", True)
                    continue
                event = event_by_id[citation_id]
                if citation_id in action_by_id:
                    self.issue("citation_action_rejected", f"multiple actions target {citation_id}", True)
                    continue
                action_by_id[citation_id] = action
                if kind in {"remove", "remove_citation"}:
                    event["uids"] = []
                    edits = [edit for edit in edits if edit[3] != citation_id]
                    edits.append((event["start"], event["end"], "", citation_id))
                elif kind in {"update", "replace", "add", "remove_members"}:
                    values = action.get("uids", [])
                    resolved = [self.resolve_uid(str(value), records, aliases) for value in values]
                    if not resolved or any(value is None for value in resolved):
                        self.issue("citation_action_rejected", f"unknown/ambiguous UID in action for {citation_id}; original retained", True)
                        continue
                    if kind in {"update", "replace"}:
                        event["uids"] = list(dict.fromkeys(resolved))
                    elif kind == "add":
                        event["uids"] = list(dict.fromkeys(event["uids"] + resolved))
                    else:
                        remove = set(resolved)
                        event["uids"] = [uid for uid in event["uids"] if uid not in remove]
                else:
                    self.issue("citation_action_rejected", f"unsupported action {kind}", True)

        def apply_segment(segment: str, global_start: int) -> str:
            global_end = global_start + len(segment)
            local = []
            for start, end, replacement, event_id in edits:
                if global_start <= start <= global_end and global_start <= end <= global_end:
                    if ref_start <= start < ref_end:
                        continue
                    local.append((start-global_start, end-global_start, replacement, event_id))
            # Non-overlap is a safety invariant; original scanner+insertion checks
            # should already guarantee it.
            ordered = sorted(local, key=lambda row: (row[0], row[1]))
            for previous, current in zip(ordered, ordered[1:]):
                if current[0] < previous[1]:
                    raise ValueError(f"overlapping citation edits {previous[3]} and {current[3]}")
            result = segment
            for start, end, replacement, _ in sorted(local, key=lambda row: (row[0], row[1]), reverse=True):
                result = result[:start] + replacement + result[end:]
            return result

        prefix_original, suffix_original = text[:ref_start], text[ref_end:]
        prefix_tokens, suffix_tokens = apply_segment(prefix_original, 0), apply_segment(suffix_original, ref_end)
        order, cited = [], set()
        for match in SENTINEL_RE.finditer(prefix_tokens + suffix_tokens):
            event = event_by_id.get(match.group(1))
            if event:
                for uid in event["uids"]:
                    if uid not in cited:
                        cited.add(uid)
                        order.append(uid)
        if scope == "all":
            order.extend(r["uid"] for r in records if r["uid"] not in cited)
            order = list(dict.fromkeys(order))
        elif scope == "original_plus_cited":
            original_order = []
            for entry in sorted(ref_entries, key=lambda row: row["start_line"]):
                uid = entry.get("uid") or number_map.get(str(entry.get("number")))
                if uid:
                    original_order.append(uid)
            order.extend(uid for uid in original_order if uid not in cited)
            order = list(dict.fromkeys(order))
        elif scope != "cited":
            raise ValueError("bibliography_scope must be cited, original_plus_cited or all")
        by_uid = {record["uid"]: record for record in records}
        order = [uid for uid in order if uid in by_uid]
        style = self.plan.get("citation_style", "auto")
        if style == "auto":
            styles = {event["style"] for event in events if event["style"] != "bohr"}
            style = "numeric-superscript" if styles == {"numeric-superscript"} else "numeric"
        if style == "numeric-superscript" and manuscript.suffix.lower() == ".docx":
            self.issue("docx_superscript_downgraded", "the DOCX text adapter writes plain bracketed numbers; review superscript styling in Word")
            style = "numeric"
        reference_style = self.plan.get("reference_style", "gbt7714")
        if reference_style not in {"gbt7714", "apa"}:
            raise ValueError("reference_style must be gbt7714 or apa")
        numbers = {uid: index+1 for index, uid in enumerate(order)} if style.startswith("numeric") else {}
        compress = bool(self.plan.get("compress_ranges", False))

        def numeric_group(uids: list[str]) -> str:
            values = sorted({numbers[uid] for uid in uids})
            if not values:
                return ""
            chunks = []
            if compress:
                start = previous = values[0]
                for value in values[1:] + [None]:
                    if value is not None and value == previous + 1:
                        previous = value
                        continue
                    if start == previous:
                        chunks.append(str(start))
                    elif previous == start + 1:
                        chunks.extend([str(start), str(previous)])
                    else:
                        chunks.append(f"{start}–{previous}")
                    if value is not None:
                        start = previous = value
            else:
                chunks = [str(value) for value in values]
            return "[" + ", ".join(chunks) + "]"

        def render(uids: list[str]) -> str:
            if not uids:
                return ""
            if style.startswith("numeric"):
                group = numeric_group(uids)
                return "<sup>" + group + "</sup>" if style == "numeric-superscript" and manuscript.suffix.lower() != ".docx" else group
            labels = []
            for uid in uids:
                record = by_uid[uid]
                authors = split_authors(record["fields"].get("author", ""))
                if not authors:
                    label = clean_tex(record["fields"].get("title", "untitled"))
                elif len(authors) == 1:
                    label = clean_tex(authors[0]).split(",")[0].split()[-1]
                elif len(authors) == 2:
                    label = " & ".join(clean_tex(x).split(",")[0].split()[-1] for x in authors)
                else:
                    label = clean_tex(authors[0]).split(",")[0].split()[-1] + " et al."
                year = record["fields"].get("year", "n.d.")
                labels.append(f"{label}, {year}")
            return "(" + "; ".join(labels) + ")"

        occurrence_map, rendered_events = [], {}
        for event in events:
            rendered = render(event["uids"])
            rendered_events[event["citation_id"]] = rendered
            occurrence_map.append({"citation_id": event["citation_id"], "uids": event["uids"],
                                   "rids": [by_uid[uid]["rid"] for uid in event["uids"]],
                                   "original_numbers": event["original_numbers"],
                                   "new_numbers": [numbers.get(uid) for uid in event["uids"]] if style.startswith("numeric") else [],
                                   "original_raw": event["raw"], "rendered": rendered,
                                   "original_offset": [event["start"], event["end"]],
                                   "context": event["context"], "inserted": bool(event.get("inserted")),
                                   "changed": event["raw"] != rendered})
            if event["raw"] != rendered:
                self.change_records.append({"change_id": "CH" + str(len(self.change_records)+1).zfill(4),
                                            "type": "citation_insert" if event.get("inserted") else "citation_update",
                                            "citation_id": event["citation_id"], "before": event["raw"],
                                            "after": rendered, "uids": event["uids"],
                                            "anchor": event.get("anchor", event["context"])})

        def replace_tokens(segment: str) -> str:
            return SENTINEL_RE.sub(lambda match: rendered_events.get(match.group(1), match.group(0)), segment)

        prefix, suffix = replace_tokens(prefix_tokens), replace_tokens(suffix_tokens)
        if style.startswith("numeric"):
            ordered_records = [by_uid[uid] for uid in order]
        else:
            ordered_records = sorted((by_uid[uid] for uid in order),
                                     key=lambda r: normalise_text(r["fields"].get("author", "") + " " + r["fields"].get("title", "")))
            order = [r["uid"] for r in ordered_records]
        original_heading = ""
        if ref_start < ref_end:
            original_heading = text[ref_start:].splitlines()[0].strip()
        heading = self.plan.get("reference_heading") or original_heading or ("参考文献" if re.search(r"[\u4e00-\u9fff]", text) else "## References")
        if REF_HEADING_RE.match(heading) and not heading.lstrip().startswith(("#", "<")) and not original_heading:
            heading = "## " + heading
        lines = [heading]
        for index, record in enumerate(ordered_records, 1):
            formatted = format_reference(record, reference_style)
            lines.append(f"[{index}] {formatted}" if style.startswith("numeric") else formatted)
        reference_block = "\n".join(lines) + ("\n" if ref_start < ref_end and text[ref_start:ref_end].endswith("\n") else "")
        if ref_start == ref_end:
            if manuscript.suffix.lower() == ".docx":
                prefix = prefix_original if not edits else prefix
            else:
                base = prefix
                prefix = base.rstrip("\n") + "\n\n" if base.strip() else ""
                reference_block += "\n"
        output_text = prefix + reference_block + suffix
        self.processed_components = {"prefix": prefix, "reference_block": reference_block, "suffix": suffix,
                                     "ref_start_line": ref_start_line, "ref_end_line": ref_end_line}
        return {"text": output_text, "events": occurrence_map, "order": order, "numbers": numbers,
                "style": style, "reference_style": reference_style,
                "original_citation_count": len([e for e in events if not e.get("inserted")]),
                "final_citation_count": len([e for e in events if e["uids"]]),
                "original_reference_count": len(ref_entries), "final_reference_count": len(order),
                "unresolved_original_citations": sum(bool(e["unresolved"]) for e in events)}

    def write_readable_inspection(self, inspection: dict) -> None:
        lines = ["# Citation inspection", "", f"Case: {inspection.get('case_id')}", "",
                 "This is an inspection of the supplied files, not a finished case answer.", "",
                 "## Duplicate and version candidates", ""]
        if inspection["duplicate_candidates"]:
            for row in inspection["duplicate_candidates"]:
                lines.append(f"- {row['candidate_id']}: {', '.join(row['uids'])} — {row['reason']}")
        else:
            lines.append("- No candidate pairs were generated by the conservative matching buckets.")
        lines.extend(["", "## Citation occurrences", ""])
        for row in inspection["citations"]:
            resolution = ", ".join(row.get("uids") or row.get("unresolved") or ["none"])
            lines.append(f"- {row['citation_id']}: `{row['raw']}` → {resolution}; context: {row['context']}")
        lines.extend(["", "## Ambiguous numeric spans retained as ordinary text", ""])
        for row in self.numeric_candidates:
            lines.append(f"- `{row['text']}`: {row['context']}")
        lines.extend(["", "## Unmatched bibliography entries", ""])
        for row in inspection["number_match_problems"]:
            lines.append(f"- Old number {row['number']}: {row['match_count']} matches; {row['text']}")
        (self.out / "inspection.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def assess_claims(self, text: str, processed: dict, records: list[dict]) -> list[dict]:
        event_by_id = {event["citation_id"]: event for event in processed["events"]}
        citation_ids = set(event_by_id)
        uids = {record["uid"] for record in records}
        assessments = []
        for index, claim in enumerate(self.plan.get("claim_assessments", []), 1):
            row = copy.deepcopy(claim)
            row["assessment_id"] = f"A{index:04d}"
            if claim.get("citation_id") not in citation_ids:
                self.issue("claim_assessment_rejected", "unknown citation_id", True, assessment_id=row["assessment_id"])
            if claim.get("uid") and claim["uid"] not in uids:
                self.issue("claim_assessment_rejected", "unknown UID in claim assessment", True,
                           assessment_id=row["assessment_id"])
            if claim.get("uid") and claim.get("citation_id") in event_by_id and claim["uid"] not in event_by_id[claim["citation_id"]]["uids"]:
                self.issue("claim_assessment_rejected", "assessment UID is not attached to the identified citation occurrence", True,
                           assessment_id=row["assessment_id"])
            anchor = claim.get("claim_anchor", "")
            locations = [match.start() for match in re.finditer(re.escape(anchor), text)] if anchor else []
            occurrence = int(claim.get("occurrence", 1))
            ambiguous = len(locations) > 1 and "occurrence" not in claim
            invalid_anchor = not anchor or occurrence < 1 or occurrence > len(locations)
            if ambiguous or invalid_anchor:
                detail = ("claim_anchor is ambiguous; supply an explicit occurrence" if ambiguous else
                          "claim_anchor and a valid occurrence are required in the original manuscript")
                self.issue("claim_assessment_rejected", detail, True,
                           assessment_id=row["assessment_id"], anchor_matches=len(locations))
                row["anchor_validated"] = False
            else:
                row["anchor_validated"] = True
                row["anchor_offset"] = locations[occurrence - 1]
            verdict = claim.get("verdict")
            if verdict not in {"supports", "partially_supports", "contradicts", "not_verifiable"}:
                self.issue("claim_assessment_rejected", "verdict must be supports/partially_supports/contradicts/not_verifiable",
                           True, assessment_id=row["assessment_id"])
            if verdict in {"supports", "partially_supports", "contradicts"} and not claim.get("evidence"):
                self.issue("claim_assessment_rejected", "a substantive verdict requires quote-bearing evidence", True,
                           assessment_id=row["assessment_id"])
            for evidence in claim.get("evidence", []):
                try:
                    source_path = self.resolve_input(evidence["text_file"])
                    content = whitespace_normalise(read_text(source_path))
                    quote = whitespace_normalise(evidence["quote"])
                    if not quote or quote not in content:
                        raise ValueError("quote not found after whitespace normalisation")
                    evidence["text_file"] = str(source_path)
                    evidence["text_file_sha256"] = sha256_file(source_path)
                    evidence["validated"] = True
                    if not evidence.get("locator"):
                        self.issue("evidence_locator_missing", "quote validated but page/paragraph locator is absent", False,
                                   assessment_id=row["assessment_id"])
                except (KeyError, OSError, ValueError) as exc:
                    self.issue("claim_evidence_rejected", str(exc), True, assessment_id=row["assessment_id"])
                    evidence["validated"] = False
            if verdict == "not_verifiable" and not claim.get("reason"):
                self.issue("claim_uncertainty_reason_missing", "not_verifiable requires a specific reason", False,
                           assessment_id=row["assessment_id"])
            assessments.append(row)
        if self.plan.get("claim_assessments") and not self.plan.get("claim_coverage_complete", False):
            self.issue("claim_coverage_unconfirmed", "claim assessments supplied without claim_coverage_complete=true", False)
        return assessments

    def render_preview(self, artifact: Path) -> dict:
        if artifact.suffix.lower() != ".docx":
            return {"status": "not_required", "reason": "editable source is text, not Office/slide/diagram"}
        office = shutil.which("soffice") or shutil.which("libreoffice")
        if not office:
            self.issue("preview_not_rendered", "DOCX written, but no soffice/libreoffice executable was found", False)
            return {"status": "unavailable", "reason": "office renderer not found"}
        pdf = self.out / (artifact.stem + ".pdf")
        try:
            completed = subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", str(self.out),
                                        str(artifact)], capture_output=True, text=True, timeout=120)
            if completed.returncode or not pdf.exists():
                raise RuntimeError((completed.stderr or completed.stdout)[-1000:])
            preview = {"status": "rendered", "pdf": str(pdf)}
            converter = shutil.which("pdftoppm")
            if converter:
                png_base = self.out / (artifact.stem + "-preview")
                run = subprocess.run([converter, "-png", "-f", "1", "-singlefile", "-r", "120",
                                      str(pdf), str(png_base)], capture_output=True, text=True, timeout=60)
                png = Path(str(png_base) + ".png")
                if run.returncode == 0 and png.exists():
                    preview["png"] = str(png)
            return preview
        except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
            self.issue("preview_not_rendered", str(exc), False)
            return {"status": "failed", "reason": str(exc)}

    def contract_result(self, artifacts: dict, processed: dict, assessments: list[dict], preview: dict) -> dict:
        required_actions = self.plan.get("required_actions", [])
        actual = {
            "insert": any(event["inserted"] for event in processed["events"]) or bool(self.satisfied_inserts),
            "renumber": processed["style"].startswith("numeric") and processed["final_reference_count"] > 0,
            "dedupe": not self.duplicate_candidates or all(c["status"] == "reviewed_not_merged" for c in self.duplicate_candidates),
            "format": True,
            "verify_metadata": bool(self.verification) and all(
                row["status"] == "verified" or (row["status"] == "candidate_match" and row.get("identity_confirmed_by_agent"))
                for row in self.verification),
            "assess_claims": bool(assessments) and bool(self.plan.get("claim_coverage_complete")) and
                             not any(i["code"].startswith("claim_") or i["code"].startswith("evidence_")
                                     for i in self.hard_issues),
        }
        for action in required_actions:
            done = bool(actual.get(action))
            self.coverage[action] = {"required": True, "completed": done}
            if not done:
                self.hard_issues.append({"code": "required_action_incomplete", "detail": action,
                                         "action": action})
        if self.plan.get("claim_assessments"):
            for row in assessments:
                if row["verdict"] != "supports":
                    self.issue("claim_requires_attention", row.get("reason", row["verdict"]),
                               bool(self.plan.get("fail_on_unsupported_claims")),
                               assessment_id=row["assessment_id"], verdict=row["verdict"])
        result = {
            "case_id": self.case_id,
            "status": "partial" if self.hard_issues else "success",
            "skill": "citation-ledger", "skill_version": VERSION,
            "completion": {"stage": "applied", "editable_manuscript": True},
            "run_started_at": self.run_started, "run_finished_at": now_utc(),
            "artifacts": artifacts,
            "manuscript": artifacts.get("manuscript"),
            "bibliography": artifacts.get("references_by_style"),
            "sources": self.sources,
            "uncertainty": self.uncertainty,
            "errors": self.hard_issues,
            "change_records": self.change_records,
            "changes": self.change_records,
            "merge_records": self.merge_log,
            "duplicate_candidates": self.duplicate_candidates,
            "verification": self.verification,
            "claim_assessments": assessments,
            "idempotent_insert_noops": self.satisfied_inserts,
            "ambiguous_numeric_spans": self.numeric_candidates,
            "citation_map": processed["events"],
            "coverage": self.coverage or actual,
            "quality_gate": {"hard_issue_count": len(self.hard_issues),
                             "unresolved_citations": processed["unresolved_original_citations"],
                             "original_citations": processed["original_citation_count"],
                             "final_citations": processed["final_citation_count"],
                             "original_references": processed["original_reference_count"],
                             "final_references": processed["final_reference_count"],
                             "unsafe_merge_policy": "different DOI/title-only/version-only matches are not automatically merged",
                             "preview": preview},
            "output_contract": copy.deepcopy(self.case.get("output_contract")),
        }
        self.materialise_contract(result, {})
        return result

    def materialise_contract(self, result: dict, overrides: dict) -> None:
        overrides = dict(overrides)
        contract = self.case.get("output_contract")

        def core_error(code: str, detail: str) -> None:
            if not any(row.get("code") == code for row in result.setdefault("errors", [])):
                result["errors"].append({"code": code, "detail": detail})

        protected = {"case_id", "id", "output_contract", "completion", "sources", "uncertainty", "errors",
                     "change_records", "changes", "artifacts", "citation_map", "coverage", "quality_gate",
                     "verification", "merge_records", "claim_assessments", "skill", "skill_version"}
        rejected = sorted(protected.intersection(overrides))
        if rejected:
            for name in rejected:
                overrides.pop(name, None)
            core_error("protected_finalize_override", "protected result fields cannot be overridden: " + ", ".join(rejected))
        if result.get("case_id") != self.case_id:
            core_error("case_identity_changed", "result case_id does not match the current case and was restored")
        result["case_id"] = self.case_id
        if "output_contract" in result and result.get("output_contract") != contract:
            core_error("output_contract_changed", "original contract was restored after detecting a change")
        result["output_contract"] = copy.deepcopy(contract)
        artifacts = result.get("artifacts", {})
        mapping = {
            "case_id": result.get("case_id"), "id": result.get("case_id"), "status": result.get("status"),
            "sources": result.get("sources"), "source": result.get("sources"),
            "evidence": result.get("sources"), "uncertainty": result.get("uncertainty"),
            "uncertainties": result.get("uncertainty"), "changes": result.get("change_records"),
            "change_records": result.get("change_records"), "change_log": result.get("change_records"),
            "manuscript": artifacts.get("manuscript"), "edited_manuscript": artifacts.get("manuscript"),
            "cleaned_manuscript": artifacts.get("manuscript"), "document": artifacts.get("manuscript"),
            "bibliography": artifacts.get("references_by_style"), "references": artifacts.get("references_by_style"),
            "reference_list": artifacts.get("references_by_style"), "bibtex": artifacts.get("bibtex"),
            "ris": artifacts.get("ris"), "endnote": artifacts.get("endnote"),
            "audit": artifacts.get("audit"), "audit_report": artifacts.get("audit"),
            "citation_map": artifacts.get("citation_map"), "diff": artifacts.get("diff"),
            "preview": result.get("quality_gate", {}).get("preview"),
        }
        mapping.update(overrides)
        names = declared_output_names(contract)
        has_field_declaration = isinstance(contract, dict) and (
            isinstance(contract.get("fields"), dict) or isinstance(contract.get("required"), list))
        if isinstance(contract, dict):
            for name in contract:
                normalised = name.lower().replace("-", "_").replace(" ", "_")
                if not has_field_declaration or normalised in mapping:
                    names.add(name)
        missing = []
        for name in sorted(names):
            key = name.lower().replace("-", "_").replace(" ", "_")
            value = mapping.get(key, mapping.get(name))
            if value is None and name in result and result[name] is not None:
                continue
            if value is None:
                result[name] = None
                missing.append(name)
            else:
                result[name] = copy.deepcopy(value)
        result["uncertainty"] = [row for row in result.get("uncertainty", [])
                                 if row.get("code") != "unmapped_output_contract_fields"]
        if missing:
            result.setdefault("uncertainty", []).append({"code": "unmapped_output_contract_fields",
                                                          "fields": missing,
                                                          "detail": "run finalize with --overrides to provide actual values for case-specific fields"})
        completion_applied = (result.get("completion", {}).get("stage") == "applied" and
                              bool(result.get("completion", {}).get("editable_manuscript")))
        result["status"] = "partial" if result.get("errors") or missing or not completion_applied else "success"
        # An override cannot hide hard errors, an unapplied run or missing values.
        if overrides.get("status") == "success" and (result.get("errors") or missing or not completion_applied):
            result["status"] = "partial"
        elif overrides.get("status") in {"success", "partial", "failed", "refused"}:
            result["status"] = overrides["status"]
        result["run_finished_at"] = now_utc()

    def save_partial_result(self, reason: str, extra: dict | None = None) -> None:
        row = {"case_id": self.case_id, "status": "partial", "reason": reason,
               "completion": {"stage": "not_applied", "editable_manuscript": False},
               "artifacts": {}, "sources": self.sources,
               "uncertainty": self.uncertainty + ([extra] if extra else []),
               "errors": self.hard_issues, "change_records": self.change_records,
               "citation_map": [], "audit": None, "quality_gate": {"preview": {"status": "not_produced"}},
               "output_contract": copy.deepcopy(self.case.get("output_contract"))}
        self.materialise_contract(row, {})
        row["status"] = "partial"
        row["run_finished_at"] = now_utc()
        dump_json(self.out / "result.json", row)


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["run", "inspect", "finalize"])
    parser.add_argument("--case")
    parser.add_argument("--task")
    parser.add_argument("--input-dir", default="/input")
    parser.add_argument("--manuscript")
    parser.add_argument("--library", action="append", default=[])
    parser.add_argument("--plan")
    parser.add_argument("--out", default="/app/output")
    parser.add_argument("--work")
    parser.add_argument("--online", action="store_true", help="perform actual Crossref queries; failures stay not_verified")
    parser.add_argument("--verify-titles", action="store_true", help="query title when DOI is absent (slower)")
    parser.add_argument("--timeout", type=float, default=12.0)
    parser.add_argument("--render", action="store_true", help="render DOCX PDF/PNG preview when local tools exist")
    parser.add_argument("--overrides", help="finalize only: JSON object with case-specific output values")
    return parser


def emergency_result(args: argparse.Namespace, exc: Exception) -> None:
    try:
        out = Path(args.out).resolve()
        out.mkdir(parents=True, exist_ok=True)
        case = load_json(args.case, {}) if args.case else {}
        contract = copy.deepcopy(case.get("output_contract")) if isinstance(case, dict) else None
        result = {"case_id": case.get("case_id", case.get("id")) if isinstance(case, dict) else None,
                  "status": "partial", "completion": {"stage": "not_applied", "editable_manuscript": False},
                  "sources": [], "uncertainty": [],
                  "errors": [{"code": "run_incomplete", "error_type": type(exc).__name__,
                              "detail": str(exc)}], "change_records": [], "output_contract": contract}
        for name in declared_output_names(contract):
            result.setdefault(name, None)
        dump_json(out / "result.json", result)
        (out / "run.log").write_text(now_utc() + " run incomplete: " + type(exc).__name__ + ": " + str(exc) + "\n",
                                     encoding="utf-8")
    except Exception:
        pass


def execute(args: argparse.Namespace) -> int:
    ledger = Ledger(args)
    manuscript, libraries = ledger.discover()
    ledger.snapshot(manuscript, libraries)
    raw_records = ledger.load_records(libraries)
    if args.command == "inspect" or not args.plan:
        if args.online:
            ledger.verify(raw_records)
        records, aliases = ledger.deduplicate(raw_records)
        if manuscript.suffix.lower() == ".docx":
            text = DocxDocument(manuscript).original_text
        else:
            text = read_text(manuscript)
        ref_start, ref_end, _, _, entries = ledger.locate_references(text)
        auto_map, map_problems = ledger.auto_number_map(entries, records)
        supplied = {str(k): ledger.resolve_uid(str(v), records, aliases) for k, v in ledger.plan.get("number_map", {}).items()}
        number_map = {**auto_map, **{k: v for k, v in supplied.items() if v}}
        events = ledger.scan_citations(text, (ref_start, ref_end), records, aliases, number_map)
        for event in events:
            event.pop("start", None)
            event.pop("end", None)
        inspect_data = {"case_id": ledger.case_id, "created_at": now_utc(), "manuscript": str(manuscript),
                        "libraries": [str(p) for p in libraries], "records": records,
                        "duplicate_candidates": ledger.duplicate_candidates, "auto_merges": ledger.merge_log,
                        "reference_entries": entries, "auto_number_map": auto_map,
                        "number_match_problems": map_problems, "citations": events,
                        "ambiguous_numeric_spans": ledger.numeric_candidates,
                        "sources": ledger.sources, "verification": ledger.verification,
                        "uncertainty": ledger.uncertainty, "errors": ledger.hard_issues,
                        "plan_requirements": {
                            "citation_actions": "use citation_id for existing groups; insert needs exact anchor+occurrence+UIDs",
                            "number_map": "map old reference numbers to input UIDs when auto matching is incomplete",
                            "version_merges": "explicit_merges needs allow_version_merge+registered evidence+reason",
                            "claims": "cite only quotes actually present in evidence text files",
                            "output_contract": copy.deepcopy(ledger.case.get("output_contract"))}}
        dump_json(ledger.work / "inspection.json", inspect_data)
        dump_json(ledger.out / "inspection.json", inspect_data)
        ledger.write_readable_inspection(inspect_data)
        ledger.inspection_generated = True
        if args.command == "inspect":
            ledger.save_partial_result("inspection only; no edited manuscript produced",
                                       {"code": "inspect_only", "inspection": str(ledger.out / "inspection.json")})
            print(json.dumps({"ok": True, "command": "inspect", "inspection": str(ledger.out / "inspection.json")}, ensure_ascii=False))
            return 0
        # A no-plan run is deliberately inspection-only rather than making
        # semantic insertion/version decisions on its own.
        ledger.save_partial_result("semantic plan required",
                                   {"code": "plan_required", "inspection": str(ledger.out / "inspection.json")})
        print(json.dumps({"ok": True, "command": "inspect-only", "reason": "plan_required",
                          "inspection": str(ledger.out / "inspection.json")}, ensure_ascii=False))
        return 0
    if args.online:
        ledger.verify(raw_records)
    else:
        ledger.apply_metadata_updates(raw_records)
    records, aliases = ledger.deduplicate(raw_records)
    if manuscript.suffix.lower() == ".docx":
        document = DocxDocument(manuscript)
        original_text = document.original_text
        if document.has_breaks:
            ledger.issue("docx_breaks_present", "explicit page/line breaks are preserved structurally; text audit addresses w:t only")
        if document.has_fields:
            ledger.issue("docx_fields_present", "Word field codes are preserved but their cached text may need refreshing in Word")
    else:
        document, original_text = None, read_text(manuscript)
    processed = ledger.process_manuscript(original_text, records, aliases, manuscript)
    assessments = ledger.assess_claims(original_text, processed, records)
    artifact = ledger.out / ("manuscript" + (".docx" if document else manuscript.suffix.lower()))
    if document:
        components = ledger.processed_components
        document.save_components(artifact, components["prefix"], components["reference_block"], components["suffix"],
                                 components["ref_start_line"], components["ref_end_line"])
    else:
        artifact.write_text(processed["text"], encoding="utf-8", newline="")
    # A UTF-8 inspection copy makes even an Office-run auditable without Word.
    (ledger.out / "manuscript.txt").write_text(processed["text"], encoding="utf-8")
    cited_records = [{k: v for k, v in record.items()} for record in records]
    bibtex, ris, endnote = ledger.out / "references.bib", ledger.out / "references.ris", ledger.out / "references.enw"
    key_map = write_bib(cited_records, bibtex)
    write_ris(cited_records, ris)
    write_endnote(cited_records, endnote)
    reference_style = processed["reference_style"]
    records_by_uid = {record["uid"]: record for record in records}
    ordered_for_style = [records_by_uid[uid] for uid in processed["order"] if uid in records_by_uid]
    if processed["style"].startswith("numeric"):
        lines = [f"[{index}] {format_reference(record, reference_style)}"
                 for index, record in enumerate(ordered_for_style, 1)]
    else:
        lines = [format_reference(record, reference_style) for record in ordered_for_style]
    (ledger.out / "references-by-style.md").write_text("\n\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    artifacts = {"manuscript": str(artifact), "manuscript_text": str(ledger.out / "manuscript.txt"),
                 "bibtex": str(bibtex), "ris": str(ris), "endnote": str(endnote),
                 "references_by_style": str(ledger.out / "references-by-style.md"),
                 "citation_map": str(ledger.out / "citation-map.json"),
                 "merge_log": str(ledger.out / "merge-log.json"),
                 "audit": str(ledger.out / "audit.json"), "diff": str(ledger.out / "changes.diff"),
                 "inspection": str(ledger.out / "inspection.json")}
    if not ledger.inspection_generated:
        artifacts.pop("inspection")
    dump_json(ledger.out / "citation-map.json", processed["events"])
    dump_json(ledger.out / "merge-log.json", ledger.merge_log)
    dump_json(ledger.out / "records.json", records)
    diff = "\n".join(difflib.unified_diff(original_text.splitlines(), processed["text"].splitlines(),
                                          fromfile=str(manuscript), tofile=str(artifact), lineterm="")) + "\n"
    (ledger.out / "changes.diff").write_text(diff, encoding="utf-8")
    dump_json(ledger.out / "changes.json", ledger.change_records)
    preview = ledger.render_preview(artifact) if args.render else {"status": "not_requested"}
    result = ledger.contract_result(artifacts, processed, assessments, preview)
    audit = {"case_id": ledger.case_id, "manuscript_sha256": sha256_file(artifact),
             "manuscript_text_sha256": sha256_file(ledger.out / "manuscript.txt"),
             "input_snapshot_directory": str(ledger.out / "input_snapshot"),
             "citation_style": processed["style"], "reference_style": reference_style,
             "bibliography_scope": ledger.plan.get("bibliography_scope", "original_plus_cited"),
             "citation_order": processed["order"], "number_map": processed["numbers"],
             "bib_key_map": key_map, "counts": {k: processed[k] for k in
                     ("original_citation_count", "final_citation_count", "original_reference_count", "final_reference_count",
                      "unresolved_original_citations")},
             "claims": assessments, "ambiguous_numeric_spans": ledger.numeric_candidates, "preview": preview,
             "hard_issues": ledger.hard_issues, "uncertainty": ledger.uncertainty,
             "checks": {"citation_numbers_assigned_from_final_first_appearance": processed["style"].startswith("numeric"),
                        "repeat_citations_reuse_record_identity": True,
                        "body_and_bibliography_generated_from_same_order": True,
                        "input_files_copied_before_editing": True,
                        "every_substantive_claim_verdict_has_quote_evidence": not any(
                            i["code"] in {"claim_assessment_rejected", "claim_evidence_rejected"} for i in ledger.hard_issues)}}
    dump_json(ledger.out / "audit.json", audit)
    dump_json(ledger.out / "verification.json", ledger.verification)
    dump_json(ledger.out / "result.json", result)
    (ledger.out / "run.log").write_text("\n".join([
        now_utc() + f" citation-ledger {VERSION} run",
        f"case_id={ledger.case_id!r}", f"manuscript={manuscript}", f"libraries={len(libraries)}",
        f"records_input={len(raw_records)} records_output={len(records)}",
        f"citations={processed['final_citation_count']} references={processed['final_reference_count']}",
        f"status={result['status']} hard_issues={len(ledger.hard_issues)} uncertainties={len(ledger.uncertainty)}",
    ]) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "status": result["status"], "result": str(ledger.out / "result.json"),
                      "manuscript": str(artifact), "hard_issues": len(ledger.hard_issues),
                      "uncertainties": len(ledger.uncertainty)}, ensure_ascii=False))
    return 0


def finalize(args: argparse.Namespace) -> int:
    if not args.case:
        raise ValueError("finalize requires --case")
    ledger = Ledger(args)
    result_path = ledger.out / "result.json"
    result = load_json(result_path)
    if not isinstance(result, dict):
        raise ValueError("result.json is absent or invalid; run the pipeline before finalize")
    overrides = load_json(args.overrides) if args.overrides else {}
    if not isinstance(overrides, dict):
        raise ValueError("overrides must be a JSON object")
    ledger.materialise_contract(result, overrides)
    dump_json(result_path, result)
    print(json.dumps({"ok": True, "status": result["status"], "result": str(result_path),
                      "unmapped_fields": next((x.get("fields") for x in result.get("uncertainty", [])
                                               if x.get("code") == "unmapped_output_contract_fields"), [])}, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = make_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "finalize":
            return finalize(args)
        return execute(args)
    except Exception as exc:
        emergency_result(args, exc)
        print(json.dumps({"ok": False, "status": "partial", "error_type": type(exc).__name__,
                          "error": str(exc), "result": str(Path(args.out).resolve() / "result.json")}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
