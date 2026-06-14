"""
Utilidades para extraer y analizar páginas individuales de un PDF.

Todas trabajan en memoria, nada se escribe a disco.
"""
import io
from pathlib import Path

import fitz  # PyMuPDF
from pdf2image import convert_from_bytes
from PIL import Image


def page_extractor(pdf_path: str, page_num: int) -> fitz.Page:
    """
    Extrae una página específica de un PDF y la devuelve en memoria.

    Args:
        pdf_path: Ruta al archivo PDF.
        page_num: Número de página (empieza en 0).

    Returns:
        fitz.Page: Objeto página en memoria.

    Raises:
        ValueError: Si page_num está fuera del rango de páginas.
    """
    doc = fitz.open(pdf_path)
    total = len(doc)

    if page_num < 0 or page_num >= total:
        doc.close()
        raise ValueError(
            f"page_num {page_num} fuera de rango. "
            f"El PDF tiene {total} páginas (0-{total - 1})."
        )

    page = doc[page_num]
    # Copiar la página a un nuevo documento en memoria
    new_doc = fitz.open()
    new_doc.insert_pdf(doc, from_page=page_num, to_page=page_num)
    page_in_memory = new_doc[0]
    doc.close()

    return page_in_memory


def page_analyzer(page: fitz.Page, pdf_path: str = "", page_num: int = 0) -> str:
    """
    Analiza una página en memoria y clasifica su contenido.

    Reglas:
      - Sin imágenes → "text" o "blank" según tenga texto.
      - Texto + imágenes → "img" directo (salta entropía, es contenido rico).
      - Solo imágenes (sin texto PyMuPDF) → filtro Pillow:
          * Extrema blanco/negro total                  → "blank"
          * Ratio no-blanco < 8% (carátula/portada)     → "blank"
          * Entropía no-blanca < umbral                 → "blank"
          * Entropía no-blanca ≥ umbral                 → "img"

    Args:
        page: fitz.Page en memoria.
        pdf_path: Ruta al PDF (necesario para renderizar img).
        page_num: Número de página 0-indexed.

    Returns:
        "text" | "img" | "blank"
    """
    text = page.get_text().strip()
    images = page.get_images(full=True)

    has_text = bool(text)
    has_images = bool(images)

    if not has_images:
        return "text" if has_text else "blank"

    # Texto + imágenes → contenido rico, no filtrar
    if has_text:
        return "img"

    # Página 100% imagen (sin texto PyMuPDF): filtrar basura
    if not pdf_path:
        return "img"

    try:
        thumb = _render_thumbnail(page, page_num)
    except Exception:
        return "img"

    if _is_extreme_image(thumb):
        return "blank"

    nw_ratio = _non_white_ratio(thumb)
    if nw_ratio < 0.08:
        return "blank"

    entropy = _shannon_entropy_non_white(thumb)
    if entropy < ENTROPY_THRESHOLD_DIAGRAM:
        return "blank"

    return "img"


def text_extractor(page: fitz.Page) -> str:
    """
    Extrae todo el texto de una página en memoria.

    Returns:
        str: Texto extraído (vacío si la página es blank o solo img).
    """
    return page.get_text().strip()


# ─────────────────────────────────────────────────────────────
#  Dynamic Embedding Dimension
# ─────────────────────────────────────────────────────────────

# Thresholds basados en la densidad semántica del texto.
# A más chars, más dimensionalidad para capturar matices;
# a menos chars, bajamos dimensionalidad para ahorrar costos de API.
DIM_THRESHOLD_ULTRA_SHORT = 150  # < 150 chars  → 256 dim  (títulos, citas, epígrafes)
DIM_THRESHOLD_SHORT = 400       # 150-400      → 512 dim  (definiciones, viñetas, notas)
DIM_THRESHOLD_MEDIUM = 800      # 401-800      → 768 dim  (párrafos estándar)
# > 800 chars → 1536 dim (full)                              (texto denso, explicaciones)


def get_embedding_dimension(char_count: int) -> int:
    """
    Determina la dimensionalidad del embedding según la cantidad de chars.

    Args:
        char_count: Número total de caracteres del texto.

    Returns:
        int: Dimensionalidad recomendada (256 | 512 | 768 | 1536).
    """
    if char_count < DIM_THRESHOLD_ULTRA_SHORT:
        return 256
    elif char_count <= DIM_THRESHOLD_SHORT:
        return 512
    elif char_count <= DIM_THRESHOLD_MEDIUM:
        return 768
    else:
        return 1536


def page_to_image(
    pdf_path: str,
    page_num: int,
    dpi: int = 150,
    fmt: str = "JPEG",
    quality: int = 90,
) -> bytes:
    """
    Renderiza una página de PDF a imagen comprimida para el LLM multimodal.

    JPEG q90 + 150 DPI da buen balance entre peso y fidelidad.
    El modelo internamente redimensiona, el PNG era sobreingeniería.

    Args:
        pdf_path: Ruta al archivo PDF.
        page_num: Número de página (empieza en 0).
        dpi: Resolución de renderizado (150 DPI default).
        fmt: Formato de salida ("JPEG" comprimido).
        quality: Calidad JPEG (90 default).

    Returns:
        bytes: Imagen en formato JPEG lista para enviar al LLM.
    """
    with open(pdf_path, "rb") as f:
        pdf_bytes = f.read()

    images = convert_from_bytes(
        pdf_bytes,
        first_page=page_num + 1,
        last_page=page_num + 1,
        dpi=dpi,
        fmt=fmt,
        use_cropbox=True,
        strict=False,
    )

    if not images:
        raise RuntimeError(f"No se pudo renderizar la página {page_num}")

    img = images[0]
    buf = io.BytesIO()
    img.save(buf, format=fmt, quality=quality, optimize=True)
    return buf.getvalue()


# ─────────────────────────────────────────────────────────────
#  Image Quality Analysis (Pillow)
# ─────────────────────────────────────────────────────────────

# Umbral de entropía de Shannon: por debajo de esto la imagen se
# considera "ruido visual" (carátula, logo simple, página vacía).
# Por encima → diagrama/dibujo con suficiente complejidad semántica.
ENTROPY_THRESHOLD_DIAGRAM = 3.5

# DPI ultra-bajo para el thumbnail de análisis (solo para entropía).
_THUMB_DPI = 36


def _render_thumbnail(page: fitz.Page, page_num: int) -> Image.Image:
    """
    Render rápido de la página a un thumbnail de baja resolución.

    Usa PyMuPDF (no pdf2image) para máxima velocidad — solo necesitamos
    los píxeles para calcular entropía, no calidad de exportación.

    Args:
        page: fitz.Page en memoria.
        page_num: Número de página (solo para logs).

    Returns:
        PIL.Image en modo "L" (escala de grises).
    """
    pix = page.get_pixmap(dpi=_THUMB_DPI, colorspace="gray")
    return Image.frombytes("L", (pix.width, pix.height), pix.samples)


def _is_extreme_image(img: Image.Image) -> bool:
    """
    Detecta si una imagen es totalmente blanca o totalmente negra.

    Usa .getextrema() de Pillow → tupla (min, max) de valores de píxel.
    Si min == max == 255 → página 100% blanca.
    Si min == max == 0   → página 100% negra.

    Args:
        img: PIL.Image en modo "L".

    Returns:
        True si la imagen es uniforme (blanca o negra total).
    """
    extrema = img.getextrema()
    if extrema is None:
        return False
    lo, hi = extrema
    return lo == hi and lo in (0, 255)


def _shannon_entropy(img: Image.Image) -> float:
    """
    Calcula la entropía de Shannon del histograma de la imagen.

    H = -Σ p_i * log2(p_i)

    Donde p_i es la probabilidad de cada nivel de intensidad.
    Una carátula o logo simple → entropía baja (0.5–2.5).
    Un diagrama anatómico o dibujo complejo → entropía alta (3.5–7+).

    Args:
        img: PIL.Image en modo "L".

    Returns:
        float: Entropía en bits. 0.0 si la imagen está vacía.
    """
    import math

    histogram = img.histogram()
    total_pixels = sum(histogram)

    if total_pixels == 0:
        return 0.0

    entropy = 0.0
    for count in histogram:
        if count == 0:
            continue
        p = count / total_pixels
        entropy -= p * math.log2(p)

    return entropy


def _non_white_ratio(img: Image.Image, white_threshold: int = 250) -> float:
    """
    Proporción de píxeles NO blancos en la imagen.

    Una portada típica tiene < 5% de contenido no-blanco (solo el título).
    Un diagrama/dibujo tiene 20-60% de área con tinta.
    Presentaciones con fondo blanco pero contenido real suelen tener > 10%.

    Returns:
        float entre 0.0 (todo blanco) y 1.0 (todo no-blanco).
    """
    histogram = img.histogram()
    total = sum(histogram)

    if total == 0:
        return 0.0

    non_white = sum(
        count for i, count in enumerate(histogram) if i < white_threshold
    )
    return non_white / total


def _shannon_entropy_non_white(img: Image.Image, white_threshold: int = 250) -> float:
    """
    Entropía de Shannon ignorando píxeles blancos (intensidad >= white_threshold).

    Así las presentaciones/diapos con mucho fondo blanco no diluyen la entropía
    del contenido real. Solo se calcula sobre la región no-blanca.

    H = -Σ p_i * log2(p_i)   sobre los bins con intensidad < white_threshold.

    Returns:
        float: Entropía en bits sobre la región no-blanca. 0.0 si no hay contenido.
    """
    import math

    histogram = img.histogram()

    non_white_counts = [
        count if i < white_threshold else 0
        for i, count in enumerate(histogram)
    ]
    total = sum(non_white_counts)

    if total == 0:
        return 0.0

    entropy = 0.0
    for count in non_white_counts:
        if count == 0:
            continue
        p = count / total
        entropy -= p * math.log2(p)

    return entropy
