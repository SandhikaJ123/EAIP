"""
Follow-up Suggestion Service  —  Option C: Retrieval-First Generation

Generates follow-up suggestions that are 100% KB-grounded by:
1. Using the already-retrieved chunks from the main query (Layer 1 — zero extra cost)
2. Doing one secondary retrieval with a broadened topic query (Layer 2 — ~80ms)
3. Prompting the LLM to generate follow-ups ONLY from the chunk content shown

This prevents the LLM from hallucinating questions about topics that don't exist
in the knowledge base.

From AGENT.md §18 Tier 1 feature 7.
"""

import asyncio
import json
import re
from typing import TYPE_CHECKING, Optional

import structlog

from ..core.llm_client import call_haiku

if TYPE_CHECKING:
    from ..api.schemas.user import UserContext

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

MAX_SUGGESTIONS = 3
MAX_SUGGESTION_LENGTH = 60

# Minimum rerank score for a chunk to be included in followup context
CHUNK_CONFIDENCE_THRESHOLD = 0.25


# ═══════════════════════════════════════════════════════════════════════════════
# CHUNK HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def _deduplicate_chunks(chunks: list[dict]) -> list[dict]:
    """Remove duplicate chunks by chunk ID, preserving order."""
    seen: set[str] = set()
    result = []
    for chunk in chunks:
        cid = str(chunk.get("id", id(chunk)))
        if cid not in seen:
            seen.add(cid)
            result.append(chunk)
    return result


def _filter_chunks_by_confidence(chunks: list[dict]) -> list[dict]:
    """Keep only chunks above the minimum confidence threshold."""
    return [
        c for c in chunks
        if c.get("rerank_score", c.get("score", 0.0)) >= CHUNK_CONFIDENCE_THRESHOLD
    ]


def _build_secondary_query(primary_chunks: list[dict], original_query: str) -> str:
    """
    Build a broader secondary query to surface related KB content.

    Extracts document titles from the primary chunks and builds a
    topic-broadened query so the secondary retrieval returns adjacent
    content rather than the same chunks again.
    """
    titles: list[str] = []
    seen: set[str] = set()
    for chunk in primary_chunks[:3]:
        title = chunk.get("payload", {}).get("title", "").strip()
        if title and title not in seen:
            titles.append(title)
            seen.add(title)

    if titles:
        # Broaden to related policies / sections within the same document(s)
        return f"related sections overview {' '.join(titles[:2])}"
    return original_query


def _format_chunks_for_prompt(chunks: list[dict], max_chars: int = 2500) -> str:
    """Format retrieved chunks into a compact block for the LLM prompt."""
    parts = []
    total = 0
    for chunk in chunks:
        payload = chunk.get("payload", {})
        title = payload.get("title", payload.get("doc_name", "Unknown Document"))
        content = (chunk.get("content", "") or "")[:500].strip()
        if not content:
            continue
        part = f"[{title}]\n{content}"
        if total + len(part) > max_chars:
            break
        parts.append(part)
        total += len(part)
    return "\n\n---\n\n".join(parts) if parts else ""


# ═══════════════════════════════════════════════════════════════════════════════
# FOLLOW-UP GENERATION  —  OPTION C: RETRIEVAL-FIRST
# ═══════════════════════════════════════════════════════════════════════════════


async def generate_followups(
    answer: str,
    department: str,
    intent: Optional[str] = None,
    query: Optional[str] = None,
    conversation_history: Optional[list] = None,
    retrieved_chunks: Optional[list] = None,
    user: Optional["UserContext"] = None,
) -> list[str]:
    """
    Generate follow-up suggestions grounded in the knowledge base.

    Option C — Retrieval-First:
    - Layer 1: Use `retrieved_chunks` (already fetched by the main query, zero cost)
    - Layer 2: Secondary retrieval for adjacent KB content (~80ms)
    - LLM is only allowed to generate questions answerable from the chunks shown

    Falls back to intent-based templates if retrieval is unavailable.

    Args:
        answer: The AI's response text (used as fallback context)
        department: User's department
        intent: Detected intent
        query: Original user query
        conversation_history: Previous turns (FT-14)
        retrieved_chunks: Primary chunks from the main retrieval (Layer 1)
        user: UserContext for secondary retrieval (Layer 2)
    """
    # ── Determine whether retrieval-first path is available ──────────────────
    is_document_intent = intent and intent.startswith("doc_")
    can_do_retrieval = is_document_intent and user is not None and query

    combined_chunks: list[dict] = []

    if can_do_retrieval:
        try:
            from engines.document_engine import retrieve_chunks

            # Layer 1: Primary chunks (passed in from main query — already retrieved)
            primary: list[dict] = retrieved_chunks or []

            # Layer 1 fallback: If primary chunks weren't passed, fetch them
            if not primary:
                primary = await asyncio.wait_for(
                    retrieve_chunks(query, user, intent=intent or "doc_qa", top_k=5),
                    timeout=3.0,
                )

            # Layer 2: Secondary retrieval — broader query for adjacent content
            secondary_query = _build_secondary_query(primary, query)
            secondary: list[dict] = []
            if secondary_query != query:  # Only retrieve if query is meaningfully different
                secondary = await asyncio.wait_for(
                    retrieve_chunks(secondary_query, user, intent="doc_qa", top_k=4),
                    timeout=3.0,
                )

            # Merge, deduplicate, filter by confidence
            combined_chunks = _deduplicate_chunks(primary + secondary)
            combined_chunks = _filter_chunks_by_confidence(combined_chunks)

            logger.info(
                "followup_chunks_ready",
                primary_count=len(primary),
                secondary_count=len(secondary),
                combined_count=len(combined_chunks),
                secondary_query=secondary_query[:60],
            )
        except (asyncio.TimeoutError, Exception) as e:
            logger.warning("followup_retrieval_failed", error=str(e))
            combined_chunks = []

    # ── Build conversation context block (FT-14) ─────────────────────────────
    history_context = ""
    if conversation_history:
        recent = conversation_history[-3:]
        history_lines = [
            f"{t.get('role', 'user').upper()}: {t.get('content', '')[:100]}"
            for t in recent
            if t.get("role") in ("user", "assistant")
        ]
        if history_lines:
            history_context = "\nRecent conversation:\n" + "\n".join(history_lines) + "\n"

    # ── Choose prompt path based on chunk availability ───────────────────────
    if combined_chunks:
        chunk_text = _format_chunks_for_prompt(combined_chunks)
        prompt = f"""You are generating follow-up questions for a document Q&A system.

Original query: {query or 'N/A'}
{history_context}
The following are excerpts from the knowledge base that were used to answer this query:

{chunk_text}

Generate exactly 3 follow-up questions that are DIRECTLY and FULLY answerable using ONLY the content shown in the excerpts above.

STRICT RULES:
1. Every question MUST be answerable from the text excerpts shown — do NOT ask about topics not present in the excerpts
2. Questions must be specific (amounts, phases, dates, names, percentages) — NOT abstract concepts
3. Each question must be different from the original query and from each other
4. Maximum {MAX_SUGGESTION_LENGTH} characters per question
5. Include the document name in each question when helpful

GOOD: "What is the ZMW 10,000 limit in Xtenda?", "What does Phase 1 cover in the BRD?"
BAD: "How does risk management work?", "What are the compliance policies?" (too abstract, may not be in excerpts)

Return ONLY a JSON array: ["Q1?", "Q2?", "Q3?"]"""
    else:
        # Fallback: answer-anchored prompt for non-document intents (analytics, generation)
        prompt = f"""You are generating follow-up questions for an enterprise Q&A system.

Original query: {query or 'N/A'}
{history_context}
Response given to the user:
{answer[:1500]}

Generate exactly 3 follow-up questions about SPECIFIC CONCRETE items mentioned in the response above.

STRICT RULES:
1. ONLY ask about items explicitly stated in the response (amounts, dates, names, percentages, phases)
2. Do NOT ask about abstract concepts (compliance, risk, efficiency, operations) unless they are named specifically in the response
3. Maximum {MAX_SUGGESTION_LENGTH} characters per question

Return ONLY a JSON array: ["Q1?", "Q2?", "Q3?"]"""

    # ── Call LLM ─────────────────────────────────────────────────────────────
    try:
        logger.info(
            "followup_generation_starting",
            query=query[:50] if query else "N/A",
            chunk_grounded=bool(combined_chunks),
            chunk_count=len(combined_chunks),
        )

        response, _ = await asyncio.wait_for(
            call_haiku(
                messages=[{"role": "user", "content": prompt}],
                max_tokens=200,
            ),
            timeout=5.0,
        )

        suggestions = _parse_suggestions(response)

        logger.info(
            "followups_generated",
            department=department,
            intent=intent,
            count=len(suggestions),
            chunk_grounded=bool(combined_chunks),
            suggestions=suggestions,
        )

        return suggestions

    except asyncio.TimeoutError:
        logger.warning("followup_generation_timeout")
        return _get_fallback_suggestions(intent, department)

    except Exception as e:
        logger.error(
            "followup_generation_failed",
            error=str(e),
            error_type=type(e).__name__,
            department=department,
        )
        return _get_fallback_suggestions(intent, department)


# ═══════════════════════════════════════════════════════════════════════════════
# PARSING
# ═══════════════════════════════════════════════════════════════════════════════


def _parse_suggestions(response: str) -> list[str]:
    """Parse LLM response into list of suggestions."""
    response = response.strip()

    # Strip markdown code block if present
    if response.startswith("```"):
        lines = response.split("\n")
        response = "\n".join(lines[1:-1])

    try:
        suggestions = json.loads(response)
        if isinstance(suggestions, list):
            return [
                str(s).strip()[:MAX_SUGGESTION_LENGTH]
                for s in suggestions[:MAX_SUGGESTIONS]
                if s
            ]
    except json.JSONDecodeError:
        pass

    # Fallback: extract quoted question strings
    matches = re.findall(r'"([^"]+\?)"', response)
    if matches:
        return [m[:MAX_SUGGESTION_LENGTH] for m in matches[:MAX_SUGGESTIONS]]

    # Last resort: split by newlines and keep lines with a question mark
    lines = [l.strip() for l in response.split("\n") if "?" in l]
    return [l[:MAX_SUGGESTION_LENGTH] for l in lines[:MAX_SUGGESTIONS]]


# ═══════════════════════════════════════════════════════════════════════════════
# FALLBACKS
# ═══════════════════════════════════════════════════════════════════════════════


def _get_fallback_suggestions(intent: Optional[str], department: str) -> list[str]:
    """Intent-based fallback when generation or retrieval fails."""
    fallbacks = {
        "doc_qa": [
            "Can you elaborate on that?",
            "Show me related documents",
            "What are the key points?",
        ],
        "doc_summarise": [
            "Compare with other documents",
            "Extract the main requirements",
            "What changed from last version?",
        ],
        "data_query": [
            "Show this as a chart",
            "Export to Excel",
            "Compare with last month",
        ],
        "data_kpi": [
            "Show trend over time",
            "Break down by category",
            "Forecast next period",
        ],
        "data_trend": [
            "Predict next quarter",
            "What caused this pattern?",
            "Export this chart",
        ],
        "generate_testcases": [
            "Add edge cases",
            "Generate test plan",
            "Export to Excel",
        ],
    }
    return fallbacks.get(intent, [
        "Tell me more",
        "Show related information",
        "Export this data",
    ])


# ═══════════════════════════════════════════════════════════════════════════════
# ASYNC WRAPPERS
# ═══════════════════════════════════════════════════════════════════════════════


async def generate_followups_async(
    answer: str,
    department: str,
    intent: Optional[str] = None,
    query: Optional[str] = None,
    conversation_history: Optional[list] = None,
    retrieved_chunks: Optional[list] = None,
    user: Optional["UserContext"] = None,
    callback=None,
) -> list[str]:
    """
    Generate follow-ups in background (non-blocking).

    Called via asyncio.create_task() from the main pipeline so that
    follow-ups appear 1-2 seconds after the main answer.
    """
    suggestions = await generate_followups(
        answer=answer,
        department=department,
        intent=intent,
        query=query,
        conversation_history=conversation_history,
        retrieved_chunks=retrieved_chunks,
        user=user,
    )

    if callback:
        await callback(suggestions)

    return suggestions


def fire_and_forget_followups(
    answer: str,
    department: str,
    intent: Optional[str] = None,
    query: Optional[str] = None,
    retrieved_chunks: Optional[list] = None,
    user: Optional["UserContext"] = None,
) -> asyncio.Task:
    """
    Fire-and-forget follow-up generation.

    Returns a Task that can be awaited later if needed,
    but doesn't block the main response.

    Usage in pipeline:
        followup_task = fire_and_forget_followups(answer, dept, intent, user=user)
        # ... send main response ...
        suggestions = await followup_task  # if you need them later
    """
    return asyncio.create_task(
        generate_followups(
            answer=answer,
            department=department,
            intent=intent,
            query=query,
            retrieved_chunks=retrieved_chunks,
            user=user,
        )
    )


# ═══════════════════════════════════════════════════════════════════════════════
# INTENT-SPECIFIC TEMPLATES (seed material for future prompt tuning)
# ═══════════════════════════════════════════════════════════════════════════════


def get_intent_specific_prompts(intent: str) -> list[str]:
    """Get pre-defined prompt templates for common follow-up patterns."""
    templates = {
        "doc_qa": [
            "What's the policy on {topic}?",
            "Who is responsible for {action}?",
            "When was this last updated?",
        ],
        "doc_compare": [
            "What are the main differences?",
            "Which version is more recent?",
            "Show me the conflict points",
        ],
        "data_query": [
            "Filter by {category}",
            "Show as percentage breakdown",
            "Compare with previous period",
        ],
        "data_kpi": [
            "What's driving this metric?",
            "Show historical trend",
            "Break down by department",
        ],
        "data_forecast": [
            "What assumptions were used?",
            "Show confidence intervals",
            "Factor in seasonal trends",
        ],
        "generate_testcases": [
            "Add negative test cases",
            "Include boundary conditions",
            "Generate for another module",
        ],
    }
    return templates.get(intent, [])

