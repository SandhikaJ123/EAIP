"""
EAIP Semantic Cache — Phase 16.

Intelligent response caching for similar queries.
Unlike exact-match caches, this uses embeddings to find semantically
similar queries, dramatically improving cache hit rates.

Features:
1. Embedding-based similarity matching
2. TTL-based expiration for freshness
3. Document-aware invalidation
4. Cost savings tracking
5. Configurable similarity threshold

Example (threshold 0.95):
    Q1: "What is the leave policy?"
    Q2: "whats the leave policy"            # Cache HIT  (same question, rephrased)
    Q3: "How many vacation days do I get?"  # Cache MISS (related topic, different question)

A cached answer is only reused when the scope is exactly the same:
same department filter and exactly the same selected documents
(including "no documents selected").
"""

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Optional

import numpy as np

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# Similarity threshold for cache hit (0.0 - 1.0)
# Higher = more similar required = fewer false hits
# Was 0.80, which reused answers for DIFFERENT questions on the same topic
# (e.g. "how many EL days?" got the answer to "when am I eligible for EL?").
# 0.95 only matches questions that mean practically the same thing.
SIMILARITY_THRESHOLD = 0.95

# Default TTL for cached responses (seconds)
DEFAULT_TTL_SECONDS = 3600  # 1 hour (increased from 15 min)

# Maximum cache entries (in-memory mode)
MAX_CACHE_ENTRIES = 5000

# Minimum query length to cache (skip very short queries)
MIN_QUERY_LENGTH = 10

# Cost assumption for LLM call (used for savings calculation)
ESTIMATED_LLM_COST_USD = 0.002  # ~$2 per 1000 queries


# ═══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class CacheEntry:
    """A cached query-response pair with metadata."""
    
    # Query information
    query_text: str
    query_embedding: list[float]
    query_hash: str
    
    # Response
    response: dict[str, Any]
    
    # Context that affects the response
    user_department: str = ""
    doc_ids: list[str] = field(default_factory=list)
    
    # Timing
    created_at: float = field(default_factory=time.time)
    expires_at: float = 0.0
    ttl_seconds: int = DEFAULT_TTL_SECONDS
    
    # Analytics
    hit_count: int = 0
    last_hit: float = 0.0
    original_latency_ms: int = 0
    original_cost_usd: float = 0.0
    
    def __post_init__(self):
        if self.expires_at == 0.0:
            self.expires_at = self.created_at + self.ttl_seconds
    
    def is_expired(self) -> bool:
        """Check if the cache entry has expired."""
        return time.time() > self.expires_at
    
    def record_hit(self) -> None:
        """Record a cache hit."""
        self.hit_count += 1
        self.last_hit = time.time()
    
    def to_dict(self) -> dict[str, Any]:
        """Serialize for storage."""
        return {
            "query_text": self.query_text,
            "query_embedding": self.query_embedding,
            "query_hash": self.query_hash,
            "response": self.response,
            "user_department": self.user_department,
            "doc_ids": self.doc_ids,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "ttl_seconds": self.ttl_seconds,
            "hit_count": self.hit_count,
            "last_hit": self.last_hit,
            "original_latency_ms": self.original_latency_ms,
            "original_cost_usd": self.original_cost_usd,
        }
    
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CacheEntry":
        """Deserialize from storage."""
        return cls(
            query_text=data["query_text"],
            query_embedding=data["query_embedding"],
            query_hash=data["query_hash"],
            response=data["response"],
            user_department=data.get("user_department", ""),
            doc_ids=data.get("doc_ids", []),
            created_at=data.get("created_at", time.time()),
            expires_at=data.get("expires_at", 0.0),
            ttl_seconds=data.get("ttl_seconds", DEFAULT_TTL_SECONDS),
            hit_count=data.get("hit_count", 0),
            last_hit=data.get("last_hit", 0.0),
            original_latency_ms=data.get("original_latency_ms", 0),
            original_cost_usd=data.get("original_cost_usd", 0.0),
        )


@dataclass
class CacheStats:
    """Cache performance statistics."""
    total_queries: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    exact_hits: int = 0
    semantic_hits: int = 0
    entries_count: int = 0
    expired_count: int = 0
    total_latency_saved_ms: int = 0
    total_cost_saved_usd: float = 0.0
    avg_similarity_on_hit: float = 0.0
    
    @property
    def hit_rate(self) -> float:
        """Calculate cache hit rate."""
        if self.total_queries == 0:
            return 0.0
        return self.cache_hits / self.total_queries
    
    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "total_queries": self.total_queries,
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "exact_hits": self.exact_hits,
            "semantic_hits": self.semantic_hits,
            "hit_rate": round(self.hit_rate, 4),
            "entries_count": self.entries_count,
            "expired_count": self.expired_count,
            "total_latency_saved_ms": self.total_latency_saved_ms,
            "total_cost_saved_usd": round(self.total_cost_saved_usd, 4),
            "avg_similarity_on_hit": round(self.avg_similarity_on_hit, 4),
        }


# ═══════════════════════════════════════════════════════════════════════════════
# SEMANTIC CACHE CLASS
# ═══════════════════════════════════════════════════════════════════════════════


class SemanticCache:
    """
    Semantic cache for query responses.
    
    Uses embeddings to find similar queries, not just exact matches.
    This dramatically improves cache hit rates since users phrase
    the same question in different ways.
    
    Usage:
        cache = SemanticCache()
        
        # Check cache
        hit = await cache.get(query, embedding, department, doc_ids)
        if hit:
            return hit.response
        
        # Process query...
        response = await process_query(...)
        
        # Store in cache
        await cache.put(query, embedding, response, department, doc_ids, latency_ms, cost)
    """
    
    def __init__(
        self,
        similarity_threshold: float = SIMILARITY_THRESHOLD,
        default_ttl: int = DEFAULT_TTL_SECONDS,
        max_entries: int = MAX_CACHE_ENTRIES,
    ):
        self.similarity_threshold = similarity_threshold
        self.default_ttl = default_ttl
        self.max_entries = max_entries
        
        # In-memory storage
        self._cache: dict[str, CacheEntry] = {}
        self._embeddings: list[tuple[str, list[float]]] = []  # (hash, embedding) pairs
        
        # Statistics
        self.stats = CacheStats()
        self._similarity_sum = 0.0
        self._similarity_count = 0
    
    def _compute_hash(self, query: str) -> str:
        """Compute normalized hash for exact match lookup."""
        normalized = " ".join(query.lower().strip().split())
        return hashlib.sha256(normalized.encode()).hexdigest()[:32]
    
    def _entry_key(
        self,
        query: str,
        department: str = "",
        doc_ids: Optional[list[str]] = None,
    ) -> str:
        """
        Storage key for an entry: the question PLUS its scope.

        With only the question text as the key, the same question asked in a
        different scope (another user, department filter or document selection)
        overwrote the earlier answer. Including the scope gives each its own slot.
        """
        scope = f"{department or ''}||{','.join(sorted(doc_ids or []))}"
        return self._compute_hash(f"{query}||{scope}")
    
    @staticmethod
    def _scope_matches(
        entry: CacheEntry,
        department: str = "",
        doc_ids: Optional[list[str]] = None,
    ) -> bool:
        """
        A cached answer may only be reused for EXACTLY the same scope.

        Both must be equal, in both directions:
          - the department filter ("" counts as its own scope)
          - the set of selected documents (no documents counts as its own scope)

        Before, the checks were skipped whenever one side was empty, so an answer
        built from a selected document could be reused for a question with no
        document selected (and vice versa).
        """
        if (department or "") != (entry.user_department or ""):
            return False
        if set(doc_ids or []) != set(entry.doc_ids or []):
            return False
        return True
    
    def _cosine_similarity(self, a: list[float], b: list[float]) -> float:
        """Compute cosine similarity between two embeddings."""
        a_arr = np.array(a)
        b_arr = np.array(b)
        
        dot_product = np.dot(a_arr, b_arr)
        norm_a = np.linalg.norm(a_arr)
        norm_b = np.linalg.norm(b_arr)
        
        if norm_a == 0 or norm_b == 0:
            return 0.0
        
        return float(dot_product / (norm_a * norm_b))
    
    def _find_similar(
        self,
        query_embedding: list[float],
        department: str = "",
        doc_ids: Optional[list[str]] = None,
    ) -> tuple[Optional[CacheEntry], float]:
        """
        Find the most similar cached query using embedding similarity.
        
        Args:
            query_embedding: Embedding of the query to look up
            department: User's department (must match exactly)
            doc_ids: Document scope (must match exactly, including "none")
            
        Returns:
            (CacheEntry or None, similarity_score)
        """
        if not self._embeddings:
            return None, 0.0
        
        best_match: Optional[CacheEntry] = None
        best_similarity = 0.0
        
        for entry_hash, entry_embedding in self._embeddings:
            entry = self._cache.get(entry_hash)
            if not entry:
                continue
            
            # Skip expired entries
            if entry.is_expired():
                continue
            
            # Department and selected documents must match exactly
            if not self._scope_matches(entry, department, doc_ids):
                continue
            
            # Compute similarity
            similarity = self._cosine_similarity(query_embedding, entry_embedding)
            
            if similarity > best_similarity:
                best_similarity = similarity
                best_match = entry
        
        # Only return if above threshold
        if best_similarity >= self.similarity_threshold:
            return best_match, best_similarity
        
        return None, best_similarity
    
    async def get(
        self,
        query: str,
        query_embedding: list[float],
        department: str = "",
        doc_ids: Optional[list[str]] = None,
    ) -> Optional[CacheEntry]:
        """
        Look up a query in the cache.
        
        First checks for exact hash match, then falls back to
        semantic similarity search.
        
        Args:
            query: The query text
            query_embedding: Pre-computed embedding of the query
            department: User's department for scope filtering
            doc_ids: Document IDs the query is scoped to
            
        Returns:
            CacheEntry if found, None otherwise
        """
        self.stats.total_queries += 1
        
        # Skip very short queries
        if len(query.strip()) < MIN_QUERY_LENGTH:
            self.stats.cache_misses += 1
            return None
        
        # Try exact match first (same question text AND same scope)
        query_hash = self._entry_key(query, department, doc_ids)
        exact_entry = self._cache.get(query_hash)
        
        if exact_entry and not exact_entry.is_expired():
            # Department and selected documents must match exactly
            if self._scope_matches(exact_entry, department, doc_ids):
                exact_entry.record_hit()
                self.stats.cache_hits += 1
                self.stats.exact_hits += 1
                self.stats.total_latency_saved_ms += exact_entry.original_latency_ms
                self.stats.total_cost_saved_usd += exact_entry.original_cost_usd
                logger.debug(f"Cache EXACT HIT: {query[:50]}...")
                return exact_entry
        
        # Fall back to semantic similarity search
        similar_entry, similarity = self._find_similar(query_embedding, department, doc_ids)
        
        if similar_entry:
            similar_entry.record_hit()
            self.stats.cache_hits += 1
            self.stats.semantic_hits += 1
            self.stats.total_latency_saved_ms += similar_entry.original_latency_ms
            self.stats.total_cost_saved_usd += similar_entry.original_cost_usd
            
            # Track similarity for analytics
            self._similarity_sum += similarity
            self._similarity_count += 1
            self.stats.avg_similarity_on_hit = self._similarity_sum / self._similarity_count
            
            logger.debug(f"Cache SEMANTIC HIT (sim={similarity:.3f}): {query[:50]}...")
            return similar_entry
        
        self.stats.cache_misses += 1
        logger.debug(f"Cache MISS: {query[:50]}...")
        return None
    
    async def put(
        self,
        query: str,
        query_embedding: list[float],
        response: dict[str, Any],
        department: str = "",
        doc_ids: Optional[list[str]] = None,
        latency_ms: int = 0,
        cost_usd: float = 0.0,
        ttl_seconds: Optional[int] = None,
    ) -> CacheEntry:
        """
        Store a query-response pair in the cache.
        
        Args:
            query: The query text
            query_embedding: Pre-computed embedding of the query
            response: The response to cache
            department: User's department
            doc_ids: Document IDs the query is scoped to
            latency_ms: Original response latency (for savings tracking)
            cost_usd: Original LLM cost (for savings tracking)
            ttl_seconds: Custom TTL (uses default if not specified)
            
        Returns:
            The created CacheEntry
        """
        # Skip very short queries
        if len(query.strip()) < MIN_QUERY_LENGTH:
            return None
        
        # Enforce max entries (simple LRU eviction)
        if len(self._cache) >= self.max_entries:
            self._evict_oldest()
        
        query_hash = self._entry_key(query, department, doc_ids)
        
        entry = CacheEntry(
            query_text=query,
            query_embedding=query_embedding,
            query_hash=query_hash,
            response=response,
            user_department=department,
            doc_ids=doc_ids or [],
            ttl_seconds=ttl_seconds or self.default_ttl,
            original_latency_ms=latency_ms,
            original_cost_usd=cost_usd or ESTIMATED_LLM_COST_USD,
        )
        
        # Replace any older entry for the same question + scope (no duplicate embeddings)
        if query_hash in self._cache:
            self._embeddings = [(h, e) for h, e in self._embeddings if h != query_hash]
        self._cache[query_hash] = entry
        self._embeddings.append((query_hash, query_embedding))
        self.stats.entries_count = len(self._cache)
        
        logger.debug(f"Cache PUT: {query[:50]}... (ttl={entry.ttl_seconds}s)")
        return entry
    
    def _evict_oldest(self, count: int = 100) -> int:
        """
        Evict oldest entries from cache.
        
        Removes expired entries first, then oldest by creation time.
        
        Returns:
            Number of entries evicted
        """
        evicted = 0
        
        # First pass: remove expired
        expired_hashes = [
            h for h, entry in self._cache.items()
            if entry.is_expired()
        ]
        for h in expired_hashes:
            del self._cache[h]
            evicted += 1
            self.stats.expired_count += 1
        
        # Remove from embeddings list
        self._embeddings = [
            (h, e) for h, e in self._embeddings
            if h in self._cache
        ]
        
        # If still need more, remove oldest by creation time
        if len(self._cache) >= self.max_entries - count:
            sorted_entries = sorted(
                self._cache.items(),
                key=lambda x: x[1].created_at
            )
            for h, _ in sorted_entries[:count]:
                del self._cache[h]
                evicted += 1
            
            self._embeddings = [
                (h, e) for h, e in self._embeddings
                if h in self._cache
            ]
        
        self.stats.entries_count = len(self._cache)
        return evicted
    
    def invalidate_for_document(self, doc_id: str) -> int:
        """
        Invalidate all cache entries that reference a specific document.
        
        Call this when a document is updated to ensure stale responses
        aren't served.
        
        Args:
            doc_id: Document ID that was updated
            
        Returns:
            Number of entries invalidated
        """
        invalidated = 0
        
        hashes_to_remove = [
            h for h, entry in self._cache.items()
            if doc_id in entry.doc_ids
        ]
        
        for h in hashes_to_remove:
            del self._cache[h]
            invalidated += 1
        
        self._embeddings = [
            (h, e) for h, e in self._embeddings
            if h in self._cache
        ]
        
        self.stats.entries_count = len(self._cache)
        
        if invalidated > 0:
            logger.info(f"Invalidated {invalidated} cache entries for doc {doc_id}")
        
        return invalidated
    
    def clear(self) -> None:
        """Clear all cache entries."""
        self._cache.clear()
        self._embeddings.clear()
        self.stats.entries_count = 0
        logger.info("Cache cleared")
    
    def get_stats(self) -> CacheStats:
        """Get cache statistics."""
        self.stats.entries_count = len(self._cache)
        return self.stats


# ═══════════════════════════════════════════════════════════════════════════════
# GLOBAL CACHE INSTANCE
# ═══════════════════════════════════════════════════════════════════════════════

# Singleton cache instance
_cache_instance: Optional[SemanticCache] = None


def get_semantic_cache() -> SemanticCache:
    """Get the global semantic cache instance."""
    global _cache_instance
    if _cache_instance is None:
        _cache_instance = SemanticCache()
    return _cache_instance


def reset_cache() -> None:
    """Reset the global cache (mainly for testing)."""
    global _cache_instance
    if _cache_instance:
        _cache_instance.clear()
    _cache_instance = None


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORTS
# ═══════════════════════════════════════════════════════════════════════════════

__all__ = [
    "SemanticCache",
    "CacheEntry",
    "CacheStats",
    "get_semantic_cache",
    "reset_cache",
    "SIMILARITY_THRESHOLD",
    "DEFAULT_TTL_SECONDS",
]
