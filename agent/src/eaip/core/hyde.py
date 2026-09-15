"""
HyDE — Hypothetical Document Embedding

Closes the semantic gap between short user questions and long policy/BRD
passages stored in the vector index.

How it works:
  User query (question-style text)
      ↓  Haiku generates a 3-5 sentence hypothetical answer passage
  Hypothetical passage (document-style text)
      ↓  embed_query
  HyDE vector  (closer to how real chunks are embedded)
      ↓  k-NN search in Qdrant

Applied only to high-precision intents:
  doc_qa, doc_extract — where a single precise answer is expected.
  NOT applied to doc_summarise / doc_compare / doc_gap — those need broad
  coverage, not pin-point precision.
"""

import asyncio
import hashlib
import json
from typing import Optional

import structlog

from .llm_client import call_haiku

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

HYDE_CACHE_TTL = 86_400  # 24 hours

# Only apply HyDE to intents where pin-point retrieval matters
HYDE_INTENTS = {"doc_qa", "doc_extract"}

# Per-intent prompts for hypothetical passage generation
_HYDE_PROMPT_BY_INTENT = {
    "doc_qa": (
        "You are an enterprise document assistant. "
        "Write a concise, factual 3-5 sentence passage from a policy, "
        "procedure, or business document that would directly answer the "
        "following question. Write the passage as if it appears verbatim in "
        "an official document. Do NOT mention the question itself.\n\n"
        "Question: {query}\n\nPassage:"
    ),
    "doc_extract": (
        "You are an enterprise document assistant. "
        "Write a concise 3-5 sentence excerpt from a requirements document, "
        "BRD, or specification that would contain the information being "
        "extracted in the following request. Write in formal document style.\n\n"
        "Request: {query}\n\nExcerpt:"
    ),
}

# Default prompt
_HYDE_DEFAULT_PROMPT = (
    "You are an enterprise document assistant. "
    "Write a concise 3-5 sentence passage from an official enterprise document "
    "that directly addresses the following query. Use formal, document-style language.\n\n"
    "Query: {query}\n\nPassage:"
)


# ═══════════════════════════════════════════════════════════════════════════════
# CACHE HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def _hyde_cache_key(query: str, intent: str) -> str:
    """Build a Redis cache key for a HyDE passage."""
    raw = f"{query.lower().strip()}|{intent}"
    hash_val = hashlib.sha256(raw.encode()).hexdigest()[:24]
    return f"eaip:cache:hyde:{hash_val}"


def _get_cached_passage(query: str, intent: str) -> Optional[str]:
    """Return cached hypothetical passage or None."""
    try:
        from .cache_service import _get_client
        client = _get_client()
        if not client:
            return None
        key = _hyde_cache_key(query, intent)
        data = client.get(key)
        if data:
            return json.loads(data)
    except Exception:
        pass
    return None


def _cache_passage(query: str, intent: str, passage: str) -> None:
    """Store hypothetical passage in Redis with 24h TTL."""
    try:
        from .cache_service import _get_client
        client = _get_client()
        if not client:
            return
        key = _hyde_cache_key(query, intent)
        client.setex(key, HYDE_CACHE_TTL, json.dumps(passage))
    except Exception:
        pass  # Cache failure is non-fatal


# ═══════════════════════════════════════════════════════════════════════════════
# PASSAGE GENERATION
# ═══════════════════════════════════════════════════════════════════════════════


async def generate_hyde_passage(
    query: str,
    intent: str = "doc_qa",
    department: str = "",
) -> Optional[str]:
    """
    Generate a hypothetical document passage that would answer the query.

    Args:
        query:      User's search query
        intent:     Detected intent — determines prompt style
        department: User department for contextual grounding

    Returns:
        A 3-5 sentence document-style passage, or None if generation fails.
    """
    # Cache lookup
    cached = _get_cached_passage(query, intent)
    if cached:
        logger.debug("hyde_cache_hit", query_preview=query[:50])
        return cached

    # Get appropriate prompt template
    prompt_template = _HYDE_PROMPT_BY_INTENT.get(intent, _HYDE_DEFAULT_PROMPT)
    prompt = prompt_template.format(query=query)

    # Add department context if available
    if department:
        prompt = f"[Context: {department} department]\n\n{prompt}"

    try:
        # 3-second timeout on passage generation
        messages = [{"role": "user", "content": prompt}]
        passage, _ = await asyncio.wait_for(
            call_haiku(messages, max_tokens=200, temperature=0.3),
            timeout=3.0
        )

        if passage:
            _cache_passage(query, intent, passage)
            logger.debug("hyde_passage_generated", query_preview=query[:50])
            return passage

    except asyncio.TimeoutError:
        logger.warning("hyde_generation_timeout", query_preview=query[:50])
    except Exception as e:
        logger.warning("hyde_generation_failed", error=str(e))

    return None


def should_use_hyde(intent: str) -> bool:
    """Check if HyDE should be used for this intent."""
    return intent in HYDE_INTENTS


# ═══════════════════════════════════════════════════════════════════════════════
# EMBEDDING WITH HYDE
# ═══════════════════════════════════════════════════════════════════════════════


async def embed_with_hyde(
    query: str,
    intent: str,
    embed_fn,
    department: str = "",
) -> list[float]:
    """
    Generate embedding for query, using HyDE if appropriate.

    Args:
        query: User query
        intent: Classified intent
        embed_fn: Async function to generate embeddings
        department: User department

    Returns:
        Embedding vector (either from HyDE passage or direct query)
    """
    if not should_use_hyde(intent):
        return await embed_fn(query)

    # Try to generate HyDE passage
    passage = await generate_hyde_passage(query, intent, department)

    if passage:
        logger.debug("using_hyde_embedding", intent=intent)
        return await embed_fn(passage)

    # Fall back to direct query embedding
    logger.debug("hyde_fallback_to_direct", intent=intent)
    return await embed_fn(query)

