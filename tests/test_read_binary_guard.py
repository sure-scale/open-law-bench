"""Tests for the `read` tool's refusal of image files, binary files, and UTF-16
and UTF-32 text.

A stub sandbox stands in for podman, so these tests run offline.
"""

import codecs
from pathlib import Path

import pytest

from lab_core.harness.tools import _BINARY_SNIFF_BYTES, ToolExecutor
from lab_core.sandbox.sandbox import ExecResult

# A complete 1x1 PNG. Like every PNG, it has NUL bytes in its first 16 bytes.
PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
)


class StubSandbox:
    """Serves file bytes by sandbox path, and records the paths read and the
    commands run.

    A file whose value is an exception raises it when read. It has the host
    paths that `ToolExecutor` reads at construction.
    """

    def __init__(self, files: dict[str, bytes | Exception], parser_stdout: str = ""):
        self.files = files
        self.parser_stdout = parser_stdout
        self.read_paths: list[str] = []
        self.commands: list[str] = []
        self.documents_dir = self.output_dir = self.workspace_dir = Path("/unused")

    def exec(self, command: str, **kwargs) -> ExecResult:
        self.commands.append(command)
        return ExecResult(stdout=self.parser_stdout, stderr="", returncode=0)

    def exists(self, path: str) -> bool:
        return path in self.files

    def read_file(self, path: str) -> bytes:
        self.read_paths.append(path)
        content = self.files[path]
        if isinstance(content, Exception):
            raise content
        return content


def _executor(sandbox: StubSandbox) -> ToolExecutor:
    return ToolExecutor(sandbox=sandbox)  # ty: ignore[invalid-argument-type]


@pytest.mark.parametrize(
    ("name", "suffix"),
    [
        ("page-1.png", ".png"),
        ("thumbs/slide-1.jpg", ".jpg"),
        ("scan.JPEG", ".jpeg"),
        ("chart.gif", ".gif"),
        ("figure.webp", ".webp"),
        ("figure.bmp", ".bmp"),
        ("scan.tif", ".tif"),
        ("scan.TIFF", ".tiff"),
    ],
)
def test_read_rejects_an_image_without_reading_it(name: str, suffix: str):
    sandbox = StubSandbox({f"/workspace/{name}": PNG_1X1})

    result = _executor(sandbox).execute("read", {"file_path": name})

    assert result == (
        f"Error: cannot read /workspace/{name}: read returns text, and this is an "
        f"image file ({suffix}). To check the content of a document, call read on "
        "the .docx, .xlsx, .pptx or .pdf file itself."
    )
    assert sandbox.read_paths == []


def test_offset_and_limit_do_not_slice_the_error_away():
    sandbox = StubSandbox({"/workspace/page-1.png": PNG_1X1})
    executor = _executor(sandbox)

    whole = executor.execute("read", {"file_path": "page-1.png"})
    paged = executor.execute(
        "read", {"file_path": "page-1.png", "offset": 100, "limit": 50}
    )

    assert paged == whole
    assert paged.startswith("Error: cannot read /workspace/page-1.png")


@pytest.mark.parametrize("name", ["blob.bin", "page", "notes.txt"])
def test_read_rejects_binary_content_whatever_the_suffix(name: str):
    data = PNG_1X1 * 20
    assert len(data) == 1_380
    sandbox = StubSandbox({f"/workspace/{name}": data})

    result = _executor(sandbox).execute("read", {"file_path": name})

    assert result == (
        f"Error: cannot read /workspace/{name}: read returns UTF-8 text, and this "
        "file has NUL bytes (1,380 bytes), so it is a binary file or text in "
        "another encoding such as UTF-16. read extracts the text of .docx, .xlsx, "
        ".pptx and .pdf files."
    )
    assert "\ufffd" not in result


CLAUSE = "Section 4.2\nTermination for cause.\n"
# Chinese text with no ASCII character, space or line break. In UTF-16 it has
# no NUL byte, so only the byte order mark shows the encoding.
CJK_CLAUSE = "第四条第二款因故终止" * 500


@pytest.mark.parametrize(
    ("data", "encoding"),
    [
        (codecs.BOM_UTF16_LE + CLAUSE.encode("utf-16-le"), "UTF-16"),
        (codecs.BOM_UTF16_BE + CLAUSE.encode("utf-16-be"), "UTF-16"),
        (codecs.BOM_UTF16_LE + CJK_CLAUSE.encode("utf-16-le"), "UTF-16"),
        (codecs.BOM_UTF32_LE + CLAUSE.encode("utf-32-le"), "UTF-32"),
        (codecs.BOM_UTF32_BE + CLAUSE.encode("utf-32-be"), "UTF-32"),
    ],
)
def test_read_rejects_utf16_and_utf32_text_with_a_byte_order_mark(
    data: bytes, encoding: str
):
    sandbox = StubSandbox({"/workspace/notes.txt": data})

    result = _executor(sandbox).execute("read", {"file_path": "notes.txt"})

    assert result == (
        "Error: cannot read /workspace/notes.txt: read returns UTF-8 text, and "
        f"this file is {encoding} text ({len(data):,} bytes). Convert it to UTF-8 "
        "to read it."
    )


def test_the_cjk_utf16_sample_has_no_nul_byte():
    data = codecs.BOM_UTF16_LE + CJK_CLAUSE.encode("utf-16-le")

    assert b"\x00" not in data


@pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"])
def test_read_rejects_utf16_and_utf32_text_without_a_byte_order_mark(codec: str):
    data = CLAUSE.encode(codec)
    sandbox = StubSandbox({"/workspace/notes.txt": data})

    result = _executor(sandbox).execute("read", {"file_path": "notes.txt"})

    assert result == (
        "Error: cannot read /workspace/notes.txt: read returns UTF-8 text, and "
        f"this file has NUL bytes ({len(data):,} bytes), so it is a binary file or "
        "text in another encoding such as UTF-16. read extracts the text of .docx, "
        ".xlsx, .pptx and .pdf files."
    )


def test_utf8_text_with_a_byte_order_mark_reads_as_before():
    sandbox = StubSandbox({"/workspace/notes.txt": codecs.BOM_UTF8 + CLAUSE.encode()})

    result = _executor(sandbox).execute("read", {"file_path": "notes.txt"})

    assert result == "\ufeff" + CLAUSE


def test_only_the_leading_bytes_are_checked_for_nul():
    last_checked = b"a" * (_BINARY_SNIFF_BYTES - 1) + b"\x00"
    first_unchecked = b"a" * _BINARY_SNIFF_BYTES + b"\x00tail"
    sandbox = StubSandbox(
        {
            "/workspace/last_checked.txt": last_checked,
            "/workspace/first_unchecked.txt": first_unchecked,
        }
    )
    executor = _executor(sandbox)

    rejected = executor.execute("read", {"file_path": "last_checked.txt"})
    passed = executor.execute("read", {"file_path": "first_unchecked.txt"})

    assert rejected.startswith("Error: cannot read /workspace/last_checked.txt")
    assert passed == first_unchecked.decode()


@pytest.mark.parametrize(
    ("data", "text"),
    [
        (b"Section 4.2\nTermination for cause.\n", "Section 4.2\nTermination for cause.\n"),
        ("§ 4.2 — Señor Núñez\n".encode(), "§ 4.2 — Señor Núñez\n"),
        # Latin-1 bytes are not valid UTF-8. They still come back, with a
        # replacement character for each one.
        (b"caf\xe9 au lait", "caf\ufffd au lait"),
        (b"", ""),
    ],
)
def test_text_files_read_as_before(data: bytes, text: str):
    sandbox = StubSandbox({"/workspace/notes.txt": data})

    assert _executor(sandbox).execute("read", {"file_path": "notes.txt"}) == text


@pytest.mark.parametrize("ext", ["docx", "xlsx", "pptx", "pdf"])
def test_office_and_pdf_files_still_go_to_the_parser(ext: str):
    # These formats are binary too. `read` never looks at their bytes.
    sandbox = StubSandbox({f"/workspace/deal.{ext}": PNG_1X1}, parser_stdout="parsed text")

    result = _executor(sandbox).execute("read", {"file_path": f"deal.{ext}"})

    assert result == "parsed text"
    assert sandbox.commands == [f"parse-doc {ext} /workspace/deal.{ext}"]
    assert sandbox.read_paths == []


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (IsADirectoryError(), "Error: /workspace/drafts is a directory, not a file"),
        (
            PermissionError("denied"),
            "Error: failed to read /workspace/drafts: PermissionError: denied",
        ),
    ],
)
def test_read_failures_come_back_as_before(error: Exception, message: str):
    sandbox = StubSandbox({"/workspace/drafts": error})

    assert _executor(sandbox).execute("read", {"file_path": "drafts"}) == message


def test_edit_rejects_empty_old_string():
    sandbox = StubSandbox({"/workspace/draft.md": b"hello"})
    result = _executor(sandbox).execute(
        "edit",
        {"file_path": "draft.md", "old_string": "", "new_string": "X", "replace_all": True},
    )
    assert "old_string is required" in result
    assert sandbox.files["/workspace/draft.md"] == b"hello"


class _WriteStubSandbox(StubSandbox):
    def write_file(self, path: str, content: str) -> None:
        self.files[path] = content.encode("utf-8")


def test_write_normalizes_output_prefix_and_rejects_bare_output():
    sandbox = _WriteStubSandbox({})
    executor = _executor(sandbox)

    ok = executor.execute("write", {"file_path": "./output/memo.md", "content": "# Memo\n"})
    assert ok.endswith("/workspace/output/memo.md")
    assert sandbox.files["/workspace/output/memo.md"] == b"# Memo\n"

    for bad in ("output", "output/", "./"):
        err = executor.execute("write", {"file_path": bad, "content": "x"})
        assert err.startswith("Error:")


def test_write_rejects_binary_extensions_and_serialized_chunks():
    sandbox = _WriteStubSandbox({})
    executor = _executor(sandbox)

    assert executor.execute("write", {"file_path": "memo.docx", "content": "# hi"}).startswith("Error:")
    chunked = repr(["# Heading\\n", "Body text that makes this longer than fifty characters overall.\\n"])
    assert executor.execute("write", {"file_path": "memo.md", "content": chunked}).startswith("Error:")
    assert not sandbox.files


def test_read_single_part_eml_is_verbatim():
    raw = (
        "From: alice@example.com\r\n"
        "To: bob@example.com\r\n"
        "Subject: Plain text notice\r\n"
        "\r\n"
        "Hello Bob,\r\n"
        "This single-part email must stay byte-identical.\r\n"
    ).encode("utf-8")
    sandbox = StubSandbox({"/workspace/documents/notice.eml": raw})

    result = _executor(sandbox).execute("read", {"file_path": "notice.eml"})

    assert result == raw.decode("utf-8")


def test_read_multipart_eml_extracts_body_nested_rfc822_and_omits_base64_attachments():
    import base64
    from email.message import EmailMessage

    inner = EmailMessage()
    inner["From"] = "counsel@example.com"
    inner["To"] = "alice@example.com"
    inner["Subject"] = "Forwarded memo"
    inner.set_content("Inner forwarded body text.")

    pdf_bytes = b"%PDF-1.4\n" + (b"0123456789ABCDEF" * 200)
    pdf_b64_sample = base64.b64encode(pdf_bytes).decode("ascii")[:60]

    outer = EmailMessage()
    outer["From"] = "alice@example.com"
    outer["To"] = "bob@example.com"
    outer["Date"] = "Mon, 23 Dec 2026 10:00:00 +0000"
    outer["Subject"] = "Closing package"
    outer.set_content("Please review the attached closing memo and PDF.")
    outer.add_attachment(inner, filename="forwarded.eml")
    outer.add_attachment(pdf_bytes, maintype="application", subtype="pdf", filename="exhibit-a.pdf")

    sandbox = StubSandbox({"/workspace/documents/closing.eml": outer.as_bytes()})
    result = _executor(sandbox).execute("read", {"file_path": "closing.eml"})

    assert "From: alice@example.com" in result
    assert "Subject: Closing package" in result
    assert "Please review the attached closing memo and PDF." in result
    assert "--- Attached Email: forwarded.eml ---" in result
    assert "Subject: Forwarded memo" in result
    assert "Inner forwarded body text." in result
    assert "[Attachments]" in result
    assert "exhibit-a.pdf (application/pdf," in result
    assert pdf_b64_sample not in result


def test_read_real_lab2_multipart_eml():
    import email
    import email.policy
    import re

    docs_dir = Path(__file__).resolve().parent.parent / "tasks" / "lab2-samples" / "litigation-sample" / "documents"
    if not docs_dir.is_dir():
        pytest.skip("LAB 2.0 sample documents not present")

    multipart_emls = [
        p
        for p in sorted(docs_dir.rglob("*.eml"))
        if email.message_from_bytes(p.read_bytes(), policy=email.policy.default).is_multipart()
    ]
    assert multipart_emls, "expected at least one multipart .eml in lab2 litigation-sample"
    target = max(multipart_emls, key=lambda p: p.stat().st_size)
    raw = target.read_bytes()

    sandbox = StubSandbox({f"/workspace/documents/{target.name}": raw})
    result = _executor(sandbox).execute("read", {"file_path": target.name})

    assert len(result) < 50_000
    assert "[Attachments]" in result
    assert not re.search(r"^[A-Za-z0-9+/=]{76}$", result, re.M)
