"""
Table Extraction Pipeline  (Sprint 6A)

Extracts structured tables from PDF documents and converts them to
Markdown representations that can be embedded alongside text chunks,
enabling precise retrieval and generation for tabular data queries.

Why this matters:
  Without table extraction, a query like "What is the overtime rate for
  Grade 3 employees?" may return only surrounding prose, missing the
  actual rate that lives inside a formatted table in the document.
  With this module, each table is embedded as a self-contained Markdown
  chunk so it can be directly matched and quoted in the answer.

Strategy:
  Primary  — pdfplumber  (pure-Python, reliable for digital PDFs,
                           handles both bordered and borderless tables)
  Fallback — camelot     (lattice mode for complex bordered tables;
                           requires ghostscript; optional dependency)

Output format per table:
  ExtractedTable dataclass with:
    - page_num    : 1-indexed PDF page number
    - table_index : position among tables on that page (0-indexed)
    - caption     : best-guess heading (text line(s) immediately above table)
    - headers     : list of column header strings
    - rows        : list[list[str]] — data rows
    - markdown    : fully rendered Markdown table (embedded as chunk content)
    - doc_id      : parent document UUID
    - chunk_id    : UUID for the Qdrant point

Integration:
  parallel_ingestion.py calls extract_tables_from_pdf(pdf_bytes, segment)
  after text extraction.  Each ExtractedTable.to_qdrant_payload() is
  emitted as a Qdrant point with content_type='table', flowing through
  the same embedding + indexing path as text chunks.

Deduplication:
  Tables with identical Markdown are fingerprinted via SHA-256 and
  deduplicated within the same document to avoid double-indexing tables
  that span page boundaries and appear in two segments.
"""

import hashlib
import io
import re
import uuid
from dataclasses import dataclass, field
from typing import Optional

import structlog

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# Minimum number of rows (excluding header) for a table to be indexed
MIN_DATA_ROWS = 1

# Minimum number of columns for a table to be worth indexing
MIN_COLUMNS = 2

# Maximum characters to look back above a table for a caption
_CAPTION_LOOKBACK_CHARS = 300

# Maximum caption length to store
_MAX_CAPTION_CHARS = 120


# ═══════════════════════════════════════════════════════════════════════════════
# DATA MODEL
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class ExtractedTable:
    """
    A single table extracted from a PDF page.

    Attributes:
        page_num    : 1-indexed page number in the PDF (or segment).
        table_index : 0-indexed position among tables on this page.
        caption     : Human-readable heading (from text above the table).
        headers     : Column header strings (may be empty if undetectable).
        rows        : Data rows — list of lists of cell strings.
        markdown    : Fully rendered Markdown representation.
        doc_id      : Parent document UUID.
        chunk_id    : UUID assigned to the Qdrant point for this table.
        content_hash: SHA-256 of the markdown (for deduplication).
    """
    page_num: int
    table_index: int
    caption: str
    headers: list[str]
    rows: list[list[str]]
    markdown: str
    doc_id: str
    chunk_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    content_hash: str = field(default="")

    def __post_init__(self):
        if not self.content_hash:
            self.content_hash = hashlib.sha256(
                self.markdown.encode("utf-8")
            ).hexdigest()

    # ── Serialisation ──────────────────────────────────────────────────────────

    def to_qdrant_payload(self) -> dict:
        """
        Return a Qdrant-compatible payload dict.

        The 'content' key holds the Markdown table — this is what is embedded
        for retrieval and returned as the chunk text to the LLM.
        'parent_content' is set to the same value (tables are self-contained).
        'content_type' = 'table' lets downstream filters distinguish tables
        from prose chunks.
        """
        section_label = f"Table (Page {self.page_num})"
        if self.caption:
            section_label = f"{self.caption} (Page {self.page_num})"

        return {
            # ── identifiers ───────────────────────────────────────────────────
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "content_hash": self.content_hash,
            # ── text tiers (matching text-chunk layout) ───────────────────────
            "text": self.markdown,           # alias for legacy embedding code
            "content": self.markdown,        # embedded + used for retrieval
            "parent_content": self.markdown, # same — tables are self-contained
            # ── metadata ─────────────────────────────────────────────────────
            "content_type": "table",
            "page_num": self.page_num,
            "table_index": self.table_index,
            "caption": self.caption,
            "section": section_label,
            "headers": self.headers,
        }


# ═══════════════════════════════════════════════════════════════════════════════
# MARKDOWN SERIALISER
# ═══════════════════════════════════════════════════════════════════════════════


def _clean_cell(cell: Optional[str]) -> str:
    """Normalise a table cell: strip whitespace, collapse internal newlines."""
    if cell is None:
        return ""
    return re.sub(r"\s+", " ", str(cell).strip())


def _table_to_markdown(
    raw_rows: list[list[Optional[str]]],
    caption: str = "",
    page_num: int = 0,
) -> tuple[list[str], list[list[str]], str]:
    """
    Convert a raw pdfplumber/camelot table (list of lists) into:
      - headers   : list[str]
      - data_rows : list[list[str]]
      - markdown  : str

    The first row is treated as the header row.
    If the table has no usable rows → returns ([], [], "").
    """
    if not raw_rows:
        return [], [], ""

    # Clean all cells
    cleaned = [[_clean_cell(cell) for cell in row] for row in raw_rows]

    # Drop fully-empty rows
    cleaned = [r for r in cleaned if any(c for c in r)]
    if len(cleaned) < 2:  # need at least header + 1 data row
        return [], [], ""

    headers = cleaned[0]
    data_rows = cleaned[1:]

    # Enforce minimum column count
    if len(headers) < MIN_COLUMNS:
        return [], [], ""

    # Build Markdown
    lines = []

    if caption:
        lines.append(f"### {caption}")
    elif page_num:
        lines.append(f"### Table (Page {page_num})")

    # Header row
    header_line = "| " + " | ".join(headers) + " |"
    separator = "| " + " | ".join("---" for _ in headers) + " |"
    lines.append(header_line)
    lines.append(separator)

    for row in data_rows:
        # Pad/truncate row to match header width
        padded = row + [""] * (len(headers) - len(row))
        padded = padded[: len(headers)]
        lines.append("| " + " | ".join(padded) + " |")

    markdown = "\n".join(lines)
    return headers, data_rows, markdown


# ═══════════════════════════════════════════════════════════════════════════════
# CAPTION DETECTION
# ═══════════════════════════════════════════════════════════════════════════════


def _extract_caption(page_text: str, table_bbox, page_height: float) -> str:
    """
    Attempt to find a caption for the table by looking at the text that
    appears immediately above its bounding box on the page.

    Args:
        page_text : Full text of the page (for simple heuristic fallback).
        table_bbox: (x0, top, x1, bottom) bounding box from pdfplumber.
        page_height: Page height in points.

    Returns:
        Caption string (stripped, ≤ _MAX_CAPTION_CHARS) or "".
    """
    if not table_bbox:
        return ""

    # Look for "Table N", "TABLE N", or "Exhibit N" patterns in page text
    # that appear before the table position (rough heuristic)
    patterns = [
        r"(?:Table|TABLE|Exhibit|EXHIBIT|Figure|FIGURE)\s+[\dA-Z]+[\s:–\-].*",
    ]
    for pat in patterns:
        m = re.search(pat, page_text)
        if m:
            caption = m.group(0).strip()
            return caption[:_MAX_CAPTION_CHARS]

    return ""


# ═══════════════════════════════════════════════════════════════════════════════
# PRIMARY EXTRACTOR — pdfplumber
# ═══════════════════════════════════════════════════════════════════════════════


def _extract_with_pdfplumber(
    pdf_bytes: bytes,
    doc_id: str,
    start_page_offset: int = 0,
) -> list[ExtractedTable]:
    """
    Extract all tables from a PDF using pdfplumber.

    Args:
        pdf_bytes        : Raw PDF bytes.
        doc_id           : Parent document UUID.
        start_page_offset: Page number of the first page in this segment
                           (for accurate page_num labelling). 0-indexed offset,
                           so actual page_num = offset + local_page_index + 1.

    Returns:
        List of ExtractedTable objects, ordered by (page_num, table_index).
    """
    import pdfplumber

    tables: list[ExtractedTable] = []

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for local_idx, page in enumerate(pdf.pages):
            page_num = start_page_offset + local_idx + 1  # 1-indexed
            page_text = page.extract_text() or ""

            raw_tables = page.extract_tables()
            if not raw_tables:
                continue

            for table_idx, raw_table in enumerate(raw_tables):
                # Try to get bounding box for caption detection
                try:
                    table_settings = page.find_tables()
                    bbox = table_settings[table_idx].bbox if table_idx < len(table_settings) else None
                except Exception:
                    bbox = None

                caption = _extract_caption(page_text, bbox, float(page.height))
                headers, data_rows, markdown = _table_to_markdown(
                    raw_table, caption=caption, page_num=page_num
                )

                if not markdown or len(data_rows) < MIN_DATA_ROWS:
                    continue

                tables.append(
                    ExtractedTable(
                        page_num=page_num,
                        table_index=table_idx,
                        caption=caption,
                        headers=headers,
                        rows=data_rows,
                        markdown=markdown,
                        doc_id=doc_id,
                    )
                )

    logger.debug(
        "pdfplumber_table_extraction_complete",
        doc_id=doc_id,
        table_count=len(tables),
    )
    return tables


# ═══════════════════════════════════════════════════════════════════════════════
# FALLBACK EXTRACTOR — camelot (lattice mode)
# ═══════════════════════════════════════════════════════════════════════════════


def _extract_with_camelot(
    pdf_bytes: bytes,
    doc_id: str,
    start_page_offset: int = 0,
) -> list[ExtractedTable]:
    """
    Extract tables using camelot in lattice mode.  Best for PDFs with
    visible grid lines.  Returns [] if camelot is not installed or fails.
    """
    try:
        import camelot
        import tempfile
        import os
    except ImportError:
        logger.debug("camelot_not_installed_skipping")
        return []

    tables: list[ExtractedTable] = []

    try:
        # camelot requires a file path, not bytes
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp.write(pdf_bytes)
            tmp_path = tmp.name

        try:
            cam_tables = camelot.read_pdf(tmp_path, flavor="lattice", pages="all")
        finally:
            os.unlink(tmp_path)

        for cam_table in cam_tables:
            local_page = cam_table.page - 1   # camelot is 1-indexed
            page_num = start_page_offset + local_page + 1
            df = cam_table.df

            if df.empty or df.shape[1] < MIN_COLUMNS:
                continue

            raw_rows = [list(df.iloc[i]) for i in range(len(df))]
            caption = ""
            headers, data_rows, markdown = _table_to_markdown(
                raw_rows, caption=caption, page_num=page_num
            )

            if not markdown or len(data_rows) < MIN_DATA_ROWS:
                continue

            tables.append(
                ExtractedTable(
                    page_num=page_num,
                    table_index=0,   # camelot doesn't give intra-page index
                    caption=caption,
                    headers=headers,
                    rows=data_rows,
                    markdown=markdown,
                    doc_id=doc_id,
                )
            )

    except Exception as e:
        logger.warning("camelot_extraction_failed", doc_id=doc_id, error=str(e))
        return []

    logger.debug(
        "camelot_table_extraction_complete",
        doc_id=doc_id,
        table_count=len(tables),
    )
    return tables


# ═══════════════════════════════════════════════════════════════════════════════
# DEDUPLICATION
# ═══════════════════════════════════════════════════════════════════════════════


def _deduplicate(tables: list[ExtractedTable]) -> list[ExtractedTable]:
    """
    Remove tables with identical content (same SHA-256 hash).
    Keeps the first occurrence (lowest page_num, lowest table_index).
    """
    seen: set[str] = set()
    unique: list[ExtractedTable] = []
    for t in tables:
        if t.content_hash not in seen:
            seen.add(t.content_hash)
            unique.append(t)
    return unique


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ═══════════════════════════════════════════════════════════════════════════════


def extract_tables_from_pdf(
    pdf_bytes: bytes,
    doc_id: str,
    start_page_offset: int = 0,
) -> list[ExtractedTable]:
    """
    Extract all tables from a PDF document (or segment).

    Tries pdfplumber first; if it finds no tables, falls back to camelot.
    Deduplicates tables by content hash before returning.

    Args:
        pdf_bytes        : Raw PDF bytes.
        doc_id           : Parent document UUID (stored in each table payload).
        start_page_offset: 0-indexed page offset of the first page in this
                           PDF segment within the full document. Defaults to 0
                           (i.e., page numbers start at 1).

    Returns:
        Deduplicated list of ExtractedTable objects, sorted by
        (page_num, table_index).
    """
    if not pdf_bytes:
        return []

    tables: list[ExtractedTable] = []

    # Stage 1: pdfplumber
    try:
        tables = _extract_with_pdfplumber(pdf_bytes, doc_id, start_page_offset)
    except Exception as e:
        logger.warning(
            "pdfplumber_table_extraction_failed",
            doc_id=doc_id,
            error=str(e),
        )
        tables = []

    # Stage 2: camelot fallback if pdfplumber found nothing
    if not tables:
        logger.debug("table_extraction_fallback_to_camelot", doc_id=doc_id)
        tables = _extract_with_camelot(pdf_bytes, doc_id, start_page_offset)

    # Deduplicate and sort
    tables = _deduplicate(tables)
    tables.sort(key=lambda t: (t.page_num, t.table_index))

    logger.info(
        "table_extraction_complete",
        doc_id=doc_id,
        table_count=len(tables),
        start_page_offset=start_page_offset,
    )
    return tables


# ═══════════════════════════════════════════════════════════════════════════════
# EXCEL TABLE EXTRACTION — Phase 14
# ═══════════════════════════════════════════════════════════════════════════════


def extract_tables_from_excel(
    excel_bytes: bytes,
    doc_id: str,
    source_file: str = "",
) -> list[ExtractedTable]:
    """
    Extract tables from Excel files (.xlsx, .xls).
    
    Each sheet with data is treated as a table. Supports:
    - Multi-sheet workbooks
    - Auto-detection of header rows
    - Currency/number formatting
    
    Args:
        excel_bytes: Excel file content as bytes
        doc_id: Document ID for tracking
        source_file: Original filename
        
    Returns:
        List of ExtractedTable objects
    """
    try:
        import openpyxl
    except ImportError:
        logger.warning("openpyxl_not_installed_skipping_excel_extraction")
        return []
    
    tables: list[ExtractedTable] = []
    
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(excel_bytes), data_only=True)
        
        for sheet_idx, sheet_name in enumerate(workbook.sheetnames):
            sheet = workbook[sheet_name]
            
            # Skip empty sheets
            if sheet.max_row < 2:
                continue
            
            # Extract headers (first row)
            headers = []
            for col in range(1, sheet.max_column + 1):
                cell = sheet.cell(row=1, column=col)
                header = str(cell.value).strip() if cell.value else f"Col{col}"
                headers.append(header)
            
            if len(headers) < MIN_COLUMNS:
                continue
            
            # Extract data rows
            data_rows = []
            for row_idx in range(2, min(sheet.max_row + 1, 1001)):  # Limit to 1000 rows
                row_data = []
                is_empty = True
                
                for col in range(1, sheet.max_column + 1):
                    cell = sheet.cell(row=row_idx, column=col)
                    value = cell.value
                    
                    # Format numbers
                    if isinstance(value, float):
                        if value == int(value):
                            value = str(int(value))
                        else:
                            value = f"{value:.4f}".rstrip("0").rstrip(".")
                    elif value is not None:
                        value = str(value).strip()
                    else:
                        value = ""
                    
                    row_data.append(value)
                    if value:
                        is_empty = False
                
                if not is_empty:
                    data_rows.append(row_data)
            
            if len(data_rows) < MIN_DATA_ROWS:
                continue
            
            # Build caption
            caption = sheet_name if sheet_name != "Sheet1" else ""
            
            # Build markdown
            _, _, markdown = _table_to_markdown(
                [headers] + data_rows,
                caption=caption,
                page_num=sheet_idx + 1,
            )
            
            if not markdown:
                continue
            
            tables.append(
                ExtractedTable(
                    page_num=sheet_idx + 1,  # Use sheet index as "page"
                    table_index=0,
                    caption=caption,
                    headers=headers,
                    rows=data_rows,
                    markdown=markdown,
                    doc_id=doc_id,
                )
            )
            
            logger.debug(
                "excel_sheet_extracted",
                sheet_name=sheet_name,
                rows=len(data_rows),
                cols=len(headers),
            )
        
        logger.info(
            "excel_table_extraction_complete",
            doc_id=doc_id,
            table_count=len(tables),
            sheets_total=len(workbook.sheetnames),
        )
        
    except Exception as e:
        logger.error("excel_table_extraction_failed", doc_id=doc_id, error=str(e))
    
    return tables


# ═══════════════════════════════════════════════════════════════════════════════
# CSV TABLE EXTRACTION — Phase 14
# ═══════════════════════════════════════════════════════════════════════════════


def extract_tables_from_csv(
    csv_bytes: bytes,
    doc_id: str,
    source_file: str = "",
    encoding: str = "utf-8",
) -> list[ExtractedTable]:
    """
    Extract table from a CSV file.
    
    Args:
        csv_bytes: CSV file content as bytes
        doc_id: Document ID for tracking
        source_file: Original filename
        encoding: File encoding (default utf-8)
        
    Returns:
        List with single ExtractedTable (CSVs are single tables)
    """
    import csv
    
    tables: list[ExtractedTable] = []
    
    try:
        # Try different encodings
        for enc in [encoding, "utf-8", "latin-1", "cp1252"]:
            try:
                content = csv_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            logger.warning("csv_decode_failed_all_encodings", doc_id=doc_id)
            return []
        
        # Detect delimiter
        try:
            dialect = csv.Sniffer().sniff(content[:4096])
        except csv.Error:
            dialect = csv.excel
        
        # Parse CSV
        reader = csv.reader(io.StringIO(content), dialect)
        all_rows = list(reader)
        
        if len(all_rows) < 2:
            return tables
        
        # First row as headers
        headers = [str(h).strip() if h else f"Col{i+1}" 
                   for i, h in enumerate(all_rows[0])]
        
        if len(headers) < MIN_COLUMNS:
            return tables
        
        # Data rows
        data_rows = []
        for row in all_rows[1:1001]:  # Limit to 1000 rows
            cleaned_row = [str(cell).strip() for cell in row]
            if any(cleaned_row):
                # Pad to match header width
                while len(cleaned_row) < len(headers):
                    cleaned_row.append("")
                data_rows.append(cleaned_row[:len(headers)])
        
        if len(data_rows) < MIN_DATA_ROWS:
            return tables
        
        # Caption from filename
        caption = source_file.rsplit(".", 1)[0] if source_file else ""
        
        # Build markdown
        _, _, markdown = _table_to_markdown(
            [headers] + data_rows,
            caption=caption,
            page_num=1,
        )
        
        if markdown:
            tables.append(
                ExtractedTable(
                    page_num=1,
                    table_index=0,
                    caption=caption,
                    headers=headers,
                    rows=data_rows,
                    markdown=markdown,
                    doc_id=doc_id,
                )
            )
            
            logger.info(
                "csv_table_extraction_complete",
                doc_id=doc_id,
                rows=len(data_rows),
                cols=len(headers),
            )
    
    except Exception as e:
        logger.error("csv_table_extraction_failed", doc_id=doc_id, error=str(e))
    
    return tables


# ═══════════════════════════════════════════════════════════════════════════════
# UNIFIED EXTRACTION INTERFACE — Phase 14
# ═══════════════════════════════════════════════════════════════════════════════


def extract_tables_from_document(
    content: bytes,
    file_extension: str,
    doc_id: str,
    source_file: str = "",
) -> list[ExtractedTable]:
    """
    Extract tables from any supported document type.
    
    Unified interface for all table extraction methods.
    
    Args:
        content: File content as bytes
        file_extension: File extension (.pdf, .xlsx, .csv, etc.)
        doc_id: Document ID
        source_file: Original filename
        
    Returns:
        List of ExtractedTable objects
    """
    ext = file_extension.lower().lstrip(".")
    
    if ext == "pdf":
        return extract_tables_from_pdf(content, doc_id)
    elif ext in ("xlsx", "xls"):
        return extract_tables_from_excel(content, doc_id, source_file)
    elif ext == "csv":
        return extract_tables_from_csv(content, doc_id, source_file)
    else:
        logger.debug("no_table_extraction_for_file_type", file_type=ext)
        return []
