"""
Analizador de PDFs.

Usa PyMuPDF para extraer texto e imágenes por página y clasifica
cada página en: texto, imagen (incluye img+txt), o nula.
"""
from dataclasses import dataclass

import fitz  # PyMuPDF


@dataclass
class PdfAnalysis:
    text_pages: int
    image_pages: int
    null_pages: int
    total_pages: int


def analyze_pdf(file_path: str) -> PdfAnalysis:
    """
    Analiza un PDF y devuelve el conteo de páginas clasificadas.

    Reglas:
    - Páginas con solo texto → text_pages
    - Páginas con imágenes (incluso si también tienen texto) → image_pages
    - Páginas sin texto ni imágenes → null_pages
    """
    doc = fitz.open(file_path)
    total_pages = len(doc)

    text_count = 0
    image_count = 0
    null_count = 0

    for page_num in range(total_pages):
        page = doc[page_num]

        # Extraer texto
        text = page.get_text().strip()

        # Extraer imágenes
        images = page.get_images(full=True)

        has_text = bool(text)
        has_images = bool(images)

        if has_images:
            image_count += 1
        elif has_text:
            text_count += 1
        else:
            null_count += 1

    doc.close()

    return PdfAnalysis(
        text_pages=text_count,
        image_pages=image_count,
        null_pages=null_count,
        total_pages=total_pages,
    )
