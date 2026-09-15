"""
Query Decomposer — Sprint 2C

Detects compound user queries and splits them into focused sub-queries that
each hit the vector store independently, then merges the retrieved chunks.

Why this matters:
  User: "What is the leave policy and how does overtime pay work?"
  → two entirely separate topics: leave + overtime
  → a single embedding blurs both, retrieves mediocre chunks for each
  → two focused queries → precise chunks per topic → richer final answer

  User: "Compare the BRD authentication requirements to the HR access policy"
  → two documents, two sets of concepts
  → decompose → retrieve per concept → merge → cross-document answer

Pipeline position:
  classify_intent → rewrite_query → [decompose_query] → for each sub-query:
      embed_with_hyde → hybrid_search → rerank_chunks
  → merge_chunks → generate

Design decisions:
- Only decomposes for multi-facet intents: doc_qa, doc_compare, doc_gap
  (doc_summarise and doc_list benefit from breadth, not decomposition)
- Minimum trigger: LLM response must return ≥ 2 sub-queries; otherwise the
  original query is returned as-is (single-item list)
- Hard cap: max 3 sub-queries to bound retrieval cost
- 4-second timeout; falls back to [original_query] on any failure
- Redis-cached per sha256(query+intent) — 24h TTL
- Returns list[str]: single item = no decomposition, multiple = decomposed
"""

import asyncio
import hashlib
import json
import re
from typing import Optional

import structlog

from .llm_client import call_haiku

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

DECOMPOSE_CACHE_TTL = 86_400  # 24 hours — decompositions are stable

# Intents where decomposition adds value
DECOMPOSABLE_INTENTS = {"doc_qa", "doc_compare", "doc_gap"}

# Maximum number of sub-queries produced (bounds retrieval cost)
MAX_SUB_QUERIES = 3

# Minimum words in original query to attempt decomposition (short queries are
# unlikely to be compound — don't waste an LLM call on them)
MIN_QUERY_WORDS = 8

# Signals that a query is likely compound
_COMPOUND_SIGNALS = [
    " and ",
    " also ",
    " as well as ",
    " plus ",
    " along with ",
    " in addition to ",
    " versus ",
    " vs ",
    " compared to ",
    " compared with ",
    " both ",
]

# ── Decomposition prompt ──────────────────────────────────────────────────────
_DECOMPOSE_PROMPT = """\
You are a query analyser for an enterprise document search system.

Decide if the user query below asks about MULTIPLE distinct topics or documents.
If yes, split it into 2-3 focused sub-queries (one topic each).
If no, return the original query unchanged as a single item.

Rules:
- Output ONLY a JSON array of strings, nothing else.
- Each sub-query must be self-contained and retrieval-ready (keyword-rich).
- Maximum 3 sub-queries.
- If the query is already focused on a single topic, return it as a one-item array.

Examples:
Q: "What is the overtime policy and how does the annual leave accrual work?"
A: ["overtime policy rules eligibility payment procedure", "annual leave accrual calculation entitlement policy"]

Q: "Compare BRD authentication requirements to HR access control policy"
A: ["BRD authentication requirements specifications", "HR access control policy rules"]

Q: "What is the notice period for resignation?"
A: ["notice period resignation policy procedure days requirement"]

Q: "How does the appraisal process work and what are the KPI targets for finance staff?"
A: ["appraisal process performance review steps procedure", "KPI targets finance staff performance metrics"]

Now analyse this query:
Q: "{query}"
A:"""


# ═══════════════════════════════════════════════════════════════════════════════
# CACHE HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def _decompose_cache_key(query: str, intent: str) -> str:
    """Build Redis cache key for a decomposition result."""
    raw = f"{query.lower().strip()}|{intent}"
    hash_val = hashlib.sha256(raw.encode()).hexdigest()[:24]
    return f"eaip:cache:decompose:{hash_val}"


def _get_cached_decomposition(query: str, intent: str) -> Optional[list[str]]:
    """Return cached sub-query list or None."""
    try:
        from .cache_service import _get_client
        client = _get_client()
        key = _decompose_cache_key(query, intent)
        data = client.get(key)
        if data:
            return json.loads(data)
    except Exception:
        pass
    return None


def _cache_decomposition(query: str, intent: str, sub_queries: list[str]) -> None:
    """Store decomposition result in Redis with 24h TTL."""
    try:
        from .cache_service import _get_client
        client = _get_client()
        key = _decompose_cache_key(query, intent)
        client.setex(key, DECOMPOSE_CACHE_TTL, json.dumps(sub_queries))
    except Exception:
        pass  # Cache failure is non-fatal


# ═══════════════════════════════════════════════════════════════════════════════
# SKIP HEURISTICS
# ═══════════════════════════════════════════════════════════════════════════════


def _should_attempt_decomposition(query: str, intent: str) -> bool:
    """
    Return True if this query is worth attempting decomposition.

    Skip conditions:
    1. Intent not in DECOMPOSABLE_INTENTS
    2. Query too short (< MIN_QUERY_WORDS words) — unlikely to be compound
    3. No compound signal words found — single-topic query
    """
    if intent not in DECOMPOSABLE_INTENTS:
        return False

    words = query.strip().split()
    if len(words) < MIN_QUERY_WORDS:
        return False

    query_lower = query.lower()
    has_compound_signal = any(sig in query_lower for sig in _COMPOUND_SIGNALS)
    return has_compound_signal


# ═══════════════════════════════════════════════════════════════════════════════
# PARSE LLM OUTPUT
# ═══════════════════════════════════════════════════════════════════════════════


def _parse_sub_queries(raw: str, original: str) -> list[str]:
    """
    Parse the JSON array returned by the LLM.

    Returns a list of 1–MAX_SUB_QUERIES non-empty strings.
    Falls back to [original] on any parse failure.
    """
    try:
        # Strip markdown fences if present
        cleaned = re.sub(r"```(?:json)?", "", raw, flags=re.IGNORECASE).strip()
        cleaned = cleaned.strip("`").strip()

        # Find the JSON array
        match = re.search(r"\[.*?\]", cleaned, flags=re.DOTALL)
        if not match:
            return [original]

        parsed = json.loads(match.group(0))

        if not isinstance(parsed, list):
            return [original]

        # Sanitise: non-empty strings only, strip whitespace
        sub_queries = [s.strip() for s in parsed if isinstance(s, str) and s.strip()]

        if not sub_queries:
            return [original]

        # Cap at maximum
        sub_queries = sub_queries[:MAX_SUB_QUERIES]

        # If only one item returned and it's close to the original → no split
        if len(sub_queries) == 1:
            return sub_queries

        return sub_queries

    except (json.JSONDecodeError, Exception):
        return [original]


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ═══════════════════════════════════════════════════════════════════════════════


async def decompose_query(
    query: str,
    intent: str = "doc_qa",
) -> list[str]:
    """
    Detect if a query is compound and split into focused sub-queries.

    Args:
        query:  User query (already rewritten by query_rewriter if applicable)
        intent: Detected intent

    Returns:
        list[str] with 1–MAX_SUB_QUERIES items.
        - Single item  → query was not decomposed; use as-is
        - Multiple items → run retrieval for each, then merge chunks
    """
    # ── Skip heuristics ──────────────────────────────────────────────────────
    if not _should_attempt_decomposition(query, intent):
        logger.debug(
            "decompose_skipped",
            reason="heuristic",
            intent=intent,
            query_preview=query[:50],
        )
        return [query]

    # ── Cache lookup ─────────────────────────────────────────────────────────
    cached = _get_cached_decomposition(query, intent)
    if cached:
        logger.debug(
            "decompose_cache_hit",
            n_sub_queries=len(cached),
            query_preview=query[:50],
        )
        return cached

    # ── LLM decomposition ────────────────────────────────────────────────────
    prompt = _DECOMPOSE_PROMPT.format(query=query)

    try:
        raw_response, _ = await asyncio.wait_for(
            call_haiku(
                messages=[{"role": "user", "content": prompt}],
                max_tokens=200,
            ),
            timeout=4.0,
        )

        sub_queries = _parse_sub_queries(raw_response, query)

        # Cache regardless of whether decomposition happened
        _cache_decomposition(query, intent, sub_queries)

        if len(sub_queries) > 1:
            logger.info(
                "query_decomposed",
                original=query[:80],
                n_sub_queries=len(sub_queries),
                sub_queries=[q[:60] for q in sub_queries],
                intent=intent,
            )
        else:
            logger.debug(
                "query_not_decomposed",
                query_preview=query[:50],
                returned=sub_queries[0][:60],
            )

        return sub_queries

    except asyncio.TimeoutError:
        logger.warning("decompose_timeout", query_preview=query[:50])
        return [query]

    except Exception as e:
        logger.warning("decompose_failed", error=str(e), query_preview=query[:50])
        return [query]


# ═══════════════════════════════════════════════════════════════════════════════
# CHUNK MERGE UTILITY
# ═══════════════════════════════════════════════════════════════════════════════


def merge_retrieved_chunks(
    chunk_lists: list[list[dict]],
    top_k: int = 10,
) -> list[dict]:
    """
    Merge multiple per-sub-query chunk lists into a single deduplicated list.

    Deduplication: same chunk ID → keep the entry with the highest rerank_score
    (or `score` if rerank_score is absent).

    The merged list is sorted by rerank_score descending and capped at top_k.

    Args:
        chunk_lists: One list of chunks per sub-query (from rerank_chunks)
        top_k:       Maximum number of chunks to return

    Returns:
        Deduplicated, sorted list of chunks ready for generation.
    """
    seen: dict[str, dict] = {}

    for chunk_list in chunk_lists:
        for chunk in chunk_list:
            chunk_id = chunk.get("id", "")
            if not chunk_id:
                continue

            existing = seen.get(chunk_id)
            current_score = chunk.get("rerank_score", chunk.get("score", 0.0))

            if existing is None:
                seen[chunk_id] = chunk
            else:
                existing_score = existing.get("rerank_score", existing.get("score", 0.0))
                if current_score > existing_score:
                    seen[chunk_id] = chunk

    merged = sorted(
        seen.values(),
        key=lambda c: c.get("rerank_score", c.get("score", 0.0)),
        reverse=True,
    )

    return merged[:top_k]

