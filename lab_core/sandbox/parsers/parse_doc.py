#!/usr/bin/env python3
"""Parse a document file to text. Runs *inside* the sandbox container.

Usage:
    parse-doc {docx|pdf|pptx|xlsx} <path>

Lives in the image so the host never reads attacker-controlled file content
through pdfplumber / pandas / markitdown. The harness invokes this via
`sandbox.exec` and captures stdout.

IMPORTANT: Keep this module free of `lab_core.*` imports so it can execute as
`/usr/local/bin/parse-doc` inside the sandbox container (where `lab_core` is
not installed) while also being importable by `lab_core.evaluation.scoring` on
the host as the single source of truth for `.docx` and `.xlsx` preparation.

Exit codes:
    0 — parsed; text on stdout
    1 — error; message on stderr
"""

from __future__ import annotations

import datetime as _dt
import io
import math
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable
from pathlib import Path

import openpyxl
from openpyxl.cell.cell import Cell as _OpenpyxlCell
from openpyxl.utils.cell import column_index_from_string, coordinate_to_tuple
import pandas as pd
import pdfplumber
from markitdown import MarkItDown

# ── DOCX Preparation (Sentinel, Tracked-Change Attrs & Word w:numPr) ──

DOCX_START = "LAB-DOCUMENT-START"
_DOCX_START = DOCX_START
_DOCX_BODY_TAG_RE = re.compile(rb"<w:body\b[^>]*>")
_DOCX_CHANGE_TAG_RE = re.compile(rb"""(<w:(?:ins|del|moveFrom|moveTo)\b)((?:[^>"']|"[^"]*"|'[^']*')*>)""")
_DOCX_CHANGE_DEFAULTS = (
    (re.compile(rb"\bw:id\s*="), b' w:id="0"'),
    (re.compile(rb"\bw:author\s*="), b' w:author=""'),
)

_W_NS_URI = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W = f"{{{_W_NS_URI}}}"
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
_MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_HEADING_NAME_RE = re.compile(r"^heading\s*[1-9]$", re.IGNORECASE)
_PLACEHOLDER_RE = re.compile(r"%([1-9])")

for _prefix, _uri in (
    ("w", _W_NS_URI),
    ("r", "http://schemas.openxmlformats.org/officeDocument/2006/relationships"),
    ("mc", "http://schemas.openxmlformats.org/markup-compatibility/2006"),
    ("wp", "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"),
    ("a", "http://schemas.openxmlformats.org/drawingml/2006/main"),
    ("pic", "http://schemas.openxmlformats.org/drawingml/2006/picture"),
    ("v", "urn:schemas-microsoft-com:vml"),
    ("o", "urn:schemas-microsoft-com:office:office"),
    ("m", "http://schemas.openxmlformats.org/officeDocument/2006/math"),
    ("w14", "http://schemas.microsoft.com/office/word/2010/wordml"),
    ("w15", "http://schemas.microsoft.com/office/word/2012/wordml"),
):
    ET.register_namespace(_prefix, _uri)


def _int_to_roman(n: int) -> str:
    if n <= 0:
        return str(n)
    out: list[str] = []
    for val, sym in (
        (1000, "M"), (900, "CM"), (500, "D"), (400, "CD"),
        (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
        (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"),
    ):
        while n >= val:
            out.append(sym)
            n -= val
    return "".join(out)


def _int_to_letter(n: int) -> str:
    if n <= 0:
        return str(n)
    idx = (n - 1) % 26
    repeat = ((n - 1) // 26) + 1
    return chr(ord("a") + idx) * repeat


def _format_word_num(n: int, num_fmt: str) -> str:
    if num_fmt == "decimal":
        return str(n)
    if num_fmt == "decimalZero":
        return f"{n:02d}"
    if num_fmt == "upperRoman":
        return _int_to_roman(n)
    if num_fmt == "lowerRoman":
        return _int_to_roman(n).lower()
    if num_fmt == "upperLetter":
        return _int_to_letter(n).upper()
    if num_fmt == "lowerLetter":
        return _int_to_letter(n)
    if num_fmt == "ordinal":
        suffix = "th" if 11 <= (n % 100) <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        return f"{n}{suffix}"
    return str(n)


def _visible_paragraph_text(para: ET.Element, *, include_deletions: bool) -> str:
    """Extract paragraph text visible under the selected track-changes mode."""
    chunks: list[str] = []

    def walk(node: ET.Element) -> None:
        tag = node.tag
        if tag in (f"{_W}pPr", _MC_FALLBACK, f"{_W}instrText"):
            return
        if not include_deletions and tag in (f"{_W}del", f"{_W}moveFrom"):
            return
        if tag == f"{_W}t" and node.text:
            chunks.append(node.text)
        elif include_deletions and tag == f"{_W}delText" and node.text:
            chunks.append(node.text)
        elif tag == f"{_W}tab":
            chunks.append("\t")
        elif tag in (f"{_W}br", f"{_W}cr"):
            chunks.append("\n")
        for child in node:
            walk(child)

    for child in para:
        walk(child)
    return "".join(chunks)


def _iter_body_paragraphs(root: ET.Element, *, include_deletions: bool) -> list[ET.Element]:
    """Return body paragraphs in document order, skipping fallback/revision-property subtrees."""
    body = root.find(f"{_W}body")
    if body is None:
        return []
    paragraphs: list[ET.Element] = []
    skip_containers = {_MC_FALLBACK, f"{_W}pPrChange", f"{_W}sectPrChange", f"{_W}rPrChange"}
    if not include_deletions:
        skip_containers = skip_containers | {f"{_W}del", f"{_W}moveFrom"}

    def walk(node: ET.Element) -> None:
        if node.tag in skip_containers:
            return
        if node.tag == f"{_W}p":
            paragraphs.append(node)
            return
        for child in node:
            walk(child)

    walk(body)
    return paragraphs


def _materialize_docx_numbering(
    doc_bytes: bytes,
    numbering_bytes: bytes,
    styles_bytes: bytes | None,
    *,
    track_changes: str,
) -> bytes | None:
    """Materialize Word `w:numPr` labels that pandoc drops into `word/document.xml`.

    Pandoc discards all `w:numPr` numbering on headings (`Heading1`..`Heading9` /
    `w:outlineLvl`) and collapses composite or custom-prefix list formats (such as
    `Section 3.%1`, `Clause %1.`, or `%1.%2`) into plain `1.` items. Simple
    single-level non-heading lists (`%1.`, `(%1)`, `%1)`) and bullets are left to
    pandoc so existing list rendering stays unchanged.

    Returns updated UTF-8 XML bytes when at least one paragraph was materialized,
    or `None` when no paragraph needed materialization.
    """
    nroot = ET.fromstring(numbering_bytes)
    droot = ET.fromstring(doc_bytes)
    sroot = ET.fromstring(styles_bytes) if styles_bytes else None

    styles: dict[str, dict] = {}
    if sroot is not None:
        for st in sroot.findall(f"{_W}style"):
            if st.get(f"{_W}type") != "paragraph":
                continue
            sid = st.get(f"{_W}styleId")
            if not sid:
                continue
            name_el = st.find(f"{_W}name")
            based_el = st.find(f"{_W}basedOn")
            ppr = st.find(f"{_W}pPr")
            outline = num_id = ilvl = None
            if ppr is not None:
                ol_el = ppr.find(f"{_W}outlineLvl")
                if ol_el is not None:
                    outline = ol_el.get(f"{_W}val")
                np_el = ppr.find(f"{_W}numPr")
                if np_el is not None:
                    ni_el = np_el.find(f"{_W}numId")
                    il_el = np_el.find(f"{_W}ilvl")
                    if ni_el is not None:
                        num_id = ni_el.get(f"{_W}val")
                    if il_el is not None:
                        ilvl = il_el.get(f"{_W}val")
            styles[sid] = {
                "name": name_el.get(f"{_W}val", "") if name_el is not None else "",
                "basedOn": based_el.get(f"{_W}val") if based_el is not None else None,
                "outline": outline,
                "num_id": num_id,
                "ilvl": ilvl,
            }

    def resolve_style(sid: str | None) -> tuple[bool, str | None, str | None]:
        seen: set[str] = set()
        is_heading = False
        outline = num_id = ilvl = None
        cur = sid
        while cur and cur in styles and cur not in seen:
            seen.add(cur)
            st = styles[cur]
            if outline is None and st["outline"] is not None:
                outline = st["outline"]
            if num_id is None and st["num_id"] is not None:
                num_id = st["num_id"]
            if ilvl is None and st["ilvl"] is not None:
                ilvl = st["ilvl"]
            if _HEADING_NAME_RE.match(cur) or _HEADING_NAME_RE.match(st["name"]):
                is_heading = True
            cur = st["basedOn"]
        if outline is not None:
            is_heading = outline in {str(i) for i in range(9)}
        return is_heading, num_id, ilvl

    abstract_nums: dict[str, dict] = {}
    pstyle_to_ilvl: dict[tuple[str, str], int] = {}
    for an in nroot.findall(f"{_W}abstractNum"):
        aid = an.get(f"{_W}abstractNumId")
        if not aid:
            continue
        link_el = an.find(f"{_W}numStyleLink")
        lvls: dict[int, dict] = {}
        for lv in an.findall(f"{_W}lvl"):
            raw_ilvl = lv.get(f"{_W}ilvl", "0")
            if not raw_ilvl.isdigit():
                continue
            idx = int(raw_ilvl)
            start_el = lv.find(f"{_W}start")
            start_raw = start_el.get(f"{_W}val", "1") if start_el is not None else "1"
            start_val = int(start_raw) if start_raw.lstrip("-").isdigit() else 1
            fmt_el = lv.find(f"{_W}numFmt")
            txt_el = lv.find(f"{_W}lvlText")
            rst_el = lv.find(f"{_W}lvlRestart")
            rst_raw = rst_el.get(f"{_W}val", "") if rst_el is not None else ""
            pst_el = lv.find(f"{_W}pStyle")
            pst_val = pst_el.get(f"{_W}val") if pst_el is not None else None
            if pst_val:
                pstyle_to_ilvl[(aid, pst_val)] = idx
            lvls[idx] = {
                "start": start_val,
                "numFmt": fmt_el.get(f"{_W}val", "decimal") if fmt_el is not None else "decimal",
                "lvlText": txt_el.get(f"{_W}val", "") if txt_el is not None else "",
                "restart": int(rst_raw) if rst_raw.isdigit() else None,
                "isLgl": lv.find(f"{_W}isLgl") is not None,
            }
        abstract_nums[aid] = {
            "lvls": lvls,
            "numStyleLink": link_el.get(f"{_W}val") if link_el is not None else None,
        }

    nums: dict[str, dict] = {}
    for nm in nroot.findall(f"{_W}num"):
        nid = nm.get(f"{_W}numId")
        aid_el = nm.find(f"{_W}abstractNumId")
        if not nid or aid_el is None:
            continue
        aid = aid_el.get(f"{_W}val", "")
        overrides: dict[int, dict] = {}
        start_overrides: dict[int, int] = {}
        for ov in nm.findall(f"{_W}lvlOverride"):
            raw_ilvl = ov.get(f"{_W}ilvl", "0")
            if not raw_ilvl.isdigit():
                continue
            idx = int(raw_ilvl)
            so_el = ov.find(f"{_W}startOverride")
            if so_el is not None:
                so_raw = so_el.get(f"{_W}val", "")
                if so_raw.lstrip("-").isdigit():
                    start_overrides[idx] = int(so_raw)
            lv = ov.find(f"{_W}lvl")
            if lv is not None:
                start_el = lv.find(f"{_W}start")
                start_raw = start_el.get(f"{_W}val", "") if start_el is not None else ""
                fmt_el = lv.find(f"{_W}numFmt")
                txt_el = lv.find(f"{_W}lvlText")
                rst_el = lv.find(f"{_W}lvlRestart")
                rst_raw = rst_el.get(f"{_W}val", "") if rst_el is not None else ""
                overrides[idx] = {
                    "start": int(start_raw) if start_raw.lstrip("-").isdigit() else None,
                    "numFmt": fmt_el.get(f"{_W}val") if fmt_el is not None else None,
                    "lvlText": txt_el.get(f"{_W}val") if txt_el is not None else None,
                    "restart": int(rst_raw) if rst_raw.isdigit() else None,
                    "isLgl": True if lv.find(f"{_W}isLgl") is not None else None,
                }
        nums[nid] = {"aid": aid, "overrides": overrides, "start_overrides": start_overrides}

    for aid, info in abstract_nums.items():
        link = info["numStyleLink"]
        if link and not info["lvls"] and link in styles:
            _, linked_nid, _ = resolve_style(link)
            if linked_nid and linked_nid in nums:
                target_aid = nums[linked_nid]["aid"]
                if target_aid in abstract_nums:
                    info["lvls"] = dict(abstract_nums[target_aid]["lvls"])
                    for (taid, pst), idx in list(pstyle_to_ilvl.items()):
                        if taid == target_aid:
                            pstyle_to_ilvl.setdefault((aid, pst), idx)

    def effective_lvl(nid: str, ilvl: int) -> dict | None:
        ninfo = nums.get(nid)
        if not ninfo:
            return None
        ainfo = abstract_nums.get(ninfo["aid"])
        if not ainfo or ilvl not in ainfo["lvls"]:
            return None
        lvl = dict(ainfo["lvls"][ilvl])
        if ilvl in ninfo["overrides"]:
            for k, v in ninfo["overrides"][ilvl].items():
                if v is not None:
                    lvl[k] = v
        if ilvl in ninfo["start_overrides"]:
            lvl["start"] = ninfo["start_overrides"][ilvl]
        return lvl

    include_deletions = track_changes != "accept"
    counters: dict[tuple[str, int], int] = {}
    changed = False

    for para in _iter_body_paragraphs(droot, include_deletions=include_deletions):
        ppr = para.find(f"{_W}pPr")
        if not include_deletions and ppr is not None and ppr.find(f"{_W}rPr/{_W}del") is not None:
            continue

        sid = direct_nid = direct_ilvl = direct_ol = None
        if ppr is not None:
            ps_el = ppr.find(f"{_W}pStyle")
            if ps_el is not None:
                sid = ps_el.get(f"{_W}val")
            ol_el = ppr.find(f"{_W}outlineLvl")
            if ol_el is not None:
                direct_ol = ol_el.get(f"{_W}val")
            np_el = ppr.find(f"{_W}numPr")
            if np_el is not None:
                ni_el = np_el.find(f"{_W}numId")
                il_el = np_el.find(f"{_W}ilvl")
                if ni_el is not None:
                    direct_nid = ni_el.get(f"{_W}val")
                if il_el is not None:
                    direct_ilvl = il_el.get(f"{_W}val")

        is_heading, st_nid, st_ilvl = resolve_style(sid)
        if direct_ol is not None:
            is_heading = direct_ol in {str(i) for i in range(9)}

        nid = direct_nid if direct_nid is not None else st_nid
        if not nid or nid == "0" or nid not in nums:
            continue
        aid = nums[nid]["aid"]

        if direct_ilvl is not None and direct_ilvl.isdigit():
            ilvl = int(direct_ilvl)
        elif direct_nid is not None:
            ilvl = pstyle_to_ilvl.get((aid, sid), 0) if sid else 0
        elif st_ilvl is not None and st_ilvl.isdigit():
            ilvl = int(st_ilvl)
        else:
            ilvl = pstyle_to_ilvl.get((aid, sid), 0) if sid else 0

        lvl = effective_lvl(nid, ilvl)
        if not lvl:
            continue
        fmt = lvl["numFmt"]
        ltxt = lvl["lvlText"]
        if fmt in ("bullet", "none") or not ltxt:
            continue

        visible = _visible_paragraph_text(para, include_deletions=include_deletions)
        if not visible.strip():
            continue

        key = (nid, ilvl)
        if key not in counters:
            counters[key] = lvl["start"]
        else:
            counters[key] += 1

        for knid, kilvl in list(counters):
            if knid == nid and kilvl > ilvl:
                klvl = effective_lvl(nid, kilvl)
                restart = klvl["restart"] if klvl else None
                if restart is None:
                    del counters[(knid, kilvl)]
                elif restart > 0 and ilvl <= restart - 1:
                    del counters[(knid, kilvl)]

        def render_placeholder(match: re.Match[str]) -> str:
            ref_lvl = int(match.group(1)) - 1
            ref_cfg = effective_lvl(nid, ref_lvl) or {"start": 1, "numFmt": "decimal"}
            val = counters.get((nid, ref_lvl), ref_cfg["start"])
            use_fmt = "decimal" if (lvl["isLgl"] and ref_lvl < ilvl) else ref_cfg["numFmt"]
            return _format_word_num(val, use_fmt)

        rendered = _PLACEHOLDER_RE.sub(render_placeholder, ltxt).strip()
        if not rendered:
            continue

        simple_single_level = (
            not is_heading
            and ltxt in (f"%{ilvl + 1}.", f"(%{ilvl + 1})", f"%{ilvl + 1})")
            and fmt in ("decimal", "lowerLetter", "upperLetter", "lowerRoman", "upperRoman")
        )
        if simple_single_level:
            continue

        if ppr is None:
            ppr = ET.Element(f"{_W}pPr")
            para.insert(0, ppr)
        np_el = ppr.find(f"{_W}numPr")
        if np_el is None:
            np_el = ET.SubElement(ppr, f"{_W}numPr")
        else:
            for child in list(np_el):
                np_el.remove(child)
        ni_el = ET.SubElement(np_el, f"{_W}numId")
        ni_el.set(f"{_W}val", "0")

        if not visible.lstrip().startswith(rendered):
            run_el = ET.Element(f"{_W}r")
            text_el = ET.SubElement(run_el, f"{_W}t")
            text_el.set(_XML_SPACE, "preserve")
            text_el.text = f"{rendered} "
            insert_at = list(para).index(ppr) + 1
            para.insert(insert_at, run_el)
        changed = True

    if not changed:
        return None
    return ET.tostring(droot, encoding="utf-8", xml_declaration=True)


def prepare_docx_for_pandoc(path: Path, folder: Path, *, track_changes: str = "accept") -> Path:
    """Write a temporary `.docx` copy preserving leading metadata styles, tracked
    changes missing `w:id`/`w:author`, and Word `w:numPr` heading/composite numbers."""
    def add_missing_attributes(tag: re.Match[bytes]) -> bytes:
        name, attributes = tag.groups()
        missing = (default for given, default in _DOCX_CHANGE_DEFAULTS if not given.search(attributes))
        return name + b"".join(missing) + attributes

    start = f"<w:p><w:r><w:t>{DOCX_START}</w:t></w:r></w:p>".encode()
    copy = folder / "document.docx"
    try:
        with zipfile.ZipFile(path) as source:
            names = set(source.namelist())
            materialized_doc: bytes | None = None
            if "word/document.xml" in names and "word/numbering.xml" in names:
                try:
                    styles_bytes = source.read("word/styles.xml") if "word/styles.xml" in names else None
                    materialized_doc = _materialize_docx_numbering(
                        source.read("word/document.xml"),
                        source.read("word/numbering.xml"),
                        styles_bytes,
                        track_changes=track_changes,
                    )
                except Exception:
                    materialized_doc = None

            with zipfile.ZipFile(copy, "w") as target:
                for part in source.infolist():
                    if part.filename == "word/document.xml" and materialized_doc is not None:
                        content = materialized_doc
                    else:
                        content = source.read(part)
                    if part.filename.startswith("word/") and part.filename.endswith(".xml"):
                        content = _DOCX_CHANGE_TAG_RE.sub(add_missing_attributes, content)
                        content = _DOCX_BODY_TAG_RE.sub(lambda tag: tag[0] + start, content, count=1)
                    target.writestr(part.filename, content)
    except Exception:
        return path
    return copy


# Backward-compatible alias.
_copy_docx_for_pandoc = prepare_docx_for_pandoc


# ── XLSX Extraction (Dual-Pass Uncached Formula & `=`-Note Recovery) ──

class _FormulaError(Exception):
    """Raised when an uncached Excel formula cannot be evaluated statically."""


_TOKEN_SPEC = re.compile(
    r"""
    \s*(?:
        (?P<STR>"(?:[^"]|"")*")
      | (?P<SHEET_REF>(?:'(?:[^']|'')+'|[A-Za-z0-9_.\[\]]+)!\$?[A-Za-z]{1,3}\$?[0-9]+(?::\$?[A-Za-z]{1,3}\$?[0-9]+)?)
      | (?P<RANGE>\$?[A-Za-z]{1,3}\$?[0-9]+:\$?[A-Za-z]{1,3}\$?[0-9]+)
      | (?P<NUM>(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?)
      | (?P<OP><=|>=|<>|[+\-*/^&=<>%,()])
      | (?P<IDENT>\$?[A-Za-z_][A-Za-z0-9_.$]*)
    )
    """,
    re.VERBOSE,
)
_CELL_COORD_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?([1-9][0-9]*)$")


def _tokenize_formula(expr: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    n = len(expr)
    while pos < n:
        if expr[pos].isspace():
            pos += 1
            continue
        m = _TOKEN_SPEC.match(expr, pos)
        if m is None or m.end() == pos:
            raise _FormulaError(f"unexpected character in {expr!r} at {pos}")
        kind = m.lastgroup
        assert kind is not None
        val = m.group(kind)
        tokens.append((kind, val))
        pos = m.end()
    return tokens


def _as_number(val: object) -> float:
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if isinstance(val, (int, float)):
        if isinstance(val, float) and math.isnan(val):
            return 0.0
        return float(val)
    if val is None or val == "":
        return 0.0
    if isinstance(val, (_dt.datetime, _dt.date)):
        base = _dt.date(1899, 12, 30)
        d = val.date() if isinstance(val, _dt.datetime) else val
        return float((d - base).days)
    if isinstance(val, str):
        cleaned = val.strip().replace(",", "")
        if cleaned.startswith("$"):
            cleaned = cleaned[1:].strip()
        try:
            return float(cleaned)
        except ValueError as exc:
            raise _FormulaError(f"non-numeric value {val!r}") from exc
    raise _FormulaError(f"unsupported value {val!r}")


def _is_number_value(val: object) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and not (
        isinstance(val, float) and math.isnan(val)
    )


def _flatten_values(items: list[object]) -> list[object]:
    flat: list[object] = []
    for item in items:
        if isinstance(item, list):
            flat.extend(_flatten_values(item))
        else:
            flat.append(item)
    return flat


def _matches_excel_criteria(val: object, criterion: object) -> bool:
    if isinstance(criterion, str):
        crit = criterion.strip()
        for op in ("<>", "<=", ">=", "<", ">", "="):
            if crit.startswith(op):
                rhs_raw = crit[len(op):].strip()
                try:
                    rhs_num = float(rhs_raw)
                    lhs_num = _as_number(val)
                    return {
                        "<>": lhs_num != rhs_num,
                        "<=": lhs_num <= rhs_num,
                        ">=": lhs_num >= rhs_num,
                        "<": lhs_num < rhs_num,
                        ">": lhs_num > rhs_num,
                        "=": lhs_num == rhs_num,
                    }[op]
                except (_FormulaError, ValueError):
                    lhs_s = "" if val is None else str(val).lower()
                    rhs_s = rhs_raw.lower()
                    return (lhs_s != rhs_s) if op == "<>" else (lhs_s == rhs_s)
        if "*" in crit or "?" in crit:
            pattern = "^" + re.escape(crit.lower()).replace(r"\*", ".*").replace(r"\?", ".") + "$"
            return re.match(pattern, "" if val is None else str(val).lower()) is not None
        try:
            return _as_number(val) == float(crit)
        except (_FormulaError, ValueError):
            return ("" if val is None else str(val).strip().lower()) == crit.lower()
    return val == criterion


def _clean_num(val: float) -> int | float:
    if math.isfinite(val) and val.is_integer() and abs(val) < 10**15:
        return int(val)
    return val


class _ExcelFormulaParser:
    def __init__(
        self,
        tokens: list[tuple[str, str]],
        current_sheet: str,
        resolve_cell: Callable[[str, str], object],
        resolve_range: Callable[[str, str, str], list[object]],
    ) -> None:
        self.tokens = tokens
        self.pos = 0
        self.current_sheet = current_sheet
        self.resolve_cell = resolve_cell
        self.resolve_range = resolve_range

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def consume(self, expected_val: str | None = None) -> tuple[str, str]:
        tok = self.peek()
        if tok is None:
            raise _FormulaError("unexpected end of formula")
        if expected_val is not None and tok[1] != expected_val:
            raise _FormulaError(f"expected {expected_val!r}, got {tok[1]!r}")
        self.pos += 1
        return tok

    def parse(self) -> object:
        if not self.tokens:
            raise _FormulaError("empty formula")
        val = self._parse_comparison()
        if self.peek() is not None:
            raise _FormulaError(f"trailing token {self.peek()!r}")
        if isinstance(val, list):
            raise _FormulaError("top-level range without aggregation")
        return val

    def _parse_comparison(self) -> object:
        left = self._parse_concat()
        while (tok := self.peek()) is not None and tok[0] == "OP" and tok[1] in ("=", "<>", "<", "<=", ">", ">="):
            op = self.consume()[1]
            right = self._parse_concat()
            if isinstance(left, str) or isinstance(right, str):
                ls = "" if left is None else str(left).lower()
                rs = "" if right is None else str(right).lower()
                left = {
                    "=": ls == rs, "<>": ls != rs,
                    "<": ls < rs, "<=": ls <= rs,
                    ">": ls > rs, ">=": ls >= rs,
                }[op]
            else:
                ln, rn = _as_number(left), _as_number(right)
                left = {
                    "=": ln == rn, "<>": ln != rn,
                    "<": ln < rn, "<=": ln <= rn,
                    ">": ln > rn, ">=": ln >= rn,
                }[op]
        return left

    def _parse_concat(self) -> object:
        left = self._parse_additive()
        while (tok := self.peek()) is not None and tok == ("OP", "&"):
            self.consume()
            right = self._parse_additive()
            ls = "" if left is None else str(_clean_num(left) if isinstance(left, float) else left)
            rs = "" if right is None else str(_clean_num(right) if isinstance(right, float) else right)
            left = ls + rs
        return left

    def _parse_additive(self) -> object:
        left = self._parse_multiplicative()
        while (tok := self.peek()) is not None and tok[0] == "OP" and tok[1] in ("+", "-"):
            op = self.consume()[1]
            right = self._parse_multiplicative()
            res = _as_number(left) + _as_number(right) if op == "+" else _as_number(left) - _as_number(right)
            left = _clean_num(res)
        return left

    def _parse_multiplicative(self) -> object:
        left = self._parse_power()
        while (tok := self.peek()) is not None and tok[0] == "OP" and tok[1] in ("*", "/"):
            op = self.consume()[1]
            right = self._parse_power()
            if op == "*":
                left = _clean_num(_as_number(left) * _as_number(right))
            else:
                denom = _as_number(right)
                if denom == 0:
                    raise ZeroDivisionError("division by zero")
                left = _clean_num(_as_number(left) / denom)
        return left

    def _parse_power(self) -> object:
        left = self._parse_unary()
        if (tok := self.peek()) is not None and tok == ("OP", "^"):
            self.consume()
            right = self._parse_power()
            left = _clean_num(_as_number(left) ** _as_number(right))
        return left

    def _parse_unary(self) -> object:
        tok = self.peek()
        if tok is not None and tok[0] == "OP" and tok[1] in ("+", "-"):
            op = self.consume()[1]
            val = _as_number(self._parse_unary())
            return _clean_num(-val if op == "-" else val)
        val = self._parse_primary()
        while (ptok := self.peek()) is not None and ptok == ("OP", "%"):
            self.consume()
            val = _clean_num(_as_number(val) / 100.0)
        return val

    def _parse_primary(self) -> object:
        tok = self.peek()
        if tok is None:
            raise _FormulaError("unexpected end of formula")
        kind, val = tok

        if kind == "NUM":
            self.consume()
            return _clean_num(float(val))
        if kind == "STR":
            self.consume()
            return val[1:-1].replace('""', '"')
        if tok == ("OP", "("):
            self.consume("(")
            inner = self._parse_comparison()
            self.consume(")")
            return inner
        if kind == "SHEET_REF":
            self.consume()
            if "[" in val or "]" in val:
                raise _FormulaError("external workbook reference")
            bang = val.rfind("!")
            raw_sheet, ref_part = val[:bang], val[bang + 1:]
            if raw_sheet.startswith("'") and raw_sheet.endswith("'"):
                sheet_name = raw_sheet[1:-1].replace("''", "'")
            else:
                sheet_name = raw_sheet
            if ":" in ref_part:
                start_ref, end_ref = ref_part.split(":", 1)
                return self.resolve_range(sheet_name, start_ref.replace("$", ""), end_ref.replace("$", ""))
            return self.resolve_cell(sheet_name, ref_part.replace("$", ""))
        if kind == "RANGE":
            self.consume()
            start_ref, end_ref = val.split(":", 1)
            return self.resolve_range(self.current_sheet, start_ref.replace("$", ""), end_ref.replace("$", ""))
        if kind == "IDENT":
            self.consume()
            upper = val.upper()
            if self.peek() == ("OP", "("):
                return self._eval_function(upper)
            if upper == "TRUE":
                return True
            if upper == "FALSE":
                return False
            if _CELL_COORD_RE.match(val):
                return self.resolve_cell(self.current_sheet, val.replace("$", ""))
            raise _FormulaError(f"unsupported identifier {val!r}")
        raise _FormulaError(f"unexpected token {tok!r}")

    def _parse_raw_arg_tokens(self) -> list[list[tuple[str, str]]]:
        """Split function call arguments at top-level commas for lazy functions (IF/IFERROR)."""
        self.consume("(")
        args: list[list[tuple[str, str]]] = []
        if self.peek() == ("OP", ")"):
            self.consume(")")
            return args
        depth = 0
        current: list[tuple[str, str]] = []
        while (tok := self.peek()) is not None:
            if tok == ("OP", "("):
                depth += 1
                current.append(self.consume())
            elif tok == ("OP", ")"):
                if depth == 0:
                    self.consume(")")
                    args.append(current)
                    return args
                depth -= 1
                current.append(self.consume())
            elif tok == ("OP", ",") and depth == 0:
                self.consume(",")
                args.append(current)
                current = []
            else:
                current.append(self.consume())
        raise _FormulaError("unclosed function call")

    def _eval_subtokens(self, subtokens: list[tuple[str, str]]) -> object:
        if not subtokens:
            return 0
        sub = _ExcelFormulaParser(subtokens, self.current_sheet, self.resolve_cell, self.resolve_range)
        val = sub._parse_comparison()
        if sub.peek() is not None:
            raise _FormulaError("trailing tokens in argument")
        return val

    def _eval_function(self, name: str) -> object:
        raw_args = self._parse_raw_arg_tokens()

        if name == "IF":
            if not (2 <= len(raw_args) <= 3):
                raise _FormulaError("IF expects 2 or 3 arguments")
            cond = self._eval_subtokens(raw_args[0])
            truthy = cond if isinstance(cond, bool) else (_as_number(cond) != 0)
            if truthy:
                return self._eval_subtokens(raw_args[1])
            return self._eval_subtokens(raw_args[2]) if len(raw_args) == 3 else False

        if name in ("IFERROR", "IFNA"):
            if len(raw_args) != 2:
                raise _FormulaError(f"{name} expects 2 arguments")
            try:
                val = self._eval_subtokens(raw_args[0])
                if isinstance(val, str) and val in {"#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#N/A", "#NUM!"}:
                    return self._eval_subtokens(raw_args[1])
                return val
            except ZeroDivisionError:
                return self._eval_subtokens(raw_args[1])

        if name == "IFS":
            if len(raw_args) < 2 or len(raw_args) % 2 != 0:
                raise _FormulaError("IFS expects pairs of arguments")
            for idx in range(0, len(raw_args), 2):
                cond = self._eval_subtokens(raw_args[idx])
                truthy = cond if isinstance(cond, bool) else (_as_number(cond) != 0)
                if truthy:
                    return self._eval_subtokens(raw_args[idx + 1])
            return "#N/A"

        eval_args = [self._eval_subtokens(a) for a in raw_args]

        if name == "SUM":
            total = 0.0
            for item in _flatten_values(eval_args):
                if isinstance(item, (int, float)) and not isinstance(item, bool) and not math.isnan(float(item)):
                    total += float(item)
            return _clean_num(total)

        if name == "AVERAGE":
            nums = [float(x) for x in _flatten_values(eval_args) if isinstance(x, (int, float)) and not isinstance(x, bool) and not math.isnan(float(x))]
            if not nums:
                raise ZeroDivisionError("AVERAGE of empty set")
            return _clean_num(sum(nums) / len(nums))

        if name == "MIN":
            nums = [float(x) for x in _flatten_values(eval_args) if isinstance(x, (int, float)) and not isinstance(x, bool) and not math.isnan(float(x))]
            return _clean_num(min(nums)) if nums else 0

        if name == "MAX":
            nums = [float(x) for x in _flatten_values(eval_args) if isinstance(x, (int, float)) and not isinstance(x, bool) and not math.isnan(float(x))]
            return _clean_num(max(nums)) if nums else 0

        if name == "MEDIAN":
            nums = sorted(float(x) for x in _flatten_values(eval_args) if isinstance(x, (int, float)) and not isinstance(x, bool) and not math.isnan(float(x)))
            if not nums:
                raise _FormulaError("MEDIAN of empty set")
            mid = len(nums) // 2
            res = nums[mid] if len(nums) % 2 == 1 else (nums[mid - 1] + nums[mid]) / 2.0
            return _clean_num(res)

        if name == "COUNT":
            return sum(1 for x in _flatten_values(eval_args) if _is_number_value(x) or isinstance(x, (_dt.date, _dt.datetime)))

        if name == "COUNTA":
            return sum(1 for x in _flatten_values(eval_args) if x is not None and x != "")

        if name == "COUNTBLANK":
            return sum(1 for x in _flatten_values(eval_args) if x is None or x == "")

        if name == "ROUND":
            if len(eval_args) != 2:
                raise _FormulaError("ROUND expects 2 arguments")
            num, digits = _as_number(eval_args[0]), int(_as_number(eval_args[1]))
            factor = 10.0 ** digits
            # Excel rounds half away from zero rather than Python banker's rounding.
            rounded = math.copysign(math.floor(abs(num) * factor + 0.5) / factor, num)
            return _clean_num(rounded)

        if name == "ROUNDUP":
            if len(eval_args) != 2:
                raise _FormulaError("ROUNDUP expects 2 arguments")
            num, digits = _as_number(eval_args[0]), int(_as_number(eval_args[1]))
            factor = 10.0 ** digits
            return _clean_num(math.copysign(math.ceil(abs(num) * factor) / factor, num))

        if name == "ROUNDDOWN":
            if len(eval_args) != 2:
                raise _FormulaError("ROUNDDOWN expects 2 arguments")
            num, digits = _as_number(eval_args[0]), int(_as_number(eval_args[1]))
            factor = 10.0 ** digits
            return _clean_num(math.copysign(math.floor(abs(num) * factor) / factor, num))

        if name == "INT":
            if len(eval_args) != 1:
                raise _FormulaError("INT expects 1 argument")
            return math.floor(_as_number(eval_args[0]))

        if name == "ABS":
            if len(eval_args) != 1:
                raise _FormulaError("ABS expects 1 argument")
            return _clean_num(abs(_as_number(eval_args[0])))

        if name == "SQRT":
            if len(eval_args) != 1:
                raise _FormulaError("SQRT expects 1 argument")
            return _clean_num(math.sqrt(_as_number(eval_args[0])))

        if name == "POWER":
            if len(eval_args) != 2:
                raise _FormulaError("POWER expects 2 arguments")
            return _clean_num(_as_number(eval_args[0]) ** _as_number(eval_args[1]))

        if name == "MOD":
            if len(eval_args) != 2:
                raise _FormulaError("MOD expects 2 arguments")
            return _clean_num(_as_number(eval_args[0]) % _as_number(eval_args[1]))

        if name == "AND":
            return all((x if isinstance(x, bool) else _as_number(x) != 0) for x in _flatten_values(eval_args) if x is not None)

        if name == "OR":
            return any((x if isinstance(x, bool) else _as_number(x) != 0) for x in _flatten_values(eval_args) if x is not None)

        if name == "NOT":
            if len(eval_args) != 1:
                raise _FormulaError("NOT expects 1 argument")
            x = eval_args[0]
            return not (x if isinstance(x, bool) else _as_number(x) != 0)

        if name == "COUNTIF":
            if len(eval_args) != 2 or not isinstance(eval_args[0], list):
                raise _FormulaError("COUNTIF expects (range, criteria)")
            return sum(1 for x in eval_args[0] if _matches_excel_criteria(x, eval_args[1]))

        if name in ("SUMIF", "AVERAGEIF"):
            if not (2 <= len(eval_args) <= 3) or not isinstance(eval_args[0], list):
                raise _FormulaError(f"{name} expects (range, criteria[, sum_range])")
            crit_range = eval_args[0]
            criterion = eval_args[1]
            val_range = eval_args[2] if (len(eval_args) == 3 and isinstance(eval_args[2], list)) else crit_range
            matched = [
                float(v)
                for c_val, v in zip(crit_range, val_range)
                if _matches_excel_criteria(c_val, criterion)
                and isinstance(v, (int, float))
                and not isinstance(v, bool)
                and not math.isnan(float(v))
            ]
            if name == "AVERAGEIF":
                if not matched:
                    raise ZeroDivisionError("AVERAGEIF of empty set")
                return _clean_num(sum(matched) / len(matched))
            return _clean_num(sum(matched))

        if name == "SUMPRODUCT":
            list_args = [a for a in eval_args if isinstance(a, list)]
            if not list_args or len(list_args) != len(eval_args):
                raise _FormulaError("SUMPRODUCT expects range arguments")
            lengths = {len(a) for a in list_args}
            if len(lengths) != 1:
                raise _FormulaError("SUMPRODUCT range length mismatch")
            total = 0.0
            for row_tuple in zip(*list_args):
                prod = 1.0
                for item in row_tuple:
                    if isinstance(item, (int, float)) and not isinstance(item, bool) and not math.isnan(float(item)):
                        prod *= float(item)
                    elif item is True:
                        prod *= 1.0
                    else:
                        prod *= 0.0
                total += prod
            return _clean_num(total)

        if name in ("CONCAT", "CONCATENATE"):
            return "".join(
                "" if x is None else str(_clean_num(x) if isinstance(x, float) else x)
                for x in _flatten_values(eval_args)
            )

        if name == "LEN" and len(eval_args) == 1:
            return len("" if eval_args[0] is None else str(eval_args[0]))

        if name == "TRIM" and len(eval_args) == 1:
            return " ".join(("" if eval_args[0] is None else str(eval_args[0])).split())

        if name == "UPPER" and len(eval_args) == 1:
            return ("" if eval_args[0] is None else str(eval_args[0])).upper()

        if name == "LOWER" and len(eval_args) == 1:
            return ("" if eval_args[0] is None else str(eval_args[0])).lower()

        raise _FormulaError(f"unsupported Excel function {name}")


def _raw_formula_string(val: object) -> str | None:
    if isinstance(val, str) and val.startswith("="):
        return val
    text = getattr(val, "text", None)
    if isinstance(text, str) and text.startswith("="):
        return text
    return None


def _is_uncached_formula_cell(cf: _OpenpyxlCell | object, cv: _OpenpyxlCell | object) -> bool:
    raw = _raw_formula_string(getattr(cf, "value", None))
    if raw is None and getattr(cf, "data_type", None) != "f":
        return False
    # When Excel/LibreOffice evaluates a formula to an empty string `""`, OOXML stores
    # `<c t="str"><f>...</f><v/></c>`, which openpyxl loads with `data_type == "str"`
    # and `value is None`. That cell *is* cached (as `""`), unlike an uncached openpyxl
    # formula (`data_type == "n"`, `value is None`).
    return getattr(cv, "value", None) is None and getattr(cv, "data_type", None) != "str"


def extract_xlsx_text(path: str | Path) -> str:
    """Extract `.xlsx` sheets to text, recovering uncached formulas and `=`-prefixed notes."""
    wb_fml = openpyxl.load_workbook(path, data_only=False)
    wb_val = openpyxl.load_workbook(path, data_only=True)
    try:
        uncached: list[tuple[str, int, int]] = []
        for sname in wb_fml.sheetnames:
            sf, sv = wb_fml[sname], wb_val[sname]
            for r in range(1, sf.max_row + 1):
                for c in range(1, sf.max_column + 1):
                    if _is_uncached_formula_cell(sf.cell(r, c), sv.cell(r, c)):
                        uncached.append((sname, r, c))

        if not uncached:
            sheets = pd.read_excel(path, sheet_name=None)
        else:
            cache: dict[tuple[str, int, int], object] = {}
            visiting: set[tuple[str, int, int]] = set()

            def resolve_coord(sname: str, r: int, c: int) -> object:
                key = (sname, r, c)
                if key in cache:
                    return cache[key]
                if sname not in wb_fml.sheetnames:
                    raise _FormulaError(f"unknown sheet {sname!r}")
                cf = wb_fml[sname].cell(r, c)
                cv = wb_val[sname].cell(r, c)
                if not _is_uncached_formula_cell(cf, cv):
                    val: object = "" if (cv.value is None and cv.data_type == "str") else cv.value
                    cache[key] = val
                    return val

                raw = _raw_formula_string(cf.value) or str(cf.value or "")
                if key in visiting or raw.startswith("==") or len(raw.strip()) <= 1:
                    cache[key] = raw
                    return raw

                visiting.add(key)
                try:
                    tokens = _tokenize_formula(raw[1:])
                    parser = _ExcelFormulaParser(
                        tokens,
                        current_sheet=sname,
                        resolve_cell=lambda sh, coord: resolve_coord(sh, *coordinate_to_tuple(coord)),
                        resolve_range=resolve_range,
                    )
                    resolved = parser.parse()
                except ZeroDivisionError:
                    resolved = "#DIV/0!"
                except (_FormulaError, ValueError, ArithmeticError):
                    resolved = raw
                finally:
                    visiting.discard(key)

                cache[key] = resolved
                return resolved

            def resolve_range(sname: str, start_coord: str, end_coord: str) -> list[object]:
                r1, c1 = coordinate_to_tuple(start_coord)
                r2, c2 = coordinate_to_tuple(end_coord)
                r_lo, r_hi = min(r1, r2), max(r1, r2)
                c_lo, c_hi = min(c1, c2), max(c1, c2)
                if (r_hi - r_lo + 1) * (c_hi - c_lo + 1) > 50_000:
                    raise _FormulaError("range too large for static evaluation")
                return [
                    resolve_coord(sname, rr, cc)
                    for rr in range(r_lo, r_hi + 1)
                    for cc in range(c_lo, c_hi + 1)
                ]

            for sname, r, c in uncached:
                resolved_val = resolve_coord(sname, r, c)
                cell = wb_val[sname].cell(r, c)
                if isinstance(resolved_val, str):
                    cell.value = resolved_val
                    # Prevent openpyxl from re-interpreting strings starting with '='
                    # as uncached formulas when saving `wb_val` to the in-memory buffer.
                    cell.data_type = "s"
                elif resolved_val is None or isinstance(resolved_val, (int, float, bool, _dt.date, _dt.datetime)):
                    cell.value = resolved_val
                else:
                    cell.value = str(resolved_val)
                    cell.data_type = "s"

            buf = io.BytesIO()
            wb_val.save(buf)
            buf.seek(0)
            sheets = pd.read_excel(buf, sheet_name=None)
    finally:
        wb_fml.close()
        wb_val.close()

    # Keep column_index_from_string referenced so linters see the import when unused directly.
    _ = column_index_from_string
    parts: list[str] = []
    for name, df in sheets.items():
        parts.append(f"=== Sheet: {name} ===")
        parts.append(df.to_string(index=False))
    return "\n".join(parts)


# ── CLI Parsers ───────────────────────────────────────────────────────

def parse_docx(path: str) -> str:
    with tempfile.TemporaryDirectory() as folder:
        source = prepare_docx_for_pandoc(Path(path), Path(folder))
        result = subprocess.run(
            ["pandoc", str(source), "-t", "markdown", "--wrap=none"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
    if result.returncode != 0:
        raise RuntimeError(f"pandoc failed: {result.stderr.strip()}")
    return result.stdout.removeprefix(DOCX_START).removeprefix("\n\n")


def parse_pdf(path: str) -> str:
    parts: list[str] = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            text = page.extract_text()
            if text:
                parts.append(text)
            tables = page.extract_tables()
            for table in tables:
                for row in table:
                    parts.append("\t".join(cell if cell else "" for cell in row))
                parts.append("")
    return "\n".join(parts)


def parse_pptx(path: str) -> str:
    return MarkItDown().convert(path).text_content


def parse_xlsx(path: str) -> str:
    return extract_xlsx_text(path)


PARSERS = {
    "docx": parse_docx,
    "pdf": parse_pdf,
    "pptx": parse_pptx,
    "xlsx": parse_xlsx,
}


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] not in PARSERS:
        print(
            f"usage: {sys.argv[0]} {{{'|'.join(PARSERS)}}} <path>",
            file=sys.stderr,
        )
        return 2
    fmt, path = sys.argv[1], sys.argv[2]
    try:
        sys.stdout.write(PARSERS[fmt](path))
        return 0
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
