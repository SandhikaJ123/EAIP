"""
EAIP Smart Chunking — Phase 11

Intelligent document chunking that preserves semantic boundaries.
Better chunks = better retrieval = better answers.
"""

from enum import Enum
from typing import Optional
import re
import structlog

logger = structlog.get_logger()


class ChunkingStrategy(str, Enum):
    """Chunking strategies."""
    FIXED = "fixed"          # Fixed size chunks
    SEMANTIC = "semantic"    # Paragraph/section based
    SENTENCE = "sentence"    # Sentence-level
    HIERARCHICAL = "hierarchical"  # Parent-child chunks


def smart_chunk_document(
    text: str,
    strategy: ChunkingStrategy = ChunkingStrategy.SEMANTIC,
    chunk_size: int = 1000,
    chunk_overlap: int = 200,
    min_chunk_size: int = 100,
) -> list[dict]:
    """
    Intelligently chunk document based on strategy.
    
    Args:
        text: Document text
        strategy: Chunking strategy to use
        chunk_size: Target chunk size in characters
        chunk_overlap: Overlap between chunks
        min_chunk_size: Minimum chunk size
        
    Returns:
        List of chunk dictionaries
    """
    if not text.strip():
        return []
    
    if strategy == ChunkingStrategy.SEMANTIC:
        return _chunk_semantic(text, chunk_size, chunk_overlap, min_chunk_size)
    elif strategy == ChunkingStrategy.SENTENCE:
        return _chunk_by_sentence(text, chunk_size, chunk_overlap)
    elif strategy == ChunkingStrategy.HIERARCHICAL:
        return _chunk_hierarchical(text, chunk_size)
    else:  # FIXED
        return _chunk_fixed(text, chunk_size, chunk_overlap)


def _chunk_fixed(text: str, chunk_size: int, overlap: int) -> list[dict]:
    """Fixed-size chunking with overlap."""
    chunks = []
    start = 0
    idx = 0
    
    while start < len(text):
        end = min(start + chunk_size, len(text))
        chunk_text = text[start:end].strip()
        
        if chunk_text:
            chunks.append({
                "text": chunk_text,
                "chunk_idx": idx,
                "start_char": start,
                "end_char": end,
                "strategy": "fixed",
            })
            idx += 1
        
        start = end - overlap
        if start >= len(text) - overlap:
            break
    
    return chunks


def _chunk_semantic(text: str, chunk_size: int, overlap: int, min_size: int) -> list[dict]:
    """
    Semantic chunking based on paragraphs and sections.
    
    Preserves paragraph boundaries and tries to keep related content together.
    """
    # Split by paragraphs (double newlines)
    paragraphs = re.split(r'\n\s*\n', text)
    
    chunks = []
    current_chunk = ""
    current_start = 0
    idx = 0
    char_pos = 0
    
    for para in paragraphs:
        para = para.strip()
        if not para:
            char_pos += 2  # Account for paragraph separator
            continue
        
        # If adding this paragraph exceeds chunk size, save current and start new
        if current_chunk and len(current_chunk) + len(para) > chunk_size:
            if len(current_chunk) >= min_size:
                chunks.append({
                    "text": current_chunk.strip(),
                    "chunk_idx": idx,
                    "start_char": current_start,
                    "end_char": char_pos,
                    "strategy": "semantic",
                })
                idx += 1
            
            # Start new chunk with overlap
            if overlap > 0 and current_chunk:
                overlap_text = current_chunk[-overlap:] if len(current_chunk) > overlap else current_chunk
                current_chunk = overlap_text + "\n\n" + para
            else:
                current_chunk = para
            current_start = char_pos
        else:
            if current_chunk:
                current_chunk += "\n\n" + para
            else:
                current_chunk = para
                current_start = char_pos
        
        char_pos += len(para) + 2  # +2 for paragraph separator
    
    # Don't forget the last chunk
    if current_chunk and len(current_chunk.strip()) >= min_size:
        chunks.append({
            "text": current_chunk.strip(),
            "chunk_idx": idx,
            "start_char": current_start,
            "end_char": char_pos,
            "strategy": "semantic",
        })
    
    return chunks


def _chunk_by_sentence(text: str, chunk_size: int, overlap: int) -> list[dict]:
    """Sentence-level chunking."""
    # Simple sentence splitting
    sentences = re.split(r'(?<=[.!?])\s+', text)
    
    chunks = []
    current_chunk = ""
    idx = 0
    
    for sentence in sentences:
        if len(current_chunk) + len(sentence) > chunk_size and current_chunk:
            chunks.append({
                "text": current_chunk.strip(),
                "chunk_idx": idx,
                "strategy": "sentence",
            })
            idx += 1
            # Overlap: keep last sentence
            last_sentences = current_chunk.split('. ')[-2:]
            current_chunk = '. '.join(last_sentences) + " " + sentence
        else:
            current_chunk += " " + sentence if current_chunk else sentence
    
    if current_chunk.strip():
        chunks.append({
            "text": current_chunk.strip(),
            "chunk_idx": idx,
            "strategy": "sentence",
        })
    
    return chunks


def _chunk_hierarchical(text: str, chunk_size: int) -> list[dict]:
    """
    Hierarchical chunking with parent-child relationships.
    
    Creates summary chunks (parents) and detail chunks (children).
    """
    # First, create semantic chunks
    detail_chunks = _chunk_semantic(text, chunk_size // 2, 100, 50)
    
    # Group into parent chunks
    chunks = []
    parent_idx = 0
    
    for i in range(0, len(detail_chunks), 3):
        children = detail_chunks[i:i+3]
        
        # Parent chunk is summary of children
        parent_text = " ".join(c["text"][:200] + "..." for c in children)
        
        # Add parent
        chunks.append({
            "text": parent_text[:chunk_size],
            "chunk_idx": parent_idx,
            "strategy": "hierarchical",
            "is_parent": True,
            "child_ids": [c["chunk_idx"] for c in children],
        })
        
        # Add children with parent reference
        for child in children:
            child["parent_idx"] = parent_idx
            child["is_parent"] = False
            chunks.append(child)
        
        parent_idx += 1
    
    return chunks


def detect_best_strategy(text: str) -> ChunkingStrategy:
    """
    Auto-detect the best chunking strategy for a document.
    
    Based on:
    - Document structure (headers, paragraphs)
    - Content type (technical vs narrative)
    - Length
    """
    # Count structural elements
    paragraph_count = len(re.split(r'\n\s*\n', text))
    header_count = len(re.findall(r'^#+\s+.+$|^.+\n[=-]+$', text, re.MULTILINE))
    sentence_count = len(re.split(r'(?<=[.!?])\s+', text))
    
    # Short documents: sentence-level
    if len(text) < 2000:
        return ChunkingStrategy.SENTENCE
    
    # Well-structured documents: hierarchical
    if header_count >= 3 and paragraph_count >= 5:
        return ChunkingStrategy.HIERARCHICAL
    
    # Documents with clear paragraphs: semantic
    if paragraph_count >= 3:
        return ChunkingStrategy.SEMANTIC
    
    # Fallback to fixed
    return ChunkingStrategy.FIXED
