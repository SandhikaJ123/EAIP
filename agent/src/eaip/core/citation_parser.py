"""
Sentence-Level Citation Parser  (Sprint 4A)

Parses inline [Source N] markers from LLM-generated answers and produces a
structured citation map linking each marker to its source document.

Why this matters:
  Current state:  "Overtime is paid at 1.5x the base rate. [Source 1]"
  After 4A:       same answer text + a citation_map that the API returns,
                  letting the frontend render clickable, section-level references.

How it works:
  1. The generation prompt (Sprint 4A) instructs the LLM to add [Source N]
     immediately after the sentence that draws from Source N.
  2. parse_citations() scans the answer for those markers, maps each to the
     corresponding SourceReference, and records the preceding sentence text
     as the "sentence" field in CitationRef.
  3. The API layer calls parse_citations(answer, sources) and includes the
     citation list in the response JSON.

Marker format: [Source N]  (1-indexed, matching the context labels)
  e.g.  "[Source 1: HR Policy]" in the context prompt → "[Source 1]" in the answer

Robustness:
  - Markers with N > len(sources) are skipped (LLM hallucinated a non-existent source).
  - Duplicate markers are deduped but the sentence field reflects each occurrence.
  - If no markers are found the answer is returned unchanged with an empty list.
  - strip_markers() lets callers produce a clean answer for contexts where
    inline numbers are distracting (e.g., voice output).
"""

import re
from dataclasses import dataclass, field
from typing import Optional

import structlog

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# DATA MODEL
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class CitationRef:
    """
    A single sentence-level citation linking answer text to a source document.

    Included in the API response so the frontend can render:
      "Overtime is paid at 1.5x [↑ HR Policy §4.2]"

    Fields:
        marker        — the numeric N from [Source N], 1-indexed
        doc_id        — source document UUID
        doc_name      — document title for display
        section       — section within the document (may be empty)
        confidence    — rerank confidence for this source chunk
        sentence      — the sentence(s) in the answer that reference this source
                        (≤ 200 chars, trailing-truncated with "…")
    """
    marker: int
    doc_id: str
    doc_name: str
    section: str
    confidence: float
    sentence: str = ""

    def to_dict(self) -> dict:
        return {
            "marker": self.marker,
            "doc_id": self.doc_id,
            "doc_name": self.doc_name,
            "section": self.section,
            "confidence": self.confidence,
            "sentence": self.sentence,
        }


# ═══════════════════════════════════════════════════════════════════════════════
# REGEX PATTERNS
# ═══════════════════════════════════════════════════════════════════════════════

# Matches [Source N] or [Source N: ...] — captures N
_MARKER_PATTERN = re.compile(r"\[Source\s+(\d+)(?:[^\]]*?)?\]", re.IGNORECASE)

# Matches bare [N] markers (LLM sometimes shortens to this)
_BARE_MARKER_PATTERN = re.compile(r"\[(\d+)\]")

# Sentence-end lookbehind for splitting
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


# ═══════════════════════════════════════════════════════════════════════════════
# INTERNAL HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def _extract_preceding_sentence(text: str, marker_start: int, max_chars: int = 200) -> str:
    """
    Find the sentence that immediately precedes the marker at marker_start.

    Walk backward from the marker to find the nearest sentence start (after
    a '.', '!', '?', or start of text).  Returns up to max_chars chars.
    """
    # Look backward from the marker
    window = text[:marker_start].rstrip()

    # Find the last sentence boundary before the marker
    for sep in (".", "!", "?", "\n"):
        idx = window.rfind(sep)
        if idx >= 0:
            sentence = window[idx + 1:].strip()
            break
    else:
        sentence = window.strip()  # no separator found — use everything before

    # Truncate
    if len(sentence) > max_chars:
        sentence = sentence[:max_chars].rstrip() + "…"

    return sentence


def _find_all_markers(text: str) -> list[tuple[int, int, int]]:
    """
    Find all citation markers in text.

    Returns list of (marker_int, match_start, match_end) tuples in document order.
    Handles both [Source N] and bare [N] patterns; [Source N] takes priority.
    """
    found: list[tuple[int, int, int]] = []
    covered: set[int] = set()  # positions already matched by [Source N]

    # Pass 1: [Source N] or [Source N: title]
    for m in _MARKER_PATTERN.finditer(text):
        try:
            n = int(m.group(1))
        except ValueError:
            continue
        found.append((n, m.start(), m.end()))
        for pos in range(m.start(), m.end()):
            covered.add(pos)

    # Pass 2: bare [N] — only accept if not already covered
    for m in _BARE_MARKER_PATTERN.finditer(text):
        if any(pos in covered for pos in range(m.start(), m.end())):
            continue
        try:
            n = int(m.group(1))
        except ValueError:
            continue
        found.append((n, m.start(), m.end()))

    # Sort by position in text
    found.sort(key=lambda t: t[1])
    return found


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ═══════════════════════════════════════════════════════════════════════════════


def parse_citations(
    answer_text: str,
    source_refs: list,  # list[SourceReference]
) -> tuple[str, list[CitationRef]]:
    """
    Parse inline [Source N] markers from the LLM answer and build a citation map.

    Args:
        answer_text:  Raw answer string produced by the LLM (may contain markers).
        source_refs:  SourceReference objects (1-indexed: marker 1 → source_refs[0]).

    Returns:
        (answer_text, citations)
        - answer_text is returned unchanged (markers kept for frontend rendering).
        - citations is a list of CitationRef in order of first appearance.
          Empty list if no markers found or sources list is empty.
    """
    if not source_refs or not answer_text:
        return answer_text, []

    markers = _find_all_markers(answer_text)

    if not markers:
        logger.debug("citation_parse_no_markers", answer_preview=answer_text[:60])
        return answer_text, []

    citations: list[CitationRef] = []
    seen_markers: set[int] = set()  # deduplicate by marker number

    for marker_n, match_start, match_end in markers:
        # Validate: marker must map to a real source (1-indexed)
        if marker_n < 1 or marker_n > len(source_refs):
            logger.debug(
                "citation_marker_out_of_range",
                marker=marker_n,
                n_sources=len(source_refs),
            )
            continue

        src = source_refs[marker_n - 1]

        # Extract the preceding sentence for display
        sentence = _extract_preceding_sentence(answer_text, match_start)

        if marker_n in seen_markers:
            # Update the existing citation's sentence if it has more content
            for cit in citations:
                if cit.marker == marker_n and sentence and not cit.sentence:
                    cit.sentence = sentence
            continue

        seen_markers.add(marker_n)

        citations.append(CitationRef(
            marker=marker_n,
            doc_id=getattr(src, "doc_id", ""),
            doc_name=getattr(src, "doc_name", ""),
            section=getattr(src, "section", "") or "",
            confidence=getattr(src, "confidence", 0.0),
            sentence=sentence,
        ))

    logger.info(
        "citations_parsed",
        n_markers_found=len(markers),
        n_unique_citations=len(citations),
        answer_preview=answer_text[:60],
    )

    return answer_text, citations


def strip_markers(text: str) -> str:
    """
    Remove all [Source N], [Source N: title], and bare [N] markers from text.

    Use for voice output, plain-text export, or any context where inline
    citation numbers would be confusing.
    """
    # Remove [Source N] and [Source N: title] patterns
    cleaned = _MARKER_PATTERN.sub("", text)
    # Remove bare [N] (only digits 1-99 to avoid stripping other bracket content)
    cleaned = re.sub(r"\[(\d{1,2})\]", "", cleaned)
    # Collapse double spaces left by removal
    cleaned = re.sub(r"  +", " ", cleaned)
    # Collapse double newlines
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def citations_to_dict_list(citations: list[CitationRef]) -> list[dict]:
    """Serialise citations to a list of plain dicts (for JSON responses)."""
    return [c.to_dict() for c in citations]

