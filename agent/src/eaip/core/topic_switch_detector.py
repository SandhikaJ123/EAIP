"""
Topic Switch Detection  (Sprint 5B)

Detects when a user's query shifts to a completely different subject from
the preceding conversation, so that coreference resolution and other
context-dependent steps are not incorrectly applied to an unrelated question.

Why this matters:
  Turn 1 — user: "What is the overtime policy?"
            SAI:  "Overtime is paid at 1.5x ..."
  Turn 2 — user: "By the way, how do I submit an expense claim?"
            Without this module: coref resolver may try to rewrite "it" /
            vague nouns against the overtime context → wrong retrieval.
            With this module: switch detected → coref skipped → fresh query.

Detection strategy (two-stage):

  Stage 1 — Heuristic (free, instant)
    Checks for explicit topic-change signal phrases at the start of the query
    ("by the way", "different question", "actually", "moving on", …).
    If found → immediately return True (is a topic switch).

  Stage 2 — LLM classifier (Haiku, binary SAME / SWITCH label)
    Only triggered when Stage 1 finds no explicit signal.
    Gives Haiku the last assistant snippet + new query; asks for one word.
    3-second timeout; on timeout/error → False (assume no switch — safer).

Pipeline position:
  [detect_topic_switch] → resolve_coreferences (skipped on switch)
                        → rewrite_query → decompose_query → embed_with_hyde
                        → hybrid_search → rerank → generate

Design:
  - Only triggers when conversation_history has ≥ 1 prior assistant turn
  - Stage 1 heuristic avoids LLM call for the most obvious switches
  - Haiku prompt returns exactly "SAME" or "SWITCH" — cheap inference
  - 3-second timeout; on failure defaults to False (no switch assumed)
  - Redis-cached per sha256(query + last_assistant_snippet[:100]) — 30 min TTL
  - Returns bool: True = topic switch detected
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

TOPIC_SWITCH_CACHE_TTL = 1_800   # 30 minutes

# How many chars of the last assistant turn to use as context
_CONTEXT_SNIPPET_CHARS = 300

# Phrases that, when found at the start of a query (or anywhere), strongly
# signal the user is explicitly changing topics.
_EXPLICIT_SWITCH_PHRASES = [
    r"\bby the way\b",
    r"\bon another note\b",
    r"\bchanging(?:\s+the)?\s+(?:topic|subject)\b",
    r"\bdifferent (?:question|topic|subject)\b",
    r"\bunrelated (?:question|topic)\b",
    r"\bforget (?:that|it|what I said)\b",
    r"\bactually[,\s]+(?:can you|I have|I want|let me|I need)\b",
    r"\bnew question\b",
    r"\bmoving on\b",
    r"\bswitching (?:topic|subject|gears)\b",
    r"\baside from that\b",
    r"\bseparate (?:question|matter|topic)\b",
    r"\boff[\s-]?topic\b",
    r"\bwhile I have you\b",
    r"\bquick question about\b",  # implies a pivot to a new area
]

_EXPLICIT_SWITCH_RE = re.compile(
    "|".join(_EXPLICIT_SWITCH_PHRASES),
    flags=re.IGNORECASE,
)


# ── Classifier prompt ─────────────────────────────────────────────────────────
_SWITCH_PROMPT = """\
You are a conversation analyst for an enterprise document Q&A system.

Your task is to determine whether the user's new question is a FOLLOW-UP to the \
same topic discussed in the previous assistant response, or a SWITCH to a \
completely different topic.

Answer with exactly one word:
- SAME   → the new question continues or relates to the previous topic
- SWITCH → the new question is about a completely different subject

Previous assistant response (context):
\"\"\"
{context}
\"\"\"

User's new question:
\"{query}\"

Answer (SAME or SWITCH):"""


# ═══════════════════════════════════════════════════════════════════════════════
# CACHE HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def _switch_cache_key(query: str, context_snippet: str) -> str:
    raw = f"{query.lower().strip()}|{context_snippet[:100].lower()}"
    hash_val = hashlib.sha256(raw.encode()).hexdigest()[:24]
    return f"eaip:cache:topicswitch:{hash_val}"


def _get_cached_switch(query: str, context_snippet: str) -> Optional[bool]:
    try:
        from .cache_service import _get_client
        client = _get_client()
        data = client.get(_switch_cache_key(query, context_snippet))
        if data is not None:
            return json.loads(data)
    except Exception:
        pass
    return None


def _cache_switch(query: str, context_snippet: str, is_switch: bool) -> None:
    try:
        from .cache_service import _get_client
        client = _get_client()
        key = _switch_cache_key(query, context_snippet)
        client.setex(key, TOPIC_SWITCH_CACHE_TTL, json.dumps(is_switch))
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════════════════════
# STAGE 1 — HEURISTIC PRE-CHECK
# ═══════════════════════════════════════════════════════════════════════════════


def _has_explicit_switch_signal(query: str) -> bool:
    """
    Return True if the query contains an explicit phrase that signals the user
    is deliberately changing the topic (e.g., "by the way", "different question").

    These patterns are high-precision — if matched, no LLM call is needed.
    """
    return bool(_EXPLICIT_SWITCH_RE.search(query))


# ═══════════════════════════════════════════════════════════════════════════════
# CONTEXT EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════════


def _extract_last_assistant_snippet(
    conversation_history: list[dict],
    max_chars: int = _CONTEXT_SNIPPET_CHARS,
) -> str:
    """
    Find the most recent assistant turn and return its first max_chars
    characters as the topic-context for the classifier.

    Returns "" if no assistant turn exists.
    """
    for turn in reversed(conversation_history):
        if turn.get("role") == "assistant":
            content = turn.get("content", "")
            if content:
                return content[:max_chars].rstrip()
    return ""


# ═══════════════════════════════════════════════════════════════════════════════
# STAGE 2 — LLM CLASSIFIER
# ═══════════════════════════════════════════════════════════════════════════════


def _parse_classifier_response(raw: str) -> bool:
    """
    Parse the Haiku classifier response into a bool.

    Accepts "SWITCH" (or any text starting with S/SWITCH) → True.
    Accepts "SAME" (or any text starting with SAME) → False.
    Anything else → False (fail-safe: assume no switch).
    """
    cleaned = raw.strip().upper()
    if cleaned.startswith("SWITCH"):
        return True
    return False


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ═══════════════════════════════════════════════════════════════════════════════


async def detect_topic_switch(
    query: str,
    conversation_history: Optional[list[dict]] = None,
) -> bool:
    """
    Determine whether the user's query represents a topic switch away from
    the subject discussed in the preceding conversation turns.

    Args:
        query:                The user's latest query.
        conversation_history: List of prior turns: [{"role": "user"|"assistant",
                              "content": str}, ...].  Most recent turn last.

    Returns:
        True  — topic switch detected; coreference resolution should be skipped.
        False — same topic or insufficient context; treat as follow-up.
    """
    # ── No history → first turn, nothing to switch from ──────────────────────
    if not conversation_history:
        return False

    # ── Stage 1: Explicit signal heuristic ───────────────────────────────────
    if _has_explicit_switch_signal(query):
        logger.info("topic_switch_explicit_signal", query_preview=query[:80])
        return True

    # ── Need prior assistant context to compare against ──────────────────────
    context_snippet = _extract_last_assistant_snippet(conversation_history)
    if not context_snippet:
        # No assistant turn to compare against → assume no switch
        return False

    # ── Cache lookup ─────────────────────────────────────────────────────────
    cached = _get_cached_switch(query, context_snippet)
    if cached is not None:
        logger.debug(
            "topic_switch_cache_hit",
            is_switch=cached,
            query_preview=query[:50],
        )
        return cached

    # ── Stage 2: LLM binary classifier ───────────────────────────────────────
    prompt = _SWITCH_PROMPT.format(context=context_snippet, query=query)

    try:
        raw_response, _ = await asyncio.wait_for(
            call_haiku(
                messages=[{"role": "user", "content": prompt}],
                max_tokens=5,   # "SAME" or "SWITCH" — nothing more needed
            ),
            timeout=3.0,
        )

        is_switch = _parse_classifier_response(raw_response)

        # Cache the result
        _cache_switch(query, context_snippet, is_switch)

        if is_switch:
            logger.info(
                "topic_switch_llm_detected",
                query_preview=query[:80],
                context_preview=context_snippet[:60],
            )
        else:
            logger.debug("topic_switch_llm_same", query_preview=query[:60])

        return is_switch

    except asyncio.TimeoutError:
        logger.warning("topic_switch_timeout", query_preview=query[:50])
        return False   # Fail-safe: assume no switch

    except Exception as e:
        logger.warning("topic_switch_failed", error=str(e), query_preview=query[:50])
        return False   # Fail-safe: assume no switch

