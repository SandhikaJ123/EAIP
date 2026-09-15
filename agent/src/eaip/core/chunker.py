"""
Parent-Child Chunk Indexing + Semantic Boundary Chunking  (Sprint 3A / 3B)

Produces two tiers of text for every position in a document:
  ┌──────────────────────────────────────────────────────┐
  │                PARENT WINDOW (~6 000 chars)          │
  │  ┌───────────────────────────────┐                   │
  │  │  CHILD CHUNK  (~1 500 chars)  │   ← embedded +    │
  │  │  aligned to semantic boundary │     reranked       │
  │  └───────────────────────────────┘                   │
  │                                                      │
  │  parent_content = wider surrounding text             │
  │  (stored in the child's Qdrant payload)              │
  └──────────────────────────────────────────────────────┘

Sprint 3A — Parent-Child Indexing:
  • Short child chunks for tight embedding / rerank signal.
  • Wide parent windows stored in the payload for richer LLM context.
  • Backward compatible: chunks without parent_content fall back to content.

Sprint 3B — Semantic Boundary Chunking:
  • chunk_document() now detects natural document structure first:
      1. Split on strong boundaries: section headings, blank-line paragraphs
      2. Merge neighbouring short segments until they reach MIN_CHILD_CHARS
      3. Sub-split over-long segments at sentence boundaries
  • Chunk edges land on paragraph / section breaks instead of mid-sentence.
  • use_semantic=True (default) — set False for the old fixed-size fallback.

Sizing (character-based; model-agnostic ~4 chars/token):
  CHILD_CHUNK_CHARS  = 1 500  (~375 tokens)   target child size
  CHILD_OVERLAP_CHARS =  200  (~50 tokens)    overlap for fixed-size mode
  PARENT_CHUNK_CHARS = 6 000  (~1 500 tokens)  parent window
  MIN_CHILD_CHARS    =  300   minimum before merging with next segment
  MAX_CHILD_CHARS    = 2 500  maximum before sub-splitting
"""

import hashlib
import re
from dataclasses import dataclass, field
from typing import Optional

import structlog

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# ── Child chunk (retrieval unit) ──────────────────────────────────────────────
CHILD_CHUNK_CHARS = 1_500    # ~375 tokens — target size, semantic mode snaps to boundary
CHILD_OVERLAP_CHARS = 200    # overlap used only in fixed-size fallback mode

# ── Parent window (generation context) ───────────────────────────────────────
PARENT_CHUNK_CHARS = 6_000   # ~1 500 tokens — wider context for the LLM
# Parent half-width padding around each child on each side
_PARENT_HALF = (PARENT_CHUNK_CHARS - CHILD_CHUNK_CHARS) // 2  # ~2 250

# ── Semantic chunking thresholds (Sprint 3B) ──────────────────────────────────
MIN_CHILD_CHARS = 300    # segments shorter than this are merged with the next one
MAX_CHILD_CHARS = 2_500  # segments longer than this are sub-split at sentences


# ═══════════════════════════════════════════════════════════════════════════════
# DATA MODEL
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class Chunk:
    """
    A single indexable unit produced by chunk_document().

    Fields stored in Qdrant payload:
      content        — the child text; embedded and used for reranking
      parent_content — wider surrounding window; used for LLM generation context
      doc_id         — document UUID
      title          — document title
      section        — section header (if detected)
      chunk_index    — position within this document
      char_start     — start offset in the original text
      char_end       — end offset in the original text
      chunk_id       — stable unique ID for this chunk
    """
    content: str
    parent_content: str
    doc_id: str
    title: str
    section: str
    chunk_index: int
    char_start: int
    char_end: int
    chunk_id: str = field(default="")

    def __post_init__(self):
        if not self.chunk_id:
            raw = f"{self.doc_id}:{self.char_start}:{self.char_end}"
            self.chunk_id = hashlib.sha256(raw.encode()).hexdigest()[:32]

    def to_qdrant_payload(self) -> dict:
        """Convert to the payload dict stored alongside the Qdrant vector."""
        return {
            "content": self.content,
            "parent_content": self.parent_content,
            "doc_id": self.doc_id,
            "title": self.title,
            "doc_name": self.title,          # alias used in retrieve_and_generate
            "section": self.section,
            "chunk_index": self.chunk_index,
            "char_start": self.char_start,
            "char_end": self.char_end,
        }


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION DETECTOR
# ═══════════════════════════════════════════════════════════════════════════════


def _detect_section(text: str, char_start: int, full_doc: str) -> str:
    """
    Walk backwards from char_start to find the most recent section heading.

    Looks for patterns like:
      "1. Introduction"  / "1.1 Overview"  / "Chapter 2"  / "## Section"
    Returns the heading text (≤ 80 chars) or "" if none found.
    """
    window = full_doc[max(0, char_start - 2_000): char_start]

    heading_patterns = [
        r"^#+\s+(.+)$",                        # Markdown ## heading
        r"^(\d+(?:\.\d+)*\.?\s+[A-Z][^\n]{3,60})$",  # 1.2 Numbered heading
        r"^(Chapter\s+\d+[^\n]{0,50})$",       # Chapter N
        r"^([A-Z][A-Z\s]{4,40})$",             # ALL-CAPS short line
    ]

    best_heading = ""
    best_pos = -1

    for pattern in heading_patterns:
        for m in re.finditer(pattern, window, re.MULTILINE):
            if m.start() > best_pos:
                best_pos = m.start()
                candidate = m.group(1).strip() if m.lastindex else m.group(0).strip()
                best_heading = candidate[:80]

    return best_heading


# ═══════════════════════════════════════════════════════════════════════════════
# SEMANTIC BOUNDARY SPLITTER  (Sprint 3B)
# ═══════════════════════════════════════════════════════════════════════════════


# Regex patterns that mark strong semantic boundaries (split BEFORE these)
# Listed in priority order (most structural → least structural)
_STRONG_BOUNDARY_PATTERNS = [
    # Markdown headings: ## Heading / ### Sub-heading
    re.compile(r"(?m)(?=^#{1,4}\s+\S)"),
    # Numbered section headings: "1.", "1.1", "1.1.1" at line start
    re.compile(r"(?m)(?=^\d+(?:\.\d+)*\.?\s+[A-Z])"),
    # "Chapter N" / "Section N"
    re.compile(r"(?m)(?=^(?:Chapter|Section|Appendix)\s+\d+)", re.IGNORECASE),
    # ALL-CAPS heading lines (≥ 4 caps, ≤ 60 chars)
    re.compile(r"(?m)(?=^[A-Z][A-Z\s]{3,58}$)"),
    # Triple+ newline (strong paragraph gap)
    re.compile(r"\n{3,}"),
]

_PARAGRAPH_BOUNDARY = re.compile(r"\n{2,}")


def _split_on_strong_boundaries(text: str) -> list[str]:
    """
    Split text on strong structural boundaries (headings, chapter breaks).

    Returns a list of non-empty text segments in document order.
    The boundary marker is kept at the start of the following segment.
    """
    # Build a sorted list of all boundary positions
    positions: list[int] = [0]
    for pattern in _STRONG_BOUNDARY_PATTERNS:
        for m in pattern.finditer(text):
            if m.start() > 0:
                positions.append(m.start())

    positions = sorted(set(positions))
    positions.append(len(text))

    segments = []
    for i in range(len(positions) - 1):
        seg = text[positions[i]: positions[i + 1]]
        if seg.strip():
            segments.append(seg)

    return segments if segments else [text]


def _split_on_paragraphs(text: str) -> list[str]:
    """Split text on double newlines (paragraph breaks)."""
    parts = _PARAGRAPH_BOUNDARY.split(text)
    return [p for p in parts if p.strip()]


def _split_at_sentences(text: str, max_chars: int) -> list[str]:
    """
    Sub-split text that is too long into sentence-bounded pieces.

    Works greedily: accumulate sentences until adding the next would
    exceed max_chars, then start a new segment.
    """
    # Quick sentence tokeniser — split on '. ', '! ', '? ', '.\n'
    sentence_end = re.compile(r"(?<=[.!?])\s+")
    raw_sentences = sentence_end.split(text)

    segments: list[str] = []
    current: list[str] = []
    current_len = 0

    for sent in raw_sentences:
        sent_len = len(sent)
        if current and current_len + sent_len > max_chars:
            segments.append(" ".join(current))
            current = [sent]
            current_len = sent_len
        else:
            current.append(sent)
            current_len += sent_len + 1  # +1 for the space re-added after split

    if current:
        segments.append(" ".join(current))

    return [s for s in segments if s.strip()]


def _semantic_segments(
    text: str,
    min_chars: int = MIN_CHILD_CHARS,
    target_chars: int = CHILD_CHUNK_CHARS,
    max_chars: int = MAX_CHILD_CHARS,
) -> list[tuple[str, int]]:
    """
    Produce a list of (segment_text, char_start) tuples aligned to semantic
    boundaries.

    Algorithm:
      1. Split on strong boundaries (headings, chapter breaks).
      2. For each strong segment that is still too long, split on paragraphs.
      3. For each paragraph that is still too long, sub-split at sentences.
      4. Merge consecutive short segments until they reach min_chars.

    Returns:
      List of (text, char_start) where char_start is the offset in the
      original document.
    """
    if not text.strip():
        return []

    # ── Step 1: strong boundaries ─────────────────────────────────────────────
    raw_segments: list[str] = _split_on_strong_boundaries(text)

    # ── Step 2-3: further split long segments ─────────────────────────────────
    fine_segments: list[str] = []
    for seg in raw_segments:
        if len(seg) <= max_chars:
            fine_segments.append(seg)
        else:
            # Try paragraph split first
            para_parts = _split_on_paragraphs(seg)
            for part in para_parts:
                if len(part) <= max_chars:
                    fine_segments.append(part)
                else:
                    # Fall back to sentence split
                    fine_segments.extend(_split_at_sentences(part, max_chars))

    # ── Step 4: merge short segments ─────────────────────────────────────────
    merged: list[str] = []
    buffer = ""

    for seg in fine_segments:
        seg = seg.strip()
        if not seg:
            continue
        tentative = (buffer + "\n\n" + seg).strip() if buffer else seg
        if len(tentative) <= target_chars or not buffer:
            buffer = tentative
        else:
            merged.append(buffer)
            buffer = seg

    if buffer:
        merged.append(buffer)

    # ── Compute char_start offsets by searching sequentially ────────────────
    result: list[tuple[str, int]] = []
    search_pos = 0
    for seg in merged:
        # Find where this segment begins in the original text
        # (strip only leading/trailing whitespace for matching)
        seg_stripped = seg.strip()
        if not seg_stripped:
            continue
        # Use the first 60 chars as an anchor (robust to minor whitespace diffs)
        anchor = seg_stripped[:60]
        idx = text.find(anchor, search_pos)
        if idx == -1:
            # Fallback: use search_pos as best guess
            idx = search_pos
        result.append((seg_stripped, idx))
        search_pos = idx + len(seg_stripped)

    return result


# ═══════════════════════════════════════════════════════════════════════════════
# CORE CHUNKER
# ═══════════════════════════════════════════════════════════════════════════════


def chunk_document(
    text: str,
    doc_id: str,
    title: str = "",
    child_chunk_chars: int = CHILD_CHUNK_CHARS,
    child_overlap_chars: int = CHILD_OVERLAP_CHARS,
    parent_chunk_chars: int = PARENT_CHUNK_CHARS,
    use_semantic: bool = True,
) -> list[Chunk]:
    """
    Split document text into parent-child chunk pairs.

    Sprint 3B default: uses semantic boundary detection to align chunk edges
    with paragraph and section breaks before applying the parent-child window.
    Set use_semantic=False for the original fixed-size sliding window.

    Args:
        text:               Full document text (already extracted from PDF/DOCX)
        doc_id:             UUID of the document being ingested
        title:              Document title (stored in every chunk payload)
        child_chunk_chars:  Target size of each child chunk in characters
        child_overlap_chars: Overlap between consecutive child chunks (fixed mode)
        parent_chunk_chars: Width of the parent context window
        use_semantic:       Use semantic boundary detection (default True)

    Returns:
        List of Chunk objects.  Each has:
          - .content        → small child text aligned to semantic boundary
          - .parent_content → wide parent window (pass to LLM)
    """
    text = text.strip()
    if not text:
        logger.warning("chunker_empty_text", doc_id=doc_id)
        return []

    doc_len = len(text)
    parent_half = (parent_chunk_chars - child_chunk_chars) // 2

    chunks: list[Chunk] = []

    if use_semantic:
        # ── Sprint 3B: semantic boundary mode ─────────────────────────────────
        segments = _semantic_segments(
            text,
            min_chars=MIN_CHILD_CHARS,
            target_chars=child_chunk_chars,
            max_chars=MAX_CHILD_CHARS,
        )

        for chunk_index, (child_text, char_start) in enumerate(segments):
            child_end = char_start + len(child_text)

            # ── Parent window ─────────────────────────────────────────────────
            parent_start = max(0, char_start - parent_half)
            parent_end = min(doc_len, child_end + parent_half)
            parent_text = text[parent_start:parent_end].strip()

            # ── Section detection ─────────────────────────────────────────────
            section = _detect_section(text, char_start, text)

            chunks.append(Chunk(
                content=child_text,
                parent_content=parent_text,
                doc_id=doc_id,
                title=title,
                section=section,
                chunk_index=chunk_index,
                char_start=char_start,
                char_end=child_end,
            ))

    else:
        # ── Fixed-size sliding window (original Sprint 3A behaviour) ──────────
        pos = 0
        chunk_index = 0

        while pos < doc_len:
            # ── Child window ──────────────────────────────────────────────────
            child_end = min(pos + child_chunk_chars, doc_len)
            child_text = text[pos:child_end]

            # Try to break at a sentence boundary near the end of the child window
            child_text, child_end = _snap_to_sentence(text, pos, child_end, doc_len)

            if not child_text.strip():
                pos = child_end
                continue

            # ── Parent window ─────────────────────────────────────────────────
            parent_start = max(0, pos - parent_half)
            parent_end = min(doc_len, child_end + parent_half)
            parent_text = text[parent_start:parent_end]

            # ── Section detection ─────────────────────────────────────────────
            section = _detect_section(text, pos, text)

            chunks.append(Chunk(
                content=child_text.strip(),
                parent_content=parent_text.strip(),
                doc_id=doc_id,
                title=title,
                section=section,
                chunk_index=chunk_index,
                char_start=pos,
                char_end=child_end,
            ))

            chunk_index += 1
            # Advance with overlap
            pos = child_end - child_overlap_chars
            if pos <= 0:
                pos = child_end  # safety: avoid infinite loop on tiny texts

    logger.info(
        "chunker_complete",
        doc_id=doc_id,
        chunk_count=len(chunks),
        doc_chars=doc_len,
        semantic=use_semantic,
        child_chunk_chars=child_chunk_chars,
        parent_chunk_chars=parent_chunk_chars,
    )

    return chunks


# ═══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def _snap_to_sentence(
    full_text: str,
    start: int,
    nominal_end: int,
    doc_len: int,
    look_back: int = 200,
) -> tuple[str, int]:
    """
    Try to end the chunk at a sentence boundary near nominal_end.

    Looks back up to look_back chars from nominal_end for ". ", ".\n", "! ", "? ".
    If found within that window, snaps the end there; otherwise keeps nominal_end.

    Returns (chunk_text, actual_end).
    """
    if nominal_end >= doc_len:
        return full_text[start:nominal_end], nominal_end

    window = full_text[max(start, nominal_end - look_back): nominal_end]
    best = -1
    for sep in (". ", ".\n", "! ", "? ", "\n\n"):
        idx = window.rfind(sep)
        if idx > best:
            best = idx

    if best >= 0:
        # Offset back into full_text coordinates
        snapped_end = max(start, nominal_end - look_back) + best + 1
        if snapped_end > start:
            return full_text[start:snapped_end], snapped_end

    return full_text[start:nominal_end], nominal_end


# ═══════════════════════════════════════════════════════════════════════════════
# GENERATION-TIME HELPER
# ═══════════════════════════════════════════════════════════════════════════════


def get_generation_content(chunk_payload: dict) -> str:
    """
    Return the best available text for LLM generation context.

    Priority:
      1. parent_content (wide window — Sprint 3A)
      2. content (child chunk — legacy / fallback)

    This function is called in retrieve_and_generate when building
    the context string passed to the LLM.
    """
    parent = chunk_payload.get("parent_content", "").strip()
    if parent:
        return parent
    return chunk_payload.get("content", "").strip()

