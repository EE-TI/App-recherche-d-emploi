"""Transforme le CV adapté (texte simple) en document Word."""

import io
import re

from docx import Document
from docx.shared import Pt


def _is_heading(line: str) -> bool:
    letters = [c for c in line if c.isalpha()]
    return len(line) <= 60 and len(letters) >= 3 and (line.isupper() or line.endswith(":"))


def cv_document(text: str) -> bytes:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        bullet = re.match(r"^[-•·*▪]\s+(.*)", line)
        if bullet:
            doc.add_paragraph(bullet.group(1), style="List Bullet")
        elif _is_heading(line):
            doc.add_heading(line.rstrip(":"), level=2)
        else:
            doc.add_paragraph(line)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
