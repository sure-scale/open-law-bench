#!/usr/bin/env python3
"""Parse a document file to text. Runs *inside* the sandbox container.

Usage:
    parse-doc {docx|pdf|pptx|xlsx} <path>

Lives in the image so the host never reads attacker-controlled file content
through pdfplumber / pandas / markitdown. The harness invokes this via
`sandbox.exec` and captures stdout.

Exit codes:
    0 — parsed; text on stdout
    1 — error; message on stderr
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import pandas as pd
import pdfplumber
from markitdown import MarkItDown

# Mirror lab_core/evaluation/scoring.py (#258 / #264): pandoc lifts leading Title,
# Subtitle, Author, Date and Abstract paragraphs into metadata and drops them without
# --standalone (and overwrites repeated Title/Subtitle values even with --standalone).
# Inserting a leading sentinel paragraph keeps all of them in body output, and filling
# missing w:id / w:author attributes keeps tracked-change text visible.
_DOCX_START = "LAB-DOCUMENT-START"
_DOCX_BODY_TAG_RE = re.compile(rb"<w:body\b[^>]*>")
_DOCX_CHANGE_TAG_RE = re.compile(rb"""(<w:(?:ins|del|moveFrom|moveTo)\b)((?:[^>"']|"[^"]*"|'[^']*')*>)""")
_DOCX_CHANGE_DEFAULTS = (
    (re.compile(rb"\bw:id\s*="), b' w:id="0"'),
    (re.compile(rb"\bw:author\s*="), b' w:author=""'),
)


def _copy_docx_for_pandoc(path: Path, folder: Path) -> Path:
    def add_missing_attributes(tag: re.Match[bytes]) -> bytes:
        name, attributes = tag.groups()
        missing = (default for given, default in _DOCX_CHANGE_DEFAULTS if not given.search(attributes))
        return name + b"".join(missing) + attributes

    start = f"<w:p><w:r><w:t>{_DOCX_START}</w:t></w:r></w:p>".encode()
    copy = folder / "document.docx"
    try:
        with zipfile.ZipFile(path) as source, zipfile.ZipFile(copy, "w") as target:
            for part in source.infolist():
                content = source.read(part)
                if part.filename.startswith("word/") and part.filename.endswith(".xml"):
                    content = _DOCX_CHANGE_TAG_RE.sub(add_missing_attributes, content)
                    content = _DOCX_BODY_TAG_RE.sub(lambda tag: tag[0] + start, content, count=1)
                target.writestr(part.filename, content)
    except Exception:
        return path
    return copy


def parse_docx(path: str) -> str:
    with tempfile.TemporaryDirectory() as folder:
        source = _copy_docx_for_pandoc(Path(path), Path(folder))
        result = subprocess.run(
            ["pandoc", str(source), "-t", "markdown", "--wrap=none"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
    if result.returncode != 0:
        raise RuntimeError(f"pandoc failed: {result.stderr.strip()}")
    return result.stdout.removeprefix(_DOCX_START).removeprefix("\n\n")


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
    sheets = pd.read_excel(path, sheet_name=None)
    parts: list[str] = []
    for name, df in sheets.items():
        parts.append(f"=== Sheet: {name} ===")
        parts.append(df.to_string(index=False))
    return "\n".join(parts)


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
