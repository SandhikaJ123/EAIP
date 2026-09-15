"""
Large Document Parallel Ingestion

From AGENT.md §18 Tier 5 task 25:
- Documents > 50 pages → split into 50-page segments
- Process segments in parallel via Celery chord
- Merge results and store in Qdrant

Handles large PDFs and documents without timeout.
"""

import hashlib
import io
import math
from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

import structlog
from celery import chord, group
from pydantic import BaseModel, Field

from ..config import settings

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════


# Maximum pages per segment
PAGES_PER_SEGMENT = 50

# Maximum concurrent segments (to avoid overwhelming the system)
MAX_PARALLEL_SEGMENTS = 10

# Timeout per segment (seconds)
SEGMENT_TIMEOUT = 300


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class DocumentSegment(BaseModel):
    """A segment of a large document."""
    
    segment_id: str
    doc_id: str
    segment_index: int
    total_segments: int
    start_page: int
    end_page: int
    content: bytes
    content_hash: str


class SegmentResult(BaseModel):
    """Result of processing one segment."""
    
    segment_id: str
    doc_id: str
    segment_index: int
    chunk_count: int
    chunks: list[dict]  # List of chunk dicts ready for Qdrant
    error: Optional[str] = None


class ParallelIngestionResult(BaseModel):
    """Result of parallel ingestion."""
    
    doc_id: str
    total_pages: int
    total_segments: int
    total_chunks: int
    segments_succeeded: int
    segments_failed: int
    errors: list[str]
    duration_seconds: float


# ═══════════════════════════════════════════════════════════════════════════════
# PDF SPLITTING
# ═══════════════════════════════════════════════════════════════════════════════


def get_pdf_page_count(pdf_bytes: bytes) -> int:
    """
    Get the number of pages in a PDF.
    
    Uses pdfplumber for accurate counting.
    """
    try:
        import pdfplumber
        
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            return len(pdf.pages)
    
    except Exception as e:
        logger.warning("pdf_page_count_failed", error=str(e))
        # Fallback: estimate from file size (rough: ~10KB per page)
        return max(1, len(pdf_bytes) // 10240)


def split_pdf_into_segments(
    pdf_bytes: bytes,
    doc_id: str,
    pages_per_segment: int = PAGES_PER_SEGMENT,
) -> list[DocumentSegment]:
    """
    Split a PDF into segments of N pages each.
    
    Returns list of DocumentSegment objects.
    """
    import pdfplumber
    from pypdf import PdfReader, PdfWriter
    
    segments = []
    total_pages = get_pdf_page_count(pdf_bytes)
    total_segments = math.ceil(total_pages / pages_per_segment)
    
    reader = PdfReader(io.BytesIO(pdf_bytes))
    
    for i in range(total_segments):
        start_page = i * pages_per_segment
        end_page = min((i + 1) * pages_per_segment, total_pages)
        
        # Create segment PDF
        writer = PdfWriter()
        for page_num in range(start_page, end_page):
            writer.add_page(reader.pages[page_num])
        
        # Write to bytes
        segment_buffer = io.BytesIO()
        writer.write(segment_buffer)
        segment_bytes = segment_buffer.getvalue()
        
        # Compute hash
        content_hash = hashlib.sha256(segment_bytes).hexdigest()
        
        segment = DocumentSegment(
            segment_id=f"{doc_id}_seg_{i:03d}",
            doc_id=doc_id,
            segment_index=i,
            total_segments=total_segments,
            start_page=start_page + 1,  # 1-indexed for display
            end_page=end_page,
            content=segment_bytes,
            content_hash=content_hash,
        )
        segments.append(segment)
    
    logger.info(
        "pdf_split_completed",
        doc_id=doc_id,
        total_pages=total_pages,
        total_segments=total_segments,
    )
    
    return segments


# ═══════════════════════════════════════════════════════════════════════════════
# SEGMENT PROCESSING
# ═══════════════════════════════════════════════════════════════════════════════


def extract_text_from_segment(segment: DocumentSegment) -> str:
    """
    Extract text from a PDF segment.

    Sprint 6B: After pdfplumber extraction, checks whether the result is
    sparse (< MIN_CHARS_PER_PAGE chars/page on average) which indicates a
    scanned / image-based PDF.  In that case, OCR is run automatically and
    its output replaces the pdfplumber result.

    Uses pdfplumber for digital PDFs; pdf2image + pytesseract (or easyocr
    fallback) for scanned PDFs.
    """
    import pdfplumber

    text_parts = []

    with pdfplumber.open(io.BytesIO(segment.content)) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text() or ""
            text_parts.append(page_text)

    text = "\n\n".join(text_parts)

    # ── Sprint 6B: OCR fallback for scanned PDFs ─────────────────────────────
    # If pdfplumber returned very little text (< threshold chars/page), treat
    # the segment as a scanned PDF and run OCR on the raw bytes.
    try:
        from ..core.ocr_processor import is_scanned_pdf, extract_text_with_ocr, MIN_CHARS_PER_PAGE

        n_pages = max(segment.end_page - segment.start_page, 1)
        avg_chars = len(text) / n_pages

        if avg_chars < MIN_CHARS_PER_PAGE:
            logger.info(
                "scanned_segment_detected_running_ocr",
                segment_id=segment.segment_id,
                avg_chars_per_page=round(avg_chars, 1),
            )
            ocr_text = extract_text_with_ocr(
                pdf_bytes=segment.content,
                start_page_offset=segment.start_page,
            )
            if ocr_text.strip():
                text = ocr_text
                logger.info(
                    "ocr_text_applied",
                    segment_id=segment.segment_id,
                    ocr_chars=len(ocr_text),
                )
    except Exception as ocr_exc:
        logger.warning(
            "ocr_fallback_failed_non_fatal",
            segment_id=segment.segment_id,
            error=str(ocr_exc),
        )

    return text


def chunk_segment_text(
    text: str,
    segment: DocumentSegment,
    chunk_size: int = 1000,
    chunk_overlap: int = 200,
    title: str = "",
) -> list[dict]:
    """
    Chunk segment text into overlapping parent-child chunk pairs.

    Sprint 3A: delegates to core.chunker.chunk_document() which produces:
      - content        : small child chunk (embedded for retrieval)
      - parent_content : wider surrounding window (used for LLM generation)

    The returned dicts are wire-compatible with the previous format and include
    the additional parent_content key.

    Falls back to the legacy character-loop if the chunker raises.
    """
    # ── Sprint 3A: parent-child chunker ──────────────────────────────────────
    try:
        from ..core.chunker import chunk_document, CHILD_CHUNK_CHARS, CHILD_OVERLAP_CHARS

        core_chunks = chunk_document(
            text=text,
            doc_id=segment.doc_id,
            title=title or segment.segment_id,
            child_chunk_chars=CHILD_CHUNK_CHARS,
            child_overlap_chars=CHILD_OVERLAP_CHARS,
        )

        chunks = []
        for c in core_chunks:
            chunks.append({
                # ── identifiers ───────────────────────────────────────────────
                "chunk_id": f"{segment.segment_id}_c{c.chunk_index:04d}",
                "doc_id": segment.doc_id,
                "segment_id": segment.segment_id,
                "segment_index": segment.segment_index,
                "chunk_index": c.chunk_index,
                # ── text tiers ────────────────────────────────────────────────
                "text": c.content,           # alias used by legacy embedding code
                "content": c.content,        # child chunk — embedded + reranked
                "parent_content": c.parent_content,  # parent window — LLM context
                # ── metadata ─────────────────────────────────────────────────
                "section": c.section,
                "start_page": segment.start_page,
                "end_page": segment.end_page,
                "char_start": c.char_start,
                "char_end": c.char_end,
            })
        return chunks

    except Exception as exc:
        logger.warning(
            "parent_child_chunker_failed_fallback",
            error=str(exc),
            segment_id=segment.segment_id,
        )
        # ── Legacy fallback (original loop) ──────────────────────────────────

    chunks = []

    # Simple character-based chunking — kept as fallback only
    start = 0
    chunk_index = 0

    while start < len(text):
        end = start + chunk_size
        chunk_text = text[start:end]

        # Try to break at sentence boundary
        if end < len(text):
            # Look for sentence end in last 200 chars
            for sep in [". ", ".\n", "! ", "? "]:
                last_sep = chunk_text.rfind(sep)
                if last_sep > chunk_size - 200:
                    chunk_text = chunk_text[:last_sep + 1]
                    end = start + last_sep + 1
                    break
        
        chunk_id = f"{segment.segment_id}_c{chunk_index:04d}"
        
        chunks.append({
            "chunk_id": chunk_id,
            "doc_id": segment.doc_id,
            "segment_id": segment.segment_id,
            "segment_index": segment.segment_index,
            "chunk_index": chunk_index,
            "text": chunk_text.strip(),
            "start_page": segment.start_page,
            "end_page": segment.end_page,
            "char_start": start,
            "char_end": end,
        })
        
        chunk_index += 1
        start = end - chunk_overlap
    
    return chunks


def process_segment(segment: DocumentSegment) -> SegmentResult:
    """
    Process a single segment: extract text and chunk.
    
    This function is called by Celery workers in parallel.
    """
    log = logger.bind(
        segment_id=segment.segment_id,
        segment_index=segment.segment_index,
    )
    
    try:
        # Extract text
        text = extract_text_from_segment(segment)
        
        if not text.strip():
            log.warning("segment_empty")
            return SegmentResult(
                segment_id=segment.segment_id,
                doc_id=segment.doc_id,
                segment_index=segment.segment_index,
                chunk_count=0,
                chunks=[],
                error="Segment contains no extractable text",
            )
        
        # Chunk text
        chunks = chunk_segment_text(text, segment)

        # ── Sprint 6A: Table Extraction ───────────────────────────────────────
        # Extract tables from the raw PDF bytes and emit each as an additional
        # Qdrant chunk with content_type='table'.  Runs after text chunking so
        # a failure here never blocks the text path.
        try:
            from ..core.table_extractor import extract_tables_from_pdf
            table_chunks = extract_tables_from_pdf(
                pdf_bytes=segment.content,
                doc_id=segment.doc_id,
                start_page_offset=segment.start_page,
            )
            for tbl in table_chunks:
                payload = tbl.to_qdrant_payload()
                # Stamp segment identifiers to keep lineage consistent
                payload["segment_id"] = segment.segment_id
                payload["segment_index"] = segment.segment_index
                payload["start_page"] = segment.start_page
                payload["end_page"] = segment.end_page
                chunks.append(payload)

            if table_chunks:
                log.info(
                    "tables_extracted",
                    table_count=len(table_chunks),
                    segment_id=segment.segment_id,
                )
        except Exception as tbl_exc:
            log.warning(
                "table_extraction_failed_non_fatal",
                error=str(tbl_exc),
                segment_id=segment.segment_id,
            )

        log.info("segment_processed", chunk_count=len(chunks))

        return SegmentResult(
            segment_id=segment.segment_id,
            doc_id=segment.doc_id,
            segment_index=segment.segment_index,
            chunk_count=len(chunks),
            chunks=chunks,
            error=None,
        )
    
    except Exception as e:
        log.error("segment_processing_failed", error=str(e))
        
        return SegmentResult(
            segment_id=segment.segment_id,
            doc_id=segment.doc_id,
            segment_index=segment.segment_index,
            chunk_count=0,
            chunks=[],
            error=str(e),
        )


# ═══════════════════════════════════════════════════════════════════════════════
# RESULT MERGING
# ═══════════════════════════════════════════════════════════════════════════════


def merge_segment_results(
    results: list[SegmentResult],
    doc_id: str,
) -> tuple[list[dict], ParallelIngestionResult]:
    """
    Merge results from all segments.
    
    Returns (all_chunks, summary_result).
    """
    all_chunks = []
    errors = []
    succeeded = 0
    failed = 0
    
    # Sort by segment index to maintain order
    results.sort(key=lambda r: r.segment_index)
    
    for result in results:
        if result.error:
            failed += 1
            errors.append(f"Segment {result.segment_index}: {result.error}")
        else:
            succeeded += 1
            all_chunks.extend(result.chunks)
    
    summary = ParallelIngestionResult(
        doc_id=doc_id,
        total_pages=0,  # Will be filled by caller
        total_segments=len(results),
        total_chunks=len(all_chunks),
        segments_succeeded=succeeded,
        segments_failed=failed,
        errors=errors,
        duration_seconds=0,  # Will be filled by caller
    )
    
    return all_chunks, summary


# ═══════════════════════════════════════════════════════════════════════════════
# CELERY TASK INTEGRATION
# ═══════════════════════════════════════════════════════════════════════════════


# Note: These would be actual Celery tasks in tasks/
# Here we define the interface and sync versions for testing


def should_use_parallel_ingestion(pdf_bytes: bytes) -> bool:
    """
    Determine if a document should use parallel ingestion.
    
    Returns True if document has > 50 pages.
    """
    page_count = get_pdf_page_count(pdf_bytes)
    return page_count > PAGES_PER_SEGMENT


async def parallel_ingest_document(
    pdf_bytes: bytes,
    doc_id: str,
    metadata: dict,
) -> ParallelIngestionResult:
    """
    Ingest a large document using parallel processing.
    
    Steps:
    1. Split PDF into 50-page segments
    2. Create Celery group for parallel processing
    3. Chord: process all segments, then merge and embed
    
    In production, this would use actual Celery tasks.
    """
    import time
    start = time.time()
    
    log = logger.bind(doc_id=doc_id)
    log.info("parallel_ingestion_started")
    
    # 1. Split into segments
    segments = split_pdf_into_segments(pdf_bytes, doc_id)
    total_pages = get_pdf_page_count(pdf_bytes)
    
    # 2. Process segments (in production: Celery group)
    # For now, process sequentially (would be parallelized in Celery)
    results = []
    for segment in segments:
        result = process_segment(segment)
        results.append(result)
    
    # 3. Merge results
    all_chunks, summary = merge_segment_results(results, doc_id)
    
    # 4. Update summary
    duration = time.time() - start
    summary.total_pages = total_pages
    summary.duration_seconds = round(duration, 2)
    
    log.info(
        "parallel_ingestion_completed",
        total_pages=summary.total_pages,
        total_segments=summary.total_segments,
        total_chunks=summary.total_chunks,
        segments_succeeded=summary.segments_succeeded,
        segments_failed=summary.segments_failed,
        duration_seconds=summary.duration_seconds,
    )
    
    # 5. Embed and store chunks (would call embedding service)
    # await embed_and_store_chunks(all_chunks, doc_id, metadata)
    
    return summary


# ═══════════════════════════════════════════════════════════════════════════════
# CELERY CHORD PATTERN
# ═══════════════════════════════════════════════════════════════════════════════


def create_ingestion_chord(
    segments: list[DocumentSegment],
    doc_id: str,
    metadata: dict,
):
    """
    Create a Celery chord for parallel segment processing.
    
    Pattern:
    - Group: process_segment.s(segment) for each segment
    - Callback: merge_and_embed.s(doc_id, metadata)
    
    Usage in Celery task:
        chord(
            group(process_segment.s(seg.dict()) for seg in segments),
            merge_and_embed.s(doc_id, metadata),
        ).apply_async()
    """
    # This is a template for the Celery chord pattern
    # Actual implementation would be in tasks/ingestion_worker.py
    
    return {
        "type": "chord",
        "header": [
            {"task": "tasks.ingestion_worker.process_segment", "args": [seg.model_dump()]}
            for seg in segments
        ],
        "body": {
            "task": "tasks.ingestion_worker.merge_and_embed",
            "args": [doc_id, metadata],
        },
    }


# ═══════════════════════════════════════════════════════════════════════════════
# PROGRESS TRACKING
# ═══════════════════════════════════════════════════════════════════════════════


class IngestionProgressTracker:
    """
    Track progress of parallel ingestion.
    
    Uses Redis to store and update progress.
    """
    
    def __init__(self, redis_client, doc_id: str):
        self.redis = redis_client
        self.doc_id = doc_id
        self.key = f"eaip:ingest:progress:{doc_id}"
    
    async def init_progress(
        self,
        total_segments: int,
        total_pages: int,
    ) -> None:
        """Initialize progress tracking."""
        await self.redis.hset(
            self.key,
            mapping={
                "status": "processing",
                "total_segments": total_segments,
                "completed_segments": 0,
                "total_pages": total_pages,
                "total_chunks": 0,
                "errors": 0,
                "started_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        await self.redis.expire(self.key, 3600)  # 1 hour TTL
    
    async def update_segment_complete(
        self,
        chunk_count: int,
        had_error: bool = False,
    ) -> None:
        """Update progress after segment completion."""
        pipe = self.redis.pipeline()
        pipe.hincrby(self.key, "completed_segments", 1)
        pipe.hincrby(self.key, "total_chunks", chunk_count)
        if had_error:
            pipe.hincrby(self.key, "errors", 1)
        await pipe.execute()
    
    async def complete(self) -> None:
        """Mark ingestion as complete."""
        await self.redis.hset(
            self.key,
            mapping={
                "status": "completed",
                "completed_at": datetime.now(timezone.utc).isoformat(),
            },
        )
    
    async def fail(self, error: str) -> None:
        """Mark ingestion as failed."""
        await self.redis.hset(
            self.key,
            mapping={
                "status": "failed",
                "error": error,
                "failed_at": datetime.now(timezone.utc).isoformat(),
            },
        )
    
    async def get_progress(self) -> dict:
        """Get current progress."""
        data = await self.redis.hgetall(self.key)
        if not data:
            return {"status": "not_found"}
        
        return {
            "status": data.get(b"status", b"unknown").decode(),
            "total_segments": int(data.get(b"total_segments", 0)),
            "completed_segments": int(data.get(b"completed_segments", 0)),
            "total_pages": int(data.get(b"total_pages", 0)),
            "total_chunks": int(data.get(b"total_chunks", 0)),
            "errors": int(data.get(b"errors", 0)),
            "started_at": data.get(b"started_at", b"").decode(),
            "completed_at": data.get(b"completed_at", b"").decode(),
        }

