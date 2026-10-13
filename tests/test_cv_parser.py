import io

import pytest
from docx import Document

from app.cv_parser import UnsupportedFormat, read_cv


def test_docx_text_includes_tables():
    doc = Document()
    doc.add_paragraph("Chargé de projet TI")
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Compétences"
    table.rows[0].cells[1].text = "Agile"
    buf = io.BytesIO()
    doc.save(buf)
    text = read_cv("cv.docx", buf.getvalue()).text
    assert "Chargé de projet TI" in text and "Agile" in text


def test_image_is_sent_as_binary():
    cv = read_cv("cv.JPG", b"\xff\xd8fake")
    assert cv.text is None and cv.media_type == "image/jpeg"


def test_txt_and_unsupported():
    assert read_cv("cv.txt", "Bonjour".encode()).text == "Bonjour"
    with pytest.raises(UnsupportedFormat):
        read_cv("cv.exe", b"")
