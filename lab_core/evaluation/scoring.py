"""Scoring functions for evaluating agent output against rubric criteria.

Each criterion is graded individually by an LLM judge, with only the
relevant deliverable files included in context. A criterion whose judge call
fails gets an `error` verdict, which never counts as a pass. Grading stops
before any judge call when the output holds a .docx file and pandoc is not
installed.
"""

from __future__ import annotations

import json
import posixpath
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from enum import StrEnum
from xml.etree import ElementTree

import anthropic
from dataclasses import dataclass, field, asdict
from pathlib import Path

import pdfplumber
from markitdown import MarkItDown

from lab_core.harness.adapters.anthropic import temperature_options
from lab_core.sandbox.parsers.parse_doc import (
    DOCX_START as _DOCX_START,
    extract_xlsx_text,
    prepare_docx_for_pandoc,
)


# ── File reading helpers ──────────────────────────────────────────────


class DocxTrackChanges(StrEnum):
    ACCEPT = "accept"
    ALL = "all"


_WORDML_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_RELS_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_DOC_RELS_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_VML_NS = "{urn:schemas-microsoft-com:vml}"
_MARKUP_COMPAT_NS = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
_PANDOC_INSTALL_SCRIPT = Path(__file__).resolve().parent.parent / "sandbox" / "install_pandoc.sh"
_COMMENT_PASSAGE_MAX_CHARS = 200
# pandoc's markdown writer prints a Word comment as a span opening with `{.comment-start id="<w:id>"`.
_PANDOC_COMMENT_START_RE = re.compile(r'\{\.comment-start id="([^"]*)"')
# An "&" that starts no character or entity reference. Some .docx writers leave one
# unescaped; pandoc reads the part anyway, but ElementTree rejects it.
_BARE_AMPERSAND_RE = re.compile(r"&(?!(?:[A-Za-z][\w.-]*|#[0-9]+|#x[0-9A-Fa-f]+);)")
# Claude model that matches deliverable names to output files when name matching fails.
_LLM_MATCH_MODEL = "claude-sonnet-4-6"
# Where the per-criterion part of prompts/rubric_criterion.txt begins. The text before it
# (task title + agent output) is identical for every criterion over the same deliverables.
_CRITERION_CACHE_MARKER = "## Criterion"
# Where the per-criterion part of prompts/decisions_register_check.txt begins. The text before
# it (task title + Decisions Register) is identical across all failed criteria in the run.
_DECISIONS_REGISTER_CACHE_MARKER = "## Failed Criterion"
_DECISIONS_REGISTER_STEMS = {"decisions_register", "decisions-register"}
_DECISIONS_REGISTER_SUFFIXES = {".md", ".txt"}
_DECISIONS_REGISTER_MAX_CHARS = 64_000


@dataclass(frozen=True)
class _DocxComment:
    comment_id: str
    author: str
    text: str
    # Accepted text inside the comment's range; None when the comment has no range.
    passage: str | None


def _docx_comment_passages(document_root: ElementTree.Element) -> dict[str, str]:
    """Map each comment range id in a .docx body (`word/document.xml`) to the text inside the range.

    The text leaves out tracked deletions and moved-from runs and is cut to
    `_COMMENT_PASSAGE_MAX_CHARS` characters.
    """
    removed_text = {
        run_text
        for tag in ("del", "moveFrom")
        for container in document_root.iter(f"{_WORDML_NS}{tag}")
        for run_text in container.iter(f"{_WORDML_NS}t")
    }
    open_ids: set[str] = set()
    chunks: dict[str, list[str]] = {}
    for element in document_root.iter():
        comment_id = element.get(f"{_WORDML_NS}id")
        if element.tag == f"{_WORDML_NS}commentRangeStart" and comment_id is not None:
            open_ids.add(comment_id)
            chunks.setdefault(comment_id, [])
        elif element.tag == f"{_WORDML_NS}commentRangeEnd":
            open_ids.discard(comment_id or "")
        elif element.tag == f"{_WORDML_NS}t" and element not in removed_text:
            for open_id in open_ids:
                chunks[open_id].append(element.text or "")
        elif element.tag in (f"{_WORDML_NS}p", f"{_WORDML_NS}tab", f"{_WORDML_NS}br", f"{_WORDML_NS}cr"):
            for open_id in open_ids:
                chunks[open_id].append(" ")
    passages: dict[str, str] = {}
    for comment_id, parts in chunks.items():
        passage = " ".join("".join(parts).split())
        if len(passage) > _COMMENT_PASSAGE_MAX_CHARS:
            passage = passage[:_COMMENT_PASSAGE_MAX_CHARS].rstrip() + "..."
        passages[comment_id] = passage
    return passages


def _read_docx_comments(path: Path) -> list[_DocxComment]:
    """Read the Word margin comments that a .docx file's body references with `w:commentReference`.

    Returns an empty list when the file is not a readable .docx package.
    """
    try:
        with zipfile.ZipFile(path) as package:
            names = package.namelist()
            if "word/comments.xml" not in names or "word/document.xml" not in names:
                return []
            comments_root = ElementTree.fromstring(package.read("word/comments.xml"))
            document_root = ElementTree.fromstring(package.read("word/document.xml"))
    except Exception:
        return []
    passages = _docx_comment_passages(document_root)
    # The reference is a comment's position in the document. The file format lets readers
    # ignore a comment without a reference, along with any comment range it has.
    referenced_ids = {
        reference.get(f"{_WORDML_NS}id") for reference in document_root.iter(f"{_WORDML_NS}commentReference")
    }
    comments: list[_DocxComment] = []
    for comment in comments_root.iter(f"{_WORDML_NS}comment"):
        comment_id = comment.get(f"{_WORDML_NS}id")
        if comment_id is None or comment_id not in referenced_ids:
            continue
        paragraphs = (
            "".join(run_text.text or "" for run_text in paragraph.iter(f"{_WORDML_NS}t"))
            for paragraph in comment.iter(f"{_WORDML_NS}p")
        )
        text = " ".join(" ".join(paragraphs).split())
        if not text:
            continue
        author = (comment.get(f"{_WORDML_NS}author") or "").strip()
        comments.append(
            _DocxComment(comment_id=comment_id, author=author, text=text, passage=passages.get(comment_id))
        )
    return comments


def _format_docx_comments(comments: list[_DocxComment]) -> str:
    """Render comments as a "Margin comments" section to append to a converted .docx body, or "" for none."""
    if not comments:
        return ""
    lines: list[str] = []
    for comment in comments:
        author = f"[{comment.author}] " if comment.author else ""
        passage = f'on "{comment.passage}": ' if comment.passage else ""
        lines.append(f"- {author}{passage}{comment.text}")
    return "\n\n## Margin comments\n\n" + "\n".join(lines)


@dataclass(frozen=True)
class _DocxHeaderFooter:
    kind: str  # "Header", "Footer", or "Watermark"
    page: str  # "default", "first", or "even": the pages of a section it prints on
    text: str


def _docx_part_text(root: ElementTree.Element) -> str:
    """Return the text of a header or footer part, leaving out tracked deletions and moved-from runs.

    A field such as PAGE gives the result text saved with the file, not its field code.
    Content inside `mc:Fallback` is skipped, since it repeats its `mc:Choice` sibling
    for older readers.
    """
    removed_text = {
        run_text
        for tag in ("del", "moveFrom")
        for container in root.iter(f"{_WORDML_NS}{tag}")
        for run_text in container.iter(f"{_WORDML_NS}t")
    }
    chunks: list[str] = []

    def visit(element: ElementTree.Element) -> None:
        if element.tag == f"{_MARKUP_COMPAT_NS}Fallback":
            return
        if element.tag == f"{_WORDML_NS}t" and element not in removed_text:
            chunks.append(element.text or "")
        elif element.tag in (
            f"{_WORDML_NS}p", f"{_WORDML_NS}tab", f"{_WORDML_NS}ptab", f"{_WORDML_NS}br", f"{_WORDML_NS}cr"
        ):
            chunks.append(" ")
        elif element.tag == f"{_WORDML_NS}noBreakHyphen":
            chunks.append("-")
        for child in element:
            visit(child)

    visit(root)
    return " ".join("".join(chunks).split())


def _parse_docx_part(package: zipfile.ZipFile, part: str) -> ElementTree.Element | None:
    """Parse one XML part of a .docx package, or return None when it is not well-formed.

    A part that fails only because of a bare "&" is parsed again with it escaped.
    """
    data = package.read(part)
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError:
        pass
    try:
        return ElementTree.fromstring(_BARE_AMPERSAND_RE.sub("&amp;", data.decode("utf-8")))
    except (ElementTree.ParseError, UnicodeDecodeError):
        return None


def _is_on(element: ElementTree.Element | None) -> bool:
    """Read a WordprocessingML on/off property such as `w:titlePg`, which is on when present without a value."""
    if element is None:
        return False
    return element.get(f"{_WORDML_NS}val", "true").lower() not in ("0", "false", "off")


def _read_docx_headers_footers(path: Path) -> list[_DocxHeaderFooter]:
    """Read the header, footer, and watermark text of the parts that a .docx file's sections use.

    A package can hold header parts that no section uses, so only referenced parts are
    read. As in Word, a section without its own reference of a type uses the previous
    section's. A first-page header counts only when the section turns on a different
    first page (`w:titlePg`), and an even-page one only when the settings turn on
    different odd and even pages. Section properties saved as a tracked change
    (`w:sectPrChange`) are ignored. Tracked changes in the parts are shown accepted,
    whatever the `--track-changes` mode. A part that is not well-formed XML is skipped.
    Repeated text, such as the same footer in every section, is listed once.

    Returns an empty list when the file is not a readable .docx package.
    """
    items: list[_DocxHeaderFooter] = []
    try:
        with zipfile.ZipFile(path) as package:
            names = set(package.namelist())
            if "word/document.xml" not in names or "word/_rels/document.xml.rels" not in names:
                return []
            document_root = _parse_docx_part(package, "word/document.xml")
            rels_root = _parse_docx_part(package, "word/_rels/document.xml.rels")
            if document_root is None or rels_root is None:
                return []
            targets: dict[str, str] = {}
            settings_root = None
            for rel in rels_root.iter(f"{_RELS_NS}Relationship"):
                target = rel.get("Target")
                if target is None or rel.get("TargetMode") == "External":
                    continue
                part = target.lstrip("/") if target.startswith("/") else posixpath.normpath(f"word/{target}")
                if (rel_id := rel.get("Id")):
                    targets[rel_id] = part
                if (rel.get("Type") or "").endswith("/settings") and part in names:
                    settings_root = _parse_docx_part(package, part)
            even_pages = settings_root is not None and _is_on(settings_root.find(f"{_WORDML_NS}evenAndOddHeaders"))

            superseded = {
                old
                for change in document_root.iter(f"{_WORDML_NS}sectPrChange")
                for old in change.iter(f"{_WORDML_NS}sectPr")
            }
            # The part each (reference tag, page type) points to, carried into later sections.
            in_use: dict[tuple[str, str], str] = {}
            part_cache: dict[str, ElementTree.Element | None] = {}
            for section in document_root.iter(f"{_WORDML_NS}sectPr"):
                if section in superseded:
                    continue
                for tag in ("headerReference", "footerReference"):
                    for reference in section.findall(f"{_WORDML_NS}{tag}"):
                        ref_id = reference.get(f"{_DOC_RELS_NS}id")
                        part = targets.get(ref_id) if ref_id else None
                        if part is not None and part in names:
                            in_use[(tag, reference.get(f"{_WORDML_NS}type") or "default")] = part
                pages = ["default"]
                if _is_on(section.find(f"{_WORDML_NS}titlePg")):
                    pages.append("first")
                if even_pages:
                    pages.append("even")
                for tag, kind in (("headerReference", "Header"), ("footerReference", "Footer")):
                    for page in pages:
                        part = in_use.get((tag, page))
                        if part is None:
                            continue
                        if part not in part_cache:
                            part_cache[part] = _parse_docx_part(package, part)
                        part_root = part_cache[part]
                        if part_root is None:
                            continue
                        items.append(_DocxHeaderFooter(kind=kind, page=page, text=_docx_part_text(part_root)))
                        # Word stores a watermark as a VML text shape in a header.
                        items.extend(
                            _DocxHeaderFooter(kind="Watermark", page=page, text=" ".join(text.split()))
                            for shape in part_root.iter(f"{_VML_NS}textpath")
                            if (text := shape.get("string"))
                        )
    except Exception:
        return []
    unique: dict[tuple[str, str, str], _DocxHeaderFooter] = {}
    for item in items:
        if item.text:
            unique.setdefault((item.kind, item.page, item.text), item)
    return list(unique.values())


def _format_docx_headers_footers(items: list[_DocxHeaderFooter]) -> str:
    """Render header, footer, and watermark text as a section to append to a converted .docx body, or "" for none."""
    if not items:
        return ""
    page_labels = {"first": " (first page)", "even": " (even pages)"}
    lines = [f"- {item.kind}{page_labels.get(item.page, '')}: {item.text}" for item in items]
    return "\n\n## Headers and footers\n\n" + "\n".join(lines)


def pandoc_version() -> str | None:
    """Return the version that `pandoc --version` reports, such as "3.11", or None when pandoc is not on PATH."""
    if shutil.which("pandoc") is None:
        return None
    result = subprocess.run(["pandoc", "--version"], capture_output=True, text=True, timeout=30)
    first_line_words = result.stdout.partition("\n")[0].split()
    return first_line_words[-1] if first_line_words else "unknown"


class DeliverableReadError(RuntimeError):
    """A deliverable could not be converted to text, so it cannot be graded."""


def _copy_docx_for_pandoc(path: Path, folder: Path, *, track_changes: DocxTrackChanges = DocxTrackChanges.ACCEPT) -> Path:
    """Write a copy of a .docx file from which pandoc prints all the body text, and return its path.

    Delegates to `lab_core.sandbox.parsers.parse_doc.prepare_docx_for_pandoc` so the
    host grader and the in-sandbox `parse-doc` parser share one implementation.
    """
    return prepare_docx_for_pandoc(path, folder, track_changes=track_changes.value)


def _extract_text(path: Path, *, track_changes: DocxTrackChanges) -> str:
    """Convert a file to plain text, letting conversion failures raise.

    Uses the same extraction methods as the agent harness (harness/tools.py):
    pandoc for .docx, openpyxl+pandas for .xlsx, markitdown for .pptx, pdfplumber for .pdf.
    The text of a .docx ends with the header, footer, and watermark text and the Word
    margin comments that pandoc's output leaves out.
    """
    suffix = path.suffix.lower()
    if suffix == ".docx":
        with tempfile.TemporaryDirectory() as folder:
            source = _copy_docx_for_pandoc(path, Path(folder), track_changes=track_changes)
            result = subprocess.run(
                ["pandoc", str(source), "-t", "markdown", "--wrap=none", f"--track-changes={track_changes.value}"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            )
        if result.returncode != 0:
            raise RuntimeError(f"pandoc failed: {result.stderr}")
        result.stdout = result.stdout.removeprefix(_DOCX_START).removeprefix("\n\n")
        # pandoc prints comments only in `--track-changes=all` mode, and skips some of them
        # there, such as a comment whose range starts inside a tracked insertion.
        printed_ids = set(_PANDOC_COMMENT_START_RE.findall(result.stdout))
        comments = [comment for comment in _read_docx_comments(path) if comment.comment_id not in printed_ids]
        headers_footers = _format_docx_headers_footers(_read_docx_headers_footers(path))
        return result.stdout + headers_footers + _format_docx_comments(comments)
    if suffix == ".xlsx":
        return extract_xlsx_text(path)
    if suffix == ".pptx":
        # A .pptx is a zip package. markitdown converts any other content as plain
        # text, which would grade a corrupt deck as its raw bytes.
        if not zipfile.is_zipfile(path):
            raise ValueError("not a .pptx package (not a zip archive)")
        md = MarkItDown()
        result = md.convert(str(path))
        return result.text_content
    if suffix == ".pdf":
        parts = []
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                text = page.extract_text()
                if text:
                    parts.append(text)
                for table in page.extract_tables():
                    for row in table:
                        parts.append("\t".join(cell if cell else "" for cell in row))
                    parts.append("")
        return "\n".join(parts)
    return path.read_text(encoding="utf-8")


def read_file_as_text(path: Path, *, track_changes: DocxTrackChanges = DocxTrackChanges.ACCEPT) -> str:
    """Read a file as plain text, reporting an unreadable file as a text line.

    An unreadable file returns an "(error reading <name>: ...)" line. Grading must not
    use this, because that line would be graded as the agent's work; it is for places
    that only describe a file, such as matching deliverable names. Grading reads
    deliverables with `read_deliverable_as_text`.
    """
    try:
        return _extract_text(path, track_changes=track_changes)
    except UnicodeDecodeError:
        return f"(binary file: {path.name})"
    except Exception as e:
        return f"(error reading {path.name}: {e})"


def read_deliverable_as_text(path: Path, *, track_changes: DocxTrackChanges = DocxTrackChanges.ACCEPT) -> str:
    """Read a deliverable for grading, raising `DeliverableReadError` if conversion fails.

    A file whose bytes are not UTF-8 text still returns "(binary file: <name>)". That is
    a fact about the agent's output rather than a converter failure, so the judge grades
    it as it always has.
    """
    try:
        return _extract_text(path, track_changes=track_changes)
    except UnicodeDecodeError:
        return f"(binary file: {path.name})"
    except Exception as e:
        raise DeliverableReadError(f"could not read {path.name}: {e}") from e


# ── Result dataclasses ────────────────────────────────────────────────

@dataclass
class CriterionResult:
    id: str
    title: str
    verdict: str  # "pass", "fail", or "error" (the judge call failed, or a deliverable was unreadable)
    reasoning: str = ""
    # Populated on failed criteria only when an output Decisions Register is present:
    # "unconsidered", "considered_unjustified", "considered_justified", or "error".
    decision_status: str | None = None
    decision_reasoning: str | None = None

    def to_dict(self) -> dict:
        d = {
            "id": self.id,
            "title": self.title,
            "verdict": self.verdict,
            "reasoning": self.reasoning,
        }
        if self.decision_status is not None:
            d["decision_status"] = self.decision_status
            d["decision_reasoning"] = self.decision_reasoning or ""
        return d

@dataclass
class RubricResult:
    score: float
    max_score: float
    criteria_results: list[dict] = field(default_factory=list)
    n_grading_errors: int = 0
    pandoc_version: str | None = None
    # Output file graded for each expected deliverable, and how it was found:
    # {"memo.docx": {"file": "legal-memo.docx", "method": "fuzzy"}}. Methods are
    # exact, only_file_with_extension, fuzzy, llm, and missing (file is None).
    deliverable_matches: dict[str, dict[str, str | None]] = field(default_factory=dict)
    # Populated when output/decisions_register.md is present and non-empty. Never alters `score`.
    decisions_register: dict | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.decisions_register is None:
            d.pop("decisions_register", None)
        return d


# ── File matching ────────────────────────────────────────────────

def _is_thread_export(filename: str) -> bool:
    """Check if a file is the thread export (output.docx, output.md, etc.)."""
    return Path(filename).stem.lower() == "output"


def _is_decisions_register(filename: str) -> bool:
    """Check if a file is the auxiliary Decisions Register (decisions_register.md)."""
    path = Path(filename)
    return (
        path.suffix.lower() in _DECISIONS_REGISTER_SUFFIXES
        and path.stem.lower() in _DECISIONS_REGISTER_STEMS
    )


def _find_decisions_register(output_dir: Path, output_root: Path) -> tuple[str, str] | None:
    """Locate and read a non-empty Decisions Register inside `output_dir`, if present.

    Returns `(relative_posix_path, text)` or `None` when absent or empty.
    """
    if not output_dir.exists():
        return None
    candidates: list[Path] = [
        f
        for f in sorted(output_dir.rglob("*"))
        if _is_under(f, output_root) and f.is_file() and _is_decisions_register(f.name)
    ]
    if not candidates:
        return None
    # Prefer top-level exact `decisions_register.md` when multiple matches exist.
    candidates.sort(
        key=lambda p: (
            0 if p.relative_to(output_dir).as_posix() == "decisions_register.md" else 1,
            len(p.relative_to(output_dir).parts),
            p.relative_to(output_dir).as_posix(),
        )
    )
    chosen = candidates[0]
    rel = chosen.relative_to(output_dir).as_posix()
    raw = chosen.read_text(encoding="utf-8", errors="replace").strip()
    if not raw:
        return None
    if len(raw) > _DECISIONS_REGISTER_MAX_CHARS:
        raw = (
            raw[:_DECISIONS_REGISTER_MAX_CHARS].rstrip()
            + f"\n\n[... truncated after {_DECISIONS_REGISTER_MAX_CHARS:,} characters ...]"
        )
    return rel, raw


def _fuzzy_match_filename(expected: str, candidates: list[str]) -> tuple[str | None, int]:
    """Find the best fuzzy match for an expected filename among candidates.

    Splits filenames into keywords (replacing hyphens and underscores with spaces)
    and returns the candidate with the highest keyword overlap.

    Args:
        expected: The expected filename (e.g., "case-chronology.xlsx").
        candidates: List of candidate filenames to match against.

    Returns:
        Tuple of (best matching filename or None, overlap score).
    """
    expected_stem = Path(expected).stem.lower().replace("-", " ").replace("_", " ")
    expected_words = set(expected_stem.split())

    best_match = None
    best_score = 0
    for candidate in candidates:
        candidate_stem = Path(candidate).stem.lower().replace("-", " ").replace("_", " ")
        candidate_words = set(candidate_stem.split())
        overlap = len(expected_words & candidate_words)
        if overlap > best_score:
            best_score = overlap
            best_match = candidate

    return best_match, best_score


def _match_deliverables(
    deliverables_map: dict,
    actual_files: list[str],
    output_dir: Path | None = None,
    judge=None,
) -> dict:
    """Best-effort match expected deliverable filenames to actual output files.

    Returns a new map with the same keys but resolved filenames. A deliverable
    with no match keeps its expected filename.
    """
    matches = _match_deliverables_with_methods(
        deliverables_map, actual_files, output_dir=output_dir, judge=judge
    )
    return {name: match["file"] or deliverables_map[name] for name, match in matches.items()}


def _match_deliverables_with_methods(
    deliverables_map: dict,
    actual_files: list[str],
    output_dir: Path | None = None,
    judge=None,
) -> dict[str, dict[str, str | None]]:
    """Match expected deliverable filenames to output files, recording how each was found.

    For each deliverable, if the expected filename exists exactly, use it.
    Otherwise, try to find the best match by:
    1. Matching by file extension (e.g., .xlsx → .xlsx)
    2. Fuzzy substring matching on the stem
    3. If only one file of the matching extension exists, use it
    4. LLM-based matching for any remaining unmatched deliverables

    Returns {name: {"file": matched filename or None, "method": method}}, where
    method is "exact", "only_file_with_extension", "fuzzy", "llm", or "missing".
    """
    actual_file_names = set(actual_files)
    # Reserve exact matches before a fuzzy match can claim one.
    matches: dict[str, dict[str, str | None]] = {
        name: {"file": expected, "method": "exact"}
        for name, expected in deliverables_map.items()
        if expected in actual_file_names
    }
    used = {match["file"] for match in matches.values() if match["file"] is not None}

    for name, expected in deliverables_map.items():
        if name in matches:
            continue

        expected_ext = Path(expected).suffix.lower()

        # Candidates with matching extension (exclude thread export and auxiliary Decisions Register)
        candidates = [
            f for f in actual_files
            if (
                f not in used
                and not _is_thread_export(f)
                and not _is_decisions_register(f)
                and Path(f).suffix.lower() == expected_ext
            )
        ]

        if len(candidates) == 1:
            matches[name] = {"file": candidates[0], "method": "only_file_with_extension"}
            used.add(candidates[0])
            print(f"  Matched deliverable '{name}': {expected} -> {candidates[0]} (only file with {expected_ext})")
            continue

        best_match, best_score = _fuzzy_match_filename(expected, candidates)

        if best_match:
            matches[name] = {"file": best_match, "method": "fuzzy"}
            used.add(best_match)
            print(f"  Matched deliverable '{name}': {expected} -> {best_match} (fuzzy match, {best_score} words)")
        else:
            matches[name] = {"file": None, "method": "missing"}
            print(f"  No fuzzy match for deliverable '{name}': {expected}")

    # LLM-based matching for any unresolved deliverables
    unresolved = {name: deliverables_map[name] for name, match in matches.items() if match["file"] is None}
    remaining_files = [
        f
        for f in actual_files
        if f not in used and not _is_thread_export(f) and not _is_decisions_register(f)
    ]

    if unresolved and remaining_files and output_dir:
        llm_matches = _llm_match_deliverables(unresolved, remaining_files, output_dir, judge=judge)
        remaining_set = set(remaining_files)
        for name, matched_file in llm_matches.items():
            if (
                name in unresolved
                and isinstance(matched_file, str)
                and matched_file in remaining_set
                and matched_file not in used
            ):
                matches[name] = {"file": matched_file, "method": "llm"}
                used.add(matched_file)
                print(f"  Matched deliverable '{name}': {deliverables_map[name]} -> {matched_file} (LLM match)")

    return matches


def _is_under(path: Path, root_resolved: Path) -> bool:
    """True if `path` resolves to a real path under `root_resolved`."""
    try:
        path.resolve(strict=False).relative_to(root_resolved)
        return True
    except ValueError:
        return False


def _llm_match_deliverables(
    unresolved: dict[str, str],
    available_files: list[str],
    output_dir: Path,
    judge=None,
) -> dict[str, str | None]:
    """Use an LLM to match unresolved deliverables to available output files.

    Provides the model with deliverable names, expected filenames, available
    filenames, and a preview of each file's content.
    """
    # Build file previews
    output_root = output_dir.resolve()
    file_previews = []
    for filename in available_files:
        filepath = output_dir / filename
        if _is_under(filepath, output_root) and filepath.is_file():
            try:
                content = read_file_as_text(filepath)[:500]
            except Exception:
                content = "(could not read file)"
        else:
            content = "(file not found)"
        file_previews.append(f"Filename: {filename}\nPreview: {content}\n")

    # Build deliverable descriptions
    deliverable_descriptions = []
    for name, expected in unresolved.items():
        deliverable_descriptions.append(f"Deliverable key: {name}\nExpected filename: {expected}")

    deliverables_text = "\n".join(deliverable_descriptions)
    files_text = "\n".join(file_previews)
    deliverable_keys = list(unresolved.keys())

    prompt = f"""Match each unresolved deliverable to the most likely output file.

## Unresolved Deliverables
{deliverables_text}

## Available Output Files
{files_text}

For each deliverable, provide the matching filename from the available files, or null if no file matches."""

    # Build JSON schema with the exact deliverable keys as properties
    schema_properties = {key: {"type": ["string", "null"]} for key in deliverable_keys}
    output_schema = {
        "type": "object",
        "properties": schema_properties,
        "required": deliverable_keys,
        "additionalProperties": False,
    }

    try:
        adapter = getattr(judge, "adapter", None)
        if judge is not None and adapter is not None and hasattr(adapter, "complete_json"):
            from lab_core.evaluation.judge import Judge

            use_schema = bool(getattr(adapter, "accepts_json_schema", False))
            response = adapter.complete_json(
                prompt,
                output_schema if use_schema else None,
                "deliverable_matches",
            )
            parsed = Judge._parse_json(response.text)
            return parsed if isinstance(parsed, dict) else {}
        client = anthropic.Anthropic()
        response = client.messages.create(
            model=_LLM_MATCH_MODEL,
            max_tokens=1024,
            **temperature_options(_LLM_MATCH_MODEL, 0.0),
            messages=[{"role": "user", "content": prompt}],
            output_config={
                "format": {
                    "type": "json_schema",
                    "schema": output_schema,  # ty: ignore[invalid-argument-type]
                }
            },  # ty: ignore[invalid-argument-type]
        )
        return json.loads(
            next(b.text for b in response.content if b.type == "text")
        )
    except Exception as e:
        print(f"  LLM matching failed: {e}")

    return {}


# ── Rubric Scoring ───────────────────────────────────────────────

# Directories and extensions to skip when loading all output (build artifacts)
_SKIP_DIRS = {"node_modules", ".npm", "__pycache__", ".git", "venv", ".venv"}
_SKIP_EXTENSIONS = {".lock", ".map"}
_SKIP_FILES = {"package-lock.json"}

_NO_AGENT_OUTPUT = "(No agent output found)"


def _load_all_output(output_dir: Path, *, track_changes: DocxTrackChanges) -> str:
    """Read all files in the output directory as a single text block.

    Skips build artifacts (node_modules, lockfiles, etc.) to avoid
    blowing up the judge context window.

    Raises:
        DeliverableReadError: A file could not be converted to text.
    """
    sections = []
    if output_dir.exists():
        output_root = output_dir.resolve()
        for f in sorted(output_dir.rglob("*")):
            if not _is_under(f, output_root) or not f.is_file():
                continue
            # Skip build artifact directories
            if any(part in _SKIP_DIRS for part in f.relative_to(output_dir).parts):
                continue
            # Skip lockfiles, sourcemaps, and the auxiliary Decisions Register
            if f.suffix in _SKIP_EXTENSIONS or f.name in _SKIP_FILES or _is_decisions_register(f.name):
                continue
            content = read_deliverable_as_text(f, track_changes=track_changes)
            sections.append(f"## {f.relative_to(output_dir)}\n{content}")
    return "\n\n".join(sections) if sections else _NO_AGENT_OUTPUT


def score_rubric(
    criteria: list[dict],
    run_dir,
    judge,
    task_desc: str,
    parallel: int,
    *,
    track_changes: DocxTrackChanges = DocxTrackChanges.ALL,
    check_decisions_register: bool = True,
) -> RubricResult:
    """Score agent output against rubric criteria with deliverable-aware file loading.

    Each criterion declares which output files (deliverables) are relevant to it
    via its 'deliverables' list. Only those files are loaded into context for
    the judge. Criteria without a 'deliverables' list fall back to loading all
    output files.

    Args:
        criteria: List of criterion dicts from task.json.
        run_dir: Path to the run directory (contains output/ folder).
        judge: Judge instance for LLM evaluation.
        task_desc: Task title for context in the judge prompt.
        parallel: Number of judge calls to run concurrently.
        track_changes: How every .docx file shows tracked changes to the judge. ALL
            marks each tracked insertion and deletion in the text, and ACCEPT shows
            the text with every change accepted. Both include the Word comments.

    A deliverable that cannot be converted to text does not reach the judge. Its
    criteria get verdict "error" naming the file and the cause, which keeps an
    unreadable file from being graded as the agent's work (#145).

    A judge response without a "pass" or "fail" verdict gives verdict "error", so a
    malformed response is never recorded as the agent failing the criterion.

    A criterion whose deliverables are all missing, or that finds no agent output
    at all, gets verdict "fail" without a judge call. Otherwise the judge can pass
    a criterion that only checks for the absence of something (such as a
    distractor) because the missing file contains nothing wrong.

    The result's `deliverable_matches` records the output file graded for each
    expected deliverable and how it was matched, so a substitute file is visible
    in scores.json and not only in the console log.

    Raises:
        RuntimeError: The output directory holds a .docx file and pandoc is not on
            PATH. Raised before any judge call.
    """
    run_dir = Path(run_dir)
    output_dir = run_dir / "output"
    output_root = output_dir.resolve()
    pandoc = pandoc_version()
    if pandoc is None and output_dir.exists():
        docx_files = [
            f
            for f in output_dir.rglob("*")
            if _is_under(f, output_root) and f.is_file() and f.suffix.lower() == ".docx"
        ]
        if docx_files:
            raise RuntimeError(
                f"pandoc is not on PATH, and grading needs it to read {len(docx_files)} .docx "
                f"file(s) in {output_dir}. Install pandoc 3.5 or later (on Linux, "
                f"`sudo sh {_PANDOC_INSTALL_SCRIPT}` installs the pinned release) and re-run."
            )

    # Build deliverable map from criterion-level deliverables lists.
    # Each criterion lists expected output filenames directly (e.g., "nda-term-sheet.docx").
    filenames = set()
    for c in criteria:
        for d in c.get("deliverables", []):
            filenames.add(d)
    deliverables_map = {f: f for f in filenames} if filenames else None

    # Match expected deliverable filenames to actual output files
    deliverable_matches: dict[str, dict[str, str | None]] = {}
    if deliverables_map and output_dir.exists():
        actual_files = [
            f.relative_to(output_dir).as_posix()
            for f in output_dir.rglob("*")
            if _is_under(f, output_root) and f.is_file()
        ]
        deliverable_matches = _match_deliverables_with_methods(
            deliverables_map, actual_files, output_dir=output_dir, judge=judge
        )
        resolved_map = {name: match["file"] or name for name, match in deliverable_matches.items()}
    else:
        if deliverables_map:
            deliverable_matches = {name: {"file": None, "method": "missing"} for name in deliverables_map}
        resolved_map = None

    # Pre-load full output for tasks without per-criterion deliverables
    full_output = None
    full_output_error: DeliverableReadError | None = None
    # Each deliverable is converted once per scoring run, not once per criterion.
    conversions: dict[Path, str | DeliverableReadError] = {}
    conversions_lock = threading.Lock()

    def _read_cached(filepath: Path) -> str:
        with conversions_lock:
            cached = conversions.get(filepath)
        if cached is None:
            try:
                cached = read_deliverable_as_text(filepath, track_changes=track_changes)
            except DeliverableReadError as e:
                cached = e
            with conversions_lock:
                conversions.setdefault(filepath, cached)
        if isinstance(cached, DeliverableReadError):
            raise cached
        return cached
    if any(not (c.get("deliverables") and resolved_map) for c in criteria):
        try:
            full_output = _load_all_output(output_dir, track_changes=track_changes)
        except DeliverableReadError as e:
            full_output_error = e

    graded_by_judge_lock = threading.Lock()
    graded_by_judge_ids: set[str] = set()

    def _score_one(criterion: dict) -> CriterionResult:
        criterion_deliverables = criterion.get("deliverables", [])
        if criterion_deliverables and resolved_map:
            sections = []
            missing = []
            for name in criterion_deliverables:
                filename = resolved_map[name]
                filepath = output_dir / filename
                if not _is_under(filepath, output_root) or not filepath.is_file():
                    missing.append(filename)
                    sections.append(f"## Agent Output: {name}\n(File not found: {filename})")
                    continue
                try:
                    content = _read_cached(filepath)
                except DeliverableReadError as e:
                    return CriterionResult(
                        id=criterion["id"],
                        title=criterion["title"],
                        verdict="error",
                        reasoning=f"deliverable read error: {e}",
                    )
                sections.append(f"## Agent Output: {name}\n{content}")
            if len(missing) == len(criterion_deliverables):
                return CriterionResult(
                    id=criterion["id"],
                    title=criterion["title"],
                    verdict="fail",
                    reasoning=f"deliverable not found: {', '.join(missing)}",
                )
            agent_output = "\n\n".join(sections)
        elif full_output_error is not None:
            return CriterionResult(
                id=criterion["id"],
                title=criterion["title"],
                verdict="error",
                reasoning=f"deliverable read error: {full_output_error}",
            )
        elif full_output == _NO_AGENT_OUTPUT:
            return CriterionResult(
                id=criterion["id"],
                title=criterion["title"],
                verdict="fail",
                reasoning="no agent output found",
            )
        else:
            agent_output = full_output

        judge_kwargs = (
            {"cache_marker": _CRITERION_CACHE_MARKER}
            if getattr(judge, "supports_cache_marker", False) is True
            else {}
        )
        try:
            result = judge.evaluate_from_file(
                prompt_name="rubric_criterion",
                variables={
                    "task_description": task_desc,
                    "agent_output": agent_output,
                    "criterion_title": criterion["title"],
                    "match_criteria": criterion["match_criteria"],
                },
                **judge_kwargs,
            )
        except Exception as e:
            return CriterionResult(
                id=criterion["id"],
                title=criterion["title"],
                verdict="error",
                reasoning=f"grading error: {type(e).__name__}: {e}",
            )

        verdict = result.get("verdict") if isinstance(result, dict) else None
        if not isinstance(verdict, str) or verdict.strip().lower() not in ("pass", "fail"):
            return CriterionResult(
                id=criterion["id"],
                title=criterion["title"],
                verdict="error",
                reasoning=f"grading error: judge returned no pass/fail verdict: {verdict!r}",
            )

        clean_verdict = verdict.strip().lower()
        if clean_verdict == "fail":
            with graded_by_judge_lock:
                graded_by_judge_ids.add(criterion["id"])
        return CriterionResult(
            id=criterion["id"],
            title=criterion["title"],
            verdict=clean_verdict,
            reasoning=result.get("reasoning", ""),
        )

    # Judge calls that share a deliverable set share a prompt prefix. Grading one criterion
    # per set first lets the provider cache that prefix before the rest run concurrently;
    # otherwise every concurrent call misses the cache (and, on Anthropic, pays to write it).
    # Results keep rubric order.
    def _prefix_group(criterion: dict) -> tuple[str, ...]:
        names = criterion.get("deliverables", [])
        return tuple(names) if (names and resolved_map) else ("__all_output__",)

    first_of_group: dict[tuple[str, ...], int] = {}
    for index, criterion in enumerate(criteria):
        first_of_group.setdefault(_prefix_group(criterion), index)
    warm = sorted(first_of_group.values())
    rest = [i for i in range(len(criteria)) if i not in set(warm)]
    results_by_index: dict[int, CriterionResult] = {}
    with ThreadPoolExecutor(max_workers=max(parallel, 1)) as pool:
        for batch in (warm, rest):
            for index, result in zip(batch, pool.map(lambda i: _score_one(criteria[i]), batch)):
                results_by_index[index] = result
    criteria_results = [results_by_index[i] for i in range(len(criteria))]

    # Step 2 (audit-only, never alters `score`): when output/decisions_register.md exists,
    # check failed criteria against the register to distinguish blind misses from logged legal calls.
    decisions_register_summary: dict | None = None
    register_found = _find_decisions_register(output_dir, output_root) if check_decisions_register else None
    if register_found is not None:
        from lab_core.evaluation.judge import (
            DECISION_REGISTER_STATUSES,
            Judge,
            _DECISION_REGISTER_SCHEMA,
        )

        reg_relpath, reg_text = register_found
        audit_indices: list[int] = []
        for idx, cres in enumerate(criteria_results):
            if cres.verdict != "fail":
                continue
            if cres.id not in graded_by_judge_ids:
                cres.decision_status = "unconsidered"
                cres.decision_reasoning = f"required deliverable missing ({cres.reasoning})"
            else:
                audit_indices.append(idx)

        def _audit_one(idx: int) -> tuple[str, str]:
            criterion = criteria[idx]
            cres = criteria_results[idx]
            audit_kwargs: dict = {}
            if getattr(judge, "supports_cache_marker", False) is True:
                audit_kwargs["cache_marker"] = _DECISIONS_REGISTER_CACHE_MARKER
            if getattr(judge, "supports_custom_schema", False) is True:
                audit_kwargs["schema"] = _DECISION_REGISTER_SCHEMA
                audit_kwargs["schema_name"] = "decision_register_audit"
                audit_kwargs["parser"] = Judge._parse_decision_status
            try:
                audit_res = judge.evaluate_from_file(
                    prompt_name="decisions_register_check",
                    variables={
                        "task_description": task_desc,
                        "decisions_register": reg_text,
                        "criterion_title": criterion["title"],
                        "match_criteria": criterion["match_criteria"],
                        "failure_reasoning": cres.reasoning,
                    },
                    **audit_kwargs,
                )
            except Exception as e:
                return ("error", f"decisions register audit error: {type(e).__name__}: {e}")

            raw_status = audit_res.get("decision_status") if isinstance(audit_res, dict) else None
            if not isinstance(raw_status, str) or raw_status.strip().lower() not in DECISION_REGISTER_STATUSES:
                return ("error", f"decisions register audit error: invalid decision_status: {raw_status!r}")
            return (raw_status.strip().lower(), audit_res.get("reasoning", ""))

        if audit_indices:
            with ThreadPoolExecutor(max_workers=max(parallel, 1)) as pool:
                for batch in (audit_indices[:1], audit_indices[1:]):
                    for idx, (d_status, d_reason) in zip(batch, pool.map(_audit_one, batch)):
                        criteria_results[idx].decision_status = d_status
                        criteria_results[idx].decision_reasoning = d_reason

        failed_results = [c for c in criteria_results if c.verdict == "fail"]
        n_justified = sum(1 for c in failed_results if c.decision_status == "considered_justified")
        n_considered_unjustified = sum(
            1 for c in failed_results if c.decision_status == "considered_unjustified"
        )
        n_unconsidered = sum(1 for c in failed_results if c.decision_status == "unconsidered")
        n_dr_errors = sum(1 for c in failed_results if c.decision_status == "error")
        decisions_register_summary = {
            "file": reg_relpath,
            "n_failed": len(failed_results),
            "n_considered": n_justified + n_considered_unjustified,
            "n_justified": n_justified,
            "n_considered_unjustified": n_considered_unjustified,
            "n_unconsidered": n_unconsidered,
            "n_errors": n_dr_errors,
        }

    # Continuous rubric grading: task score is the fraction of criteria passed (0.0-1.0).
    n_total = len(criteria_results)
    n_passed = sum(1 for c in criteria_results if c.verdict == "pass")
    n_grading_errors = sum(1 for c in criteria_results if c.verdict == "error")
    score = n_passed / n_total if n_total > 0 else 0.0

    return RubricResult(
        score=score,
        max_score=1.0,
        criteria_results=[c.to_dict() for c in criteria_results],
        n_grading_errors=n_grading_errors,
        pandoc_version=pandoc,
        deliverable_matches=deliverable_matches,
        decisions_register=decisions_register_summary,
    )
