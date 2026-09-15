"""
EAIP Hierarchical Retrieval — Phase 22

Implements parent-child chunk retrieval.
Allows retrieving summaries first, then details.
"""

from typing import Optional
import structlog

logger = structlog.get_logger()


async def hierarchical_search(
    query: str,
    top_k: int = 5,
    expand_children: bool = True,
) -> list[dict]:
    """
    Hierarchical search that retrieves at multiple levels.
    
    1. First retrieves parent/summary chunks
    2. Then expands to child/detail chunks for top results
    
    Args:
        query: Search query
        top_k: Number of results
        expand_children: Whether to expand parent chunks
        
    Returns:
        List of chunks with hierarchical context
    """
    from .hybrid_search import hybrid_search_with_fusion
    from .parent_child_retrieval import retrieve_siblings, build_hierarchical_context
    
    # Initial search
    results = await hybrid_search_with_fusion(query, top_k=top_k * 2)
    
    if not results:
        return []
    
    # Separate parents and children
    parents = [r for r in results if r.get("is_parent", False)]
    children = [r for r in results if not r.get("is_parent", False)]
    
    # If we have parents, expand them
    if parents and expand_children:
        expanded = []
        for parent in parents[:top_k]:
            child_ids = parent.get("child_ids", [])
            if child_ids:
                # Get child chunks
                child_chunks = await _get_chunks_by_ids(child_ids, parent.get("doc_id"))
                expanded.append({
                    **parent,
                    "children": child_chunks,
                    "has_children": True,
                })
            else:
                expanded.append(parent)
        return expanded[:top_k]
    
    # Otherwise return regular results with context
    enriched = []
    for result in results[:top_k]:
        context = await build_hierarchical_context(
            result.get("doc_id", ""),
            result.get("chunk_idx", 0),
        )
        enriched.append({
            **result,
            "context": context,
        })
    
    return enriched


async def _get_chunks_by_ids(chunk_ids: list[int], doc_id: str) -> list[dict]:
    """Retrieve specific chunks by their IDs."""
    from qdrant_client import QdrantClient
    from qdrant_client.models import Filter, FieldCondition, MatchValue, MatchAny
    from ..config import get_settings
    
    settings = get_settings()
    
    try:
        client = QdrantClient(host=settings.qdrant_host, port=settings.qdrant_port)
        
        results = client.scroll(
            collection_name="eaip_documents",
            scroll_filter=Filter(
                must=[
                    FieldCondition(key="doc_id", match=MatchValue(value=doc_id)),
                    FieldCondition(key="chunk_idx", match=MatchAny(any=chunk_ids)),
                ]
            ),
            limit=len(chunk_ids),
            with_payload=True,
        )
        
        chunks = []
        for point in results[0]:
            chunks.append({
                "text": point.payload.get("text", ""),
                "chunk_idx": point.payload.get("chunk_idx"),
                "doc_id": doc_id,
            })
        
        return chunks
        
    except Exception as e:
        logger.warning("chunk_retrieval_failed", error=str(e))
        return []


async def search_with_summary_expansion(
    query: str,
    top_k: int = 3,
) -> dict:
    """
    Search that returns summaries with expandable details.
    
    Good for UI that shows collapsed summaries first.
    """
    results = await hierarchical_search(query, top_k=top_k, expand_children=False)
    
    summary_results = []
    for result in results:
        summary = result.get("summary", result.get("text", "")[:200] + "...")
        
        summary_results.append({
            "id": result.get("chunk_idx"),
            "doc_id": result.get("doc_id"),
            "doc_name": result.get("doc_name", "Unknown"),
            "summary": summary,
            "score": result.get("score", 0),
            "has_details": True,
            "detail_chunk_id": result.get("chunk_idx"),
        })
    
    return {
        "summaries": summary_results,
        "total": len(summary_results),
        "expandable": True,
    }


async def get_chunk_details(doc_id: str, chunk_idx: int) -> dict:
    """
    Get full details for a specific chunk.
    
    Called when user expands a summary in the UI.
    """
    from .parent_child_retrieval import retrieve_siblings
    
    # Get the chunk and its siblings
    siblings = await retrieve_siblings(doc_id, chunk_idx, window=1)
    
    main_chunk = next((s for s in siblings if s.get("chunk_idx") == chunk_idx), None)
    
    if not main_chunk:
        return {"error": "Chunk not found"}
    
    return {
        "chunk": main_chunk,
        "context_before": [s for s in siblings if s.get("chunk_idx", 0) < chunk_idx],
        "context_after": [s for s in siblings if s.get("chunk_idx", 0) > chunk_idx],
    }
