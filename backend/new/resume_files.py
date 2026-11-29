"""Identify resumes by content and extract their text."""
import io
import os
import zipfile
from typing import Optional

MAX_TEXT_CHARS = 50_000
MAX_PDF_PAGES = 100
MAX_DOCX_UNZIPPED = 50 * 1024 * 1024


class UnsupportedFile(ValueError):
    pass


def detect_kind(content: bytes) -> Optional[str]:
    if content.startswith(b"%PDF-"):
        return ".pdf"
    if content.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as z:
                names = set(z.namelist())
        except zipfile.BadZipFile:
            return None
        return ".docx" if {"[Content_Types].xml", "word/document.xml"} <= names else None
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    return ".txt" if all(c.isprintable() or c in "\t\n\r\f\xa0" or ord(c) > 127 for c in text) else None


def _pdf_text(content: bytes) -> str:
    from pypdf import PdfReader

    parts: list[str] = []
    size = 0
    for i, page in enumerate(PdfReader(io.BytesIO(content)).pages):
        if i >= MAX_PDF_PAGES or size >= MAX_TEXT_CHARS:
            break
        parts.append(page.extract_text() or "")
        size += len(parts[-1])
    return "\n".join(parts)


def _docx_text(content: bytes) -> str:
    from docx import Document
    from docx.table import Table

    with zipfile.ZipFile(io.BytesIO(content)) as z:
        if sum(i.file_size for i in z.infolist()) > MAX_DOCX_UNZIPPED:
            raise UnsupportedFile("Document is too large when unpacked.")

    parts: list[str] = []
    for block in Document(io.BytesIO(content)).iter_inner_content():
        if isinstance(block, Table):
            # Résumé templates often lay content out in tables.
            for row in block.rows:
                parts.append("\t".join(cell.text for cell in row.cells))
        else:
            parts.append(block.text)
    return "\n".join(parts)


def extract_text(filename: str, content: bytes) -> str:
    kind = detect_kind(content)
    if kind is None or os.path.splitext(filename)[1].lower() != kind:
        raise UnsupportedFile(
            "Only PDF, DOCX and TXT files are supported, and the content must match the extension."
        )
    try:
        if kind == ".pdf":
            text = _pdf_text(content)
        elif kind == ".docx":
            text = _docx_text(content)
        else:
            text = content.decode("utf-8-sig")
    except UnsupportedFile:
        raise
    except Exception as e:  # parsers raise many types on malformed input
        raise UnsupportedFile("Could not read this file.") from e
    return text[:MAX_TEXT_CHARS]
