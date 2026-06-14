"""
Utilidades para procesamiento por LOTES de PDF.

Flujo:
  1. Clasificar todas las páginas → hash map (keep / discard)
  2. Filtrar PDF en memoria (solo keep pages)
  3. Dividir páginas limpias en batches de N (default 10)
  4. Para cada batch, extraer contenido en formato multimodal listo para DeepSeek
"""
import io
import base64
from dataclasses import dataclass, field
from typing import List

import fitz  # PyMuPDF
from pdf2image import convert_from_bytes

from src.utils.page_utils import page_analyzer, text_extractor, page_to_image


# ─────────────────────────────────────────────────────────────
#  Dataclasses
# ─────────────────────────────────────────────────────────────

@dataclass
class PageClassification:
    """Resultado de clasificación de una página."""
    page_num: int
    classification: str  # "text" | "img" | "blank"
    has_text: bool
    has_images: bool


@dataclass
class BatchContent:
    """Contenido extraído de un batch listo para DeepSeek."""
    batch_index: int
    pages: List[int]
    content_parts: list  # list[dict] → multimodal para DeepSeek
    batch_type: str      # "text" | "images" | "mixed"


# ─────────────────────────────────────────────────────────────
#  1. Clasificar PDF entero → hash map page → classification
# ─────────────────────────────────────────────────────────────

def classify_all_pages(pdf_path: str) -> list[PageClassification]:
    """
    Clasifica TODAS las páginas de un PDF usando page_analyzer.

    Returns:
        list[PageClassification]: Una por página, con su tipo y metadatos.
    """
    doc = fitz.open(pdf_path)
    total = len(doc)
    results: list[PageClassification] = []

    for page_num in range(total):
        page = doc[page_num]
        text = page.get_text().strip()
        images = page.get_images(full=True)

        classification = page_analyzer(
            page=page,
            pdf_path=pdf_path,
            page_num=page_num,
        )

        results.append(PageClassification(
            page_num=page_num,
            classification=classification,
            has_text=bool(text),
            has_images=bool(images),
        ))

    doc.close()
    return results


def build_keep_map(classifications: list[PageClassification]) -> list[int]:
    """
    Filtra páginas: solo conserva las que NO son "blank".

    Returns:
        list[int]: Números de página (0-indexed) a conservar.
    """
    return [
        c.page_num for c in classifications
        if c.classification != "blank"
    ]


# ─────────────────────────────────────────────────────────────
#  2. Filtrar PDF en memoria (solo keep pages)
# ─────────────────────────────────────────────────────────────

def filter_pdf_in_memory(pdf_bytes: bytes, keep_pages: list[int]) -> bytes:
    """
    Crea un nuevo PDF en memoria con SOLO las páginas indicadas.

    Args:
        pdf_bytes: PDF original en bytes.
        keep_pages: Lista de números de página (0-indexed) a conservar.

    Returns:
        bytes: Nuevo PDF filtrado.
    """
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    new_doc = fitz.open()

    for page_num in keep_pages:
        new_doc.insert_pdf(doc, from_page=page_num, to_page=page_num)

    output_bytes = new_doc.tobytes()
    new_doc.close()
    doc.close()
    return output_bytes


# ─────────────────────────────────────────────────────────────
#  3. Dividir páginas en batches
# ─────────────────────────────────────────────────────────────

def create_batches(
    keep_pages: list[int],
    classifications: list[PageClassification],
    batch_size: int = 10,
) -> list[list[int]]:
    """
    Divide las páginas a conservar en batches de tamaño fijo.

    Args:
        keep_pages: Páginas filtradas (no blank).
        classifications: Clasificaciones de todas las páginas.
        batch_size: Máximo de páginas por batch (default 10).

    Returns:
        list[list[int]]: Lista de batches, cada batch es una lista de page_nums.
    """
    return [
        keep_pages[i:i + batch_size]
        for i in range(0, len(keep_pages), batch_size)
    ]


# ─────────────────────────────────────────────────────────────
#  4. Extraer contenido de un batch (multimodal)
# ─────────────────────────────────────────────────────────────

def classify_batch_type(
    batch_pages: list[int],
    classifications: list[PageClassification],
) -> str:
    """
    Clasifica un batch completo según el tipo de contenido.

    Returns:
        "text"   → todas las páginas del batch son solo texto
        "images" → todas las páginas del batch son imágenes
        "mixed"  → combinación de texto e imágenes
    """
    types_in_batch = set()
    for page_num in batch_pages:
        c = classifications[page_num]
        types_in_batch.add(c.classification)

    if "img" in types_in_batch and "text" in types_in_batch:
        return "mixed"
    if "img" in types_in_batch:
        return "images"
    return "text"


def extract_batch_content(
    pdf_path: str,
    batch_pages: list[int],
    classifications: list[PageClassification],
    batch_index: int,
    dpi: int = 200,
) -> BatchContent:
    """
    Extrae el contenido de un batch en formato multimodal listo para DeepSeek.

    Para páginas "text" → extrae texto plano.
    Para páginas "img"  → renderiza a PNG y convierte a base64.
    Para "mixed"        → combina ambos formatos en orden.

    Args:
        pdf_path: Ruta al PDF en disco (temporal).
        batch_pages: Páginas que componen este batch.
        classifications: Clasificaciones del PDF completo.
        batch_index: Índice del batch (para logging).
        dpi: Resolución para renderizar imágenes (200 default para ahorrar tokens).

    Returns:
        BatchContent: Contenido listo para enviar a DeepSeek.
    """
    batch_type = classify_batch_type(batch_pages, classifications)
    content_parts = []

    for page_num in batch_pages:
        c = classifications[page_num]

        if c.classification == "text" or (c.classification == "img" and c.has_text and batch_type == "mixed"):
            # Extraer texto
            doc = fitz.open(pdf_path)
            page = doc[page_num]
            text = text_extractor(page)
            doc.close()
            if text:
                content_parts.append({
                    "type": "text",
                    "text": f"[Page {page_num + 1}]: {text}"
                })

        if c.classification == "img":
            # Renderizar a imagen base64 (JPEG comprimido)
            img_bytes = page_to_image(pdf_path, page_num, dpi=dpi)
            b64 = base64.b64encode(img_bytes).decode("utf-8")
            content_parts.append({
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{b64}"
                }
            })

    # ── Guard: MiMo (y muchos modelos multimodales) requieren al menos
    #     un bloque "text" en el mensaje del usuario. Si el batch es
    #     solo imágenes, inyectamos una instrucción mínima.
    if not any(part.get("type") == "text" for part in content_parts):
        page_range = f"{batch_pages[0] + 1}-{batch_pages[-1] + 1}" if len(batch_pages) > 1 else str(batch_pages[0] + 1)
        content_parts.insert(0, {
            "type": "text",
            "text": f"[Instrucción] Analiza las siguientes {len(batch_pages)} páginas (págs. {page_range}) del documento y genera flashcards según las indicaciones del system prompt.",
        })

    return BatchContent(
        batch_index=batch_index,
        pages=batch_pages,
        content_parts=content_parts,
        batch_type=batch_type,
    )


def extract_all_batches(
    pdf_path: str,
    classifications: list[PageClassification],
    keep_pages: list[int] | None = None,
    batch_size: int = 10,
    dpi: int = 200,
) -> list[BatchContent]:
    """
    Orquesta el flujo completo: clasifica (si no se pasa), filtra, divide en batches
    y extrae el contenido de cada uno.

    Args:
        pdf_path: Ruta al PDF en disco.
        classifications: Clasificaciones (opcional, se calculan si no se pasa).
        keep_pages: Páginas a conservar (opcional, se calculan si no se pasa).
        batch_size: Tamaño del batch (default 10).
        dpi: Resolución para imágenes.

    Returns:
        list[BatchContent]: Contenido de cada batch listo para DeepSeek.
    """
    if classifications is None:
        classifications = classify_all_pages(pdf_path)
    if keep_pages is None:
        keep_pages = build_keep_map(classifications)

    batches = create_batches(keep_pages, classifications, batch_size=batch_size)
    results: list[BatchContent] = []

    for i, batch_pages in enumerate(batches):
        batch_content = extract_batch_content(
            pdf_path=pdf_path,
            batch_pages=batch_pages,
            classifications=classifications,
            batch_index=i,
            dpi=dpi,
        )
        results.append(batch_content)

    return results
