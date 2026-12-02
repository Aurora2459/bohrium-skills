#!/usr/bin/env python3
"""Dependency-free bibliographic record I/O for citation-ledger.

The internal record is a dictionary with uid, key, entrytype, fields and source.
Unknown RIS/EndNote tags are retained as x_ris_*/x_endnote_* fields rather than
being silently discarded. The writers never invent missing metadata.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s<>\"']+", re.I)


def normalise_doi(value: str | None) -> str:
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", str(value)).strip()
    text = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi\s*:\s*)", "", text, flags=re.I)
    match = DOI_RE.search(text)
    if match:
        text = match.group(0)
    # Export formats commonly put sentence/field punctuation after a DOI.
    # Internal punctuation and balanced closing parentheses are retained.
    text = text.rstrip(";,，；。")
    while text.endswith(".") and text.count("/") == 1:
        text = text[:-1]
    while text.endswith(")") and text.count("(") < text.count(")"):
        text = text[:-1]
    return text.casefold()


def normalise_text(value: str | None) -> str:
    text = unicodedata.normalize("NFKD", value or "").casefold()
    # Preserve macro names as identity-bearing tokens: deleting alpha vs beta
    # could silently collapse distinct scientific titles. Escaped symbols
    # receive explicit tokens for the same reason (percent and hash are not equal).
    macro_tokens = {"%": " percent ", "#": " hash ", "&": " ampersand ", "_": " underscore ",
                    "$": " dollar ", "{": " left brace ", "}": " right brace ", "\\": " backslash "}
    def preserve_macro(match: re.Match) -> str:
        token = match.group(1)
        if token in macro_tokens:
            return macro_tokens[token]
        return " " + token + " "
    text = re.sub(r"\\([a-zA-Z]+|.)", preserve_macro, text)
    text = re.sub(r"[{}\[\]_$&]", "", text)
    return " ".join(re.findall(r"[\w]+", text, flags=re.UNICODE))


def decode_text(path: Path) -> tuple[str, str]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            pass
    raise ValueError(f"{path}: neither UTF-8 nor GB18030 decoding succeeded")


def strip_outer_braces(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == "{" and value[-1] == "}":
        depth = 0
        wraps = True
        for i, char in enumerate(value):
            if char == "{" and (i == 0 or value[i - 1] != "\\"):
                depth += 1
            elif char == "}" and (i == 0 or value[i - 1] != "\\"):
                depth -= 1
                if depth == 0 and i != len(value) - 1:
                    wraps = False
                    break
        if wraps:
            return value[1:-1].strip()
    return value


def _bib_entries(text: str) -> list[tuple[str, str]]:
    entries = []
    i = 0
    while True:
        at = text.find("@", i)
        if at < 0:
            break
        match = re.match(r"@\s*([A-Za-z]+)\s*([{(])", text[at:])
        if not match:
            i = at + 1
            continue
        kind = match.group(1).lower()
        opener = match.group(2)
        closer = "}" if opener == "{" else ")"
        start = at + match.end()
        depth = 1
        quote = False
        escaped = False
        j = start
        while j < len(text) and depth:
            char = text[j]
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quote = not quote
            elif not quote:
                if char == opener:
                    depth += 1
                elif char == closer:
                    depth -= 1
            j += 1
        if depth:
            raise ValueError(f"unclosed BibTeX @{kind} entry at character {at}")
        entries.append((kind, text[start:j - 1]))
        i = j
    return entries


def _split_top_level(text: str, delimiter: str = ",") -> list[str]:
    pieces, start, depth, quote, escaped = [], 0, 0, False, False
    for i, char in enumerate(text):
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
        elif char == '"':
            quote = not quote
        elif not quote:
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
            elif char == delimiter and depth == 0:
                pieces.append(text[start:i])
                start = i + 1
    pieces.append(text[start:])
    return pieces


def parse_bib(text: str) -> list[tuple[str, str, dict[str, str]]]:
    parsed = []
    for kind, body in _bib_entries(text):
        if kind in {"comment", "preamble", "string"}:
            continue
        parts = _split_top_level(body)
        if not parts or not parts[0].strip():
            raise ValueError("BibTeX entry has an empty citation key")
        key = parts[0].strip()
        fields: dict[str, str] = {}
        for part in parts[1:]:
            if not part.strip():
                continue
            equals = part.find("=")
            if equals < 1:
                raise ValueError(f"BibTeX {key}: field without '=' near {part[:40]!r}")
            name = part[:equals].strip().lower()
            value = strip_outer_braces(part[equals + 1:].strip())
            fields[name] = re.sub(r"\s+", " ", value).strip()
        parsed.append((kind, key, fields))
    return parsed


RIS_TO_FIELD = {
    "T1": "title", "TI": "title", "TT": "title", "BT": "title",
    "JO": "journal", "JF": "journal", "JA": "journal", "T2": "journal",
    "PY": "year", "Y1": "year", "DA": "date", "VL": "volume", "IS": "number",
    "SP": "pages_start", "EP": "pages_end", "DO": "doi", "UR": "url",
    "SN": "issn_isbn", "AB": "abstract", "N2": "abstract", "N1": "note",
    "PB": "publisher", "CY": "address", "ET": "edition", "M3": "type",
    "LA": "language", "C7": "articlenumber", "DB": "database",
}
ENDNOTE_TO_FIELD = {
    "T": "title", "B": "journal", "J": "journal", "D": "year", "8": "date",
    "V": "volume", "N": "number", "P": "pages", "R": "doi", "U": "url",
    "@": "issn_isbn", "X": "abstract", "I": "publisher", "C": "address",
    "7": "edition", "G": "language", "Z": "note",
}


def _finish_values(fields: dict[str, str]) -> dict[str, str]:
    fields = {k: v.strip() for k, v in fields.items() if str(v).strip()}
    if "year" in fields:
        match = re.search(r"(?:18|19|20|21)\d{2}", fields["year"])
        fields["year"] = match.group(0) if match else fields["year"]
    if "date" in fields and "year" not in fields:
        match = re.search(r"(?:18|19|20|21)\d{2}", fields["date"])
        if match:
            fields["year"] = match.group(0)
    if "pages_start" in fields:
        start = fields.pop("pages_start")
        end = fields.pop("pages_end", "")
        fields["pages"] = start + (("-") + end if end else "")
    if "doi" in fields:
        fields["doi"] = normalise_doi(fields["doi"])
    return fields


def parse_ris(text: str) -> list[tuple[str, str, dict[str, str]]]:
    records, fields, authors, editors, record_type = [], {}, [], [], "misc"
    counter = 0
    last_tag = ""

    def flush() -> None:
        nonlocal fields, authors, editors, record_type, counter
        if not fields and not authors:
            return
        counter += 1
        if authors:
            fields["author"] = " and ".join(authors)
        if editors:
            fields["editor"] = " and ".join(editors)
        fields = _finish_values(fields)
        title_key = normalise_text(fields.get("title"))[:32] or "untitled"
        key = f"ris_{counter}_{title_key}"
        records.append((record_type, key, fields))
        fields, authors, editors, record_type = {}, [], [], "misc"

    for raw in text.splitlines():
        line = raw.rstrip("\r")
        match = re.match(r"^([A-Z][A-Z0-9])  ?- ?(.*)$", line)
        if not match:
            if line.strip() and last_tag and last_tag in fields:
                fields[last_tag] += " " + line.strip()
            continue
        tag, value = match.group(1), match.group(2).strip()
        last_tag = ""
        if tag == "TY":
            if fields or authors:
                flush()
            record_type = {"JOUR": "article", "ART": "article", "BOOK": "book",
                           "CHAP": "incollection", "CONF": "inproceedings",
                           "CPAPER": "inproceedings", "THES": "phdthesis",
                           "RPRT": "techreport", "ELEC": "online",
                           "PREPRINT": "misc"}.get(value.upper(), "misc")
        elif tag == "ER":
            flush()
        elif tag in {"AU", "A1", "A2"}:
            # RIS A2 is normally an editor only for books; preserving it as an
            # author is safer than dropping it when the export is ambiguous.
            authors.append(value)
        elif tag in {"ED", "A3"}:
            editors.append(value)
        elif tag == "KW":
            fields["keywords"] = (fields.get("keywords", "") + " and " + value).strip(" and")
        elif tag in RIS_TO_FIELD:
            name = RIS_TO_FIELD[tag]
            if name in fields and fields[name] != value:
                fields[name] += " || " + value
            else:
                fields[name] = value
            last_tag = name
        else:
            name = f"x_ris_{tag.lower()}"
            fields[name] = (fields.get(name, "") + " || " + value).strip(" |")
            last_tag = name
    flush()
    return records


def parse_endnote(text: str) -> list[tuple[str, str, dict[str, str]]]:
    records, fields, authors, editors, kind, counter = [], {}, [], [], "misc", 0

    def flush() -> None:
        nonlocal fields, authors, editors, kind, counter
        if not fields and not authors and not editors:
            return
        counter += 1
        if authors:
            fields["author"] = " and ".join(authors)
        if editors:
            fields["editor"] = " and ".join(editors)
        fields = _finish_values(fields)
        key = f"enw_{counter}_{normalise_text(fields.get('title'))[:32] or 'untitled'}"
        records.append((kind, key, fields))
        fields, authors, editors, kind = {}, [], [], "misc"

    for line in text.splitlines():
        if not line.strip():
            continue
        match = re.match(r"^%(.)\s?(.*)$", line)
        if not match:
            if "note" in fields:
                fields["note"] += " " + line.strip()
            continue
        tag, value = match.group(1), match.group(2).strip()
        if tag == "0":
            if fields or authors or editors:
                flush()
            kind = {"Journal Article": "article", "Book": "book",
                    "Book Section": "incollection", "Conference Paper": "inproceedings",
                    "Conference Proceedings": "proceedings", "Thesis": "phdthesis",
                    "Report": "techreport", "Web Page": "online"}.get(value, "misc")
        elif tag == "A":
            authors.append(value)
        elif tag == "E":
            editors.append(value)
        elif tag == "K":
            fields["keywords"] = (fields.get("keywords", "") + " and " + value).strip(" and")
        elif tag in ENDNOTE_TO_FIELD:
            fields[ENDNOTE_TO_FIELD[tag]] = value
        else:
            name = f"x_endnote_{tag.lower()}"
            fields[name] = (fields.get(name, "") + " || " + value).strip(" |")
    flush()
    return records


CNKI_MAP = {
    "题名": "title", "标题": "title", "作者": "author", "刊名": "journal",
    "来源": "journal", "年": "year", "年份": "year", "卷": "volume",
    "期": "number", "页码": "pages", "页": "pages", "DOI": "doi",
    "摘要": "abstract", "关键词": "keywords",
    "出版社": "publisher", "出版地": "address", "链接": "url", "网址": "url",
}


def parse_cnki(text: str) -> list[tuple[str, str, dict[str, str]]]:
    # CNKI exports vary. This reader covers the common Chinese labelled form and
    # RefWorks-like records. Unknown labels are retained in x_cnki_* fields.
    if re.search(r"^RT\s+", text, flags=re.M):
        mapped = []
        for block in re.split(r"\n\s*\n", text):
            fields, authors = {}, []
            for line in block.splitlines():
                match = re.match(r"^([A-Z][A-Z0-9])\s+(.*)$", line.strip())
                if not match:
                    continue
                tag, value = match.groups()
                if tag in {"A1", "AU"}:
                    authors.append(value)
                elif tag in {"T1", "TI"}:
                    fields["title"] = value
                elif tag in {"JO", "JF", "T2"}:
                    fields["journal"] = value
                elif tag in {"YR", "PY", "Y1"}:
                    fields["year"] = value
                elif tag in {"VL", "VO"}:
                    fields["volume"] = value
                elif tag in {"IS", "NO"}:
                    fields["number"] = value
                elif tag in {"SP", "OP"}:
                    fields["pages"] = value
                elif tag == "DO":
                    fields["doi"] = value
                elif tag not in {"RT", "SR", "FD", "ID"}:
                    fields[f"x_refworks_{tag.lower()}"] = value
            if authors:
                fields["author"] = " and ".join(authors)
            mapped.append(("article", f"refworks_{len(mapped)+1}", _finish_values(fields)))
        return [row for row in mapped if row[2]]

    records, fields, kind = [], {}, "article"
    for raw in text.splitlines() + ["【题名】"]:
        line = raw.strip()
        match = re.match(r"^[【\[]([^】\]]+)[】\]]\s*[:：]?\s*(.*)$", line)
        if not match:
            if line and "note" in fields:
                fields["note"] += " " + line
            continue
        label, value = match.group(1).strip(), match.group(2).strip()
        if label in {"题名", "标题"} and fields.get("title"):
            records.append((kind, f"cnki_{len(records)+1}", _finish_values(fields)))
            fields, kind = {}, "article"
        name = CNKI_MAP.get(label, "x_cnki_" + normalise_text(label).replace(" ", "_"))
        if name == "author":
            value = " and ".join(x.strip() for x in re.split(r"[;；,，]", value) if x.strip())
        elif name == "keywords":
            value = " and ".join(x.strip() for x in re.split(r"[;；,，]", value) if x.strip())
        fields[name] = value
        if label in {"文献类型", "类型"}:
            kind = "book" if "专著" in value else "article"
    return [(k, key, f) for k, key, f in records if f]


def read_library(path: str | Path) -> tuple[list[dict], dict]:
    source = Path(path).resolve()
    text, encoding = decode_text(source)
    suffix = source.suffix.lower()
    if suffix == ".bib" or re.search(r"@\s*[A-Za-z]+\s*[{(]", text):
        parsed = parse_bib(text)
        detected = "bibtex"
    elif suffix == ".ris" or re.search(r"^TY  ?-", text, flags=re.M):
        parsed = parse_ris(text)
        detected = "ris"
    elif suffix in {".enw", ".endnote"} or re.search(r"^%0\s", text, flags=re.M):
        parsed = parse_endnote(text)
        detected = "endnote"
    else:
        parsed = parse_cnki(text)
        detected = "cnki_or_refworks"
    records, used = [], {}
    for index, (kind, key, fields) in enumerate(parsed, 1):
        base_uid = f"{source.name}::{key}"
        used[base_uid] = used.get(base_uid, 0) + 1
        uid = base_uid if used[base_uid] == 1 else f"{base_uid}#{used[base_uid]}"
        if not fields.get("title") and not fields.get("doi"):
            raise ValueError(f"{source.name} entry {key}: both title and DOI are absent")
        if fields.get("doi"):
            fields["doi"] = normalise_doi(fields["doi"])
        records.append({"uid": uid, "key": key, "entrytype": kind or "misc",
                        "fields": fields, "source": str(source), "source_index": index})
    return records, {"path": str(source), "format": detected, "encoding": encoding,
                     "record_count": len(records)}


def safe_key(value: str) -> str:
    key = re.sub(r"[^A-Za-z0-9_:.+/-]+", "_", value).strip("_")
    if not key:
        key = "record"
    if key[0].isdigit():
        key = "r_" + key
    return key


def write_bib(records: list[dict], path: str | Path) -> None:
    chunks, used = [], set()
    key_map = {}
    for record in records:
        base = safe_key(record.get("key") or record["uid"].split("::")[-1])
        key, number = base, 2
        while key in used:
            key = f"{base}_{number}"
            number += 1
        used.add(key)
        key_map[record["uid"]] = key
        fields = dict(record.get("fields", {}))
        chunks.append("@" + (record.get("entrytype") or "misc") + "{" + key + ",\n" +
                      "".join(f"  {name} = {{{str(value).strip()}}},\n" for name, value in fields.items()
                              if str(value).strip()) + "}")
    Path(path).write_text("\n\n".join(chunks) + ("\n" if chunks else ""), encoding="utf-8")
    return key_map


def _record_doi(record: dict) -> str:
    return normalise_doi(record.get("fields", {}).get("doi"))


def write_ris(records: list[dict], path: str | Path) -> None:
    reverse = {"title": "TI", "journal": "JF", "volume": "VL", "number": "IS",
               "doi": "DO", "url": "UR", "issn_isbn": "SN", "abstract": "AB",
               "publisher": "PB", "address": "CY", "edition": "ET", "language": "LA",
               "articlenumber": "C7", "note": "N1"}
    lines = []
    for record in records:
        fields = record.get("fields", {})
        lines.append("TY  - " + {"article": "JOUR", "book": "BOOK", "incollection": "CHAP",
                                      "inproceedings": "CONF", "phdthesis": "THES",
                                      "techreport": "RPRT", "online": "ELEC"}.get(record.get("entrytype"), "GEN"))
        for author in split_authors(fields.get("author", "")):
            lines.append("AU  - " + clean_tex(author))
        for editor in split_authors(fields.get("editor", "")):
            lines.append("ED  - " + clean_tex(editor))
        if fields.get("year"):
            lines.append("PY  - " + fields["year"])
        for name, value in fields.items():
            if name in {"author", "editor", "year", "date", "keywords", "pages_start", "pages_end"}:
                continue
            if name == "pages":
                pages = re.split(r"\s*[-–—]+\s*", value, maxsplit=1)
                lines.append("SP  - " + pages[0])
                if len(pages) > 1:
                    lines.append("EP  - " + pages[1])
            elif name in reverse:
                serialized = (normalise_doi(str(value)) if name == "doi" else
                              str(value).strip() if name == "url" else clean_tex(str(value)))
                lines.append(f"{reverse[name]}  - {serialized}")
        for name, value in fields.items():
            if name.startswith("x_ris_"):
                for item in str(value).split(" || "):
                    lines.append(name[6:].upper() + "  - " + item)
            elif name.startswith("x_"):
                lines.append("N1  - " + name + ": " + str(value))
        for keyword in re.split(r"\s+and\s+|[;；]", fields.get("keywords", "")):
            if keyword.strip():
                lines.append("KW  - " + keyword.strip())
        lines.extend(["ER  - ", ""])
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def write_endnote(records: list[dict], path: str | Path) -> None:
    reverse = {"title": "T", "journal": "J", "year": "D", "date": "8", "volume": "V",
               "number": "N", "pages": "P", "doi": "R", "url": "U", "issn_isbn": "@",
               "abstract": "X", "publisher": "I", "address": "C", "edition": "7",
               "language": "G", "note": "Z"}
    lines = []
    for record in records:
        fields = record.get("fields", {})
        lines.append("%0 " + {"article": "Journal Article", "book": "Book",
                                    "incollection": "Book Section", "inproceedings": "Conference Paper",
                                    "phdthesis": "Thesis", "techreport": "Report",
                                    "online": "Web Page"}.get(record.get("entrytype"), "Generic"))
        for author in split_authors(fields.get("author", "")):
            lines.append("%A " + clean_tex(author))
        for editor in split_authors(fields.get("editor", "")):
            lines.append("%E " + clean_tex(editor))
        for keyword in re.split(r"\s+and\s+|[;；]", fields.get("keywords", "")):
            if keyword.strip():
                lines.append("%K " + keyword.strip())
        for name, value in fields.items():
            if name in reverse:
                serialized = (normalise_doi(str(value)) if name == "doi" else
                              str(value).strip() if name == "url" else clean_tex(str(value)))
                lines.append("%" + reverse[name] + " " + serialized)
            elif name.startswith("x_endnote_"):
                for item in str(value).split(" || "):
                    lines.append("%" + name[10:].upper() + " " + item)
            elif name.startswith("x_"):
                lines.append("%Z " + name + ": " + str(value))
        lines.append("")
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def split_authors(value: str) -> list[str]:
    return [x.strip() for x in re.split(r"\s+and\s+", value or "", flags=re.I) if x.strip()]


def clean_tex(value: str) -> str:
    text = strip_outer_braces(str(value))
    text = re.sub(r"\\(?:text)?(?:bf|it|emph|mathrm|textrm)\s*\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\[;&,!]", " ", text)
    text = re.sub(r"(?<!\\)[{}]", "", text)
    text = text.replace(r"\{", "{").replace(r"\}", "}")
    text = text.replace("--", "–")
    return text.strip()


def apa_author(author: str) -> str:
    author = clean_tex(author)
    if not author:
        return ""
    if author.startswith("{") and author.endswith("}"):
        return author[1:-1]
    if not re.search(r"\s", author) and re.search(r"[\u4e00-\u9fff]", author):
        return author
    if "," in author:
        family, given = author.split(",", 1)
    else:
        pieces = author.split()
        family, given = pieces[-1], " ".join(pieces[:-1])
    initials = " ".join((part[0].upper() + ".") for part in re.findall(r"[\w]+", given) if part)
    return f"{family.strip()}, {initials}".strip()


def author_list(record: dict, style: str) -> str:
    authors = split_authors(record.get("fields", {}).get("author", ""))
    if not authors:
        return ""
    if style == "apa":
        converted = [apa_author(x) for x in authors]
        if len(converted) == 1:
            return converted[0]
        if len(converted) <= 20:
            return ", ".join(converted[:-1]) + ", & " + converted[-1]
        return ", ".join(converted[:19]) + ", … " + converted[-1]
    converted = [clean_tex(x) for x in authors]
    if len(converted) > 3:
        return ", ".join(converted[:3]) + ", et al."
    return ", ".join(converted)


def format_reference(record: dict, style: str = "gbt7714") -> str:
    fields = record.get("fields", {})
    title = clean_tex(fields.get("title", "")) or "[题名缺失]"
    year = clean_tex(fields.get("year", ""))
    authors = author_list(record, style)
    doi = _record_doi(record)
    journal = clean_tex(fields.get("journal", fields.get("booktitle", "")))
    volume = clean_tex(fields.get("volume", ""))
    number = clean_tex(fields.get("number", ""))
    pages = clean_tex(fields.get("pages", fields.get("articlenumber", "")))
    publisher = clean_tex(fields.get("publisher", ""))
    url = str(fields.get("url", "")).strip()
    kind = record.get("entrytype", "misc")
    if style == "apa":
        author_year = (authors + " " if authors else "") + (f"({year})." if year else "(n.d.).")
        text = f"{author_year} {title}."
        if kind == "article" or journal:
            vi = volume + (f"({number})" if number else "")
            bits = ", ".join(x for x in ["*" + journal + "*" if journal else "", "*" + volume + "*" if volume else ""] if x)
            if number:
                bits += f"({number})"
            if pages:
                bits += (", " if bits else "") + pages
            if bits:
                text += " " + bits + "."
        elif publisher:
            text += " " + publisher + "."
        if doi:
            text += " https://doi.org/" + doi
        elif url:
            text += " " + url
        return text.strip()
    marker = {"article": "J", "book": "M", "incollection": "M", "inproceedings": "C",
              "proceedings": "C", "phdthesis": "D", "mastersthesis": "D",
              "techreport": "R", "online": "EB/OL"}.get(kind, "Z")
    author_prefix = (authors + (" " if authors.endswith((".", "。", "!", "?", "！", "？")) else ". ")) if authors else ""
    text = author_prefix + title + f"[{marker}]"
    if journal:
        text += ". " + journal
    if year:
        text += ", " + year
    if volume:
        text += ", " + volume
    if number:
        text += "(" + number + ")"
    if pages:
        text += ": " + pages
    if publisher and not journal:
        text += ". " + publisher
    if not text.endswith((".", "。")):
        text += "."
    if doi:
        text += " DOI: " + doi + "."
    elif url:
        text += " " + url + "."
    return text.strip()
