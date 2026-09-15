"""
EAIP Semantic Deduplication — Phase 16

Removes semantically similar/duplicate results from retrieval.
Improves answer diversity and reduces redundancy.
"""

from typing import Optional
import numpy as np
import structlog

logger = structlog.get_logger()


async def deduplicate_results(
    results: list[dict],
    threshold: float = 0.85,
    use_embeddings: bool = True,
) -> list[dict]:
    """
    Remove semantically similar results.
    
    Args:
        results: List of result dicts with 'text' and optionally 'embedding'
        threshold: Similarity threshold for deduplication (0-1)
        use_embeddings: Whether to use embeddings for similarity
        
    Returns:
        Deduplicated results list
    """
    if len(results) <= 1:
        return results
    
    if use_embeddings and all("embedding" in r for r in results):
        return await _dedupe_by_embedding(results, threshold)
    else:
        return _dedupe_by_text(results, threshold)


async def _dedupe_by_embedding(results: list[dict], threshold: float) -> list[dict]:
    """Deduplicate using embedding similarity."""
    deduped = []
    
    for result in results:
        is_duplicate = False
        result_emb = np.array(result["embedding"])
        
        for kept in deduped:
            kept_emb = np.array(kept["embedding"])
            similarity = _cosine_similarity(result_emb, kept_emb)
            
            if similarity >= threshold:
                is_duplicate = True
                # Keep the one with higher score
                if result.get("score", 0) > kept.get("score", 0):
                    deduped.remove(kept)
                    deduped.append(result)
                break
        
        if not is_duplicate:
            deduped.append(result)
    
    return deduped


def _dedupe_by_text(results: list[dict], threshold: float) -> list[dict]:
    """Deduplicate using text similarity."""
    from difflib import SequenceMatcher
    
    deduped = []
    
    for result in results:
        is_duplicate = False
        result_text = result.get("text", "").lower()[:500]
        
        for kept in deduped:
            kept_text = kept.get("text", "").lower()[:500]
            similarity = SequenceMatcher(None, result_text, kept_text).ratio()
            
            if similarity >= threshold:
                is_duplicate = True
                # Keep the one with higher score
                if result.get("score", 0) > kept.get("score", 0):
                    deduped.remove(kept)
                    deduped.append(result)
                break
        
        if not is_duplicate:
            deduped.append(result)
    
    return deduped


def _cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Calculate cosine similarity between two vectors."""
    dot = np.dot(a, b)
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    
    if norm_a == 0 or norm_b == 0:
        return 0.0
    
    return float(dot / (norm_a * norm_b))


def cluster_similar_results(
    results: list[dict],
    num_clusters: int = 3,
) -> list[list[dict]]:
    """
    Cluster similar results together.
    
    Useful for showing grouped results from different documents
    that talk about the same topic.
    """
    if len(results) <= num_clusters:
        return [[r] for r in results]
    
    # Simple clustering by document
    clusters = {}
    for result in results:
        doc_id = result.get("doc_id", "unknown")
        if doc_id not in clusters:
            clusters[doc_id] = []
        clusters[doc_id].append(result)
    
    return list(clusters.values())


def merge_overlapping_chunks(chunks: list[dict], overlap_threshold: float = 0.5) -> list[dict]:
    """
    Merge chunks that have significant text overlap.
    
    Useful when chunks from the same document cover overlapping content.
    """
    if len(chunks) <= 1:
        return chunks
    
    merged = []
    used = set()
    
    for i, chunk in enumerate(chunks):
        if i in used:
            continue
        
        chunk_text = chunk.get("text", "")
        combined_text = chunk_text
        combined_chunk = chunk.copy()
        
        for j, other in enumerate(chunks[i+1:], i+1):
            if j in used:
                continue
            
            other_text = other.get("text", "")
            
            # Check overlap
            overlap = _calculate_overlap(chunk_text, other_text)
            if overlap >= overlap_threshold:
                # Merge chunks
                combined_text = _merge_texts(combined_text, other_text)
                combined_chunk["text"] = combined_text
                combined_chunk["merged_from"] = combined_chunk.get("merged_from", [chunk.get("chunk_idx")]) + [other.get("chunk_idx")]
                used.add(j)
        
        merged.append(combined_chunk)
        used.add(i)
    
    return merged


def _calculate_overlap(text1: str, text2: str) -> float:
    """Calculate word overlap between two texts."""
    words1 = set(text1.lower().split())
    words2 = set(text2.lower().split())
    
    intersection = len(words1 & words2)
    union = len(words1 | words2)
    
    return intersection / max(union, 1)


def _merge_texts(text1: str, text2: str) -> str:
    """Merge two texts, removing duplicate parts."""
    # Simple merge: combine unique sentences
    sentences1 = set(text1.split('. '))
    sentences2 = set(text2.split('. '))
    
    all_sentences = sentences1 | sentences2
    return '. '.join(sorted(all_sentences, key=lambda s: text1.find(s) if s in text1 else len(text1)))
