"""
Database Engine Utilities (Cross-Cutting Concerns)

This module provides shared utilities for the database query engine:
- CC.1: Error Handling with standardized error codes
- CC.2: Rate Limiting with token bucket algorithm
- CC.3: Query Caching with TTL support

These utilities are designed to be used across all database engine layers.
"""

import time
import json
import hashlib
import asyncio
import traceback
from enum import Enum
from typing import Optional, Any
from datetime import datetime, timedelta
from collections import defaultdict
from dataclasses import dataclass

import structlog

logger = structlog.get_logger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# CC.1 — ERROR HANDLING
# ═══════════════════════════════════════════════════════════════════════════════


class ErrorCode(Enum):
    """Standardized error codes for database engine operations."""
    # Connection errors
    DB_CONNECTION_FAILED = "DB_CONNECTION_FAILED"
    DB_CONNECTION_TIMEOUT = "DB_CONNECTION_TIMEOUT"
    
    # Query errors
    SQL_EXECUTION_FAILED = "SQL_EXECUTION_FAILED"
    SQL_SYNTAX_ERROR = "SQL_SYNTAX_ERROR"
    SQL_UNSAFE = "SQL_UNSAFE"
    
    # LLM errors
    LLM_CALL_FAILED = "LLM_CALL_FAILED"
    LLM_TIMEOUT = "LLM_TIMEOUT"
    LLM_PARSE_ERROR = "LLM_PARSE_ERROR"
    
    # Embedding errors
    EMBEDDING_FAILED = "EMBEDDING_FAILED"
    
    # Timeout errors
    TIMEOUT_EXCEEDED = "TIMEOUT_EXCEEDED"
    
    # Input validation
    INVALID_INPUT = "INVALID_INPUT"
    MISSING_PARAMETER = "MISSING_PARAMETER"
    
    # Access errors
    ACCESS_DENIED = "ACCESS_DENIED"
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    
    # Rate limiting
    RATE_LIMITED = "RATE_LIMITED"
    
    # Feature-specific errors
    FORECAST_FAILED = "FORECAST_FAILED"
    CORRELATION_FAILED = "CORRELATION_FAILED"
    EXPORT_FAILED = "EXPORT_FAILED"
    
    # Configuration
    CONFIG_MISSING = "CONFIG_MISSING"
    CONFIG_INVALID = "CONFIG_INVALID"
    
    # Generic
    INTERNAL_ERROR = "INTERNAL_ERROR"
    UNKNOWN_ERROR = "UNKNOWN_ERROR"


@dataclass
class ErrorResponse:
    """Structured error response."""
    error_code: ErrorCode
    message: str
    technical_detail: Optional[str] = None
    recoverable: bool = True
    suggested_action: Optional[str] = None
    
    def to_dict(self) -> dict:
        """Convert to dictionary for API response."""
        return {
            "error_code": self.error_code.value,
            "message": self.message,
            "technical_detail": self.technical_detail,
            "recoverable": self.recoverable,
            "suggested_action": self.suggested_action,
        }


def build_error_response(
    error_code: ErrorCode,
    user_message: str,
    technical_detail: Optional[str] = None,
    recoverable: bool = True,
    suggested_action: Optional[str] = None,
) -> dict:
    """
    Build a standardized error response dict.
    
    Args:
        error_code: Standardized error code
        user_message: User-friendly error message
        technical_detail: Technical details for debugging
        recoverable: Whether the error is recoverable
        suggested_action: Suggested action for the user
        
    Returns:
        Error response dictionary
    """
    return {
        "error_code": error_code.value,
        "message": user_message,
        "technical_detail": technical_detail,
        "recoverable": recoverable,
        "suggested_action": suggested_action,
    }


def handle_exception(
    e: Exception,
    operation: str,
    fallback_code: ErrorCode = ErrorCode.INTERNAL_ERROR,
) -> dict:
    """
    Handle an exception and return a standardized error response.
    
    Args:
        e: The exception that occurred
        operation: Description of the operation that failed
        fallback_code: Error code to use if not mapped
        
    Returns:
        Error response dictionary
    """
    error_str = str(e)
    tb = traceback.format_exc()
    
    logger.error(
        f"{operation}_failed",
        error=error_str,
        traceback=tb,
        exception_type=type(e).__name__,
    )
    
    # Map common exceptions to error codes
    error_mapping = {
        "ConnectionError": ErrorCode.DB_CONNECTION_FAILED,
        "TimeoutError": ErrorCode.TIMEOUT_EXCEEDED,
        "asyncio.TimeoutError": ErrorCode.TIMEOUT_EXCEEDED,
        "PermissionError": ErrorCode.ACCESS_DENIED,
        "FileNotFoundError": ErrorCode.RESOURCE_NOT_FOUND,
        "ValueError": ErrorCode.INVALID_INPUT,
        "KeyError": ErrorCode.MISSING_PARAMETER,
        "json.JSONDecodeError": ErrorCode.LLM_PARSE_ERROR,
    }
    
    exception_name = type(e).__name__
    error_code = error_mapping.get(exception_name, fallback_code)
    
    return build_error_response(
        error_code=error_code,
        user_message=f"An error occurred during {operation}. Please try again.",
        technical_detail=error_str,
        recoverable=True,
        suggested_action="If the problem persists, contact support.",
    )


# ═══════════════════════════════════════════════════════════════════════════════
# CC.2 — RATE LIMITING
# ═══════════════════════════════════════════════════════════════════════════════


class RateLimitExceeded(Exception):
    """Raised when rate limit is exceeded."""
    def __init__(self, limiter_name: str, wait_seconds: float = 0):
        self.limiter_name = limiter_name
        self.wait_seconds = wait_seconds
        super().__init__(f"Rate limit exceeded for {limiter_name}")


class RateLimiter:
    """
    Token bucket rate limiter for expensive operations.
    Thread-safe and supports per-user/per-key limiting.
    
    Usage:
        limiter = RateLimiter(max_tokens=10, refill_rate=1.0)
        if limiter.try_acquire("user:123"):
            # Proceed with operation
        else:
            # Rate limited
    """
    
    def __init__(
        self,
        max_tokens: int = 10,
        refill_rate: float = 1.0,
        name: str = "default",
    ):
        """
        Initialize rate limiter.
        
        Args:
            max_tokens: Maximum tokens in the bucket
            refill_rate: Tokens added per second
            name: Limiter name for logging
        """
        self.max_tokens = max_tokens
        self.refill_rate = refill_rate
        self.name = name
        self._buckets: dict[str, float] = defaultdict(lambda: float(max_tokens))
        self._last_refill: dict[str, float] = defaultdict(time.time)
        self._lock = asyncio.Lock()
    
    def _refill(self, key: str):
        """Refill tokens based on elapsed time."""
        now = time.time()
        elapsed = now - self._last_refill[key]
        self._buckets[key] = min(
            self.max_tokens,
            self._buckets[key] + elapsed * self.refill_rate
        )
        self._last_refill[key] = now
    
    def try_acquire(self, key: str, tokens: int = 1) -> bool:
        """
        Try to acquire tokens synchronously.
        
        Args:
            key: Rate limit key (e.g., user ID)
            tokens: Number of tokens to acquire
            
        Returns:
            True if tokens acquired, False if rate limited
        """
        self._refill(key)
        if self._buckets[key] >= tokens:
            self._buckets[key] -= tokens
            return True
        return False
    
    async def acquire(
        self,
        key: str,
        tokens: int = 1,
        timeout: float = 10.0,
    ):
        """
        Acquire tokens, waiting if necessary.
        
        Args:
            key: Rate limit key
            tokens: Number of tokens to acquire
            timeout: Maximum wait time in seconds
            
        Raises:
            RateLimitExceeded: If timeout exceeded
        """
        start = time.time()
        async with self._lock:
            while not self.try_acquire(key, tokens):
                elapsed = time.time() - start
                if elapsed > timeout:
                    raise RateLimitExceeded(self.name, timeout - elapsed)
                await asyncio.sleep(0.1)
    
    def get_wait_time(self, key: str, tokens: int = 1) -> float:
        """
        Get estimated wait time for tokens.
        
        Args:
            key: Rate limit key
            tokens: Number of tokens needed
            
        Returns:
            Estimated wait time in seconds (0 if tokens available)
        """
        self._refill(key)
        available = self._buckets[key]
        if available >= tokens:
            return 0.0
        needed = tokens - available
        return needed / self.refill_rate
    
    def reset(self, key: str = None):
        """Reset rate limiter for a key or all keys."""
        if key:
            self._buckets[key] = float(self.max_tokens)
            self._last_refill[key] = time.time()
        else:
            self._buckets.clear()
            self._last_refill.clear()


# Recommended rate limiters for each operation type
RATE_LIMITERS: dict[str, RateLimiter] = {
    # L1: Understanding - moderate limits
    "embedding": RateLimiter(max_tokens=50, refill_rate=10, name="embedding"),
    "glossary": RateLimiter(max_tokens=100, refill_rate=20, name="glossary"),
    
    # L2: Analysis - strict limits (expensive operations)
    "forecast": RateLimiter(max_tokens=5, refill_rate=0.1, name="forecast"),  # 6/min
    "correlation": RateLimiter(max_tokens=5, refill_rate=0.1, name="correlation"),
    "whatif": RateLimiter(max_tokens=10, refill_rate=0.2, name="whatif"),
    
    # L3: Presentation - moderate limits
    "chart": RateLimiter(max_tokens=30, refill_rate=5, name="chart"),
    "narrative": RateLimiter(max_tokens=20, refill_rate=2, name="narrative"),
    
    # L4: Delivery - strict limits (I/O heavy)
    "export_excel": RateLimiter(max_tokens=10, refill_rate=0.5, name="export_excel"),
    "export_pdf": RateLimiter(max_tokens=5, refill_rate=0.2, name="export_pdf"),
    "schedule": RateLimiter(max_tokens=20, refill_rate=1, name="schedule"),
    
    # L5: Trust - moderate limits
    "audit_query": RateLimiter(max_tokens=20, refill_rate=2, name="audit_query"),
    
    # General query - per-user
    "query": RateLimiter(max_tokens=30, refill_rate=5, name="query"),
}


def get_rate_limiter(operation: str) -> RateLimiter:
    """Get rate limiter for an operation."""
    return RATE_LIMITERS.get(operation, RATE_LIMITERS["query"])


def check_rate_limit(operation: str, key: str, tokens: int = 1) -> Optional[dict]:
    """
    Check rate limit and return error response if exceeded.
    
    Args:
        operation: Operation name (key in RATE_LIMITERS)
        key: Rate limit key (e.g., user ID)
        tokens: Number of tokens to acquire
        
    Returns:
        Error response dict if rate limited, None if allowed
    """
    limiter = get_rate_limiter(operation)
    if not limiter.try_acquire(key, tokens):
        wait_time = limiter.get_wait_time(key, tokens)
        return build_error_response(
            ErrorCode.RATE_LIMITED,
            f"You've made too many requests. Please wait {wait_time:.0f} seconds.",
            suggested_action=f"Wait {max(1, int(wait_time))} seconds and try again",
        )
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# CC.3 — QUERY CACHING
# ═══════════════════════════════════════════════════════════════════════════════


class QueryCache:
    """
    In-memory cache with TTL for query results.
    
    For production, consider replacing with Redis for:
    - Persistence across restarts
    - Distributed caching
    - Memory management
    """
    
    def __init__(self, max_size: int = 1000, default_ttl: int = 300):
        """
        Initialize cache.
        
        Args:
            max_size: Maximum number of cached entries
            default_ttl: Default time-to-live in seconds
        """
        self.max_size = max_size
        self.default_ttl = default_ttl
        self._cache: dict[str, tuple[Any, datetime]] = {}
        self._access_times: dict[str, datetime] = {}
    
    def _make_key(self, **kwargs) -> str:
        """Create a cache key from kwargs."""
        # Sort items for consistent key generation
        sorted_items = sorted(kwargs.items())
        key_str = json.dumps(sorted_items, default=str, sort_keys=True)
        return hashlib.sha256(key_str.encode()).hexdigest()[:16]
    
    def get(self, **kwargs) -> Optional[Any]:
        """
        Get cached value if exists and not expired.
        
        Args:
            **kwargs: Cache key components
            
        Returns:
            Cached value or None if not found/expired
        """
        key = self._make_key(**kwargs)
        if key in self._cache:
            value, expiry = self._cache[key]
            if datetime.utcnow() < expiry:
                self._access_times[key] = datetime.utcnow()
                return value
            else:
                # Expired, remove
                del self._cache[key]
                self._access_times.pop(key, None)
        return None
    
    def set(self, value: Any, ttl: Optional[int] = None, **kwargs):
        """
        Set cache value with TTL.
        
        Args:
            value: Value to cache
            ttl: Time-to-live in seconds (uses default if None)
            **kwargs: Cache key components
        """
        if len(self._cache) >= self.max_size:
            self._evict_oldest()
        
        key = self._make_key(**kwargs)
        expiry = datetime.utcnow() + timedelta(seconds=ttl or self.default_ttl)
        self._cache[key] = (value, expiry)
        self._access_times[key] = datetime.utcnow()
    
    def _evict_oldest(self):
        """Remove oldest 10% of entries based on access time."""
        if not self._cache:
            return
        
        # Sort by last access time
        sorted_keys = sorted(
            self._access_times.keys(),
            key=lambda k: self._access_times.get(k, datetime.min)
        )
        
        # Remove oldest 10%
        to_remove = max(1, len(sorted_keys) // 10)
        for key in sorted_keys[:to_remove]:
            self._cache.pop(key, None)
            self._access_times.pop(key, None)
    
    def invalidate(self, **kwargs):
        """Invalidate a specific cache entry."""
        key = self._make_key(**kwargs)
        self._cache.pop(key, None)
        self._access_times.pop(key, None)
    
    def invalidate_pattern(self, prefix: str):
        """Invalidate all entries with keys starting with prefix."""
        # Note: In production with Redis, use SCAN + DEL
        to_remove = [k for k in self._cache if k.startswith(prefix)]
        for key in to_remove:
            self._cache.pop(key, None)
            self._access_times.pop(key, None)
    
    def clear(self):
        """Clear all cached entries."""
        self._cache.clear()
        self._access_times.clear()
    
    def stats(self) -> dict:
        """Get cache statistics."""
        now = datetime.utcnow()
        expired = sum(1 for _, (_, exp) in self._cache.items() if exp < now)
        return {
            "size": len(self._cache),
            "max_size": self.max_size,
            "expired_pending": expired,
            "default_ttl": self.default_ttl,
        }


# Cache instances per operation type
CACHES: dict[str, QueryCache] = {
    # L1: Understanding - long TTL (glossary/embeddings rarely change)
    "glossary": QueryCache(max_size=500, default_ttl=3600),      # 1 hour
    "embeddings": QueryCache(max_size=5000, default_ttl=3600),   # 1 hour
    "column_ranks": QueryCache(max_size=1000, default_ttl=600),  # 10 min
    
    # L2: Analysis - short TTL (data changes)
    "forecast": QueryCache(max_size=100, default_ttl=300),       # 5 min
    "correlation": QueryCache(max_size=100, default_ttl=300),    # 5 min
    
    # L3: Presentation - medium TTL
    "chart_config": QueryCache(max_size=500, default_ttl=600),   # 10 min
    "narrative": QueryCache(max_size=200, default_ttl=300),      # 5 min
    
    # Query results
    "query_results": QueryCache(max_size=500, default_ttl=300),  # 5 min
    
    # SQL explanations
    "sql_explain": QueryCache(max_size=200, default_ttl=1800),   # 30 min
}


def get_cache(cache_type: str) -> QueryCache:
    """Get cache instance for a specific type."""
    return CACHES.get(cache_type, CACHES["query_results"])


# ═══════════════════════════════════════════════════════════════════════════════
# CC.5 — COMPUTATIONAL COST GUIDELINES
# ═══════════════════════════════════════════════════════════════════════════════


# Maximum rows for different operations
MAX_ROWS = {
    "forecast": 100_000,
    "correlation": 50_000,
    "whatif": 100_000,
    "chart": 10_000,
    "narrative": 1_000,
    "excel_export": 1_000_000,
    "pdf_export": 50,
}

# Timeouts in seconds
TIMEOUTS = {
    "forecast": 30,
    "correlation": 20,
    "whatif": 15,
    "chart": 5,
    "narrative": 10,
    "excel_export": 60,
    "pdf_export": 30,
    "sql_explain": 10,
}


def get_max_rows(operation: str) -> int:
    """Get maximum rows for an operation."""
    return MAX_ROWS.get(operation, 100_000)


def get_timeout(operation: str) -> int:
    """Get timeout for an operation."""
    return TIMEOUTS.get(operation, 30)


def sample_data(
    data: list[dict],
    max_rows: int,
    strategy: str = "even",
) -> list[dict]:
    """
    Sample data to fit within row limits.
    
    Args:
        data: Original data list
        max_rows: Maximum rows to return
        strategy: Sampling strategy ("even", "random", "head", "tail")
        
    Returns:
        Sampled data list
    """
    if len(data) <= max_rows:
        return data
    
    if strategy == "even":
        # Take evenly spaced rows
        step = len(data) // max_rows
        return data[::step][:max_rows]
    elif strategy == "random":
        import random
        return random.sample(data, max_rows)
    elif strategy == "head":
        return data[:max_rows]
    elif strategy == "tail":
        return data[-max_rows:]
    else:
        return data[:max_rows]


async def run_with_timeout(
    coro,
    operation: str,
    timeout: int = None,
) -> tuple[Any, Optional[dict]]:
    """
    Run a coroutine with timeout.
    
    Args:
        coro: Coroutine to run
        operation: Operation name (for error messages)
        timeout: Timeout in seconds (uses default if None)
        
    Returns:
        Tuple of (result, error_dict). If error, result is None.
    """
    timeout = timeout or get_timeout(operation)
    
    try:
        result = await asyncio.wait_for(coro, timeout=timeout)
        return result, None
    except asyncio.TimeoutError:
        return None, build_error_response(
            ErrorCode.TIMEOUT_EXCEEDED,
            f"The {operation} calculation took too long. Try with less data.",
            suggested_action=f"Reduce the data range or simplify the query",
        )
    except Exception as e:
        return None, handle_exception(e, operation)
