#!/usr/bin/env python3
"""Small, standard-library DOCX adapter used by citation-ledger.

Only visible w:t text is changed. Paragraph/run properties, relationships,
media, footnotes and all other package members are copied without modification.
"""
from __future__ import annotations

import copy
import difflib
import io
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import quoteattr

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML = "http://www.w3.org/XML/1998/namespace"
ET.register_namespace("w", W)


def qn(name: str) -> str:
    return "{" + W + "}" + name


class DocxDocument:
    def __init__(self, path: str | Path):
        self.path = Path(path).resolve()
        try:
            with zipfile.ZipFile(self.path) as archive:
                self.document_xml = archive.read("word/document.xml")
        except (OSError, KeyError, zipfile.BadZipFile) as exc:
            raise ValueError(f"invalid or unsupported DOCX {self.path}: {exc}") from exc
        self.namespaces = []
        for _, declaration in ET.iterparse(io.BytesIO(self.document_xml), events=("start-ns",)):
            prefix, uri = declaration
            self.namespaces.append((prefix or "", uri))
            if prefix != "xml" and not re.fullmatch(r"ns\d+", prefix or ""):
                ET.register_namespace(prefix or "", uri)
        self.root = ET.fromstring(self.document_xml)
        body = self.root.find(qn("body"))
        if body is None:
            raise ValueError("DOCX has no word/document.xml body")
        self.body = body
        self.paragraphs = list(body.iter(qn("p")))
        self.original_text = "\n".join(self.text_of(p) for p in self.paragraphs)
        self.has_breaks = any(next(p.iter(qn("br")), None) is not None for p in self.paragraphs)
        self.has_fields = any(next(p.iter(qn("instrText")), None) is not None for p in self.paragraphs)

    @staticmethod
    def text_of(paragraph: ET.Element) -> str:
        pieces = []
        for node in paragraph.iter():
            if node.tag == qn("t"):
                pieces.append(node.text or "")
            elif node.tag == qn("tab"):
                pieces.append("\t")
        return "".join(pieces)

    @staticmethod
    def _set_node_text(node: ET.Element, value: str) -> None:
        node.text = value
        if value[:1].isspace() or value[-1:].isspace():
            node.set("{" + XML + "}space", "preserve")
        elif "{" + XML + "}space" in node.attrib:
            del node.attrib["{" + XML + "}space"]

    @classmethod
    def _replace_span(cls, nodes: list[ET.Element], start: int, end: int, replacement: str) -> None:
        if not nodes:
            return
        lengths = [len(node.text or "") for node in nodes]
        cumulative, total = [], 0
        for length in lengths:
            cumulative.append(total)
            total += length
        start, end = max(0, start), min(total, end)
        if start == end:
            if not total:
                cls._set_node_text(nodes[0], replacement)
                return
            index = len(nodes) - 1 if start == total else next(
                i for i, base in enumerate(cumulative) if base <= start < base + lengths[i])
            local = start - cumulative[index]
            original = nodes[index].text or ""
            cls._set_node_text(nodes[index], original[:local] + replacement + original[local:])
            return
        first = next(i for i, base in enumerate(cumulative) if base <= start < base + lengths[i])
        last = next(i for i, base in enumerate(cumulative) if base < end <= base + lengths[i])
        first_base, last_base = cumulative[first], cumulative[last]
        first_text, last_text = nodes[first].text or "", nodes[last].text or ""
        local_start, local_end = start - first_base, end - last_base
        if first == last:
            cls._set_node_text(nodes[first], first_text[:local_start] + replacement + first_text[local_end:])
            return
        cls._set_node_text(nodes[first], first_text[:local_start] + replacement)
        for index in range(first + 1, last):
            cls._set_node_text(nodes[index], "")
        cls._set_node_text(nodes[last], last_text[local_end:])

    @classmethod
    def update_paragraph(cls, paragraph: ET.Element, new_text: str) -> None:
        nodes = list(paragraph.iter(qn("t")))
        old_text = cls.text_of(paragraph)
        if old_text == new_text:
            return
        if next(paragraph.iter(qn("tab")), None) is not None:
            raise ValueError("citation edits in a DOCX paragraph containing w:tab are refused: text-node offsets would be unsafe")
        if not nodes:
            run = ET.SubElement(paragraph, qn("r"))
            nodes = [ET.SubElement(run, qn("t"))]
        matcher = difflib.SequenceMatcher(None, old_text, new_text, autojunk=False)
        edits = []
        for operation, i1, i2, j1, j2 in matcher.get_opcodes():
            if operation != "equal":
                edits.append((i1, i2, new_text[j1:j2]))
        for start, end, replacement in reversed(edits):
            cls._replace_span(nodes, start, end, replacement)

    @classmethod
    def replace_whole_paragraph(cls, paragraph: ET.Element, text: str) -> None:
        # Used only for newly regenerated bibliography paragraphs. Retain pPr
        # and the first run's rPr, while discarding stale field/hyperlink text.
        prototype_rpr = paragraph.find(".//" + qn("rPr"))
        for child in list(paragraph):
            if child.tag != qn("pPr"):
                paragraph.remove(child)
        run = ET.SubElement(paragraph, qn("r"))
        if prototype_rpr is not None:
            run.append(copy.deepcopy(prototype_rpr))
        node = ET.SubElement(run, qn("t"))
        cls._set_node_text(node, text)

    def save_components(self, destination: str | Path, prefix: str, reference_block: str,
                        suffix: str, original_ref_start: int, original_ref_end: int) -> None:
        destination = Path(destination).resolve()
        original_count = len(self.paragraphs)
        if not (0 <= original_ref_start <= original_ref_end <= original_count):
            raise ValueError("DOCX reference paragraph range is invalid")
        prefix_lines = prefix.split("\n") if prefix else []
        suffix_lines = suffix.split("\n") if suffix else []
        # A trailing newline belongs to the joiner between paragraph components,
        # not to an extra Word paragraph.
        if prefix.endswith("\n") and prefix_lines and prefix_lines[-1] == "":
            prefix_lines.pop()
        if suffix.startswith("\n") and suffix_lines and suffix_lines[0] == "":
            suffix_lines.pop(0)
        if suffix.endswith("\n") and suffix_lines and suffix_lines[-1] == "":
            suffix_lines.pop()
        expected_prefix = original_ref_start
        expected_suffix = original_count - original_ref_end
        if len(prefix_lines) != expected_prefix or len(suffix_lines) != expected_suffix:
            raise ValueError(
                f"DOCX paragraph alignment failed: prefix {len(prefix_lines)}/{expected_prefix}, "
                f"suffix {len(suffix_lines)}/{expected_suffix}")
        for paragraph, new_text in zip(self.paragraphs[:original_ref_start], prefix_lines):
            self.update_paragraph(paragraph, new_text)
        for paragraph, new_text in zip(self.paragraphs[original_ref_end:], suffix_lines):
            self.update_paragraph(paragraph, new_text)

        old_refs = self.paragraphs[original_ref_start:original_ref_end]
        new_lines = reference_block.splitlines() if reference_block else []
        if old_refs:
            parent_map = {child: parent for parent in self.root.iter() for child in parent}
            first_parent = parent_map[old_refs[0]]
            if first_parent is not self.body:
                raise ValueError("bibliography inside a table/text box is not automatically replaced in DOCX")
            insertion = list(first_parent).index(old_refs[0])
            prototype = old_refs[-1] if len(old_refs) > 1 else old_refs[0]
            new_paragraphs = []
            for line in new_lines:
                paragraph = copy.deepcopy(prototype)
                self.replace_whole_paragraph(paragraph, line)
                new_paragraphs.append(paragraph)
            for paragraph in old_refs:
                first_parent.remove(paragraph)
            for offset, paragraph in enumerate(new_paragraphs):
                first_parent.insert(insertion + offset, paragraph)
        elif new_lines:
            insertion = len(self.body) - 1 if len(self.body) and self.body[-1].tag == qn("sectPr") else len(self.body)
            prototype = self.paragraphs[-1] if self.paragraphs else ET.Element(qn("p"))
            for offset, line in enumerate(new_lines):
                paragraph = copy.deepcopy(prototype)
                self.replace_whole_paragraph(paragraph, line)
                self.body.insert(insertion + offset, paragraph)
        xml_bytes = ET.tostring(self.root, encoding="utf-8", xml_declaration=True)
        # ElementTree drops declarations used only inside mc:Ignorable values.
        # Reattach all original root-scope namespace declarations so those
        # prefixes cannot become undeclared on an ordinary Word document.
        declaration = xml_bytes.decode("utf-8")
        root_end = declaration.find(">", declaration.find("<w:document"))
        root_tag = declaration[declaration.find("<w:document"):root_end]
        additions = []
        for prefix, uri in self.namespaces:
            name = "xmlns" if not prefix else "xmlns:" + prefix
            if not re.search(r"(?:^|\s)" + re.escape(name) + r"\s*=", root_tag):
                additions.append(" " + name + "=" + quoteattr(uri))
        if additions:
            declaration = declaration[:root_end] + "".join(additions) + declaration[root_end:]
            xml_bytes = declaration.encode("utf-8")
        with zipfile.ZipFile(self.path) as source, zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as target:
            for item in source.infolist():
                data = xml_bytes if item.filename == "word/document.xml" else source.read(item.filename)
                target.writestr(item, data)
