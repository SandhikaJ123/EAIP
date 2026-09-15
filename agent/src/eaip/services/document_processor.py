"""
Document Processor Service

Handles document text extraction and chunking:
- PDF, DOCX, TXT, CSV, XLSX text extraction
- Smart chunking with sentence boundaries
- Embedding generation (placeholder for vector DB integration)
- Claude Vision API for scanned/structured documents (PO, Invoice)
"""

import os
import re
from pathlib import Path
from typing import Optional

import structlog

from ..config import get_settings

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# TEXT EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════════


def extract_text_from_file(file_path: str) -> str:
    """
    Extract text content from a document file.
    
    Supports: PDF, DOCX, DOC, TXT, CSV, XLSX, XLS, PPTX, PPT
    
    Args:
        file_path: Path to the document file
        
    Returns:
        Extracted text content
    """
    path = Path(file_path)
    ext = path.suffix.lower()
    
    try:
        if ext == '.txt':
            return _extract_txt(file_path)
        elif ext == '.pdf':
            return _extract_pdf(file_path)
        elif ext in ['.docx', '.doc']:
            return _extract_docx(file_path)
        elif ext in ['.xlsx', '.xls']:
            return _extract_xlsx(file_path)
        elif ext == '.csv':
            return _extract_csv(file_path)
        elif ext in ['.pptx', '.ppt']:
            return _extract_pptx(file_path)
        else:
            logger.warning("unsupported_file_type", ext=ext, path=file_path)
            return ""
    except Exception as e:
        logger.error("text_extraction_failed", error=str(e), path=file_path)
        return ""


async def extract_text_from_file_async(
    file_path: str, 
    use_vision_for_scanned: bool = True
) -> tuple[str, float]:
    """
    Async version of extract_text_from_file with Claude Vision support.
    
    For scanned PDFs (especially PO/Invoice), uses Claude Vision API 
    for better table extraction and handwriting recognition.
    
    Args:
        file_path: Path to the document file
        use_vision_for_scanned: Use Claude Vision for scanned/structured PDFs
        
    Returns:
        (extracted_text, cost_usd) - cost is 0.0 for Tesseract
    """
    path = Path(file_path)
    ext = path.suffix.lower()
    cost = 0.0
    
    try:
        if ext == '.pdf':
            # Check if scanned or structured document
            is_structured = _is_structured_document(file_path)
            
            # Try standard extraction first
            text = _extract_pdf(file_path)
            
            # If scanned/structured and Vision enabled, try Claude Vision
            if use_vision_for_scanned and (is_structured or len(text.strip()) < 100):
                doc_type = _detect_document_type(file_path)
                vision_text, vision_cost = await _extract_pdf_with_vision(file_path, doc_type)
                
                if vision_text and len(vision_text) > len(text):
                    logger.info("vision_extraction_preferred",
                              path=file_path,
                              tesseract_len=len(text),
                              vision_len=len(vision_text),
                              doc_type=doc_type)
                    return vision_text, vision_cost
            
            return text, cost
        else:
            # Non-PDF files use sync extraction
            text = extract_text_from_file(file_path)
            return text, cost
            
    except Exception as e:
        logger.error("async_text_extraction_failed", error=str(e), path=file_path)
        return "", cost

def _extract_txt(file_path: str) -> str:
    """Extract text from TXT file."""
    with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
        return f.read()


def _is_structured_document(file_path: str, text: str = "") -> bool:
    """
    Detect if document is likely a structured form (PO, Invoice, etc.)
    based on filename and content patterns.
    """
    filename = Path(file_path).name.lower()
    
    # Filename patterns for structured documents
    structured_patterns = [
        'po', 'purchase', 'order', 'invoice', 'quotation', 'quote',
        'bill', 'receipt', 'estimate', 'contract', 'agreement'
    ]
    
    if any(p in filename for p in structured_patterns):
        return True
    
    # Content patterns - check if text contains table-like structures
    if text:
        text_lower = text.lower()
        # Common PO/Invoice keywords
        keywords = ['total', 'qty', 'quantity', 'amount', 'unit price', 
                   'subtotal', 'tax', 'gst', 'item', 'description',
                   'po number', 'invoice number', 'date', 'vendor']
        match_count = sum(1 for k in keywords if k in text_lower)
        if match_count >= 4:  # At least 4 keywords present
            return True
    
    return False


def _extract_pdf(file_path: str, use_vision: bool = False) -> str:
    """
    Extract text from PDF file with OCR fallback for scanned PDFs.
    
    Args:
        file_path: Path to PDF file
        use_vision: If True, use Claude Vision API for structured docs (async caller required)
    """
    text_parts = []
    
    # Check if this is likely a structured document (PO, Invoice)
    is_structured = _is_structured_document(file_path)
    
    # Try standard text extraction first
    try:
        import PyPDF2
        with open(file_path, 'rb') as f:
            reader = PyPDF2.PdfReader(f)
            for page in reader.pages:
                text = page.extract_text()
                if text:
                    text_parts.append(text)
    except ImportError:
        logger.warning("pypdf2_not_installed", path=file_path)
        # Fallback: try pdfplumber
        try:
            import pdfplumber
            with pdfplumber.open(file_path) as pdf:
                for page in pdf.pages:
                    text = page.extract_text()
                    if text:
                        text_parts.append(text)
        except ImportError:
            logger.warning("pdfplumber_not_installed", path=file_path)
    
    result = '\n\n'.join(text_parts)
    
    # If structured doc or no text extracted (scanned PDF), try OCR with table mode
    use_ocr = is_structured or len(result.strip()) < 100
    if use_ocr:
        # Use table mode for structured documents
        ocr_text = _extract_pdf_with_ocr(file_path, use_table_mode=is_structured)
        if ocr_text and len(ocr_text) > len(result):
            logger.info("ocr_extraction_used", path=file_path, ocr_length=len(ocr_text), is_structured=is_structured)
            return ocr_text
    
    return result


def _preprocess_image_for_ocr(image):
    """
    Preprocess image for better OCR quality.
    - Convert to grayscale
    - Enhance contrast
    - Apply thresholding for clearer text
    """
    try:
        from PIL import Image, ImageEnhance, ImageFilter
        
        # Convert to grayscale
        if image.mode != 'L':
            image = image.convert('L')
        
        # Enhance contrast
        enhancer = ImageEnhance.Contrast(image)
        image = enhancer.enhance(1.5)
        
        # Sharpen slightly
        image = image.filter(ImageFilter.SHARPEN)
        
        return image
    except Exception:
        return image  # Return original if preprocessing fails


def _extract_pdf_with_ocr(file_path: str, use_table_mode: bool = False) -> str:
    """
    Extract text from scanned PDF using OCR with preprocessing.
    
    Args:
        file_path: Path to PDF file
        use_table_mode: Use PSM 6 (table/uniform block mode) for better table extraction
    """
    try:
        import fitz  # pymupdf
        import pytesseract
        from PIL import Image
        import io
        import os
        
        # Configure Tesseract path for Windows
        tesseract_paths = [
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            r"C:\Tesseract-OCR\tesseract.exe",
            os.path.expanduser(r"~\AppData\Local\Programs\Tesseract-OCR\tesseract.exe"),
        ]
        for tess_path in tesseract_paths:
            if os.path.exists(tess_path):
                pytesseract.pytesseract.tesseract_cmd = tess_path
                break
        
        # OCR config: PSM 6 for tables, PSM 3 for general
        # Also enable better number recognition
        psm_mode = 6 if use_table_mode else 3
        ocr_config = f'--psm {psm_mode} --oem 3 -c preserve_interword_spaces=1'
        
        text_parts = []
        doc = fitz.open(file_path)
        
        for page_num, page in enumerate(doc):
            # Render page to image at 300 DPI for better OCR
            mat = fitz.Matrix(300/72, 300/72)
            pix = page.get_pixmap(matrix=mat)
            img_data = pix.tobytes("png")
            
            # Open and preprocess image
            image = Image.open(io.BytesIO(img_data))
            image = _preprocess_image_for_ocr(image)
            
            # OCR with configured options
            ocr_text = pytesseract.image_to_string(image, config=ocr_config)
            
            if ocr_text.strip():
                text_parts.append(f"[Page {page_num + 1}]\n{ocr_text}")
        
        doc.close()
        logger.info("ocr_extraction_complete", path=file_path, pages=len(text_parts), table_mode=use_table_mode)
        return '\n\n'.join(text_parts)
        
    except ImportError as e:
        logger.warning("ocr_dependencies_missing", error=str(e), path=file_path)
        return ""
    except Exception as e:
        logger.error("ocr_extraction_failed", error=str(e), path=file_path)
        return ""


async def _extract_pdf_with_vision(file_path: str, document_type: str = "general") -> tuple[str, float]:
    """
    Extract text from scanned PDF using Claude Vision API.
    
    Better than Tesseract for:
    - Complex tables (PO, Invoice)
    - Handwritten annotations
    - Poor quality scans
    - Mixed language content
    
    Args:
        file_path: Path to PDF file
        document_type: "po", "invoice", "form", or "general"
        
    Returns:
        (extracted_text, cost_usd)
    """
    try:
        import fitz  # pymupdf
        from ..core.llm_client import extract_text_with_vision
        
        text_parts = []
        total_cost = 0.0
        
        doc = fitz.open(file_path)
        
        for page_num, page in enumerate(doc):
            # Render page to image at 300 DPI
            mat = fitz.Matrix(300/72, 300/72)
            pix = page.get_pixmap(matrix=mat)
            img_data = pix.tobytes("png")
            
            # Call Claude Vision
            page_text, cost = await extract_text_with_vision(
                image_data=img_data,
                media_type="image/png",
                document_type=document_type,
            )
            
            total_cost += cost
            
            if page_text.strip():
                text_parts.append(f"[Page {page_num + 1}]\n{page_text}")
        
        doc.close()
        logger.info("vision_extraction_complete", 
                   path=file_path, 
                   pages=len(text_parts), 
                   cost_usd=total_cost,
                   document_type=document_type)
        
        return '\n\n'.join(text_parts), total_cost
        
    except ImportError as e:
        logger.warning("vision_dependencies_missing", error=str(e), path=file_path)
        return "", 0.0
    except Exception as e:
        logger.error("vision_extraction_failed", error=str(e), path=file_path)
        return "", 0.0


def _detect_document_type(file_path: str) -> str:
    """
    Detect document type from filename for optimized Vision extraction.
    
    Returns: "po", "invoice", "form", or "general"
    """
    filename = Path(file_path).name.lower()
    
    if any(x in filename for x in ['po', 'purchase', 'order']):
        return "po"
    elif any(x in filename for x in ['invoice', 'inv', 'bill']):
        return "invoice"
    elif any(x in filename for x in ['form', 'application', 'registration']):
        return "form"
    else:
        return "general"


def _extract_docx(file_path: str) -> str:
    """Extract text from DOCX file including tables, with fallback for corrupted files."""
    try:
        from docx import Document
        doc = Document(file_path)
        
        # Extract paragraphs
        paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
        
        # Extract tables - convert to markdown-like format for better chunking
        table_texts = []
        for table in doc.tables:
            table_rows = []
            for row in table.rows:
                row_cells = [cell.text.strip() for cell in row.cells]
                # Skip empty rows
                if any(cell for cell in row_cells):
                    table_rows.append(" | ".join(row_cells))
            if table_rows:
                table_texts.append("\n".join(table_rows))
        
        # Combine paragraphs and tables
        all_text = paragraphs + table_texts
        return '\n\n'.join(all_text)
    except ImportError:
        logger.warning("python_docx_not_installed", path=file_path)
        return ""
    except Exception as e:
        logger.warning("docx_extraction_failed_trying_fallback", path=file_path, error=str(e))
        return _fallback_extract_docx(file_path)


def _fallback_extract_docx(file_path: str) -> str:
    """Fallback DOCX extraction using raw XML parsing for corrupted files."""
    try:
        import zipfile
        import re
        
        with zipfile.ZipFile(file_path, 'r') as z:
            if 'word/document.xml' not in z.namelist():
                return ""
            xml_content = z.read('word/document.xml').decode('utf-8', errors='ignore')
            
            # Extract text from paragraphs <w:t> tags
            text_matches = re.findall(r'<w:t[^>]*>([^<]+)</w:t>', xml_content)
            text = ' '.join(text_matches)
            
            # Also try to extract table cell text patterns
            # Tables in DOCX XML have <w:tc> (table cell) containing <w:t> tags
            # Look for table row patterns
            table_rows = re.findall(r'<w:tr[^>]*>(.*?)</w:tr>', xml_content, re.DOTALL)
            if table_rows:
                for row in table_rows:
                    cells = re.findall(r'<w:t[^>]*>([^<]+)</w:t>', row)
                    if cells:
                        text += ' | ' + ' | '.join(cells)
            
            # Clean up whitespace
            text = re.sub(r'\s+', ' ', text).strip()
            logger.info("fallback_docx_extraction_success", path=file_path, chars=len(text))
            return text
    except Exception as e:
        logger.error("fallback_docx_extraction_failed", path=file_path, error=str(e))
        return ""


def _extract_xlsx(file_path: str) -> str:
    """
    Extract text from Excel file with rich, structured formatting.

    Output per sheet:
      1. Column schema block with dtype annotation
      2. Each row in two forms: structured (col=val | ...) + natural language sentence
      3. Aggregates summary block (sum/max/min/avg/top-values per column)

    The dual-form rows improve embedding similarity for both exact-match
    and conversational queries.  The aggregates block lets the LLM answer
    aggregate questions even when individual row chunks are not retrieved.
    """
    try:
        import pandas as pd
        import json
        from pathlib import Path

        dfs = pd.read_excel(file_path, sheet_name=None)
        text_parts = []
        all_sheet_aggregates: dict = {}

        for sheet_name, df in dfs.items():
            if df.empty:
                continue

            # ─────────────────────────────────────────────
            # 1. Column schema block
            # ─────────────────────────────────────────────
            col_types: dict[str, str] = {}
            for col in df.columns:
                dtype = str(df[col].dtype)
                if "int" in dtype or "float" in dtype:
                    col_types[str(col)] = "number"
                elif "datetime" in dtype:
                    col_types[str(col)] = "date"
                elif "bool" in dtype:
                    col_types[str(col)] = "boolean"
                else:
                    col_types[str(col)] = "text"

            schema_parts = [f"{c} [{t}]" for c, t in col_types.items()]
            text_parts.append(f"=== Sheet: {sheet_name} ===")
            text_parts.append(
                f"Columns ({len(df.columns)}): {', '.join(schema_parts)}"
            )
            text_parts.append(f"Total rows: {len(df)}")
            text_parts.append("")

            columns = list(df.columns)

            # ─────────────────────────────────────────────
            # 2. Rows — structured form + natural language
            # ─────────────────────────────────────────────
            for idx, row in df.iterrows():
                # Build structured form: COL=val | COL=val
                struct_parts: list[str] = []
                nl_parts: list[str] = []

                for col in columns:
                    value = row[col]
                    if pd.isna(value) or str(value).strip() == "":
                        continue
                    val_str = str(value).strip()
                    struct_parts.append(f"{col}={val_str}")
                    nl_parts.append(f"{col} is {val_str}")

                if not struct_parts:
                    continue

                structured = " | ".join(struct_parts)
                natural = ", ".join(nl_parts) + "."

                text_parts.append(f"[Row {idx + 1}] {structured}")
                text_parts.append(f"[Row {idx + 1} NL] {natural}")

            text_parts.append("")

            # ─────────────────────────────────────────────
            # 3. Aggregates summary block
            # ─────────────────────────────────────────────
            agg_lines: list[str] = []
            sheet_agg: dict = {"row_count": len(df), "columns": {}}

            for col in columns:
                col_type = col_types[str(col)]
                series = df[col].dropna()
                col_agg: dict = {"type": col_type}

                if col_type == "number":
                    try:
                        col_agg["sum"] = float(series.sum())
                        col_agg["max"] = float(series.max())
                        col_agg["min"] = float(series.min())
                        col_agg["avg"] = float(series.mean())
                        # Find which row holds the max value
                        max_idx = df[col].idxmax()
                        # Pick a label column for citation
                        label_col = columns[0] if columns else None
                        if label_col and max_idx in df.index:
                            col_agg["max_row_label"] = str(df.loc[max_idx, label_col])
                        agg_lines.append(
                            f"{col}: sum={col_agg['sum']:,.0f}, "
                            f"max={col_agg['max']:,.0f}"
                            + (f" ({col_agg.get('max_row_label','')})" if col_agg.get("max_row_label") else "")
                            + f", min={col_agg['min']:,.0f}, avg={col_agg['avg']:,.1f}"
                        )
                    except Exception:
                        pass

                elif col_type in ("text", "boolean"):
                    try:
                        vc = series.value_counts().head(10)
                        col_agg["unique_count"] = int(series.nunique())
                        col_agg["top_values"] = {str(k): int(v) for k, v in vc.items()}
                        top_str = ", ".join(
                            f"{k} ({v})" for k, v in list(col_agg["top_values"].items())[:5]
                        )
                        agg_lines.append(
                            f"{col}: {col_agg['unique_count']} unique — {top_str}"
                        )
                    except Exception:
                        pass

                elif col_type == "date":
                    try:
                        dates = pd.to_datetime(series, errors="coerce").dropna()
                        if len(dates):
                            col_agg["min_date"] = str(dates.min().date())
                            col_agg["max_date"] = str(dates.max().date())
                            agg_lines.append(
                                f"{col}: range {col_agg['min_date']} → {col_agg['max_date']}"
                            )
                    except Exception:
                        pass

                sheet_agg["columns"][str(col)] = col_agg

            if agg_lines:
                text_parts.append("=== Aggregates ===")
                text_parts.extend(agg_lines)
                text_parts.append("")

            all_sheet_aggregates[sheet_name] = sheet_agg

        # ─────────────────────────────────────────────────
        # Persist aggregates as a sidecar JSON file so
        # ingestion_service can store them in extra_metadata
        # without re-parsing the whole Excel.
        # ─────────────────────────────────────────────────
        try:
            sidecar_path = Path(file_path).with_suffix(".agg.json")
            sidecar_path.write_text(
                json.dumps(all_sheet_aggregates, default=str, indent=2),
                encoding="utf-8",
            )
            logger.info("excel_aggregates_written", path=str(sidecar_path))
        except Exception as sidecar_err:
            logger.warning("excel_aggregates_sidecar_failed", error=str(sidecar_err))

        return '\n'.join(text_parts)

    except ImportError:
        logger.warning("pandas_not_installed", path=file_path)
        return ""
    except Exception as e:
        logger.error("xlsx_extraction_failed", path=file_path, error=str(e))
        return ""


def _extract_csv(file_path: str) -> str:
    """Extract text from CSV file."""
    try:
        import pandas as pd
        df = pd.read_csv(file_path)
        return df.to_string(index=False)
    except ImportError:
        # Fallback to basic CSV reading
        import csv
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            reader = csv.reader(f)
            rows = [', '.join(row) for row in reader]
        return '\n'.join(rows)


def _extract_pptx(file_path: str) -> str:
    """Extract text from PowerPoint file."""
    try:
        from pptx import Presentation
        prs = Presentation(file_path)
        text_parts = []
        for i, slide in enumerate(prs.slides, 1):
            slide_text = []
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text.strip():
                    slide_text.append(shape.text)
            if slide_text:
                text_parts.append(f"=== Slide {i} ===")
                text_parts.append('\n'.join(slide_text))
        return '\n\n'.join(text_parts)
    except ImportError:
        logger.warning("python_pptx_not_installed", path=file_path)
        return ""


# ═══════════════════════════════════════════════════════════════════════════════
# CHUNKING
# ═══════════════════════════════════════════════════════════════════════════════


def chunk_text(
    text: str,
    chunk_size: int = 512,
    chunk_overlap: int = 50,
    min_chunk_size: int = 100,
) -> list[dict]:
    """
    Split text into overlapping chunks for embedding.
    
    Uses sentence boundaries to avoid cutting mid-sentence.
    
    Args:
        text: Full document text
        chunk_size: Target size per chunk (in characters)
        chunk_overlap: Overlap between consecutive chunks
        min_chunk_size: Minimum chunk size to keep
        
    Returns:
        List of chunk dicts with 'text', 'start_idx', 'end_idx'
    """
    if not text or not text.strip():
        return []
    
    # Split into sentences using regex
    sentence_pattern = r'(?<=[.!?])\s+(?=[A-Z])'
    sentences = re.split(sentence_pattern, text)
    
    # Clean sentences
    sentences = [s.strip() for s in sentences if s.strip()]
    
    if not sentences:
        return []
    
    chunks = []
    current_chunk = []
    current_length = 0
    chunk_start_idx = 0
    
    text_position = 0
    sentence_positions = []
    
    # Track positions of each sentence in original text
    for sentence in sentences:
        idx = text.find(sentence, text_position)
        if idx == -1:
            idx = text_position
        sentence_positions.append(idx)
        text_position = idx + len(sentence)
    
    for i, sentence in enumerate(sentences):
        sentence_length = len(sentence)
        
        # If adding this sentence exceeds chunk size
        if current_length + sentence_length > chunk_size and current_chunk:
            # Save current chunk
            chunk_text_content = ' '.join(current_chunk)
            if len(chunk_text_content) >= min_chunk_size:
                chunks.append({
                    'text': chunk_text_content,
                    'start_idx': chunk_start_idx,
                    'end_idx': chunk_start_idx + len(chunk_text_content),
                    'chunk_index': len(chunks),
                })
            
            # Start new chunk with overlap
            overlap_sentences = []
            overlap_length = 0
            
            # Add sentences from end of current chunk for overlap
            for j in range(len(current_chunk) - 1, -1, -1):
                if overlap_length + len(current_chunk[j]) > chunk_overlap:
                    break
                overlap_sentences.insert(0, current_chunk[j])
                overlap_length += len(current_chunk[j]) + 1
            
            current_chunk = overlap_sentences
            current_length = overlap_length
            
            # Update start index for new chunk
            chunk_start_idx = sentence_positions[i - len(overlap_sentences)] if overlap_sentences else sentence_positions[i]
        
        current_chunk.append(sentence)
        current_length += sentence_length + 1  # +1 for space
    
    # Don't forget the last chunk
    if current_chunk:
        chunk_text_content = ' '.join(current_chunk)
        if len(chunk_text_content) >= min_chunk_size:
            chunks.append({
                'text': chunk_text_content,
                'start_idx': chunk_start_idx,
                'end_idx': chunk_start_idx + len(chunk_text_content),
                'chunk_index': len(chunks),
            })
    
    logger.info(
        "text_chunked",
        total_length=len(text),
        chunk_count=len(chunks),
        avg_chunk_size=sum(len(c['text']) for c in chunks) // len(chunks) if chunks else 0,
    )
    
    return chunks


# ═══════════════════════════════════════════════════════════════════════════════
# DOCUMENT PROCESSING PIPELINE
# ═══════════════════════════════════════════════════════════════════════════════


async def process_document(
    doc_id: str,
    file_path: str,
    title: str,
    department: str,
    access_level: str,
    chunk_size: int = 512,
    chunk_overlap: int = 50,
) -> dict:
    """
    Full document processing pipeline.
    
    Steps:
    1. Extract text from file
    2. Generate summary using Haiku
    3. Chunk text
    4. Update database with chunk count and status
    
    Args:
        doc_id: Document ID
        file_path: Path to the document file
        title: Document title
        department: Department code
        access_level: Access level (L1-L4)
        chunk_size: Target chunk size
        chunk_overlap: Overlap between chunks
        
    Returns:
        dict with processing results
    """
    from ..db.models import Document
    from ..db.database import SessionLocal
    
    log = logger.bind(doc_id=doc_id, title=title)
    
    result = {
        "doc_id": doc_id,
        "status": "processing",
        "text_length": 0,
        "chunk_count": 0,
        "summary_generated": False,
        "cost_usd": 0.0,
        "error": None,
    }
    
    # Create own db session for background processing
    db = SessionLocal()
    
    try:
        # Update status to processing
        document = db.query(Document).filter(Document.doc_id == doc_id).first()
        if not document:
            result["status"] = "error"
            result["error"] = "Document not found"
            return result
        
        document.status = "processing"
        db.commit()
        
        # Step 1: Extract text (use Vision API for scanned/structured PDFs if enabled)
        log.info("extracting_text")
        ext = Path(file_path).suffix.lower()
        settings = get_settings()
        
        # Use async extraction with Claude Vision for PDFs
        if ext == '.pdf':
            text, extraction_cost = await extract_text_from_file_async(
                file_path, 
                use_vision_for_scanned=settings.use_vision_for_scanned_docs
            )
            result["extraction_cost_usd"] = extraction_cost
        else:
            text = extract_text_from_file(file_path)
        
        if not text:
            result["status"] = "failed"
            result["error"] = "Could not extract text from document"
            document.status = "failed"
            db.commit()
            return result
        
        result["text_length"] = len(text)
        log.info("text_extracted", length=len(text))
        
        # Step 2: Generate summary (skip if LLM unavailable)
        try:
            import asyncio
            from .ingestion_service import generate_document_summary
            # Timeout after 30 seconds to avoid hanging
            summary, cost = await asyncio.wait_for(
                generate_document_summary(text[:20000], title),  # Limit text to avoid payload too large
                timeout=30.0
            )
            if summary:
                # Refetch document in case it was modified
                document = db.query(Document).filter(Document.doc_id == doc_id).first()
                if document:
                    document.cached_summary = summary
                    result["summary_generated"] = True
                    result["cost_usd"] = cost
                    log.info("summary_generated")
        except asyncio.TimeoutError:
            log.warning("summary_generation_timeout", doc_id=doc_id)
        except Exception as e:
            log.warning("summary_generation_skipped", error=str(e))
        
        # Step 3: Chunk text
        # Use larger chunks for structured documents (PO, Invoice) to keep tables intact
        is_structured = _is_structured_document(file_path, text)
        actual_chunk_size = 1500 if is_structured else chunk_size  # Larger for PO/Invoice
        actual_overlap = 100 if is_structured else chunk_overlap
        
        chunks = chunk_text(text, chunk_size=actual_chunk_size, chunk_overlap=actual_overlap)
        result["chunk_count"] = len(chunks)
        log.info("chunking_params", is_structured=is_structured, chunk_size=actual_chunk_size)
        
        # Step 4: Update document with chunk count (status stays 'processing' until vectors done)
        document = db.query(Document).filter(Document.doc_id == doc_id).first()
        if document:
            document.chunk_count = len(chunks)
            document.status = "processing"  # Will be 'indexing' then 'indexed' after vectors
            db.commit()
            result["status"] = "processing"
            log.info("document_chunked", chunks=len(chunks))
        else:
            log.warning("document_deleted_during_processing", doc_id=doc_id)
            result["status"] = "deleted"
            return result
        
        # Step 5: Generate embeddings and store in Qdrant
        # The vector_indexer will update status to 'indexing' then 'indexed'
        try:
            from .vector_indexer import index_single_document_to_qdrant
            
            # Refetch document for indexing
            document = db.query(Document).filter(Document.doc_id == doc_id).first()
            if document:
                log.info("indexing_to_qdrant", doc_id=doc_id)
                index_result = await index_single_document_to_qdrant(document)
                result["vectors_created"] = index_result.get("vectors_created", 0)
                result["status"] = "indexed"
                log.info("qdrant_indexing_complete", 
                        doc_id=doc_id, 
                        vectors=index_result.get("vectors_created", 0))
        except Exception as e:
            log.error("qdrant_indexing_failed", doc_id=doc_id, error=str(e))
            # Mark as failed if vector indexing fails
            document = db.query(Document).filter(Document.doc_id == doc_id).first()
            if document:
                document.status = "failed"
                db.commit()
            result["status"] = "failed"
            result["error"] = str(e)
        
    except Exception as e:
        log.error("document_processing_failed", error=str(e))
        result["status"] = "failed"
        result["error"] = str(e)
        
        # Update document status
        try:
            document = db.query(Document).filter(Document.doc_id == doc_id).first()
            if document:
                document.status = "failed"
                db.commit()
        except Exception:
            pass
    
    finally:
        db.close()
    
    return result


def process_document_sync(
    doc_id: str,
    file_path: str,
    title: str,
    department: str,
    access_level: str,
    chunk_size: int = 512,
    chunk_overlap: int = 50,
) -> dict:
    """
    Synchronous wrapper for process_document.
    Used by FastAPI BackgroundTasks for reliable background processing.
    """
    import asyncio
    
    # Create new event loop for background thread
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(
            process_document(
                doc_id=doc_id,
                file_path=file_path,
                title=title,
                department=department,
                access_level=access_level,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )
        )
    finally:
        loop.close()
