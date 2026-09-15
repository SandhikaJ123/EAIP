"""
EAIP Chunk Cleaner

Implements AGENT.md §17 layer 10: Adaptive top-K + chunk stripping.

Strips boilerplate content from document chunks:
- Headers/footers
- Page numbers
- Disclaimers
- Legal notices
- Copyright notices
- Repetitive formatting

This reduces token consumption by ~35%.
"""

import re
from typing import NamedTuple

import structlog

logger = structlog.get_logger()


class CleanResult(NamedTuple):
    """Result of chunk cleaning."""
    
    text: str
    original_length: int
    cleaned_length: int
    reduction_percent: float
    patterns_removed: list[str]


# ═══════════════════════════════════════════════════════════════════════════════
# BOILERPLATE PATTERNS
# ═══════════════════════════════════════════════════════════════════════════════

# Page number patterns
PAGE_NUMBER_PATTERNS = [
    r"^\s*Page\s+\d+\s*(?:of\s+\d+)?\s*$",
    r"^\s*\d+\s*$",  # Standalone numbers (likely page numbers)
    r"^\s*-\s*\d+\s*-\s*$",  # - 5 - style
    r"^\s*\[\s*\d+\s*\]\s*$",  # [5] style
]

# Header/footer patterns
HEADER_FOOTER_PATTERNS = [
    r"^(?:CONFIDENTIAL|INTERNAL USE ONLY|DO NOT DISTRIBUTE)\s*$",
    r"^\s*(?:Draft|Version\s*[\d.]+|Rev\.\s*\d+)\s*$",
    r"^\s*(?:All Rights Reserved|Copyright\s*©?\s*\d{4})\s*$",
    r"^\s*(?:Prepared by|Authored by|Created by)[:\s]+.*$",
    r"^\s*(?:Date|Last Updated)[:\s]+\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}\s*$",
]

# Disclaimer patterns
DISCLAIMER_PATTERNS = [
    r"(?i)this\s+document\s+is\s+(?:confidential|proprietary)",
    r"(?i)for\s+internal\s+use\s+only",
    r"(?i)do\s+not\s+copy\s+or\s+distribute",
    r"(?i)unauthorized\s+(?:use|distribution|copying)\s+(?:is\s+)?prohibited",
    r"(?i)^disclaimer[:\s]*.*$",
]

# Legal notice patterns
LEGAL_PATTERNS = [
    r"(?i)©\s*\d{4}\s*[-–]\s*\d{4}.*?(?:inc|corp|ltd|llc|company)\.?",
    r"(?i)all\s+rights\s+reserved\.?",
    r"(?i)registered\s+trademark",
    r"(?i)terms\s+and\s+conditions\s+apply",
]

# Repetitive formatting
FORMATTING_PATTERNS = [
    r"^\s*[-=_]{3,}\s*$",  # Horizontal lines
    r"^\s*\*{3,}\s*$",  # Asterisk lines
    r"^\s*#{3,}\s*$",  # Hash lines (not markdown headers)
    r"^\s*\+[-+]+\+\s*$",  # Table borders
]

# Compiled patterns for efficiency
_PATTERNS: list[tuple[re.Pattern, str]] = []


def _compile_patterns() -> None:
    """Compile all patterns once."""
    global _PATTERNS
    if _PATTERNS:
        return
    
    pattern_groups = [
        (PAGE_NUMBER_PATTERNS, "page_number"),
        (HEADER_FOOTER_PATTERNS, "header_footer"),
        (DISCLAIMER_PATTERNS, "disclaimer"),
        (LEGAL_PATTERNS, "legal"),
        (FORMATTING_PATTERNS, "formatting"),
    ]
    
    for patterns, category in pattern_groups:
        for pattern in patterns:
            try:
                _PATTERNS.append((re.compile(pattern, re.MULTILINE | re.IGNORECASE), category))
            except re.error as e:
                logger.warning("pattern_compile_error", pattern=pattern, error=str(e))


# ═══════════════════════════════════════════════════════════════════════════════
# CLEANING FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════


def clean_chunk(text: str, aggressive: bool = False) -> CleanResult:
    """
    Clean a document chunk by removing boilerplate.
    
    Args:
        text: Raw chunk text
        aggressive: If True, apply more aggressive cleaning
    
    Returns:
        CleanResult with cleaned text and statistics
    """
    _compile_patterns()
    
    original_length = len(text)
    patterns_removed = []
    
    if original_length == 0:
        return CleanResult(
            text="",
            original_length=0,
            cleaned_length=0,
            reduction_percent=0.0,
            patterns_removed=[],
        )
    
    cleaned = text
    
    # Apply line-by-line cleaning
    lines = cleaned.split("\n")
    clean_lines = []
    
    for line in lines:
        should_remove = False
        
        for pattern, category in _PATTERNS:
            if pattern.search(line):
                should_remove = True
                if category not in patterns_removed:
                    patterns_removed.append(category)
                break
        
        if not should_remove:
            clean_lines.append(line)
    
    cleaned = "\n".join(clean_lines)
    
    # Remove excessive whitespace
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)  # Max 2 newlines
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)  # Max 1 space
    cleaned = cleaned.strip()
    
    # Aggressive cleaning (optional)
    if aggressive:
        # Remove very short lines (likely headers/labels)
        lines = cleaned.split("\n")
        cleaned = "\n".join(line for line in lines if len(line.strip()) > 10 or not line.strip())
        cleaned = cleaned.strip()
    
    cleaned_length = len(cleaned)
    reduction = ((original_length - cleaned_length) / original_length * 100) if original_length > 0 else 0
    
    return CleanResult(
        text=cleaned,
        original_length=original_length,
        cleaned_length=cleaned_length,
        reduction_percent=round(reduction, 2),
        patterns_removed=patterns_removed,
    )


def clean_chunks(chunks: list[str], log_stats: bool = True) -> list[CleanResult]:
    """
    Clean multiple chunks and optionally log statistics.
    
    Args:
        chunks: List of raw chunk texts
        log_stats: If True, log aggregate cleaning statistics
    
    Returns:
        List of CleanResult objects
    """
    results = [clean_chunk(chunk) for chunk in chunks]
    
    if log_stats and results:
        total_original = sum(r.original_length for r in results)
        total_cleaned = sum(r.cleaned_length for r in results)
        
        if total_original > 0:
            overall_reduction = (total_original - total_cleaned) / total_original * 100
            
            all_patterns = set()
            for r in results:
                all_patterns.update(r.patterns_removed)
            
            logger.info(
                "chunks_cleaned",
                chunk_count=len(results),
                original_bytes=total_original,
                cleaned_bytes=total_cleaned,
                reduction_percent=round(overall_reduction, 2),
                patterns_found=list(all_patterns),
            )
    
    return results


def strip_boilerplate(text: str) -> str:
    """
    Simple interface to strip boilerplate from text.
    
    Returns cleaned text only (no statistics).
    """
    result = clean_chunk(text)
    return result.text


# ═══════════════════════════════════════════════════════════════════════════════
# SPECIALIZED CLEANERS
# ═══════════════════════════════════════════════════════════════════════════════


def clean_pdf_artifacts(text: str) -> str:
    """
    Remove PDF-specific artifacts.
    
    - Form field placeholders
    - OCR artifacts
    - Encoding issues
    """
    # Form field placeholders
    text = re.sub(r"\[?\s*(?:Enter|Type|Insert)\s+.*?\s*here\s*\]?", "", text, flags=re.IGNORECASE)
    
    # OCR artifacts (random character sequences)
    text = re.sub(r"[^\x00-\x7F]{3,}", "", text)  # Remove non-ASCII sequences
    
    # Bullet point normalization
    text = re.sub(r"^[\u2022\u2023\u25E6\u2043\u2219]\s*", "• ", text, flags=re.MULTILINE)
    
    return text


def clean_html_artifacts(text: str) -> str:
    """
    Remove HTML/web artifacts from extracted text.
    """
    # Script/style content that may have leaked
    text = re.sub(r"<script[^>]*>.*?</script>", "", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL | re.IGNORECASE)
    
    # Navigation elements
    text = re.sub(r"(?i)(?:home|about|contact|login|sign\s+up)\s*\|", "", text)
    
    # Cookie notices
    text = re.sub(r"(?i)this\s+(?:site|website)\s+uses\s+cookies.*?(?:accept|agree|ok)", "", text)
    
    return text


def clean_for_embedding(text: str) -> str:
    """
    Clean text specifically for embedding generation.
    
    More aggressive cleaning to ensure semantic content only.
    """
    # First pass: standard cleaning
    result = clean_chunk(text, aggressive=True)
    text = result.text
    
    # Remove URLs
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"www\.\S+", "", text)
    
    # Remove email addresses
    text = re.sub(r"\S+@\S+\.\S+", "", text)
    
    # Remove file paths
    text = re.sub(r"[A-Za-z]:\\[^\s]+", "", text)
    text = re.sub(r"/(?:home|usr|var|etc)/[^\s]+", "", text)
    
    # Normalize whitespace
    text = " ".join(text.split())
    
    return text

