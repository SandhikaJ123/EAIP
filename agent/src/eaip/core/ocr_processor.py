"""
OCR Processor  (Sprint 6B)

Extracts text from scanned (image-based) PDF documents that pdfplumber
cannot read because they contain no embedded text layer.

Why this matters:
  Many enterprise documents — signed contracts, scanned policy manuals,
  legacy HR forms — are stored as image PDFs.  pdfplumber returns "" for
  every page, so the chunker produces no chunks and the document is
  effectively invisible to the RAG pipeline.
  This module detects that condition and runs OCR to produce a text layer
  that flows through the normal chunking → embedding → indexing path.

Detection:
  is_scanned_pdf(pdf_bytes) → True when extracted text averages fewer
  than MIN_CHARS_PER_PAGE characters per page.  This is fast (pdfplumber
  text extraction only) and used as a gate before the expensive OCR call.

OCR strategy (two-stage):
  Primary  — pdf2image + pytesseract
              Converts each PDF page to a PIL Image, then runs Tesseract
              OCR.  Requires:  poppler (system), tesseract (system).
              Produces the highest quality output.

  Fallback — easyocr
              Pure-Python deep-learning OCR; no system dependencies beyond
              the pip package and a GPU (optional).  Slower than Tesseract
              but usable in environments where poppler/tesseract cannot be
              installed.

Output:
  Page-tagged plain text string.  Each page's OCR result is prefixed with
  a marker line so the downstream chunker can track page provenance:

      --- Page 1 ---
      This is the recognised text from page one ...

      --- Page 2 ---
      This is page two ...

  This format is identical whether the primary or fallback path is used.

Caching:
  OCR is expensive (seconds per page).  Results are Redis-cached for 24 h
  keyed by sha256(pdf_bytes)[:32].  Cache hits are returned immediately
  without re-running OCR.

Pipeline position:
  extract_text_from_segment()
    → pdfplumber extraction
    → if is_scanned_pdf() → extract_text_with_ocr()  [this module]
    → chunk_segment_text()
    → embed + index
"""

import hashlib
import io
import json
from typing import Optional

import structlog

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# If the pdfplumber extraction averages fewer than this many characters per page,
# the document is treated as scanned / image-based.
MIN_CHARS_PER_PAGE: int = 50

# DPI for pdf2image rendering — higher = better OCR, slower + more memory.
# 300 DPI recommended for documents with tables, forms, or small text.
OCR_DPI: int = 300

# Language hint for Tesseract.  "eng" covers most enterprise documents.
# For multilingual corpora, set to e.g. "eng+fra" or read from config.
TESSERACT_LANG: str = "eng"

# Tesseract PSM (Page Segmentation Mode) for different document types
# 3 = fully automatic (default)
# 4 = assume single column of text (good for forms)
# 6 = assume single uniform block (good for tables)
# 11 = sparse text, find as much as possible
TESSERACT_PSM_DEFAULT: int = 3
TESSERACT_PSM_TABLE: int = 6  # For PO/Invoice table detection

# Redis TTL for cached OCR results — 24 hours.
OCR_CACHE_TTL: int = 86_400

# Separator placed between recognised pages in the output string.
_PAGE_SEPARATOR = "\n\n"


# ═══════════════════════════════════════════════════════════════════════════════
# CACHE HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def _ocr_cache_key(pdf_bytes: bytes) -> str:
    """SHA-256 fingerprint of the PDF bytes → Redis key."""
    digest = hashlib.sha256(pdf_bytes).hexdigest()[:32]
    return f"eaip:cache:ocr:{digest}"


def _get_cached_ocr(pdf_bytes: bytes) -> Optional[str]:
    try:
        from .cache_service import _get_client
        client = _get_client()
        data = client.get(_ocr_cache_key(pdf_bytes))
        if data:
            return json.loads(data)
    except Exception:
        pass
    return None


def _cache_ocr(pdf_bytes: bytes, text: str) -> None:
    try:
        from .cache_service import _get_client
        client = _get_client()
        client.setex(_ocr_cache_key(pdf_bytes), OCR_CACHE_TTL, json.dumps(text))
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════════════════════
# SCANNED PDF DETECTION
# ═══════════════════════════════════════════════════════════════════════════════


def is_scanned_pdf(
    pdf_bytes: bytes,
    min_chars_per_page: int = MIN_CHARS_PER_PAGE,
) -> bool:
    """
    Detect whether a PDF is image-based (scanned) by checking whether
    pdfplumber can extract meaningful text from it.

    Args:
        pdf_bytes:          Raw PDF bytes.
        min_chars_per_page: Minimum average characters per page to be
                            considered a digital (text-layer) PDF.
                            PDFs below this threshold are treated as scanned.

    Returns:
        True  → PDF appears to be scanned; OCR recommended.
        False → PDF has a text layer; normal extraction is sufficient.
    """
    if not pdf_bytes:
        return False

    try:
        import pdfplumber

        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            n_pages = len(pdf.pages)
            if n_pages == 0:
                return False

            total_chars = sum(
                len(page.extract_text() or "") for page in pdf.pages
            )
            avg_chars = total_chars / n_pages

        is_scanned = avg_chars < min_chars_per_page
        logger.debug(
            "scanned_pdf_check",
            avg_chars_per_page=round(avg_chars, 1),
            threshold=min_chars_per_page,
            is_scanned=is_scanned,
        )
        return is_scanned

    except Exception as e:
        logger.warning("scanned_pdf_detection_failed", error=str(e))
        # Err on the side of caution: assume not scanned to avoid unnecessary OCR
        return False


# ═══════════════════════════════════════════════════════════════════════════════
# PAGE TEXT FORMATTER
# ═══════════════════════════════════════════════════════════════════════════════


def _format_page_text(page_texts: list[str], start_page_offset: int = 0) -> str:
    """
    Join a list of per-page OCR results into a single string, prefixing
    each page with a ``--- Page N ---`` marker.

    Args:
        page_texts:        List of text strings, one per page.
        start_page_offset: 0-indexed offset of the first page within the
                           full document (for correct page numbering).

    Returns:
        Single string with page markers and double-newline separators.
    """
    parts = []
    for local_idx, text in enumerate(page_texts):
        page_num = start_page_offset + local_idx + 1  # 1-indexed
        cleaned = (text or "").strip()
        if cleaned:
            parts.append(f"--- Page {page_num} ---\n{cleaned}")
    return _PAGE_SEPARATOR.join(parts)


# ═══════════════════════════════════════════════════════════════════════════════
# PRIMARY — pdf2image + pytesseract
# ═══════════════════════════════════════════════════════════════════════════════


def _ocr_with_pytesseract(
    pdf_bytes: bytes,
    start_page_offset: int = 0,
) -> Optional[str]:
    """
    Convert PDF pages to images with pdf2image, then OCR with pytesseract.

    Returns:
        Page-tagged text string, or None if the libraries are unavailable
        or OCR fails entirely.
    """
    try:
        from pdf2image import convert_from_bytes
        import pytesseract
    except ImportError:
        logger.debug("pdf2image_or_pytesseract_not_installed")
        return None

    try:
        images = convert_from_bytes(pdf_bytes, dpi=OCR_DPI)
    except Exception as e:
        logger.warning("pdf2image_conversion_failed", error=str(e))
        return None

    page_texts: list[str] = []
    for img in images:
        try:
            text = pytesseract.image_to_string(img, lang=TESSERACT_LANG)
            page_texts.append(text)
        except Exception as e:
            logger.warning("pytesseract_page_failed", error=str(e))
            page_texts.append("")  # keep page slot so numbering is correct

    result = _format_page_text(page_texts, start_page_offset)
    logger.debug(
        "pytesseract_ocr_complete",
        pages=len(images),
        output_chars=len(result),
    )
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# FALLBACK — easyocr
# ═══════════════════════════════════════════════════════════════════════════════


def _ocr_with_easyocr(
    pdf_bytes: bytes,
    start_page_offset: int = 0,
) -> Optional[str]:
    """
    Convert PDF pages to images with pdf2image, then OCR with easyocr.

    Used when pytesseract is unavailable (e.g., no system Tesseract install).
    easyocr is slower but requires only pip packages.

    Returns:
        Page-tagged text string, or None if the libraries are unavailable
        or OCR fails entirely.
    """
    try:
        from pdf2image import convert_from_bytes
        import easyocr
        import numpy as np
    except ImportError:
        logger.debug("pdf2image_or_easyocr_not_installed")
        return None

    try:
        images = convert_from_bytes(pdf_bytes, dpi=OCR_DPI)
    except Exception as e:
        logger.warning("pdf2image_conversion_failed_easyocr", error=str(e))
        return None

    try:
        # Initialise reader once; gpu=False for broad compatibility
        reader = easyocr.Reader(["en"], gpu=False, verbose=False)
    except Exception as e:
        logger.warning("easyocr_init_failed", error=str(e))
        return None

    page_texts: list[str] = []
    for img in images:
        try:
            img_array = np.array(img)
            results = reader.readtext(img_array, detail=0)
            page_texts.append(" ".join(results))
        except Exception as e:
            logger.warning("easyocr_page_failed", error=str(e))
            page_texts.append("")

    result = _format_page_text(page_texts, start_page_offset)
    logger.debug(
        "easyocr_ocr_complete",
        pages=len(images),
        output_chars=len(result),
    )
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ═══════════════════════════════════════════════════════════════════════════════


def extract_text_with_ocr(
    pdf_bytes: bytes,
    start_page_offset: int = 0,
) -> str:
    """
    Run OCR on a scanned PDF and return page-tagged plain text.

    Strategy:
      1. Check Redis cache — return immediately on hit.
      2. Try pdf2image + pytesseract (primary).
      3. Try pdf2image + easyocr (fallback).
      4. If both fail, return "".

    Args:
        pdf_bytes:          Raw PDF bytes of the segment to OCR.
        start_page_offset:  0-indexed page offset within the full document
                            (for correct ``--- Page N ---`` numbering).

    Returns:
        Page-tagged plain text string ready for chunk_segment_text().
        Returns "" if OCR cannot be performed (both engines unavailable
        or the PDF has no recognisable content).
    """
    if not pdf_bytes:
        return ""

    # ── Cache check ──────────────────────────────────────────────────────────
    cached = _get_cached_ocr(pdf_bytes)
    if cached is not None:
        logger.debug("ocr_cache_hit", output_chars=len(cached))
        return cached

    # ── Primary: pytesseract ─────────────────────────────────────────────────
    result = _ocr_with_pytesseract(pdf_bytes, start_page_offset)

    # ── Fallback: easyocr ────────────────────────────────────────────────────
    if result is None:
        logger.info("ocr_falling_back_to_easyocr")
        result = _ocr_with_easyocr(pdf_bytes, start_page_offset)

    if result is None:
        logger.warning("ocr_all_engines_failed")
        result = ""

    # ── Cache result (even empty string — avoids redundant retries) ──────────
    _cache_ocr(pdf_bytes, result)

    logger.info(
        "ocr_complete",
        output_chars=len(result),
        start_page_offset=start_page_offset,
    )
    return result

