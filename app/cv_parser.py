"""Lecture d'un CV, quel que soit son format.

Les formats texte (PDF, Word, TXT) sont convertis localement. Les images et les PDF
numérisés (sans couche texte) sont transmis tels quels à Claude, qui sait les lire.
"""

import io
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from pypdf import PdfReader

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
SUPPORTED = {".pdf", ".docx", ".txt", ".md", *IMAGE_TYPES}

# En dessous de ce nombre de caractères, on considère le PDF comme numérisé.
MIN_PDF_TEXT = 200


class UnsupportedFormat(ValueError):
    pass


@dataclass
class CvContent:
    """Soit du texte, soit un fichier binaire à faire lire par Claude."""

    text: str | None = None
    binary: bytes | None = None
    media_type: str | None = None


def read_cv(filename: str, data: bytes) -> CvContent:
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED:
        raise UnsupportedFormat(f"Format non pris en charge : {ext or 'inconnu'}")

    if ext == ".pdf":
        text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
        if len(text.strip()) >= MIN_PDF_TEXT:
            return CvContent(text=text)
        return CvContent(binary=data, media_type="application/pdf")

    if ext == ".docx":
        doc = Document(io.BytesIO(data))
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                parts.append(" | ".join(cell.text for cell in row.cells))
        return CvContent(text="\n".join(parts))

    if ext in IMAGE_TYPES:
        return CvContent(binary=data, media_type=IMAGE_TYPES[ext])

    return CvContent(text=data.decode("utf-8", errors="replace"))
