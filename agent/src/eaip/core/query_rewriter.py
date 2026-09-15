"""
Query Rewriter  —  Sprint 2A

Converts colloquial user questions into retrieval-optimised search phrases
before they hit the vector store.

Why this matters:
  User:    "what's the deal with overtime?"
  Vector:  embeds a conversational question
  Rewrite: "overtime policy rules eligibility payment calculation"
  Vector:  embeds keyword-rich phrases → much closer to how policy docs are written

Pipeline position:
  classify_intent → [rewrite_query] → hybrid_search → rerank → generate

Design decisions:
- Only rewrites document intents — analytics/generation queries go unchanged
- Skips rewrites for already-terse queries (<=3 words or no question words)
- Caches rewrites in Redis: key = eaip:cache:rewrite:{sha256(query+intent+dept)}
  TTL = 86400s (24h) — rewrites are stable for the same phrase
- 3-second timeout; falls back to original query on any failure
- Returns (rewritten_query, was_rewritten) so callers can log the delta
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

REWRITE_CACHE_TTL = 86_400  # 24 hours — rewrites are stable

# Intents that benefit from rewriting (document retrieval path only)
REWRITABLE_INTENTS = {
    "doc_qa", "doc_summarise", "doc_extract", "doc_compare", "doc_gap", "doc_list",
    "document",  # generic document intent from unified query understanding
}

# Question words that signal conversational phrasing → worth rewriting
_QUESTION_WORDS = {
    "what", "who", "where", "when", "why", "how", "is", "are", "can",
    "could", "would", "should", "does", "do", "did", "tell", "explain",
    "describe", "give", "show", "find", "get",
}

# ── Few-shot examples shown in the rewrite prompt ────────────────────────────
_FEW_SHOT_EXAMPLES = """Examples:
Q: "what's the deal with overtime?"
A: overtime policy rules eligibility payment calculation procedure

Q: "can I take a day off next week?"
A: annual leave application approval process policy requirements

Q: "who do I contact for a laptop issue?"
A: IT support contact escalation procedure hardware laptop issue

Q: "summarise the onboarding document"
A: onboarding document summary new employee process overview

Q: "what does the BRD say about authentication?"
A: BRD authentication requirements specifications section

Q: "compare the leave policy to the HR handbook"
A: leave policy HR handbook comparison differences similarities

Q: "how many days notice for resignation?"
A: resignation notice period days requirement policy procedure

Q: "what is the maximum loan tenure for personal loan?"
A: personal loan maximum tenure repayment months EMI schedule

Q: "how does CIBIL score affect loan eligibility?"
A: CIBIL score minimum threshold personal loan eligibility credit check

Q: "what KYC documents are required for the loan application?"
A: KYC documents required personal loan identity address income proof

Q: "list all personal loan schemes in the SRS document"
A: personal loan product schemes salaried non-salaried SRS types list

Q: "how does login authentication work in the bank system?"
A: login authentication user ID password OTP bank LENDperfect access

Q: "compare guarantor requirements across banks"
A: guarantor co-applicant requirements eligibility personal loan bank comparison"""


# ═══════════════════════════════════════════════════════════════════════════════
# CACHE HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def _rewrite_cache_key(query: str, intent: str, department: str) -> str:
    """Build a Redis cache key for a query rewrite."""
    raw = f"{query.lower().strip()}|{intent}|{department.lower()}"
    hash_val = hashlib.sha256(raw.encode()).hexdigest()[:24]
    return f"eaip:cache:rewrite:{hash_val}"


def _get_cached_rewrite(query: str, intent: str, department: str) -> Optional[str]:
    """Return cached rewrite or None if not cached / Redis unavailable."""
    try:
        from .cache_service import _get_client
        client = _get_client()
        key = _rewrite_cache_key(query, intent, department)
        data = client.get(key)
        if data:
            return json.loads(data)
    except Exception:
        pass
    return None


def _cache_rewrite(query: str, intent: str, department: str, rewritten: str) -> None:
    """Store rewrite in Redis with 24h TTL."""
    try:
        from .cache_service import _get_client
        client = _get_client()
        key = _rewrite_cache_key(query, intent, department)
        client.setex(key, REWRITE_CACHE_TTL, json.dumps(rewritten))
    except Exception:
        pass  # Cache failure is non-fatal; rewrite still used in-memory


def purge_rewrite_cache(query: str, intent: str, department: str) -> bool:
    """
    Purge a specific cached rewrite when feedback signals it causes harm.

    Called by the harm detection pipeline when a (query, rewrite) pair
    consistently correlates with negative feedback.

    Returns True if key was deleted, False if not found or Redis unavailable.
    """
    try:
        from .cache_service import _get_client
        client = _get_client()
        key = _rewrite_cache_key(query, intent, department)
        deleted = client.delete(key)
        logger.info(
            "rewrite_cache_purged",
            query=query[:50],
            deleted=bool(deleted),
        )
        return bool(deleted)
    except Exception as e:
        logger.warning("rewrite_cache_purge_failed", error=str(e))
        return False


# ═══════════════════════════════════════════════════════════════════════════════
# SKIP HEURISTICS
# ═══════════════════════════════════════════════════════════════════════════════


def _should_skip_rewrite(query: str, intent: str) -> bool:
    """
    Return True if this query should NOT be rewritten.

    Skip conditions:
    1. Intent is not in the document engine set
    2. Query is very short (<=3 words) — too little context to improve
    3. Query looks already terse / keyword-style (no question words, >= 4 words)
       e.g. "Xtenda policy access level" is already retrieval-ready
    """
    if intent not in REWRITABLE_INTENTS:
        return True

    words = query.strip().split()
    if len(words) <= 3:
        return True

    # Check for conversational signals — if none found, query is already terse
    query_lower = query.lower()
    first_word = words[0].lower().rstrip("'s")  # handle "what's", "who's"
    has_question_word = (
        first_word in _QUESTION_WORDS
        or query_lower.endswith("?")
        or any(f" {w} " in f" {query_lower} " for w in ["tell me", "explain", "show me"])
    )

    if not has_question_word and len(words) >= 4:
        # Already looks like keyword-style — skip
        return True

    return False


# ═══════════════════════════════════════════════════════════════════════════════
# REWRITE LOGIC
# ═══════════════════════════════════════════════════════════════════════════════


def _clean_rewrite(raw: str, original: str) -> str:
    """
    Sanitise the LLM's rewrite output.

    - Strip quotes, leading 'A:', markdown
    - Collapse whitespace
    - If result is empty or identical to original, return original
    - If result is suspiciously long (>25 words), truncate
    """
    cleaned = raw.strip()
    # Remove markdown code fences
    cleaned = re.sub(r"```.*?```", "", cleaned, flags=re.DOTALL)
    # Remove leading labels like "A:", "Rewritten:", "Query:"
    cleaned = re.sub(r"^(A|Rewritten|Query|Search)\s*:\s*", "", cleaned, flags=re.IGNORECASE)
    # Strip surrounding quotes
    cleaned = cleaned.strip('"\'')
    # Collapse whitespace
    cleaned = " ".join(cleaned.split())

    if not cleaned or cleaned.lower() == original.lower():
        return original

    # Truncate if the LLM got verbose
    words = cleaned.split()
    if len(words) > 25:
        cleaned = " ".join(words[:25])

    return cleaned


async def rewrite_query(
    query: str,
    intent: str = "doc_qa",
    department: str = "",
) -> tuple[str, bool]:
    """
    Rewrite a user query into a retrieval-optimised search phrase.

    Args:
        query:      Original user query
        intent:     Detected intent (determines whether rewriting applies)
        department: User department (used for cache key scoping)

    Returns:
        (rewritten_query, was_rewritten)
        - rewritten_query: the optimised phrase (or original if skipped/failed)
        - was_rewritten:   True if the query was actually changed
    """
    # ── Skip heuristics ──────────────────────────────────────────────────────
    if _should_skip_rewrite(query, intent):
        logger.debug("query_rewrite_skipped", reason="heuristic", intent=intent, query=query[:50])
        return query, False

    # ── Cache lookup ─────────────────────────────────────────────────────────
    cached = _get_cached_rewrite(query, intent, department)
    if cached:
        logger.debug("query_rewrite_cache_hit", original=query[:50], rewritten=cached[:50])
        return cached, cached.lower() != query.lower()

    # ── LLM rewrite ──────────────────────────────────────────────────────────
    prompt = f"""{_FEW_SHOT_EXAMPLES}

Now rewrite this query for an enterprise document search system.
The user works in the {department or "enterprise"} department.
Intent: {intent}

Q: "{query}"
A:"""

    try:
        raw_response, _ = await asyncio.wait_for(
            call_haiku(
                messages=[{"role": "user", "content": prompt}],
                max_tokens=100,  # bumped from 60 — banking domain terms need more room
            ),
            timeout=4.0,  # bumped from 3.0 — slight extra headroom for Haiku
        )

        rewritten = _clean_rewrite(raw_response, query)

        # Only accept the rewrite if it's meaningfully different
        if rewritten.lower() == query.lower():
            logger.debug("query_rewrite_unchanged", query=query[:50])
            return query, False

        # Cache the successful rewrite
        _cache_rewrite(query, intent, department, rewritten)

        logger.info(
            "query_rewritten",
            original=query[:80],
            rewritten=rewritten[:80],
            intent=intent,
            department=department,
        )

        return rewritten, True

    except asyncio.TimeoutError:
        logger.warning("query_rewrite_timeout", query=query[:50])
        return query, False

    except Exception as e:
        logger.warning("query_rewrite_failed", error=str(e), query=query[:50])
        return query, False

