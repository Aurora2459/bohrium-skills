#!/usr/bin/env python3
"""Synthetic regression tests for citation-ledger; not official case answers."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "citation_ledger.py"
sys.path.insert(0, str(ROOT / "scripts"))
from citation_ledger import Ledger
from ledger_docx import DocxDocument
from ledger_formats import format_reference, normalise_text, parse_bib, parse_ris, read_library, write_endnote, write_ris


def run_cli(arguments: list[str]) -> dict:
    completed = subprocess.run([sys.executable, str(SCRIPT), *arguments], text=True,
                               capture_output=True, timeout=60)
    if completed.returncode:
        raise AssertionError(f"CLI exit {completed.returncode}: {completed.stderr}\n{completed.stdout}")
    payload = json.loads(completed.stdout.strip().splitlines()[-1])
    if not payload.get("ok"):
        raise AssertionError(f"CLI reports incomplete fixture: {payload}")
    return payload


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def library_text() -> str:
    return r"""
@article{one,
  title = {Alpha and beta measurement},
  author = {Alice Smith and Bob Jones},
  journal = {Journal of Tests},
  year = {2020}, volume = {10}, number = {2}, pages = {101--110},
  doi = {10.1000/one}
}
@article{two,
  title = {Second {T}itle with detail},
  author = {Carol Brown},
  journal = {Journal of Examples},
  year = {2021}, volume = {4}, pages = {20--29},
  doi = {https://doi.org/10.1000/TWO}
}
@article{two_duplicate,
  title = {Second {T}itle with detail},
  author = {Carol Brown},
  journal = {Journal of Examples},
  year = {2021}, volume = {4}, pages = {20--29},
  doi = {10.1000/two}, note = {Exported by a second database}
}
@book{three,
  title = {Third source monograph},
  author = {Dana White and {Example Research Consortium}},
  year = {2019}, publisher = {Example Press},
  editor = {Ed Editor}
}
@misc{four,
  title = {Fourth inserted evidence},
  author = {Eve Green},
  year = {2024}, url = {https://example.org/four}, note = {PREPRINT only}
}
"""


def manuscript_text() -> str:
    return """# Study

Novel claim. Alpha uses the second source [2] and beta uses [1,3]. The interval [0,1] is mathematics. Later alpha repeats [2].

## References

[1] Alice Smith. Alpha and beta measurement[J]. Journal of Tests, 2020. DOI: 10.1000/one.
[2] Carol Brown. Second Title with detail[J]. Journal of Examples, 2021. DOI: 10.1000/two.
[3] Dana White. Third source monograph[M]. Example Press, 2019.
"""


def plan_for(records: list[dict]) -> dict:
    by_key = {record["key"]: record["uid"] for record in records}
    return {
        "citation_style": "numeric", "reference_style": "gbt7714", "bibliography_scope": "cited",
        "reference_heading": "## References", "required_actions": ["insert", "renumber", "dedupe", "format"],
        "citation_actions": [{"action": "insert", "anchor": "Novel claim.", "placement": "before_terminal_punctuation",
                              "uids": [by_key["four"]]}]
    }


def make_case(root: Path) -> tuple[Path, Path, Path, Path, Path]:
    inputs = root / "input"
    inputs.mkdir()
    manuscript = inputs / "manuscript.md"
    manuscript.write_text(manuscript_text(), encoding="utf-8")
    library = inputs / "library.bib"
    library.write_text(library_text(), encoding="utf-8")
    records, _ = read_library(library)
    case = inputs / "case.json"
    write_json(case, {"case_id": "synthetic-正常-01", "manuscript": "manuscript.md", "library": "library.bib",
                      "output_contract": {"fields": {"case_id": "string", "edited_manuscript": "path",
                                                     "bibtex": "path", "sources": "array", "uncertainty": "array",
                                                     "change_records": "array", "sentinel": "runtime object"},
                                          "sentinel": {"preserved": True, "nested": [1, 2, 3]}}})
    plan = root / "plan.json"
    write_json(plan, plan_for(records))
    output = root / "output"
    return case, manuscript, library, plan, output


def test_end_to_end(root: Path) -> None:
    case, manuscript, library, plan, output = make_case(root)
    input_hash = hashlib.sha256(manuscript.read_bytes()).hexdigest()
    library_hash = hashlib.sha256(library.read_bytes()).hexdigest()
    run_cli(["inspect", "--case", str(case), "--task", str(root / "task.md"), "--input-dir", str(case.parent),
             "--out", str(output), "--work", str(root / "work")])
    inspection = json.loads((output / "inspection.json").read_text(encoding="utf-8"))
    assert len(inspection["citations"]) == 3, inspection["citations"]
    assert any(row["text"] == "[0,1]" for row in inspection["ambiguous_numeric_spans"])
    assert len(inspection["auto_merges"]) == 1
    inspect_overrides = root / "inspect-overrides.json"
    write_json(inspect_overrides, {"sentinel": {"actual": "inspection value"}, "status": "success"})
    run_cli(["finalize", "--case", str(case), "--out", str(output), "--overrides", str(inspect_overrides)])
    inspect_result = json.loads((output / "result.json").read_text(encoding="utf-8"))
    assert inspect_result["status"] == "partial" and inspect_result["completion"]["stage"] == "not_applied"
    run_cli(["run", "--case", str(case), "--input-dir", str(case.parent), "--plan", str(plan),
             "--out", str(output), "--work", str(root / "work-run")])
    edited = (output / "manuscript.md").read_text(encoding="utf-8")
    assert "Novel claim[1]." in edited, edited
    assert "second source [2]" in edited and "beta uses [3, 4]" in edited, edited
    assert "Later alpha repeats [2]." in edited
    assert "interval [0,1] is mathematics" in edited
    reference_lines = [line for line in edited.splitlines() if line.startswith("[") and "] " in line]
    assert len(reference_lines) == 4, reference_lines
    assert reference_lines[0].startswith("[1] Eve Green.")
    assert "Second {T}itle" not in reference_lines[1]  # visible output has TeX braces removed
    assert len(json.loads((output / "merge-log.json").read_text(encoding="utf-8"))) == 1
    result = json.loads((output / "result.json").read_text(encoding="utf-8"))
    assert result["case_id"] == "synthetic-正常-01"
    assert result["output_contract"]["sentinel"]["nested"] == [1, 2, 3]
    assert result["status"] == "partial"  # case-specific sentinel still needs a real value
    assert result["sentinel"] is None
    assert result["coverage"]["insert"]["completed"]
    assert "10.1000/two" in (output / "references.ris").read_text(encoding="utf-8").lower()
    assert "%E Ed Editor" in (output / "references.enw").read_text(encoding="utf-8")  # normalized full library retains editors
    overrides = root / "overrides.json"
    write_json(overrides, {"sentinel": {"preserved": True, "nested": [1, 2, 3], "actual": "runtime value"}})
    run_cli(["finalize", "--case", str(case), "--out", str(output), "--overrides", str(overrides)])
    result = json.loads((output / "result.json").read_text(encoding="utf-8"))
    assert result["status"] == "success", result["errors"]
    assert result["sentinel"]["actual"] == "runtime value"
    malicious = root / "malicious-overrides.json"
    write_json(malicious, {"case_id": "changed", "output_contract": {}, "sources": [], "status": "success"})
    run_cli(["finalize", "--case", str(case), "--out", str(output), "--overrides", str(malicious)])
    protected = json.loads((output / "result.json").read_text(encoding="utf-8"))
    assert protected["case_id"] == "synthetic-正常-01" and protected["status"] == "partial"
    assert protected["output_contract"] == result["output_contract"] and protected["sources"]
    assert any(row["code"] == "protected_finalize_override" for row in protected["errors"])
    assert hashlib.sha256(manuscript.read_bytes()).hexdigest() == input_hash
    assert hashlib.sha256(library.read_bytes()).hexdigest() == library_hash

    # Repeating the same insertion on the edited manuscript must not duplicate it.
    output2 = root / "repeat-output"
    run_cli(["run", "--case", str(case), "--input-dir", str(case.parent), "--manuscript", str(output / "manuscript.md"),
             "--library", str(library), "--plan", str(plan), "--out", str(output2), "--work", str(root / "repeat-work")])
    repeated = (output2 / "manuscript.md").read_text(encoding="utf-8")
    assert "Novel claim[1]." in repeated, repeated
    assert "Novel claim[1][1]." not in repeated and "Novel claim[1][2]." not in repeated
    repeat_result = json.loads((output2 / "result.json").read_text(encoding="utf-8"))
    assert repeat_result["idempotent_insert_noops"], repeat_result


def test_format_roundtrip(root: Path) -> None:
    parsed = parse_bib(library_text())
    assert len(parsed) == 5
    assert parsed[1][2]["title"] == "Second {T}itle with detail"
    bib = root / "roundtrip.bib"
    bib.write_text(library_text(), encoding="utf-8")
    records, _ = read_library(bib)
    ris, enw = root / "roundtrip.ris", root / "roundtrip.enw"
    write_ris(records, ris)
    write_endnote(records, enw)
    ris_records, _ = read_library(ris)
    enw_records, _ = read_library(enw)
    assert len(ris_records) == len(records) == len(enw_records)
    for source, target in zip(records, ris_records):
        assert normalise_text(source["fields"]["title"]) == normalise_text(target["fields"]["title"])
        assert source["fields"].get("doi", "") == target["fields"].get("doi", "")
        assert normalise_text(source["fields"].get("author", "")) == normalise_text(target["fields"].get("author", ""))
    assert enw_records[3]["fields"]["editor"] == "Ed Editor"
    assert enw_records[3]["fields"]["title"] == "Third source monograph"
    abbreviated = {"uid": "synthetic", "key": "synthetic", "entrytype": "article",
                   "fields": {"title": "Punctuation check", "author": "Zhang A.", "journal": "Synthetic Journal",
                              "year": "2025"}}
    formatted = format_reference(abbreviated, "gbt7714")
    assert formatted.startswith("Zhang A. Punctuation check") and "A.." not in formatted, formatted
    special = [{"uid": "special", "key": "special", "entrytype": "online",
                "fields": {"title": "Identifier safety", "doi": "10.1000/a--b", "url": "https://example.org/a--b"}}]
    special_ris, special_enw = root / "special.ris", root / "special.enw"
    write_ris(special, special_ris)
    write_endnote(special, special_enw)
    for path in (special_ris, special_enw):
        content = path.read_text(encoding="utf-8")
        assert "10.1000/a--b" in content and "https://example.org/a--b" in content, content
        assert "a–b" not in content


def test_negative_controls(root: Path) -> None:
    # Same title but different DOI values must remain two records.
    work = root / "negative"
    work.mkdir()
    manuscript = work / "manuscript.md"
    manuscript.write_text("A claim [@first].\n", encoding="utf-8")
    library = work / "library.bib"
    library.write_text("""@article{first,title={Identical title},author={A One},year={2020},doi={10.1000/a}}\n@article{second,title={Identical title},author={A One},year={2020},doi={10.1000/b}}\n""", encoding="utf-8")
    records, _ = read_library(library)
    plan = work / "plan.json"
    write_json(plan, {"citation_style": "numeric", "bibliography_scope": "all",
                      "reviewed_duplicate_candidate_ids": ["D0001"], "required_actions": ["dedupe"]})
    out = work / "out"
    run_cli(["run", "--manuscript", str(manuscript), "--library", str(library), "--input-dir", str(work),
             "--plan", str(plan), "--out", str(out), "--work", str(work / "tmp")])
    final_records = json.loads((out / "records.json").read_text(encoding="utf-8"))
    assert len(final_records) == 2
    assert (out / "result.json").exists()

    # Duplicate anchors are not edited unless an occurrence is explicitly selected.
    ambiguous = work / "ambiguous.md"
    ambiguous.write_text("Same sentence. Same sentence.\n", encoding="utf-8")
    ambiguous_plan = work / "ambiguous-plan.json"
    write_json(ambiguous_plan, {"citation_actions": [{"action": "insert", "anchor": "Same sentence.",
                                                        "uids": [records[0]["uid"]]}]})
    ambiguous_out = work / "ambiguous-out"
    run_cli(["run", "--manuscript", str(ambiguous), "--library", str(library), "--input-dir", str(work),
             "--plan", str(ambiguous_plan), "--out", str(ambiguous_out), "--work", str(work / "tmp2")])
    assert "Same sentence. Same sentence." in (ambiguous_out / "manuscript.md").read_text(encoding="utf-8")
    result = json.loads((ambiguous_out / "result.json").read_text(encoding="utf-8"))
    assert result["status"] == "partial" and result["errors"]

    # A substantive claim assessment without a verbatim quote is rejected.
    evidence = work / "evidence.txt"
    evidence.write_text("The actual paper states a completely different result.\n", encoding="utf-8")
    claim_plan = work / "claim-plan.json"
    write_json(claim_plan, {"claim_assessments": [{"citation_id": "C0001", "uid": records[0]["uid"],
                                                     "claim_anchor": "A claim", "verdict": "supports",
                                                     "evidence": [{"text_file": str(evidence), "quote": "invented support",
                                                                   "locator": "page 1"}]}],
                              "claim_coverage_complete": True, "required_actions": ["assess_claims"]})
    claim_out = work / "claim-out"
    run_cli(["run", "--manuscript", str(manuscript), "--library", str(library), "--input-dir", str(work),
             "--plan", str(claim_plan), "--out", str(claim_out), "--work", str(work / "tmp3")])
    result = json.loads((claim_out / "result.json").read_text(encoding="utf-8"))
    assert any(row["code"] == "claim_evidence_rejected" for row in result["errors"])


def test_mapping_and_unnumbered_references(root: Path) -> None:
    work = root / "mapping"
    work.mkdir()
    library = work / "library.bib"
    library.write_text("""@article{alpha,title={Alpha title},author={Alice Smith},journal={Journal A},year={2020},doi={10.1000/right}}\n@article{beta,title={Beta title},author={Bob Jones},journal={Journal B},year={2021}}\n""", encoding="utf-8")
    conflict = work / "conflict.md"
    conflict.write_text("Claim [1].\n\n## References\n[1] Alice Smith. Alpha title[J]. Journal A, 2020. DOI: 10.1000/wrong.\n", encoding="utf-8")
    conflict_out = work / "conflict-out"
    run_cli(["inspect", "--manuscript", str(conflict), "--library", str(library), "--input-dir", str(work),
             "--out", str(conflict_out), "--work", str(work / "inspect1")])
    inspection = json.loads((conflict_out / "inspection.json").read_text(encoding="utf-8"))
    assert inspection["auto_number_map"] == {}
    assert inspection["number_match_problems"][0]["detected_doi"] == "10.1000/wrong"

    duplicate = work / "duplicate.md"
    duplicate.write_text("Claim [1].\n\n## References\n[1] Alice Smith. Alpha title[J]. Journal A, 2020.\n[1] Bob Jones. Beta title[J]. Journal B, 2021.\n", encoding="utf-8")
    duplicate_out = work / "duplicate-out"
    run_cli(["inspect", "--manuscript", str(duplicate), "--library", str(library), "--input-dir", str(work),
             "--out", str(duplicate_out), "--work", str(work / "inspect2")])
    duplicate_inspection = json.loads((duplicate_out / "inspection.json").read_text(encoding="utf-8"))
    assert any(row.get("code") == "duplicate_reference_number" for row in duplicate_inspection["number_match_problems"])

    unnumbered = work / "unnumbered.md"
    unnumbered.write_text("Alpha claim [[cite:alpha]].\n\n## References\n\nAlice Smith (2020). Alpha title. Journal A.\nBob Jones (2021). Beta title. Journal B.\n", encoding="utf-8")
    plan = work / "author-date-plan.json"
    write_json(plan, {"citation_style": "author-date", "reference_style": "apa"})
    output = work / "unnumbered-out"
    run_cli(["run", "--manuscript", str(unnumbered), "--library", str(library), "--input-dir", str(work),
             "--plan", str(plan), "--out", str(output), "--work", str(work / "run-author-date")])
    edited = (output / "manuscript.md").read_text(encoding="utf-8")
    assert "Alpha title" in edited and "Beta title" in edited, edited

    unmatched = work / "unmatched.md"
    unmatched.write_text("Alpha claim [[cite:alpha]].\n\n## References\n\nAlice Smith (2020). Alpha title. Journal A.\nAn unresolved original entry that cannot be discarded.\n", encoding="utf-8")
    rejected_out = work / "unmatched-out"
    completed = subprocess.run([sys.executable, str(SCRIPT), "run", "--manuscript", str(unmatched),
                                "--library", str(library), "--input-dir", str(work), "--plan", str(plan),
                                "--out", str(rejected_out), "--work", str(work / "run-unmatched")],
                               text=True, capture_output=True, timeout=60)
    assert completed.returncode != 0 and not (rejected_out / "manuscript.md").exists()
    assert (rejected_out / "result.json").exists()


def test_identity_merge_guards(root: Path) -> None:
    work = root / "merge-guards"
    work.mkdir()
    manuscript = work / "manuscript.md"
    manuscript.write_text("No citations in this identity fixture.\n", encoding="utf-8")
    library = work / "library.bib"
    library.write_text(r"""@article{journal_version,title={Same work title},author={A Author},year={2020},journal={Journal A}}
@inproceedings{conference_version,title={Same work title},author={A Author},year={2020},booktitle={Conference B}}
@article{alpha,title={Study of \alpha particles},author={A Author},year={2020},journal={Journal A}}
@article{beta,title={Study of \beta particles},author={A Author},year={2020},journal={Journal A}}
@article{macro_percent,title={Study of \% particles},author={A Author},year={2020},journal={Journal A}}
@article{macro_hash,title={Study of \# particles},author={A Author},year={2020},journal={Journal A}}
@article{doi_alpha,title={Study of \alpha particles},author={A Author},year={2020},journal={Journal A},doi={10.1000/same}}
@article{doi_beta,title={Study of \beta particles},author={A Author},year={2020},journal={Journal A},doi={10.1000/same}}
""", encoding="utf-8")
    output = work / "out"
    run_cli(["inspect", "--manuscript", str(manuscript), "--library", str(library), "--input-dir", str(work),
             "--out", str(output), "--work", str(work / "tmp")])
    inspection = json.loads((output / "inspection.json").read_text(encoding="utf-8"))
    assert len(inspection["records"]) == 8
    assert inspection["auto_merges"] == []
    assert any("conference/journal" in row["reason"] for row in inspection["duplicate_candidates"])
    assert any("TeX/math macro sequences differ" in row["reason"] for row in inspection["duplicate_candidates"])
    assert any("Study of \\% particles" in record["fields"].get("title", "") for record in inspection["records"])
    assert any("Study of \\# particles" in record["fields"].get("title", "") for record in inspection["records"])


def test_no_doi_positive_merge(root: Path) -> None:
    work = root / "positive-no-doi-merge"
    work.mkdir()
    manuscript = work / "manuscript.md"
    manuscript.write_text("No citations are required for this merge-coverage fixture.\n", encoding="utf-8")
    library = work / "library.bib"
    library.write_text("""@article{a,title={Study of particles},author={A Author},year={2020},journal={Journal A}}\n@article{b,title={Study of particles},author={A Author},year={2020},journal={Journal A}}\n""", encoding="utf-8")
    plan = work / "plan.json"
    write_json(plan, {"required_actions": ["dedupe", "format"], "bibliography_scope": "cited"})
    output = work / "out"
    run_cli(["run", "--manuscript", str(manuscript), "--library", str(library), "--input-dir", str(work),
             "--plan", str(plan), "--out", str(output), "--work", str(work / "tmp")])
    result = json.loads((output / "result.json").read_text(encoding="utf-8"))
    assert result["status"] == "success", result["errors"]
    assert result["coverage"]["dedupe"]["completed"] is True
    assert result["duplicate_candidates"] == []
    assert len(result["merge_records"]) == 1
    final_records = json.loads((output / "records.json").read_text(encoding="utf-8"))
    assert len(final_records) == 1


def test_mixed_verification_ids(root: Path) -> None:
    work = root / "verification-ids"
    args = argparse.Namespace(out=str(work / "out"), work=str(work / "work"), case=None, task=None,
                              plan=None, input_dir=str(work), online=True, verify_titles=True, timeout=1.0)
    ledger = Ledger(args)
    ledger.plan = {"accepted_title_verification_source_ids": ["Q0001"], "required_actions": ["verify_metadata"]}
    records = [{"uid": "without_doi", "key": "a", "fields": {"title": "Title only record", "year": "2020"}},
               {"uid": "with_doi", "key": "b", "fields": {"title": "DOI record", "doi": "10.1000/doi"}}]

    def mocked_query(record, index, by_title):
        row = {"uid": record["uid"], "source_id": f"Q{index:04d}", "query_url": "https://mock.invalid/query",
               "accessed_at": "2026-01-01T00:00:00+00:00", "http_status": 200}
        if by_title:
            row.update({"status": "candidate_match", "returned_records": [
                {"title": "Title only record", "title_similarity": 1.0, "doi": "10.1000/found", "year": "2020"}]})
        else:
            row.update({"status": "verified", "matched_metadata": {"doi": "10.1000/doi"}})
        return row

    ledger.crossref_one = mocked_query  # offline unit test: no live verification is claimed
    ledger.verify(records)
    ids = [row["source_id"] for row in ledger.verification]
    assert len(ids) == len(set(ids)) == 2, ids
    assert all(row["status"] != "no_identifier" for row in ledger.verification)
    processed = {"events": [], "style": "numeric", "final_reference_count": 1,
                 "original_citation_count": 0, "final_citation_count": 0, "original_reference_count": 1,
                 "unresolved_original_citations": 0}
    result = ledger.contract_result({"manuscript": str(work / "out" / "manuscript.md")}, processed, [], {})
    assert result["coverage"]["verify_metadata"]["completed"] is True, result["coverage"]
    assert result["status"] == "success", result["errors"]


def test_metadata_evidence(root: Path) -> None:
    work = root / "metadata"
    work.mkdir()
    manuscript = work / "manuscript.md"
    manuscript.write_text("Metadata check [@item].\n", encoding="utf-8")
    library = work / "library.bib"
    library.write_text("@article{item,title={Metadata example},author={A Author},year={2020}}\n", encoding="utf-8")
    records, _ = read_library(library)
    evidence = work / "source.txt"
    evidence.write_text("Original publisher record\n\nThe article Metadata example was published in 2022.\n", encoding="utf-8")
    plan = work / "plan.json"
    write_json(plan, {"bibliography_scope": "all",
                      "external_sources": [{"source_id": "EXT1", "text_file": str(evidence),
                                            "quote": "The article Metadata example was published in 2022.",
                                            "locator": "paragraph 2"}],
                      "metadata_updates": [{"uid": records[0]["uid"], "fields": {"year": "2022"},
                                            "evidence_ids": ["EXT1"], "reason": "publisher record explicitly gives 2022"}]})
    out = work / "out"
    run_cli(["run", "--manuscript", str(manuscript), "--library", str(library), "--input-dir", str(work),
             "--plan", str(plan), "--out", str(out), "--work", str(work / "tmp")])
    assert "year = {2022}" in (out / "references.bib").read_text(encoding="utf-8")
    # Editing the registered quote so it no longer occurs in the actual source
    # invalidates the update; the pipeline must not retain 2022.
    write_json(plan, {"bibliography_scope": "all",
                      "external_sources": [{"source_id": "EXT1", "text_file": str(evidence),
                                            "quote": "The article Metadata example was published in 1999.",
                                            "locator": "paragraph 2"}],
                      "metadata_updates": [{"uid": records[0]["uid"], "fields": {"year": "1999"},
                                            "evidence_ids": ["EXT1"], "reason": "invalid fabricated source claim"}]})
    rejected = work / "rejected"
    run_cli(["run", "--manuscript", str(manuscript), "--library", str(library), "--input-dir", str(work),
             "--plan", str(plan), "--out", str(rejected), "--work", str(work / "tmp-rejected")])
    assert "year = {2020}" in (rejected / "references.bib").read_text(encoding="utf-8")
    assert "1999" not in (rejected / "references.bib").read_text(encoding="utf-8")
    result = json.loads((rejected / "result.json").read_text(encoding="utf-8"))
    assert result["status"] == "partial" and any(row["code"] == "invalid_external_source" for row in result["errors"])


def test_failure_contract(root: Path) -> None:
    work = root / "failure"
    work.mkdir()
    manuscript = work / "manuscript.md"
    manuscript.write_text("Nothing processed.\n", encoding="utf-8")
    library = work / "broken.bib"
    library.write_text("@article{broken,title={Unclosed record}\n", encoding="utf-8")
    case = work / "case.json"
    contract = {"fields": {"case_id": "string", "edited_manuscript": "path", "sources": "array"},
                "unknown_nested": {"must_survive": [1, {"x": True}]}}
    write_json(case, {"case_id": "failure-contract", "manuscript": "manuscript.md", "library": "broken.bib",
                      "output_contract": contract})
    output = work / "out"
    completed = subprocess.run([sys.executable, str(SCRIPT), "run", "--case", str(case), "--input-dir", str(work),
                                "--plan", str(case), "--out", str(output), "--work", str(work / "tmp")],
                               text=True, capture_output=True, timeout=60)
    assert completed.returncode != 0
    result = json.loads((output / "result.json").read_text(encoding="utf-8"))
    assert result["case_id"] == "failure-contract" and result["status"] == "partial"
    assert "edited_manuscript" in result and "sources" in result
    assert result["output_contract"] == contract


def minimal_docx(path: Path) -> None:
    document = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing" mc:Ignorable="w14 wp14"><w:body>
<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>References</w:t></w:r></w:p>
</w:body></w:document>"""
    # Body order is manuscript paragraphs followed by bibliography.
    document = document.replace('<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>References</w:t></w:r></w:p>', """
<w:p><w:r><w:t>Novel </w:t></w:r><w:r><w:rPr><w:i/></w:rPr><w:t>claim.</w:t></w:r><w:r><w:t> Existing [1].</w:t></w:r></w:p>
<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>References</w:t></w:r></w:p>
<w:p><w:r><w:t>[1] Alice Smith. Alpha and beta measurement[J]. Journal of Tests, 2020. DOI: 10.1000/one.</w:t></w:r></w:p>
<w:p><w:pPr><w:pStyle w:val="Normal"/></w:pPr><w:r><w:t>1</w:t></w:r></w:p>""")
    # Replace the last numeric paragraph with section properties; it is a sentinel
    # for preserving package structure, not manuscript content.
    document = document.replace('<w:p><w:pPr><w:pStyle w:val="Normal"/></w:pPr><w:r><w:t>1</w:t></w:r></w:p>',
                                '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>')
    content_types = """<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>"""
    rels = """<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>"""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("word/document.xml", document)
        archive.writestr("custom/sentinel.txt", "preserve-me")


def test_docx(root: Path) -> None:
    work = root / "docx"
    work.mkdir()
    manuscript = work / "manuscript.docx"
    minimal_docx(manuscript)
    library = work / "library.bib"
    library.write_text(library_text(), encoding="utf-8")
    records, _ = read_library(library)
    uid = next(record["uid"] for record in records if record["key"] == "four")
    plan = work / "plan.json"
    write_json(plan, {"bibliography_scope": "cited", "citation_actions": [{"action": "insert", "anchor": "Novel claim.",
                                                                             "placement": "before_terminal_punctuation", "uids": [uid]}]})
    out = work / "out"
    run_cli(["run", "--manuscript", str(manuscript), "--library", str(library), "--input-dir", str(work),
             "--plan", str(plan), "--out", str(out), "--work", str(work / "tmp")])
    artifact = out / "manuscript.docx"
    with zipfile.ZipFile(artifact) as archive:
        assert archive.read("custom/sentinel.txt") == b"preserve-me"
        assert archive.testzip() is None
        document_xml = archive.read("word/document.xml").decode("utf-8")
        for declaration in ("xmlns:mc=", "xmlns:w14=", "xmlns:wp14="):
            assert declaration in document_xml, document_xml[:1000]
        assert 'mc:Ignorable="w14 wp14"' in document_xml
    reopened = DocxDocument(artifact)
    assert reopened.original_text == (out / "manuscript.txt").read_text(encoding="utf-8")
    assert "Novel claim[1]. Existing [2]." in reopened.original_text, reopened.original_text
    assert "[1] Eve Green. Fourth inserted evidence" in reopened.original_text
    result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert result["status"] == "success", result["errors"]

    namespace = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    tabbed = ET.fromstring(f'<w:p xmlns:w="{namespace}"><w:r><w:t>AB</w:t><w:tab/><w:t>CD [1].</w:t></w:r></w:p>')
    try:
        DocxDocument.update_paragraph(tabbed, "AB\tCD [2].")
    except ValueError as exc:
        assert "w:tab" in str(exc)
    else:
        raise AssertionError("tab-containing DOCX edit was not refused")


def execute_tests(root: Path) -> None:
    tests = [test_format_roundtrip, test_end_to_end, test_mapping_and_unnumbered_references,
             test_identity_merge_guards, test_no_doi_positive_merge, test_mixed_verification_ids, test_negative_controls,
             test_metadata_evidence, test_failure_contract, test_docx]
    for test in tests:
        test(root)
        print(f"PASS {test.__name__}")
    print("All citation-ledger synthetic tests passed. No online result is claimed by these tests.")


def main() -> None:
    # --root is useful on hosts whose temporary-directory ACL is managed by a
    # sandbox. The directory must be empty and is retained for inspection.
    if len(sys.argv) > 1 and sys.argv[1] == "--root":
        root = Path(sys.argv[2]).resolve()
        if root.exists() and any(root.iterdir()):
            raise SystemExit("--root must name an empty directory")
        root.mkdir(parents=True, exist_ok=True)
        execute_tests(root)
        return
    with tempfile.TemporaryDirectory(prefix="citation-ledger-selftest-") as temporary:
        execute_tests(Path(temporary))


if __name__ == "__main__":
    main()
