import io
import zipfile

import pytest
from docx import Document
from fastapi import HTTPException

from new import resume_files
from new.middleware import BodyLimitMiddleware, MAX_BODY_BYTES, MAX_UPLOAD_BYTES
from new.resume_files import UnsupportedFile, extract_text


def upload(client, headers, name, body):
    return client.post("/api/new/resumes", headers=headers, files={"file": (name, body)})


def docx_bytes():
    doc = Document()
    doc.add_paragraph("Senior Python Engineer")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Skills"
    table.cell(0, 1).text = "Docker and Kubernetes, 7 years"
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def test_docx_text_includes_tables():
    text = extract_text("cv.docx", docx_bytes())
    assert "Senior Python Engineer" in text
    assert "Docker and Kubernetes" in text
    assert "PK" not in text


def test_docx_upload_end_to_end(client, alice):
    res = upload(client, alice, "cv.docx", docx_bytes())
    assert res.status_code == 200
    assert {"python", "docker", "kubernetes"} <= set(res.json()["parsed_skills"])
    assert res.json()["years_experience"] == 7


def test_exactly_10_mb_is_accepted(client, alice):
    assert upload(client, alice, "cv.txt", b"a" * MAX_UPLOAD_BYTES).status_code == 200


def test_one_byte_over_is_rejected(client, alice):
    assert upload(client, alice, "cv.txt", b"a" * (MAX_UPLOAD_BYTES + 1)).status_code == 413


def test_declared_length_over_limit_is_rejected(client, alice):
    assert upload(client, alice, "cv.txt", b"a" * (MAX_BODY_BYTES + 1)).status_code == 413


def test_chunked_body_without_length_is_rejected(client, alice):
    def body():
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="cv.txt"\r\n\r\n'
        for _ in range(12):
            yield b"a" * 1024 * 1024
        yield b"\r\n--b--\r\n"

    headers = {**alice, "Content-Type": "multipart/form-data; boundary=b"}
    assert client.post("/api/new/resumes", headers=headers, content=body()).status_code == 413


def plain_zip():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("x.txt", "hi")
    return out.getvalue()


@pytest.mark.parametrize("name,body", [
    ("cv.pdf", b"just text"),
    ("cv.txt", b"%PDF-1.4 pretending"),
    ("cv.txt", b"\x7fELF\x00\x01"),
    ("cv.txt", b"\xff\xfe\x00bad"),
    ("cv.docx", plain_zip()),
    ("cv.docx", b"PK\x03\x04 truncated"),
    ("cv.pdf", b"%PDF-1.4 corrupt"),
    ("cv.html", b"<script>alert(1)</script>"),
    ("cv", b"no extension"),
])
def test_type_is_checked_by_content(client, alice, name, body):
    assert upload(client, alice, name, body).status_code == 415


def test_real_pdf_is_accepted():
    from pypdf import PdfWriter
    out = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    writer.write(out)
    assert extract_text("cv.PDF", out.getvalue()) == ""


def test_docx_bomb_is_rejected(monkeypatch):
    monkeypatch.setattr(resume_files, "MAX_DOCX_UNZIPPED", 100)
    with pytest.raises(UnsupportedFile, match="too large"):
        extract_text("cv.docx", docx_bytes())


async def test_streaming_limit_stops_reading_early():
    """The body must be cut off in flight, not after it has been spooled to disk."""
    reads = 0

    async def receive():
        nonlocal reads
        reads += 1
        return {"type": "http.request", "body": b"a" * 1024 * 1024, "more_body": reads < 50}

    async def app(scope, receive, send):
        while (await receive())["more_body"]:
            pass

    async def send(message):
        pass

    with pytest.raises(HTTPException) as e:
        await BodyLimitMiddleware(app)({"type": "http", "headers": []}, receive, send)
    assert e.value.status_code == 413 and reads <= 11
