"""
Coreference Resolution  (Sprint 5A)

Rewrites follow-up queries that contain ambiguous references back to the
preceding topic so every query entering the retrieval pipeline is self-contained.

Why this matters:
  Turn 1 — user: "What is the overtime policy?"
            SAI:  "Overtime is paid at 1.5x ..."
  Turn 2 — user: "How do I apply for it?"    ← "it" = overtime
            Without this module: vector search embeds "How do I apply for it?"
            → weak, ambiguous retrieval
            With this module: rewrites to "How do I apply for overtime?"
            → precise retrieval

Patterns detected (heuristic pre-check before LLM call):
  Pronouns      — it, its, they, them, their, this, that, these, those
  Vague nouns   — the document, the policy, the procedure, the rule, the guide,
                   the report, the form, the process, the system, the feature,
                   the above, the same, the following
  Elliptical Qs — "And the deadline?", "What about exceptions?",
                   "Can I do the same?"

Pipeline position:
  [resolve_coreferences] → rewrite_query → decompose_query → embed_with_hyde
                         → hybrid_search → rerank → generate

Design:
  - Only triggers when conversation_history has ≥ 1 prior turn
  - Heuristic pre-check avoids LLM call for already-explicit queries
  - Haiku prompt uses the last assistant turn as context (most recent topic)
  - 3-second timeout; falls back to original query on any failure
  - Redis-cached per sha256(query + last_assistant_snippet) — 1h TTL
  - Returns (resolved_query, was_resolved: bool)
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

COREF_CACHE_TTL = 3_600   # 1 hour — follow-up context is short-lived

# Words that strongly signal a pronoun / anaphoric reference
_PRONOUN_SIGNALS = {
    "it", "its", "they", "them", "their", "this", "that", "these", "those",
    "such", "said", "aforementioned",
}

# Noun phrases that signal vague reference to a document/policy
_VAGUE_NOUN_PATTERNS = [
    r"\bthe\s+(?:document|policy|procedure|rule|guide|report|form|process|"
    r"system|feature|section|clause|requirement|specification|above|same|"
    r"following|previous|latter|former)\b",
    r"\bit\b",
    r"\bthey\b",
    r"\bthem\b",
    r"\btheir\b",
]
_VAGUE_NOUN_RE = re.compile(
    "|".join(_VAGUE_NOUN_PATTERNS),
    flags=re.IGNORECASE,
)

# Very short queries (≤ 5 words) that look like follow-ups
_MIN_WORDS_FOR_EXPLICIT = 6

# How many chars of the last assistant turn to include as context
_CONTEXT_SNIPPET_CHARS = 400


# ── Coreference prompt ────────────────────────────────────────────────────────
_COREF_PROMPT = """\
You are a query rewriter for an enterprise document Q&A system.

The user is in a multi-turn conversation. Their latest question may use pronouns \
or vague references ("it", "they", "the policy", "the document") that refer to \
something discussed in the previous assistant turn.

Your task: rewrite the user's question so it is FULLY SELF-CONTAINED and can be \
understood without reading the conversation history.

Rules:
- Replace pronouns and vague references with the specific subject they refer to.
- If the question is already self-contained (no ambiguous references), return it UNCHANGED.
- Output ONLY the rewritten question — no explanation, no quotes, no labels.
- Keep the rewrite concise and retrieval-friendly (keyword-rich).

Previous assistant response (context):
\"\"\"
{context}
\"\"\"

User's follow-up question:
\"{query}\"

Rewritten question:"""


# ═══════════════════════════════════════════════════════════════════════════════
# CACHE HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def _coref_cache_key(query: str, context_snippet: str) -> str:
    raw = f"{query.lower().strip()}|{context_snippet[:100].lower()}"
    hash_val = hashlib.sha256(raw.encode()).hexdigest()[:24]
    return f"eaip:cache:coref:{hash_val}"


def _get_cached_coref(query: str, context_snippet: str) -> Optional[str]:
    try:
        from .cache_service import _get_client
        client = _get_client()
        data = client.get(_coref_cache_key(query, context_snippet))
        if data:
            return json.loads(data)
    except Exception:
        pass
    return None


def _cache_coref(query: str, context_snippet: str, resolved: str) -> None:
    try:
        from .cache_service import _get_client
        client = _get_client()
        key = _coref_cache_key(query, context_snippet)
        client.setex(key, COREF_CACHE_TTL, json.dumps(resolved))
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════════════════════
# HEURISTIC PRE-CHECK
# ═══════════════════════════════════════════════════════════════════════════════


def _needs_resolution(query: str) -> bool:
    """
    Return True if the query likely contains an ambiguous reference that
    requires coreference resolution.

    Two conditions trigger resolution:
    1. Query contains a known pronoun/vague-noun signal, OR
    2. Query is very short (≤ _MIN_WORDS_FOR_EXPLICIT words) — likely elliptical
       (e.g., "And the exceptions?", "What about weekends?")
    """
    words = query.strip().split()
    word_set = {w.lower().strip("?!.,;:") for w in words}

    if len(words) <= _MIN_WORDS_FOR_EXPLICIT:
        return True

    if word_set & _PRONOUN_SIGNALS:
        return True

    if _VAGUE_NOUN_RE.search(query):
        return True

    return False


# ═══════════════════════════════════════════════════════════════════════════════
# CONTEXT EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════════


def _extract_last_assistant_snippet(
    conversation_history: list[dict],
    max_chars: int = _CONTEXT_SNIPPET_CHARS,
) -> str:
    """
    Find the most recent assistant turn in conversation_history and return
    its first max_chars characters as context for the resolver.

    Returns "" if no assistant turn exists.
    """
    for turn in reversed(conversation_history):
        if turn.get("role") == "assistant":
            content = turn.get("content", "")
            if content:
                snippet = content[:max_chars]
                return snippet.rstrip()
    return ""


# ═══════════════════════════════════════════════════════════════════════════════
# RESPONSE CLEANER
# ═══════════════════════════════════════════════════════════════════════════════


def _clean_resolved(raw: str, original: str) -> str:
    """
    Sanitise the LLM's output.

    - Strip quotes, markdown, leading labels
    - If empty or identical to original (after normalisation) → return original
    - Truncate to 200 words
    """
    cleaned = raw.strip()
    cleaned = re.sub(r"```.*?```", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(
        r"^(Rewritten|Question|Query|Answer)\s*:\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = cleaned.strip('"\'')
    cleaned = " ".join(cleaned.split())

    if not cleaned or cleaned.lower() == original.lower():
        return original

    words = cleaned.split()
    if len(words) > 200:
        cleaned = " ".join(words[:200])

    return cleaned


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ═══════════════════════════════════════════════════════════════════════════════


async def resolve_coreferences(
    query: str,
    conversation_history: Optional[list[dict]] = None,
) -> tuple[str, bool]:
    """
    Resolve ambiguous references in a follow-up query.

    Args:
        query:                The user's latest query (may contain pronouns).
        conversation_history: List of prior turns: [{"role": "user"|"assistant",
                              "content": str}, ...].  Most recent turn last.

    Returns:
        (resolved_query, was_resolved)
        - resolved_query: self-contained query ready for retrieval
        - was_resolved:   True if the query was actually changed
    """
    # ── No history — nothing to resolve against ───────────────────────────────
    if not conversation_history:
        return query, False

    # ── Heuristic: skip if already self-contained ─────────────────────────────
    if not _needs_resolution(query):
        logger.debug("coref_skip_explicit", query_preview=query[:60])
        return query, False

    # ── Extract context from last assistant turn ──────────────────────────────
    context_snippet = _extract_last_assistant_snippet(conversation_history)
    if not context_snippet:
        # No prior assistant turn — can't resolve
        return query, False

    # ── Cache lookup ─────────────────────────────────────────────────────────
    cached = _get_cached_coref(query, context_snippet)
    if cached:
        logger.debug("coref_cache_hit", original=query[:50], resolved=cached[:50])
        return cached, cached.lower() != query.lower()

    # ── LLM resolution ───────────────────────────────────────────────────────
    prompt = _COREF_PROMPT.format(context=context_snippet, query=query)

    try:
        raw_response, _ = await asyncio.wait_for(
            call_haiku(
                messages=[{"role": "user", "content": prompt}],
                max_tokens=80,
            ),
            timeout=3.0,
        )

        resolved = _clean_resolved(raw_response, query)

        # Cache — even if unchanged (avoids redundant LLM calls on repeated Qs)
        _cache_coref(query, context_snippet, resolved)

        was_resolved = resolved.lower() != query.lower()
        if was_resolved:
            logger.info(
                "coref_resolved",
                original=query[:80],
                resolved=resolved[:80],
            )
        else:
            logger.debug("coref_unchanged", query_preview=query[:60])

        return resolved, was_resolved

    except asyncio.TimeoutError:
        logger.warning("coref_timeout", query_preview=query[:50])
        return query, False

    except Exception as e:
        logger.warning("coref_failed", error=str(e), query_preview=query[:50])
        return query, False

