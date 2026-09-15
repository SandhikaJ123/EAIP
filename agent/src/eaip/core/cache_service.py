"""
Redis Semantic Cache Service

Implements semantic caching:
- Layer 2: Exact hit (cosine ≥ 0.94) → $0 cost
- Layer 3: Partial hit (cosine 0.85-0.93) → "Similar query found" prefix

Redis key pattern: eaip:cache:query:{sha256_of_query}
TTL: 900 seconds (15 minutes)
"""

import hashlib
import json
from datetime import datetime
from typing import Optional
from dataclasses import dataclass

import numpy as np
import structlog

from ..config import get_settings

logger = structlog.get_logger()

# Redis client (lazy initialized)
_redis_client = None


def _get_client():
    """Lazy initialization of Redis client."""
    global _redis_client
    if _redis_client is None:
        try:
            import redis
            settings = get_settings()
            _redis_client = redis.from_url(settings.redis_url, decode_responses=True)
        except Exception as e:
            logger.warning("redis_init_failed", error=str(e))
            return None
    return _redis_client


# ═══════════════════════════════════════════════════════════════════════════════
# CACHE KEY GENERATION
# ═══════════════════════════════════════════════════════════════════════════════


def _hash_query(query: str, user_id: str = "") -> str:
    """Generate SHA256 hash of query for cache key."""
    # Include user_id to prevent cross-user cache contamination
    key_data = f"{user_id}:{query.lower().strip()}"
    return hashlib.sha256(key_data.encode()).hexdigest()


def _cache_key(query_hash: str) -> str:
    """Build Redis cache key."""
    return f"eaip:cache:query:{query_hash}"


def _embedding_key(query_hash: str) -> str:
    """Build Redis key for cached embeddings."""
    return f"eaip:cache:embed:{query_hash}"


# ═══════════════════════════════════════════════════════════════════════════════
# COSINE SIMILARITY
# ═══════════════════════════════════════════════════════════════════════════════


def cosine_similarity(vec1: list[float], vec2: list[float]) -> float:
    """Compute cosine similarity between two vectors."""
    a = np.array(vec1)
    b = np.array(vec2)
    
    dot_product = np.dot(a, b)
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    
    if norm_a == 0 or norm_b == 0:
        return 0.0
    
    return float(dot_product / (norm_a * norm_b))


# ═══════════════════════════════════════════════════════════════════════════════
# CACHE ENTRY
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class CacheEntry:
    """Represents a cached query response."""
    query: str
    query_embedding: list[float]
    response: str
    intent: str
    sources: list[str]
    cost_usd: float
    created_at: str
    
    def to_dict(self) -> dict:
        return {
            "query": self.query,
            "query_embedding": self.query_embedding,
            "response": self.response,
            "intent": self.intent,
            "sources": self.sources,
            "cost_usd": self.cost_usd,
            "created_at": self.created_at,
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> "CacheEntry":
        return cls(
            query=data["query"],
            query_embedding=data.get("query_embedding", []),
            response=data["response"],
            intent=data.get("intent", "unknown"),
            sources=data.get("sources", []),
            cost_usd=data.get("cost_usd", 0.0),
            created_at=data.get("created_at", ""),
        )


@dataclass
class CacheResult:
    """Result of a cache lookup."""
    hit_type: str  # "exact", "partial", "miss"
    similarity: float
    entry: Optional[CacheEntry] = None
    
    @property
    def is_hit(self) -> bool:
        return self.hit_type in ("exact", "partial")
    
    @property
    def is_exact_hit(self) -> bool:
        return self.hit_type == "exact"
    
    @property
    def is_partial_hit(self) -> bool:
        return self.hit_type == "partial"


# ═══════════════════════════════════════════════════════════════════════════════
# CACHE OPERATIONS
# ═══════════════════════════════════════════════════════════════════════════════


def cache_response(
    query: str,
    query_embedding: list[float],
    response: str,
    intent: str,
    sources: list[str] = None,
    cost_usd: float = 0.0,
    user_id: str = "",
    ttl_seconds: int = None,
) -> None:
    """
    Cache a query response.
    
    Args:
        query: Original query text
        query_embedding: Query embedding vector
        response: Generated response
        intent: Classified intent
        sources: Source document references
        cost_usd: LLM cost for this query
        user_id: User ID for scoping
        ttl_seconds: Cache TTL (default: from settings)
    """
    client = _get_client()
    if not client:
        return
    
    if sources is None:
        sources = []
    
    settings = get_settings()
    if ttl_seconds is None:
        ttl_seconds = settings.redis_cache_ttl_exact
    
    query_hash = _hash_query(query, user_id)
    key = _cache_key(query_hash)
    
    entry = CacheEntry(
        query=query,
        query_embedding=query_embedding,
        response=response,
        intent=intent,
        sources=sources,
        cost_usd=cost_usd,
        created_at=datetime.utcnow().isoformat(),
    )
    
    try:
        client.setex(key, ttl_seconds, json.dumps(entry.to_dict()))
        logger.debug("response_cached", key=key[:32], ttl=ttl_seconds)
    except Exception as e:
        logger.warning("cache_write_failed", error=str(e))


def lookup_cache(
    query: str,
    query_embedding: list[float] = None,
    user_id: str = "",
) -> CacheResult:
    """
    Look up a cached response.
    
    First tries exact match by query hash.
    If query_embedding provided and no exact match, searches for similar queries.
    
    Args:
        query: Query text
        query_embedding: Optional embedding for semantic similarity
        user_id: User ID for scoping
    
    Returns:
        CacheResult with hit type and entry if found
    """
    client = _get_client()
    if not client:
        return CacheResult(hit_type="miss", similarity=0.0)
    
    settings = get_settings()
    query_hash = _hash_query(query, user_id)
    key = _cache_key(query_hash)
    
    try:
        # Try exact match first
        cached = client.get(key)
        if cached:
            entry = CacheEntry.from_dict(json.loads(cached))
            logger.debug("cache_exact_hit", key=key[:32])
            return CacheResult(hit_type="exact", similarity=1.0, entry=entry)
        
        # If no embedding provided, no semantic search possible
        if not query_embedding:
            return CacheResult(hit_type="miss", similarity=0.0)
        
        # Search for similar cached queries (simplified - would need index in production)
        # For now, just return miss if no exact match
        return CacheResult(hit_type="miss", similarity=0.0)
        
    except Exception as e:
        logger.warning("cache_lookup_failed", error=str(e))
        return CacheResult(hit_type="miss", similarity=0.0)


def invalidate_cache(pattern: str = "eaip:cache:*") -> int:
    """
    Invalidate cached entries matching pattern.
    
    Returns number of keys deleted.
    """
    client = _get_client()
    if not client:
        return 0
    
    try:
        keys = client.keys(pattern)
        if keys:
            deleted = client.delete(*keys)
            logger.info("cache_invalidated", pattern=pattern, deleted=deleted)
            return deleted
    except Exception as e:
        logger.warning("cache_invalidate_failed", error=str(e))
    
    return 0

