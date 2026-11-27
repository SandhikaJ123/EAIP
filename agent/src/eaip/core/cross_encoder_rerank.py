"""
Cross-Encoder Reranking Module

Provides options for reranking retrieved chunks:
1. Cohere Rerank API (default, best quality)
2. Local LLM-based reranking (cost-free, offline)
3. Hybrid: fast filter + Cohere for top candidates

Cross-encoders directly compare query-document pairs, giving more accurate
relevance scores than embedding similarity alone.
"""

import asyncio
import structlog
from typing import Optional

from .llm_client import call_haiku, call_llm, LLMMessage
from ..config import get_settings

logger = structlog.get_logger()


async def rerank_with_llm(
    query: str,
    chunks: list[dict],
    top_k: int = 5,
) -> list[dict]:
    """
    Rerank chunks using local LLM as a cross-encoder.
    
    Uses the LLM to score relevance of each chunk to the query.
    Slower than Cohere but free and offline.
    
    Args:
        query: User query
        chunks: List of chunks with 'text' field
        top_k: Number of top results to return
    
    Returns:
        Reranked chunks with 'rerank_score' field
    """
    if not chunks:
        return []
    
    # Score chunks in parallel batches
    batch_size = 10  # score up to 10 chunks at once (was 3, for local models)
    scored_chunks = []
    
    for i in range(0, len(chunks), batch_size):
        batch = chunks[i:i + batch_size]
        tasks = [_score_relevance(query, chunk) for chunk in batch]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        for chunk, result in zip(batch, results):
            if isinstance(result, Exception):
                chunk_copy = chunk.copy()
                chunk_copy["rerank_score"] = chunk.get("vector_score", 0.5)
                scored_chunks.append(chunk_copy)
            else:
                score, _ = result
                chunk_copy = chunk.copy()
                chunk_copy["rerank_score"] = score
                scored_chunks.append(chunk_copy)
    
    # Sort by rerank score
    scored_chunks.sort(key=lambda x: x.get("rerank_score", 0), reverse=True)
    
    logger.info(
        "llm_rerank_complete",
        query=query[:50],
        chunks_scored=len(chunks),
        top_score=scored_chunks[0].get("rerank_score") if scored_chunks else 0,
    )
    
    return scored_chunks[:top_k]


async def _score_relevance(query: str, chunk: dict) -> tuple[float, float]:
    """
    Score a single chunk's relevance to the query using LLM.
    
    Returns (score 0-1, cost in USD)
    """
    text = chunk.get("text", "")[:800]  # Limit context
    
    prompt = f"""Rate how well this document passage answers the question on a scale of 0-10.

Question: {query}

Passage: {text}

Output ONLY a single number 0-10:"""

    try:
        messages = [LLMMessage(role="user", content=prompt)]
        response, cost = await call_llm(
            messages,
            intent="rerank_scoring",
            max_tokens=10,
            temperature=0.0,
        )
        
        # Parse score
        score_text = response.strip()
        # Extract first number found
        import re
        match = re.search(r'(\d+(?:\.\d+)?)', score_text)
        if match:
            score = float(match.group(1)) / 10.0  # Normalize to 0-1
            score = max(0.0, min(1.0, score))
            return score, cost
        
        # Default if parsing fails
        return 0.5, cost
        
    except Exception as e:
        logger.debug("relevance_scoring_failed", error=str(e))
        return chunk.get("vector_score", 0.5), 0.0


async def rerank_hybrid(
    query: str,
    chunks: list[dict],
    top_k: int = 5,
    fast_filter_k: int = 15,
) -> list[dict]:
    """
    Two-stage reranking:
    1. Fast filter using vector scores + simple heuristics
    2. LLM rerank on top candidates
    
    Balances cost and quality.
    """
    if len(chunks) <= top_k:
        # When few chunks, use vector_score as rerank_score to avoid returning without scores
        for chunk in chunks:
            if "rerank_score" not in chunk:
                chunk["rerank_score"] = chunk.get("vector_score", 0.5)
        return chunks
    
    # Stage 1: Fast filter
    # Score based on vector score + keyword overlap
    scored = []
    query_words = set(query.lower().split())
    
    for chunk in chunks:
        text_words = set(chunk.get("text", "").lower().split())
        keyword_overlap = len(query_words & text_words) / max(len(query_words), 1)
        
        vector_score = chunk.get("vector_score", 0)
        combined_score = 0.7 * vector_score + 0.3 * keyword_overlap
        
        chunk_copy = chunk.copy()
        chunk_copy["fast_score"] = combined_score
        scored.append(chunk_copy)
    
    # Sort by fast score
    scored.sort(key=lambda x: x.get("fast_score", 0), reverse=True)
    
    # Stage 2: LLM rerank top candidates
    candidates = scored[:fast_filter_k]
    reranked = await rerank_with_llm(query, candidates, top_k=top_k)
    
    return reranked


async def rerank_with_cohere(
    query: str,
    chunks: list[dict],
    top_k: int = 5,
) -> list[dict]:
    """
    Rerank using Cohere's rerank API.
    
    Best quality but requires API key and has cost.
    """
    import httpx
    settings = get_settings()
    
    if not settings.cohere_api_key:
        logger.warning("cohere_api_key_not_set_using_llm_rerank")
        return await rerank_with_llm(query, chunks, top_k)
    
    url = "https://api.cohere.ai/v1/rerank"
    headers = {
        "Authorization": f"Bearer {settings.cohere_api_key}",
        "Content-Type": "application/json",
    }
    
    documents = [chunk.get("text", "")[:2000] for chunk in chunks]
    
    payload = {
        "query": query,
        "documents": documents,
        "model": settings.cohere_rerank_model,
        "top_n": top_k,
    }
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
        
        # Reorder chunks by rerank scores
        reranked = []
        for result in data.get("results", []):
            idx = result.get("index", 0)
            if idx < len(chunks):
                chunk = chunks[idx].copy()
                chunk["rerank_score"] = result.get("relevance_score", 0)
                reranked.append(chunk)
        
        logger.info(
            "cohere_rerank_complete",
            query=query[:50],
            top_score=reranked[0].get("rerank_score") if reranked else 0,
        )
        
        return reranked
        
    except Exception as e:
        logger.warning("cohere_rerank_failed", error=str(e))
        return await rerank_with_llm(query, chunks, top_k)


async def rerank_chunks(
    query: str,
    chunks: list[dict],
    top_k: int = 5,
    method: str = "auto",
) -> list[dict]:
    """
    Main reranking function with method selection.
    
    Args:
        query: User query
        chunks: Chunks to rerank
        top_k: Number of results
        method: "cohere", "llm", "hybrid", "vector", or "auto"
    
    Returns:
        Reranked chunks
    """
    if not chunks:
        return []
    
    settings = get_settings()
    
    # Auto-select method
    if method == "auto":
        if settings.cohere_api_key:
            method = "cohere"
        else:
            # Skip slow LLM reranking - use fast vector scores instead
            method = "vector"
            logger.info("rerank_using_vector_scores", reason="no_cohere_api_key")
    
    if method == "cohere":
        return await rerank_with_cohere(query, chunks, top_k)
    elif method == "hybrid":
        return await rerank_hybrid(query, chunks, top_k)
    elif method == "vector":
        # Fast path: just use vector scores, no LLM calls
        return _rerank_with_vector_scores(query, chunks, top_k)
    else:
        return await rerank_with_llm(query, chunks, top_k)


def _rerank_with_vector_scores(query: str, chunks: list[dict], top_k: int) -> list[dict]:
    """
    Fast reranking using only vector similarity scores.
    No LLM calls - very fast but less accurate than cross-encoder.
    """
    # Add keyword boost for better relevance
    query_words = set(query.lower().split())
    
    scored = []
    for chunk in chunks:
        chunk_copy = chunk.copy()
        vector_score = chunk.get("vector_score", 0.5)
        
        # Small keyword overlap boost
        text_words = set(chunk.get("text", "").lower().split()[:100])
        keyword_overlap = len(query_words & text_words) / max(len(query_words), 1)
        
        # Combined score: mostly vector, small keyword boost
        rerank_score = 0.85 * vector_score + 0.15 * keyword_overlap
        chunk_copy["rerank_score"] = rerank_score
        scored.append(chunk_copy)
    
    # Sort by rerank score
    scored.sort(key=lambda x: x.get("rerank_score", 0), reverse=True)
    
    logger.info(
        "vector_rerank_complete",
        query=query[:50],
        chunks_scored=len(chunks),
        top_score=scored[0].get("rerank_score") if scored else 0,
    )
    
    return scored[:top_k]


# Alias for Phase 4 API compatibility
async def rerank_with_cross_encoder(
    query: str,
    chunks: list[dict],
    top_k: int = 5,
) -> list[dict]:
    """
    Rerank chunks using cross-encoder approach (alias for rerank_chunks).
    
    Args:
        query: User query
        chunks: Chunks to rerank (must have 'text' field)
        top_k: Number of top results to return
        
    Returns:
        Reranked chunks with 'rerank_score' field
    """
    return await rerank_chunks(query, chunks, top_k, method="auto")
