"""
Parent-Child Chunk Retrieval

Implements a two-level chunking strategy:
- Child chunks: Small (300-500 tokens) for precise retrieval
- Parent chunks: Larger (1500-2000 tokens) for context

When a child chunk is retrieved, its parent is fetched to provide
complete context to the LLM while maintaining retrieval precision.
"""

import structlog
from typing import Optional
from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue, MatchAny

from ..config import get_settings

logger = structlog.get_logger()


async def retrieve_with_parent_context(
    child_chunks: list[dict],
    expand_to_parent: bool = True,
) -> list[dict]:
    """
    Expand child chunks to include parent context.
    
    Args:
        child_chunks: Retrieved child chunks with parent_id field
        expand_to_parent: Whether to fetch parent chunks
    
    Returns:
        List of chunks with parent context merged
    """
    if not expand_to_parent or not child_chunks:
        return child_chunks
    
    settings = get_settings()
    
    try:
        client = QdrantClient(url=settings.qdrant_url)
        
        # Collect unique parent IDs
        parent_ids = set()
        for chunk in child_chunks:
            parent_id = chunk.get("parent_id")
            if parent_id:
                parent_ids.add(parent_id)
        
        if not parent_ids:
            # No parent references, return as-is
            return child_chunks
        
        # Fetch parent chunks from Qdrant
        parent_chunks = {}
        for parent_id in parent_ids:
            try:
                result = client.retrieve(
                    collection_name=settings.qdrant_collection_name,
                    ids=[parent_id],
                )
                if result:
                    payload = result[0].payload or {}
                    parent_chunks[parent_id] = payload.get("text", "")
            except Exception as e:
                logger.debug("parent_fetch_failed", parent_id=parent_id, error=str(e))
        
        # Merge parent context into children
        expanded_chunks = []
        seen_parents = set()
        
        for chunk in child_chunks:
            parent_id = chunk.get("parent_id")
            
            if parent_id and parent_id in parent_chunks:
                # Use parent text, but keep child's metadata and score
                if parent_id not in seen_parents:
                    expanded = chunk.copy()
                    expanded["text"] = parent_chunks[parent_id]
                    expanded["is_parent"] = True
                    expanded["child_text"] = chunk.get("text", "")
                    expanded_chunks.append(expanded)
                    seen_parents.add(parent_id)
            else:
                # No parent, keep child as-is
                expanded_chunks.append(chunk)
        
        logger.info(
            "parent_context_expanded",
            original_chunks=len(child_chunks),
            expanded_chunks=len(expanded_chunks),
            parents_used=len(seen_parents),
        )
        
        return expanded_chunks
        
    except Exception as e:
        logger.warning("parent_retrieval_failed", error=str(e))
        return child_chunks


async def retrieve_siblings(
    chunk: dict,
    before: int = 1,
    after: int = 1,
) -> list[dict]:
    """
    Retrieve sibling chunks (adjacent in the same document).
    
    Useful for getting surrounding context without full parent.
    
    Args:
        chunk: The target chunk
        before: Number of chunks before
        after: Number of chunks after
    
    Returns:
        List of sibling chunks in order
    """
    settings = get_settings()
    
    doc_id = chunk.get("doc_id")
    chunk_index = chunk.get("chunk_index", 0)
    
    if not doc_id:
        return [chunk]
    
    try:
        client = QdrantClient(url=settings.qdrant_url)
        
        # Get chunks from same document with adjacent indices
        indices_needed = list(range(
            max(0, chunk_index - before),
            chunk_index + after + 1
        ))
        
        siblings = [chunk]  # Start with current chunk
        
        for idx in indices_needed:
            if idx == chunk_index:
                continue  # Skip current chunk
            
            # Search for sibling by doc_id and chunk_index
            results = client.scroll(
                collection_name=settings.qdrant_collection_name,
                scroll_filter=Filter(
                    must=[
                        FieldCondition(key="doc_id", match=MatchValue(value=doc_id)),
                        FieldCondition(key="chunk_index", match=MatchValue(value=idx)),
                    ]
                ),
                limit=1,
            )
            
            if results and results[0]:
                point = results[0][0]
                payload = point.payload or {}
                siblings.append({
                    "id": str(point.id),
                    "text": payload.get("text", ""),
                    "doc_id": doc_id,
                    "chunk_index": idx,
                    "doc_name": payload.get("doc_name") or payload.get("title", "Unknown"),
                    "section": payload.get("section"),
                    "is_sibling": True,
                })
        
        # Sort by chunk_index
        siblings.sort(key=lambda x: x.get("chunk_index", 0))
        
        return siblings
        
    except Exception as e:
        logger.warning("sibling_retrieval_failed", error=str(e))
        return [chunk]


def merge_overlapping_chunks(chunks: list[dict]) -> list[dict]:
    """
    Merge chunks that overlap significantly.
    
    Prevents redundant context when multiple child chunks
    come from the same parent.
    """
    if len(chunks) <= 1:
        return chunks
    
    # Group by document
    by_doc = {}
    for chunk in chunks:
        doc_id = chunk.get("doc_id", "unknown")
        if doc_id not in by_doc:
            by_doc[doc_id] = []
        by_doc[doc_id].append(chunk)
    
    merged = []
    
    for doc_id, doc_chunks in by_doc.items():
        if len(doc_chunks) == 1:
            merged.extend(doc_chunks)
            continue
        
        # Sort by chunk_index or position
        doc_chunks.sort(key=lambda x: x.get("chunk_index", 0))
        
        # Merge adjacent chunks
        current = doc_chunks[0]
        for next_chunk in doc_chunks[1:]:
            current_end = current.get("chunk_index", 0) + 1
            next_start = next_chunk.get("chunk_index", 0)
            
            # If adjacent or overlapping, merge
            if next_start <= current_end:
                # Merge texts
                current_text = current.get("text", "")
                next_text = next_chunk.get("text", "")
                
                # Simple merge - could be smarter about overlap
                if next_text not in current_text:
                    current["text"] = current_text + "\n\n" + next_text
                
                # Keep better score
                current["vector_score"] = max(
                    current.get("vector_score", 0),
                    next_chunk.get("vector_score", 0)
                )
            else:
                merged.append(current)
                current = next_chunk
        
        merged.append(current)
    
    logger.debug(
        "chunks_merged",
        original=len(chunks),
        merged=len(merged),
    )
    
    return merged


def build_hierarchical_context(
    chunks: list[dict],
    max_tokens: int = 4000,
) -> str:
    """
    Build context string with hierarchical structure.
    
    Formats chunks showing document -> section -> content hierarchy.
    """
    # Group by document and section
    hierarchy = {}
    
    for chunk in chunks:
        doc_name = chunk.get("doc_name", "Unknown Document")
        section = chunk.get("section", "General")
        text = chunk.get("text", "")
        score = chunk.get("rerank_score", chunk.get("vector_score", 0))
        
        if doc_name not in hierarchy:
            hierarchy[doc_name] = {}
        if section not in hierarchy[doc_name]:
            hierarchy[doc_name][section] = []
        
        hierarchy[doc_name][section].append({
            "text": text,
            "score": score,
        })
    
    # Build formatted context
    parts = []
    char_count = 0
    char_limit = max_tokens * 4  # Approximate
    
    source_num = 1
    for doc_name, sections in hierarchy.items():
        doc_header = f"## Document: {doc_name}\n"
        parts.append(doc_header)
        char_count += len(doc_header)
        
        for section, contents in sections.items():
            if char_count >= char_limit:
                break
            
            if section != "General":
                section_header = f"### {section}\n"
                parts.append(section_header)
                char_count += len(section_header)
            
            for content in contents:
                if char_count >= char_limit:
                    break
                
                text = content["text"]
                if char_count + len(text) > char_limit:
                    text = text[:char_limit - char_count - 50] + "..."
                
                formatted = f"[Source {source_num}]\n{text}\n\n"
                parts.append(formatted)
                char_count += len(formatted)
                source_num += 1
    
    return "".join(parts)
