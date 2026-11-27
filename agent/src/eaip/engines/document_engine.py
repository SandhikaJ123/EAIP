"""
Document Intelligence Engine (RAG) - AI Enhanced

Handles document search, retrieval, and question answering with maximum intelligence.
Uses hybrid search: semantic (vector) + BM25 (keyword) + AI rewriting.

AI-Enhanced Pipeline:
1. Query understanding & rewriting (LLM-powered prompt refactoring)
2. Entity extraction
3. Smart document matching
4. Hybrid search (vector + BM25)
5. AI-powered reranking
6. Access control filtering
7. Injection detection
8. Context-aware generation with citations
"""

from pathlib import Path
from typing import Optional
import asyncio
import structlog

from sqlalchemy.orm import Session

from ..db.models import Document
from ..core.llm_client import call_haiku, call_sonnet, LLMMessage, get_fallback_info, clear_fallback_context
from ..core.scope_resolver import UserContext
from ..core.security import scan_text, build_safe_system_prompt, FLAG_PREFIX
from ..core.knowledge_loader import get_enhanced_system_prompt, get_conversational_rules
from ..core.hyde import should_use_hyde, generate_hyde_passage
from ..core.hybrid_search import hybrid_search_with_fusion, search_with_query_expansion
from ..core.query_decomposer import decompose_query  # Phase 10: Query decomposition
from ..core.grounding_check import verify_grounding, add_grounding_caveat
from ..core.query_expansion import expand_query_for_retrieval, is_complex_query
from ..core.contextual_compression import compress_context, should_compress
from ..core.cross_encoder_rerank import rerank_chunks as enhanced_rerank
from ..core.query_router import route_query, adjust_strategy_for_context
from ..core.citation_extraction import (
    extract_citations, 
    add_citation_links, 
    format_citations_block,
    generate_inline_citations,
    highlight_unsupported_claims,
)
from ..core.parent_child_retrieval import retrieve_with_parent_context, merge_overlapping_chunks
from ..core.conversation_memory import compress_conversation_history, extract_key_entities
from ..core.conflict_detector import check_for_conflicts
from ..core.freshness_score import apply_freshness_to_chunks, get_freshness_summary
from ..core.user_memory import get_relevant_memories, format_memories_for_prompt
# Phase 11: Hallucination Detection
from ..core.hallucination_detection import (
    check_kb_coverage,
    build_i_dont_know_response,
    verify_response_grounding,
    calibrate_confidence,
    add_confidence_indicator,
    add_hallucination_warning,
    ENABLE_PRE_CHECK,
    ENABLE_POST_CHECK,
    ENABLE_I_DONT_KNOW,
)
# Phase 12: Agentic Multi-Step Reasoning
from ..core.agentic_reasoning import (
    run_agentic_reasoning,
    should_use_agentic_reasoning,
    QueryComplexity,
)
from ..core.query_rewriter import rewrite_query  # Phase 14: Query rewriting for retrieval
from ..config import get_settings

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# STATUS HELPER - Emits progress updates for real-time UI feedback
# ═══════════════════════════════════════════════════════════════════════════════
async def _emit_progress(status_queue: Optional[asyncio.Queue], message: str, detail: str = None):
    """Safely emit a progress status to the queue if provided."""
    if status_queue is not None:
        try:
            status_queue.put_nowait({"status": message, "detail": detail})
        except asyncio.QueueFull:
            pass  # Queue full, skip this update


# Feature flags
ENABLE_AGENTIC_REASONING = True  # Phase 12: Enable multi-step reasoning for complex queries
ENABLE_QUERY_REWRITING = False   # Phase 14: Rewriter harm detection (OFF until staging validated)

# Retrieval confidence thresholds (raised to reduce irrelevant responses)
RETRIEVAL_CONFIDENCE_THRESHOLD = 0.45  # Minimum score to use a chunk
RETRIEVAL_WARN_THRESHOLD = 0.60        # Below this, add uncertainty warning
RETRIEVAL_REFUSE_THRESHOLD = 0.30      # Below this, refuse to answer from this context

# Discovery Gate thresholds
DISCOVERY_AUTO_SKIP_MAX_DOCS   = 3     # ≤ this many candidates → skip gate if confident
DISCOVERY_AUTO_SKIP_MIN_SCORE  = 0.70  # auto-skip only when top candidate ≥ this score
DISCOVERY_MAX_CANDIDATES       = 15    # cap shown to user

# Uncertainty caveats
_UNCERTAINTY_CAVEAT = (
    "\n\n---\n⚠️ *Confidence is moderate on this answer — "
    "please verify against the source document before acting on it.*"
)

# Template for keyword search responses (when user types just a name/term)
_KEYWORD_SEARCH_RESPONSE = """I found a document matching **"{search_term}"**:

📄 **{doc_title}**
{doc_description}

**What would you like to know?**

I can help you with:
- 📋 **Overview**: Get a summary of the document
- 🔍 **Specific topics**: Ask about particular sections or information
- 📊 **Key points**: List the main highlights
- ❓ **Details**: Ask any specific question about the content

Just ask your question, and I'll find the relevant information for you!"""

_KEYWORD_SEARCH_MULTIPLE = """<h2><strong>📄 Document Search Results</strong></h2>

<p>I found <strong>{count} documents</strong> matching <strong>"{search_term}"</strong>:</p>

{doc_list}

<hr>

<h3><strong>What would you like to do?</strong></h3>
<table>
  <thead>
    <tr><th>Option</th><th>Action</th></tr>
  </thead>
  <tbody>
    <tr><td>Ask about a specific document</td><td>"Tell me about [document name]"</td></tr>
    <tr><td>Search across all</td><td>Ask a question, and I'll search all results</td></tr>
    <tr><td>Quick select</td><td>Say "the first one" or "option 2"</td></tr>
  </tbody>
</table>

<p>💡 <em>Tip: Be specific in your questions for better results!</em></p>"""

_LOW_RELEVANCE_RESPONSE = """<h2><strong>⚠️ Limited Results Found</strong></h2>

<p>I found some documents, but they may not directly address your question about <strong>"{query_topic}"</strong>.</p>

<h3><strong>Documents Found</strong></h3>
{found_docs}

<h3><strong>Suggestions to Get Better Results</strong></h3>
<table>
  <thead>
    <tr><th>Approach</th><th>Example</th></tr>
  </thead>
  <tbody>
    <tr><td>Be More Specific</td><td>Include exact terms: "annual leave approval process"</td></tr>
    <tr><td>Reference a Document</td><td>"What does <strong>[Doc Name]</strong> say about [topic]?"</td></tr>
    <tr><td>Browse Available</td><td>Ask "What documents are available?"</td></tr>
  </tbody>
</table>

<hr>
<p>📋 <em>If this information should exist, contact your document administrator.</em></p>"""

_NO_RESULTS_TEMPLATE = """<h2><strong>🔍 No Matching Documents Found</strong></h2>

<p>I searched the knowledge base but couldn't find documents matching your query.</p>

<h3><strong>Try These Alternatives</strong></h3>
<table>
  <thead>
    <tr><th>Approach</th><th>Example</th></tr>
  </thead>
  <tbody>
    <tr><td>Use specific terms</td><td>Exact policy names, section titles, document types</td></tr>
    <tr><td>Browse available docs</td><td>Ask: <em>"What documents are available?"</em></td></tr>
    <tr><td>Check by category</td><td>"Show me all HR documents" or "List Finance policies"</td></tr>
  </tbody>
</table>

<h3><strong>Still Can't Find It?</strong></h3>
<ul>
  <li>✅ Verify you have access permissions for the document</li>
  <li>✅ Contact your document administrator to confirm the document is indexed</li>
  <li>✅ Try searching with alternative keywords or document titles</li>
</ul>

<hr>
<p>💡 <em>Need help? Ask "What can you help me with?" for guidance.</em></p>"""


import re
from collections import defaultdict


def _merge_decomposed_results(
    chunk_lists: list[list[dict]],
    top_k: int = 10,
    rrf_k: int = 60,
) -> list[dict]:
    """
    Merge results from multiple sub-query searches using Reciprocal Rank Fusion.
    
    Phase 10: Used when a complex query is decomposed into sub-queries.
    Each sub-query retrieves relevant chunks, and this function merges them
    to provide comprehensive coverage across all aspects of the original query.
    
    Args:
        chunk_lists: List of chunk lists, one per sub-query
        top_k: Maximum number of merged results to return
        rrf_k: RRF constant (higher = more equal weighting across ranks)
    
    Returns:
        Merged and deduplicated list of chunks sorted by RRF score
    """
    if not chunk_lists:
        return []
    
    if len(chunk_lists) == 1:
        return chunk_lists[0][:top_k]
    
    # Calculate RRF scores
    rrf_scores = defaultdict(float)
    chunk_map = {}
    
    for chunk_list in chunk_lists:
        for rank, chunk in enumerate(chunk_list, start=1):
            # Use chunk ID or construct one from doc_id + text hash
            chunk_id = chunk.get("id") or f"{chunk.get('doc_id', '')}_{hash(chunk.get('text', '')[:100])}"
            
            # RRF formula: 1 / (k + rank)
            rrf_scores[chunk_id] += 1.0 / (rrf_k + rank)
            
            # Keep chunk with best individual score if duplicate
            if chunk_id not in chunk_map:
                chunk_map[chunk_id] = chunk
            else:
                existing_score = chunk_map[chunk_id].get("vector_score", 0) or chunk_map[chunk_id].get("rerank_score", 0)
                new_score = chunk.get("vector_score", 0) or chunk.get("rerank_score", 0)
                if new_score > existing_score:
                    chunk_map[chunk_id] = chunk
    
    # Sort by RRF score and take top_k
    sorted_ids = sorted(rrf_scores.keys(), key=lambda x: rrf_scores[x], reverse=True)
    
    merged = []
    for chunk_id in sorted_ids[:top_k]:
        chunk = chunk_map[chunk_id].copy()
        chunk["decomposition_rrf_score"] = rrf_scores[chunk_id]
        merged.append(chunk)
    
    return merged


def _deduplicate_sources(chunks: list[dict], max_sources: int = 3) -> list[dict]:
    """
    Deduplicate sources by doc_id, keeping the highest confidence entry for each document.
    
    Args:
        chunks: List of chunk dictionaries with doc_id, doc_name, rerank_score, etc.
        max_sources: Maximum number of unique sources to return
    
    Returns:
        List of deduplicated source dictionaries
    """
    seen_docs = {}
    
    for chunk in chunks:
        doc_id = chunk.get("doc_id")
        if not doc_id:
            continue
            
        confidence = chunk.get("rerank_score", 0) or chunk.get("confidence", 0)
        
        if doc_id not in seen_docs:
            seen_docs[doc_id] = {
                "doc_id": doc_id,
                "doc_name": chunk.get("doc_name"),
                "section": chunk.get("section"),
                "confidence": confidence,
                "summary": chunk.get("text", "")[:200] if chunk.get("text") else "",
                "access_level": chunk.get("access_level"),
                "age_days": chunk.get("age_days", -1),
                "age_display": chunk.get("age_display", "unknown"),
            }
        elif confidence > seen_docs[doc_id].get("confidence", 0):
            # Update with higher confidence entry
            seen_docs[doc_id].update({
                "confidence": confidence,
                "section": chunk.get("section"),
                "summary": chunk.get("text", "")[:200] if chunk.get("text") else "",
            })
    
    # Sort by confidence descending and take top max_sources
    sources = sorted(seen_docs.values(), key=lambda x: x.get("confidence", 0), reverse=True)
    return sources[:max_sources]


def _find_mentioned_document(query: str, docs: list) -> Optional[Document]:
    """
    Check if the query mentions a specific document by name.
    
    Returns the Document if found, None otherwise.
    """
    query_lower = query.lower()
    
    best_match = None
    best_score = 0
    
    for doc in docs:
        title_lower = doc.title.lower()
        
        # Check for exact or partial title match
        # Remove common suffixes like (1), (2), etc. for matching
        title_clean = title_lower.replace("(1)", "").replace("(2)", "").replace("(3)", "").strip()
        title_words = set(title_clean.replace("_", " ").replace("-", " ").split())
        
        # Score based on how many title words appear in the query
        score = 0
        for word in title_words:
            if len(word) > 2 and word in query_lower:
                score += 1
        
        # Exact title match (or close to it)
        if title_lower in query_lower or title_clean in query_lower:
            score = 100  # High score for exact match
        
        # Check for partial matches like "PersonalLoan" or "Vela Policies"
        if any(part in query_lower for part in title_lower.split()):
            if len(title_lower.split()[0]) > 3:  # Significant word
                score = max(score, 50)
        
        if score > best_score:
            best_score = score
            best_match = doc
    
    # Only return if we have a reasonable match
    if best_score >= 2:
        return best_match
    
    return None


def _refers_to_selected_document(query: str) -> bool:
    """
    Check if the query refers to a selected/current/attached document using natural language.
    
    Recognizes phrases like:
    - "the selected document"
    - "current document"
    - "attached file"
    - "chosen doc"
    - "this document"
    - "the document I selected"
    - etc.
    """
    query_lower = query.lower()
    
    # Patterns that indicate reference to a selected/current document
    reference_patterns = [
        # Direct references
        r'\b(the\s+)?(selected|current|attached|chosen|picked|this)\s+(document|doc|file|pdf|attachment)s?\b',
        r'\b(document|doc|file|pdf)\s+i\s+(selected|chose|picked|attached)\b',
        r'\bmy\s+(selected|current|attached)\s+(document|doc|file)s?\b',
        r'\babove\s+(document|doc|file|selection)s?\b',
        r'\bwhat\s+i\s+(selected|chose|attached)\b',
        # Short references when context is clear
        r'\b(this|that)\s+(one|doc|document|file)\b',
        r'\b(the|these)\s+(attached|uploaded)\s*(files?|docs?|documents?)?\b',
        # Implicit references (brief about, summarize, etc. without specifying what)
        r'^(brief|summarize|summary|overview|explain|describe|tell\s+me)\s+(about|of)?\s*(it|this|the\s+doc(ument)?)?$',
        r'^what\s+(is|does)\s+(it|this)\s+(about|contain|say)\b',
        r'^(brief|summarize|summary)\s*(about)?\s*$',  # Just "brief" or "summarize"
    ]
    
    for pattern in reference_patterns:
        if re.search(pattern, query_lower):
            logger.info("detected_selected_document_reference", query=query[:50], pattern=pattern)
            return True
    
    return False


def _is_comparison_intent(query: str) -> bool:
    """
    Check if the query is asking for a comparison between documents.
    
    Recognizes phrases like:
    - "compare these documents"
    - "what are the differences"
    - "how do they differ"
    - "similarities between"
    - "vs" or "versus"
    - "contrast"
    - etc.
    """
    query_lower = query.lower()
    
    comparison_patterns = [
        # Direct comparison words
        r'\b(compare|comparison|comparing)\b',
        r'\b(difference|differences|differ|different)\b',
        r'\b(similar|similarities|similarity)\b',
        r'\b(contrast|contrasting)\b',
        r'\b(vs|versus|v\.s\.)\b',
        # Comparison phrases
        r'\bhow\s+(do|are)\s+(they|these|the\s+docs?)\s+(differ|different|compare)\b',
        r'\bwhat\s+(are|is)\s+the\s+(difference|similarities|comparison)\b',
        r'\b(common|shared|same)\s+(between|across|in)\b',
        r'\b(between|across)\s+(these|the|both)\s+(document|doc|file)s?\b',
        r'\bboth\s+(document|doc|file)s?\b',
        r'\b(match|matching|overlap|overlapping)\b',
        r'\bside\s+by\s+side\b',
        r'\bhead\s+to\s+head\b',
        r'\bpros?\s+(and|&)\s+cons?\b',
        # Implicit comparison (when multiple docs selected)
        r'\bhow\s+do\s+they\b',
        r'\bwhat\'?s?\s+the\s+diff\b',
    ]
    
    for pattern in comparison_patterns:
        if re.search(pattern, query_lower):
            logger.info("detected_comparison_intent", query=query[:50], pattern=pattern)
            return True
    
    return False


async def _run_discovery_gate(
    query: str,
    user: UserContext,
    db: Session,
    raw_query: Optional[str] = None,
    topic_query: Optional[str] = None,  # topic-only string for embedding (strips org names)
    context_department: Optional[str] = None,  # UI-selected department — narrows discovery scope
    document_keywords: Optional[list[str]] = None,  # NEW: LLM-extracted doc title keywords
) -> tuple[list[dict], str]:
    """
    Run document-level discovery when no documents are pre-selected.

    Returns:
      (candidates, decision) where decision is one of:
        "skip"     — high-confidence, few docs, proceed with RAG using these doc_ids
        "confirm"  — show confirmation card to user
        "empty"    — nothing found
    """
    from ..core.hybrid_search import discover_relevant_documents

    try:
        # Use topic-only query for embedding when available — prevents org/company
        # names from dominating the vector and returning wrong documents.
        # E.g. "sysarc leave policy" → embed "leave policy" only.
        # Fallback to full query if topic_query is absent.
        _embed_str = topic_query.strip() if topic_query and topic_query.strip() else query
        if topic_query and topic_query.strip():
            logger.info("discovery_using_topic_query",
                        topic=topic_query[:60], full=query[:60])
        embedding = await embed_query(_embed_str)
        # When a topic-only query is available, use it for SQL title matching too
        # so that "sysarc leave policy" → title search for "leave policy" not "sysarc".
        # Fall back to raw_query when no topic stripping was done.
        _meta_str = topic_query.strip() if topic_query and topic_query.strip() else raw_query
        # When user has explicitly selected a department in the UI, restrict discovery
        # to that department only — prevents S&M/other-dept docs flooding BA-dept queries.
        _dept_filter = [context_department] if _allowed_context_department(context_department, user) else user.permitted_departments
        candidates = await discover_relevant_documents(
            query=query,
            query_embedding=embedding,
            db=db,
            department_filter=_dept_filter,
            access_level_filter=user.permitted_levels,
            top_n=DISCOVERY_MAX_CANDIDATES,
            metadata_query=_meta_str,
        )
    except Exception as e:
        logger.warning("discovery_gate_failed", error=str(e))
        return [], "skip"   # fail-open: fall through to normal RAG

    if not candidates:
        # Standard threshold (0.35) found nothing.  Retry with a much lower
        # threshold (0.10) — this surfaces documents that have ANY semantic
        # overlap with the query even if weak.  Present as a "confirm" card
        # so the user can pick the right one rather than hit a dead end.
        try:
            _weak_candidates = await discover_relevant_documents(
                query=query,
                query_embedding=embedding,
                db=db,
                department_filter=_dept_filter,   # honour context_department in fallback too
                access_level_filter=user.permitted_levels,
                top_n=5,
                min_score=0.10,
                metadata_query=raw_query,
            )
            if _weak_candidates:
                for c in _weak_candidates:
                    c["match_reason"] = "weak semantic match — please confirm"
                logger.info(
                    "discovery_gate_weak_match_confirm",
                    count=len(_weak_candidates),
                    top_score=_weak_candidates[0]["relevance_score"],
                )
                return _weak_candidates, "confirm"
        except Exception as _fe:
            logger.warning("discovery_gate_weak_retry_failed", error=str(_fe))

        # No candidates found at all - return "empty" so user gets proper feedback
        # instead of irrelevant results from generic semantic search
        logger.info("discovery_gate_no_candidates_at_all")
        return [], "empty"

    top_score = candidates[0]["relevance_score"]

    # Auto-skip: single result → always proceed, no ambiguity to resolve
    if len(candidates) == 1:
        logger.info("discovery_auto_skip_single", top_score=top_score, top_doc=candidates[0]["title"])
        return candidates, "skip"

    # ═══════════════════════════════════════════════════════════════════════════
    # ENHANCEMENT: Title-matching shortcut for obvious document references
    # If query explicitly mentions a document title (e.g., "leave policy 2026"),
    # auto-select that document without requiring user confirmation.
    # This prevents the discovery gate from triggering on clear-intent queries.
    # ═══════════════════════════════════════════════════════════════════════════
    _lookup_query = (raw_query or query).lower()
    
    # Extract meaningful words from query (ignore common stop words)
    _stop_words = {"what", "is", "the", "for", "how", "many", "does", "do", "can", "you",
                   "tell", "me", "about", "in", "of", "a", "an", "to", "and", "are", "show"}
    _query_words = [w for w in _lookup_query.split() if w not in _stop_words and len(w) > 2]
    
    # ═══════════════════════════════════════════════════════════════════════════
    # ENHANCEMENT: Use LLM-extracted document_keywords for smarter title matching
    # document_keywords are curated multi-word phrases from QueryUnderstanding,
    # specifically designed to match document titles (e.g., "leave policy", "code of ethics")
    # ═══════════════════════════════════════════════════════════════════════════
    _doc_keywords = [kw.lower() for kw in (document_keywords or []) if kw and len(kw) > 2]
    if _doc_keywords:
        logger.info("discovery_using_doc_keywords", keywords=_doc_keywords)
    
    # Check for title matches - if query words significantly match a doc title
    _title_matched = []
    for c in candidates:
        _title_lower = c["title"].lower()
        _title_words = _title_lower.replace("-", " ").replace("_", " ").split()
        
        # Primary: LLM-curated document_keywords (multi-word phrase matching)
        # These get +2 bonus per match since they're pre-processed by the LLM
        _keyword_match_count = sum(2 for kw in _doc_keywords if kw in _title_lower)
        
        # Secondary: Raw query word matching (single words)
        _word_match_count = sum(1 for qw in _query_words if qw in _title_lower or any(qw in tw for tw in _title_words))
        
        _match_count = _keyword_match_count + _word_match_count
        
        # Strong match: LLM keyword matches OR at least 2 query words OR single unique word
        if _keyword_match_count > 0 or _match_count >= 2 or (len(_query_words) == 1 and _query_words[0] in _title_lower):
            _title_matched.append((c, _match_count))
    
    if _title_matched:
        # Sort by match count descending
        _title_matched.sort(key=lambda x: x[1], reverse=True)
        _best_match = _title_matched[0]
        # If clear winner (highest match count with good margin), auto-select
        if len(_title_matched) == 1 or _best_match[1] > _title_matched[1][1]:
            logger.info("discovery_title_match_shortcut",
                        title=_best_match[0]["title"],
                        match_count=_best_match[1],
                        query_words=_query_words,
                        doc_keywords=_doc_keywords)  # NEW: Show LLM-extracted keywords
            return [_best_match[0]], "skip"
        else:
            # Multiple equally strong matches - narrow candidates but still confirm
            _top_count = _best_match[1]
            _equal_matches = [c for c, cnt in _title_matched if cnt == _top_count]
            if len(_equal_matches) < len(candidates):
                candidates = _equal_matches
                top_score = candidates[0]["relevance_score"]
                logger.info("discovery_title_match_narrowed",
                            count=len(candidates),
                            match_count=_top_count,
                            doc_keywords=_doc_keywords)  # NEW: Show LLM-extracted keywords

    # Named-entity shortcut: if the query explicitly names a specific bank/document,
    # narrow candidates to that entity and auto-proceed — no disambiguation needed.
    # Handles queries like "sections under Decision Making in DLB SRS" when 4 BA docs exist.
    _entity_map = {
        "dlb": ["dlb", "dhanlaxmi"],
        "iob": ["iob", "indian overseas"],
        "kgb": ["kgb", "karnataka gramin", "karnataka grameena"],
    }
    for _bank_code, _keywords in _entity_map.items():
        if any(_kw in _lookup_query for _kw in _keywords):
            _named = [c for c in candidates if any(_kw in c["title"].lower() for _kw in _keywords)]
            if len(_named) == 1:
                logger.info("discovery_named_entity_shortcut",
                            bank=_bank_code, doc=_named[0]["title"])
                return _named, "skip"
            elif _named:
                # Multiple docs match the named entity — narrow then re-apply thresholds
                candidates = _named
                top_score = candidates[0]["relevance_score"]
                logger.info("discovery_named_entity_narrowed",
                            bank=_bank_code, count=len(candidates))
                break

    # Auto-skip: few high-confidence candidates → proceed with RAG
    if len(candidates) <= DISCOVERY_AUTO_SKIP_MAX_DOCS and top_score >= DISCOVERY_AUTO_SKIP_MIN_SCORE:
        logger.info(
            "discovery_auto_skip",
            count=len(candidates),
            top_score=top_score,
            top_doc=candidates[0]["title"],
        )
        return candidates, "skip"

    # Show confirmation card
    logger.info(
        "discovery_confirmation_required",
        count=len(candidates),
        top_score=top_score,
    )
    return candidates, "confirm"


async def document_query(
    query: str,
    user: UserContext,
    db: Session,
    context_doc_id: Optional[str] = None,
    context_doc_ids: Optional[list[str]] = None,
    context_department: Optional[str] = None,
    intent: str = "doc_qa",
    conversation_history: Optional[list] = None,
    raw_query: Optional[str] = None,  # pre-enrichment query for discovery metadata matching
    discovery_topic: Optional[str] = None,  # topic-only query for discovery embedding (no org names)
    document_keywords: Optional[list[str]] = None,  # NEW: LLM-extracted doc title keywords for title matching
    status_queue: Optional[asyncio.Queue] = None,  # Real-time progress updates
) -> dict:
    """
    Process a document-related query using RAG.
    
    Args:
        query: User's question
        user: User context for access control
        db: Database session
        context_doc_id: Legacy - optional specific document to query
        context_doc_ids: Multiple document IDs to scope query to
        context_department: Department to scope query to
        intent: Query intent classification
        conversation_history: Previous messages for context (may be compressed)
    
    Pipeline:
    1. Query rewriting for better retrieval
    2. Hybrid search (vector + BM25)
    3. Reranking
    4. Access control filtering
    5. Injection scanning
    6. Generation with retrieved context
    """
    logger.info("document_query_START", 
                query=query[:100], 
                intent=intent, 
                context_doc_id=context_doc_id,
                context_doc_ids=context_doc_ids,
                context_department=context_department,
                num_words=len(query.split()))
    
    result = {
        "answer": "",
        "sources": [],
        "citations": [],
        "retrieval_confidence": 0.0,
        "low_confidence": False,
        "faithfulness_score": 1.0,
        "hallucination_risk": False,
        "cost_usd": 0.0,
        "query_type": "factual",
    }

    # The question to ANSWER is what the user typed (raw_query), not the enriched
    # version used for searching. The enriched version adds extra topics
    # ("including X, Y, Z"), which made answers list unasked topics as "not found".
    _answer_question = raw_query.strip() if raw_query and raw_query.strip() else query
    logger.info("answer_question_selected",
                used_original=bool(raw_query and raw_query.strip()),
                answer_question=_answer_question[:80])

    try:
        settings = get_settings()

        # ═══════════════════════════════════════════════════════════════════════════
        # FAST PATH: keyword_search — pure title match, no embeddings needed
        # MUST run before the discovery gate to avoid a wasted Ollama embed call
        # (remote Ollama at 192.168.0.119 can add 60–180 s on timeout/cold-start).
        # ═══════════════════════════════════════════════════════════════════════════
        if intent == "keyword_search" and not context_doc_ids and not context_doc_id:
            dept_filter_ks = user.permitted_departments if not user.is_super_admin else None
            ks_query = db.query(Document).filter(Document.status == "indexed")
            if dept_filter_ks and "*" not in dept_filter_ks:
                ks_query = ks_query.filter(Document.department.in_(dept_filter_ks))
            if user.permitted_levels:
                # Handle both string ('L1') and integer (1) permitted_levels
                str_levels_ks = [
                    lvl if isinstance(lvl, str) and lvl.startswith('L') else f"L{lvl}"
                    for lvl in user.permitted_levels
                ]
                ks_query = ks_query.filter(Document.access_level.in_(str_levels_ks))
            all_docs_ks = ks_query.all()

            query_lower_ks = query.lower()
            # Content tokens only (length > 2) — avoids matching on "a", "of", etc.
            _ks_tokens = [t for t in query_lower_ks.split() if len(t) > 2]

            matching_docs_ks = [
                d for d in all_docs_ks
                if query_lower_ks in d.title.lower() or any(
                    t in d.title.lower() for t in _ks_tokens
                )
            ]

            if matching_docs_ks:
                # ── Score + rank by relevance before presenting ──────────────────
                # Exact phrase match > multi-token match > single-token match.
                # This prevents a single org-name token ("sysarc") from pushing
                # unrelated docs above the actually relevant document.
                def _ks_score(doc: "Document") -> float:
                    tl = doc.title.lower()
                    if query_lower_ks in tl:           # exact full-phrase hit
                        return 1.0
                    hits = sum(1 for t in _ks_tokens if t in tl)
                    return 0.6 + 0.1 * min(hits, 4)   # 0.7=1tok, 0.8=2tok, 0.9=3tok

                matching_docs_ks.sort(key=_ks_score, reverse=True)

                logger.info(
                    "keyword_search_fast_path",
                    query=query,
                    count=len(matching_docs_ks),
                    titles=[d.title for d in matching_docs_ks[:3]],
                )
                if len(matching_docs_ks) == 1:
                    doc = matching_docs_ks[0]
                    doc_description = (
                        f"*{doc.department or 'General'}* • "
                        f"Uploaded {doc.created_at.strftime('%b %d, %Y') if doc.created_at else 'recently'}"
                    )
                    result["answer"] = _KEYWORD_SEARCH_RESPONSE.format(
                        search_term=query,
                        doc_title=doc.title,
                        doc_description=doc_description,
                    )
                    result["sources"] = [{
                        "doc_id": doc.doc_id,
                        "doc_name": doc.title,
                        "section": "Document Overview",
                        "confidence": 1.0,
                        "summary": f"Document matching your search for '{query}'",
                        "access_level": doc.access_level,
                    }]
                else:
                    # Multiple matches → return doc_candidates so frontend shows
                    # the DocCandidatesCard checkbox UI (same as discovery gate confirm)
                    result["doc_candidates"] = [
                        {
                            "doc_id":        d.doc_id,
                            "title":         d.title,
                            "department":    d.department or "",
                            "file_type":     d.file_type or "",
                            "relevance_score": round(_ks_score(d), 2),
                            "match_reason":  f"title match: '{query}'",
                        }
                        for d in matching_docs_ks[:5]
                    ]
                    result["answer"] = ""   # frontend renders DocCandidatesCard
                    result["engine"] = "document"
                    result["intent"] = "keyword_search"
                result["retrieval_confidence"] = 0.95
                return result
            # No title match → fall through to full RAG (discovery gate will run)
            logger.info("keyword_search_no_title_match", query=query)

        # ═══════════════════════════════════════════════════════════════════════════
        # EXCEL GUARD: context docs are Excel files → can't RAG-search them here
        # ExcelQueryEngine handles Excel files; document_query only covers text docs.
        # When document_query is called directly with Excel context (e.g. follow-up
        # after a keyword_search result), redirect cleanly rather than hallucinating
        # "No source document provided" from an empty Qdrant result.
        # ═══════════════════════════════════════════════════════════════════════════
        _ctx_ids_for_excel = context_doc_ids or ([context_doc_id] if context_doc_id else [])
        if _ctx_ids_for_excel:
            _excel_ext = {'.xlsx', '.xls', '.xlsm', '.xlsb'}
            _excel_ft  = {'xlsx', 'xls', 'xlsm', 'xlsb'}
            _ctx_docs  = db.query(Document).filter(Document.doc_id.in_(_ctx_ids_for_excel)).all()
            _all_excel = _ctx_docs and all(
                Path(d.file_path).suffix.lower() in _excel_ext
                or (d.file_type or "").lower().split(".")[-1] in _excel_ft
                or (d.file_type or "").lower().split("/")[-1] in _excel_ft
                for d in _ctx_docs
            )
            if _all_excel:
                # Signal to the caller (__init__.py) to re-route via ExcelQueryEngine
                result["answer"] = ""
                result["_redirect_to_excel"] = True
                result["sources"] = [
                    {"doc_id": d.doc_id, "doc_name": d.title,
                     "section": "Excel file", "confidence": 1.0,
                     "access_level": d.access_level}
                    for d in _ctx_docs
                ]
                logger.info("excel_redirect_from_document_query",
                            doc_ids=_ctx_ids_for_excel,
                            doc_names=[d.title for d in _ctx_docs])
                return result

        # ═══════════════════════════════════════════════════════════════════════════
        # DISCOVERY GATE: No documents selected → find relevant docs first
        # ═══════════════════════════════════════════════════════════════════════════
        if not context_doc_ids and not context_doc_id:
            disc_candidates, disc_decision = await _run_discovery_gate(
                query=query,
                user=user,
                db=db,
                raw_query=raw_query,
                topic_query=discovery_topic,
                context_department=context_department,
                document_keywords=document_keywords,  # NEW: Pass LLM-extracted doc title keywords
            )

            if disc_decision == "empty":
                result["answer"] = _NO_RESULTS_TEMPLATE
                return result

            elif disc_decision == "confirm":
                # Return candidates — frontend will show confirmation card
                result["doc_candidates"] = disc_candidates
                result["answer"] = ""          # no answer yet
                result["engine"] = "document"
                result["intent"] = "doc_qa"
                return result

            elif disc_decision == "skip":
                # Auto-selected: scope remaining pipeline to these docs
                context_doc_ids = [c["doc_id"] for c in disc_candidates]
                logger.info(
                    "discovery_auto_selected",
                    doc_ids=context_doc_ids,
                )
        # ═══════════════════════════════════════════════════════════════════════════
        
        # ═══════════════════════════════════════════════════════════════════════════
        # NOTE: Query understanding is now done at the process_query level
        # The query passed here is already enriched by the unified LLM understanding
        # ═══════════════════════════════════════════════════════════════════════════
        
        # Get document names first for context
        dept_filter = user.permitted_departments if not user.is_super_admin else None
        query_base = db.query(Document).filter(Document.status == "indexed")
        
        if dept_filter and "*" not in dept_filter:
            query_base = query_base.filter(Document.department.in_(dept_filter))
        
        if user.permitted_levels:
            # Handle both string ('L1') and integer (1) permitted_levels
            # Database stores access_level as 'L1', 'L2', 'L3', 'L4' strings
            str_levels = [
                lvl if isinstance(lvl, str) and lvl.startswith('L') else f"L{lvl}"
                for lvl in user.permitted_levels
            ]
            query_base = query_base.filter(Document.access_level.in_(str_levels))
        
        # Filter by context (selected documents from UI take priority)
        if context_doc_ids and len(context_doc_ids) > 0:
            query_base = query_base.filter(Document.doc_id.in_(context_doc_ids))
            logger.info("filtering_by_selected_docs", doc_ids=context_doc_ids)
        elif context_doc_id:
            query_base = query_base.filter(Document.doc_id == context_doc_id)
        
        docs = query_base.all()
        
        # Log selected documents
        if context_doc_ids and len(context_doc_ids) > 0:
            selected_doc_names = [doc.title for doc in docs]
            logger.info("selected_documents", names=selected_doc_names)
        
        # Step 0.5: Route query to optimal strategy
        strategy, routing_cost = await route_query(query, use_llm_classification=False)
        result["cost_usd"] += routing_cost
        result["query_type"] = strategy.query_type
        logger.debug("query_routed", query_type=strategy.query_type)
        
        # ═══════════════════════════════════════════════════════════════════════════
        # Phase 14: Query rewriting for retrieval optimisation
        # Rewritten query is used ONLY for search; original query goes to generation
        # ═══════════════════════════════════════════════════════════════════════════
        was_rewritten = False
        rewritten_query = query
        if ENABLE_QUERY_REWRITING:
            try:
                rewritten_query, was_rewritten = await rewrite_query(
                    query=query,
                    intent=intent,
                    department=context_department or getattr(user, "department", "") or "",
                )
                if was_rewritten:
                    logger.info(
                        "query_rewritten_for_retrieval",
                        original=query[:80],
                        rewritten=rewritten_query[:80],
                    )
            except Exception as e:
                logger.warning("query_rewrite_error", error=str(e))
                rewritten_query = query  # safe fallback

        result["was_rewritten"] = was_rewritten
        result["rewritten_query"] = rewritten_query if was_rewritten else None
        
        # Step 0.5: Compress conversation history if needed
        compressed_history = conversation_history
        if conversation_history and len(conversation_history) > 8:
            compressed_history, compress_cost = await compress_conversation_history(
                conversation_history,
                max_tokens=2000,
                preserve_last_n=4,
            )
            result["cost_usd"] += compress_cost
        
        if not docs:
            if context_doc_ids or context_doc_id:
                result["answer"] = """The selected document(s) could not be found or you don't have access to them.

Please try:
1. Click **[+ Files]** and select different documents
2. Check if the documents are still available
3. Contact your administrator if you believe you should have access"""
            else:
                result["answer"] = _NO_RESULTS_TEMPLATE
            return result
        
        # ═══════════════════════════════════════════════════════════════════════════
        # Phase 12: Agentic Multi-Step Reasoning for Complex Queries
        # Check if this query would benefit from agentic reasoning (calculations,
        # comparisons, multi-hop reasoning)
        # OPTIMIZATION: Skip agentic when docs are selected - direct RAG is faster
        # ═══════════════════════════════════════════════════════════════════════════
        has_selected_docs = bool(context_doc_ids or context_doc_id)
        if ENABLE_AGENTIC_REASONING and should_use_agentic_reasoning(query, intent) and not has_selected_docs:
            logger.info("using_agentic_reasoning", query=query[:100])
            
            try:
                # Create search function for the agent
                async def agent_search_fn(search_query: str) -> list[dict]:
                    """Search function for the agent to use."""
                    search_embedding = await embed_query(search_query)
                    return await hybrid_search_with_fusion(
                        query=search_query,
                        query_embedding=search_embedding,
                        department_filter=user.permitted_departments,
                        access_level_filter=user.permitted_levels,
                        top_k=8,
                        doc_id_filter=context_doc_ids or context_doc_id,
                    )
                
                # Run agentic reasoning
                agent_result = await run_agentic_reasoning(
                    query=query,
                    search_fn=agent_search_fn,
                )
                
                result["answer"] = agent_result.answer
                result["cost_usd"] += agent_result.cost_usd
                result["retrieval_confidence"] = agent_result.confidence
                result["agentic_reasoning"] = {
                    "steps_taken": agent_result.steps_taken,
                    "tools_used": agent_result.tools_used,
                    "reasoning_trace": agent_result.reasoning_trace,
                }
                
                # Add sources from agent's reasoning (if available)
                if hasattr(agent_result, 'sources') and agent_result.sources:
                    result["sources"] = agent_result.sources
                elif docs:
                    # Fallback to document metadata
                    result["sources"] = [
                        {
                            "doc_id": doc.doc_id,
                            "doc_name": doc.title,
                            "section": None,
                            "confidence": agent_result.confidence,
                            "summary": doc.description or "",
                            "access_level": doc.access_level,
                        }
                        for doc in docs[:3]
                    ]
                
                logger.info(
                    "agentic_reasoning_complete",
                    steps=agent_result.steps_taken,
                    tools=agent_result.tools_used,
                    confidence=agent_result.confidence,
                )
                
                return result
            
            except Exception as e:
                logger.warning("agentic_reasoning_failed", error=str(e))
                # Fall through to normal RAG pipeline
        
        # Step 1.5: Handle keyword search (user typed just a name/term, no question)
        # This provides a helpful "I found this document" response instead of trying to answer
        # DO NOT treat summary/brief requests as keyword search
        # DO NOT trigger when context_doc_ids already set (discovery gate resolved the doc)
        is_keyword_search = not (context_doc_ids or context_doc_id) and (
            intent == "keyword_search" or (
                len(query.split()) <= 3 and
                not any(w in query.lower() for w in [
                    "what", "how", "why", "when", "where", "tell", "show", "list", "find",
                    "brief", "summarize", "summary", "compare", "extract", "explain", "overview"
                ])
            )
        )
        
        if is_keyword_search:
            # Find documents matching the keyword - SCORE BY MATCH COUNT
            query_lower = query.lower()
            query_terms = [t for t in query_lower.split() if len(t) > 2]  # Ignore short words
            matching_docs = []
            
            for doc in docs:
                title_lower = doc.title.lower()
                # Count how many query terms match
                match_count = sum(1 for term in query_terms if term in title_lower)
                
                # Also check full phrase match (bonus)
                if query_lower in title_lower:
                    match_count += 2  # Bonus for full phrase match
                
                # Require at least one term to match
                if match_count > 0:
                    matching_docs.append((doc, match_count))
            
            # Sort by match count descending - documents matching MORE terms rank higher
            matching_docs.sort(key=lambda x: x[1], reverse=True)
            matching_docs = [doc for doc, _ in matching_docs]  # Drop scores
            
            if matching_docs:
                logger.info("keyword_search_found_docs", query=query, count=len(matching_docs),
                            top_doc=matching_docs[0].title if matching_docs else None)
                
                if len(matching_docs) == 1:
                    # Single document match - offer helpful response
                    doc = matching_docs[0]
                    doc_description = f"*{doc.department or 'General'}* • Uploaded {doc.created_at.strftime('%b %d, %Y') if doc.created_at else 'recently'}"
                    
                    result["answer"] = _KEYWORD_SEARCH_RESPONSE.format(
                        search_term=query,
                        doc_title=doc.title,
                        doc_description=doc_description,
                    )
                    result["sources"] = [{
                        "doc_id": doc.doc_id,
                        "doc_name": doc.title,
                        "section": "Document Overview",
                        "confidence": 1.0,
                        "summary": f"Document matching your search for '{query}'",
                        "access_level": doc.access_level,
                    }]
                    result["retrieval_confidence"] = 0.95
                    return result
                else:
                    # Multiple matches - list them
                    doc_list = "\n".join([
                        f"{i+1}. **{doc.title}** ({doc.department or 'General'})"
                        for i, doc in enumerate(matching_docs[:5])
                    ])
                    
                    result["answer"] = _KEYWORD_SEARCH_MULTIPLE.format(
                        count=len(matching_docs),
                        search_term=query,
                        doc_list=doc_list,
                    )
                    result["sources"] = [{
                        "doc_id": doc.doc_id,
                        "doc_name": doc.title,
                        "section": "Document List",
                        "confidence": 0.9,
                        "summary": f"Document matching '{query}'",
                        "access_level": doc.access_level,
                    } for doc in matching_docs[:3]]
                    result["retrieval_confidence"] = 0.90
                    return result

        # Step 1.5: Check if query mentions a specific document by name
        mentioned_doc = _find_mentioned_document(query, docs)
        if mentioned_doc:
            logger.info("document_mentioned_in_query", doc_id=mentioned_doc.doc_id, title=mentioned_doc.title)
            # Filter to only this document for more relevant results
            docs = [mentioned_doc]

        # ═══════════════════════════════════════════════════════════════════════════
        # SPECIAL HANDLING: Summary/Comparison of selected documents
        # When user wants to summarize or compare SELECTED documents, we should
        # retrieve ALL chunks from those documents, not do similarity search
        # NOTE: doc_qa uses similarity search WITH doc filter (not get_all_chunks)
        # ═══════════════════════════════════════════════════════════════════════════
        
        # Check if this is a summary/comparison request with selected docs
        # IMPORTANT: doc_qa should NOT use get_all_chunks - it needs targeted similarity search
        is_summary_of_selected = (
            intent in ["summary", "doc_summarise", "comparison", "compare", "doc_compare"] and 
            (context_doc_ids or context_doc_id)
        )
        
        logger.debug("summary_check", 
                    intent=intent, 
                    context_doc_ids=context_doc_ids,
                    context_doc_id=context_doc_id,
                    is_summary_of_selected=is_summary_of_selected)
        
        if is_summary_of_selected:
            logger.info("summary_of_selected_docs", 
                       intent=intent, 
                       doc_ids=context_doc_ids or [context_doc_id])
            
            # Get ALL chunks from the selected documents (no similarity filter)
            from ..core.hybrid_search import get_all_chunks_for_documents
            
            selected_ids = context_doc_ids if context_doc_ids else [context_doc_id]
            
            chunks = await get_all_chunks_for_documents(
                doc_ids=selected_ids,
                max_chunks_per_doc=50,  # Limit to avoid context overflow
            )
            # Take pieces from each selected file in turn, so the first file cannot
            # fill every slot and push the other files out of the summary/comparison.
            chunks = _interleave_by_document(chunks)
            
            logger.info("retrieved_all_chunks_for_summary", 
                       chunk_count=len(chunks) if chunks else 0)
            
            if chunks:
                # Set high confidence since we're using all content from selected docs
                result["retrieval_confidence"] = 1.0
                result["low_confidence"] = False
                
                # Skip to generation (no reranking needed for full document summary)
                answer, cost = await generate_with_context(_answer_question, chunks, user, intent, compressed_history, db)
                result["answer"] = answer
                result["cost_usd"] += cost
                
                # Add sources - deduplicate by doc_id (one entry per document)
                seen_docs = {}
                for chunk in chunks:
                    doc_id = chunk.get("doc_id")
                    if doc_id and doc_id not in seen_docs:
                        seen_docs[doc_id] = {
                            "doc_id": doc_id,
                            "doc_name": chunk.get("doc_name"),
                            "section": "Full Document",
                            "confidence": 1.0,
                            "summary": f"Document used for {intent}",
                            "access_level": chunk.get("access_level"),
                        }
                result["sources"] = list(seen_docs.values())
                
                return result
            else:
                # No chunks found - document might not be indexed in Qdrant
                doc_names = [doc.title for doc in docs if doc.doc_id in selected_ids]
                result["answer"] = f"""The selected document(s) are not indexed in the vector store yet.

**Document(s):** {', '.join(doc_names) if doc_names else 'Unknown'}
**IDs:** {', '.join(selected_ids[:3])}{'...' if len(selected_ids) > 3 else ''}

**This means:**
- The document metadata exists but text chunks haven't been processed
- Vector embeddings were not created

**To fix:**
1. Go to **Documents** page
2. Find the document and click **Reprocess** 
3. Wait for processing to complete (status = "indexed")
4. Then try again"""
                # Add sources even when chunks not found
                result["sources"] = [
                    {
                        "doc_id": doc.doc_id,
                        "doc_name": doc.title,
                        "section": None,
                        "confidence": 0.0,
                        "summary": f"Document not indexed",
                        "access_level": doc.access_level,
                    }
                    for doc in docs if doc.doc_id in selected_ids
                ][:3]
                return result

        # Step 2: Try vector search first, fallback to keyword search
        chunks = []
        
        # Adjust strategy based on context
        strategy = adjust_strategy_for_context(
            strategy,
            doc_count=len(docs),
            has_cohere=bool(settings.cohere_api_key),
            is_local_mode=settings.use_local_models,
        )
        
        try:
            # Determine document filter for vector search:
            # 1. If context_doc_ids passed (multiple docs from UI), use them
            # 2. Else if context_doc_id passed (from conversation context), use it
            # 3. Else if mentioned_doc detected from query, use it
            # 4. Else no filter
            if context_doc_ids and len(context_doc_ids) > 0:
                doc_filter = context_doc_ids  # Array of doc IDs
            elif context_doc_id:
                doc_filter = context_doc_id  # Single doc ID (legacy)
            elif mentioned_doc:
                doc_filter = mentioned_doc.doc_id
            else:
                doc_filter = None
            
            # Determine department filter:
            # 1. If context_department passed (from UI), use it exclusively
            # 2. Else use user's permitted departments
            if _allowed_context_department(context_department, user):
                department_filter = [context_department]
            else:
                department_filter = user.permitted_departments
            
            logger.info("starting_vector_search", 
                       doc_filter=doc_filter, 
                       department_filter=department_filter,
                       context_doc_id=context_doc_id, 
                       context_doc_ids=context_doc_ids,
                       context_department=context_department,
                       mentioned_doc=mentioned_doc.doc_id if mentioned_doc else None, 
                       use_multi_query=strategy.use_multi_query)
            
            await _emit_progress(status_queue, "Retrieving document chunks...", "Vector + keyword search")
            
            # Phase 10: Query Decomposition for complex compound queries
            # Check if decomposition should be attempted
            sub_queries = [query]  # Default to original query
            was_decomposed = False
            
            if strategy.use_decomposition and not doc_filter:
                try:
                    sub_queries = await decompose_query(query, intent)
                    was_decomposed = len(sub_queries) > 1
                    if was_decomposed:
                        logger.info(
                            "query_decomposed",
                            original=query[:50],
                            sub_query_count=len(sub_queries),
                            sub_queries=[sq[:40] for sq in sub_queries],
                        )
                        result["decomposed_queries"] = sub_queries
                except Exception as e:
                    logger.warning("query_decomposition_failed", error=str(e))
                    sub_queries = [query]
            
            # For complex queries or when strategy says use multi-query
            if strategy.use_multi_query and not doc_filter:
                logger.debug("using_rag_fusion_multi_query", query=query[:50])
                
                # Expand query into variants
                query_variants, expansion_cost = await expand_query_for_retrieval(
                    query=query,
                    intent=intent,
                    department=user.department,
                )
                result["cost_usd"] += expansion_cost
                
                # Search with all variants and fuse results
                chunks = await search_with_query_expansion(
                    original_query=query,
                    query_variants=query_variants,
                    embed_func=embed_query,
                    department_filter=department_filter,
                    access_level_filter=user.permitted_levels,
                    top_k=strategy.top_k,
                )
            elif was_decomposed:
                # Phase 10: Search for each decomposed sub-query and merge results
                logger.debug("using_decomposed_search", sub_query_count=len(sub_queries))
                
                all_chunk_lists = []
                for sq in sub_queries:
                    try:
                        # Generate embedding for sub-query
                        sq_embedding = await embed_query(sq)
                        
                        # Apply HyDE if appropriate
                        if strategy.use_hyde and should_use_hyde(intent):
                            hyde_passage = await generate_hyde_passage(sq, intent, user.department)
                            if hyde_passage:
                                sq_embedding = await embed_query(hyde_passage)
                        
                        # Search for this sub-query
                        sq_chunks = await hybrid_search_with_fusion(
                            query=sq,
                            query_embedding=sq_embedding,
                            department_filter=department_filter,
                            access_level_filter=user.permitted_levels,
                            top_k=strategy.top_k,
                            doc_id_filter=doc_filter,
                            vector_weight=strategy.vector_weight,
                            bm25_weight=strategy.bm25_weight,
                        )
                        all_chunk_lists.append(sq_chunks)
                        logger.debug("sub_query_search_done", query=sq[:40], chunks=len(sq_chunks))
                    except Exception as e:
                        logger.warning("sub_query_search_failed", query=sq[:40], error=str(e))
                
                # Merge results from all sub-queries using RRF
                if all_chunk_lists:
                    chunks = _merge_decomposed_results(all_chunk_lists, top_k=strategy.top_k)
                    logger.info("decomposed_search_merged", 
                               sub_queries=len(sub_queries), 
                               total_chunks=len(chunks))
            else:
                # Standard hybrid search
                # Phase 14: Use rewritten_query for embedding and search (original query for generation)
                query_embedding = await embed_query(rewritten_query)
                
                if strategy.use_hyde and should_use_hyde(intent):
                    hyde_passage = await generate_hyde_passage(query, intent, user.department)
                    if hyde_passage:
                        query_embedding = await embed_query(hyde_passage)
                        logger.debug("using_hyde_embedding", intent=intent)
                
                # Use hybrid search with BM25+Vector fusion (strategy weights)
                chunks = await hybrid_search_with_fusion(
                    query=rewritten_query,
                    query_embedding=query_embedding,
                    department_filter=department_filter,
                    access_level_filter=user.permitted_levels,
                    top_k=strategy.top_k,
                    doc_id_filter=doc_filter,
                    vector_weight=strategy.vector_weight,
                    bm25_weight=strategy.bm25_weight,
                )
            
            logger.debug("hybrid_search_finished", chunks_found=len(chunks) if chunks else 0)
        except Exception as e:
            logger.warning("vector_search_unavailable", error=str(e))
        
        # Fallback: Use database-based search with LLM
        if not chunks:
            logger.info("using_database_fallback_search")
            chunks = await database_keyword_search(query, docs, top_k=5)
        
        # Step 2.5: Parent-child retrieval (expand to parent context if strategy says so)
        if chunks and strategy.parent_retrieval:
            logger.debug("expanding_to_parent_context")
            chunks = await retrieve_with_parent_context(chunks, expand_to_parent=True)
            chunks = merge_overlapping_chunks(chunks)
        
        # Initialize conflict tracking
        conflict_message = ""
        freshness_message = ""
        
        # Step 3: Rerank chunks using enhanced cross-encoder
        if chunks:
            logger.debug(
                "before_rerank",
                chunk_count=len(chunks),
                rerank_method=strategy.rerank_method,
                top_vector_score=chunks[0].get("vector_score", 0) if chunks else 0,
            )
            
            # Use enhanced reranking based on strategy
            chunks = await enhanced_rerank(
                query, chunks, 
                top_k=settings.rerank_top_k, 
                method=strategy.rerank_method
            )
            
            # Check confidence threshold
            top_score = chunks[0].get("rerank_score", 0) if chunks else 0
            result["retrieval_confidence"] = top_score
            result["low_confidence"] = top_score < RETRIEVAL_WARN_THRESHOLD
            
            # LOG: Critical for debugging irrelevant responses
            logger.info(
                "retrieval_confidence_check",
                query=query[:50],
                top_score=top_score,
                low_confidence=result["low_confidence"],
                refuse_threshold=RETRIEVAL_REFUSE_THRESHOLD,
                warn_threshold=RETRIEVAL_WARN_THRESHOLD,
                top_chunk_doc=chunks[0].get("doc_name") if chunks else None,
            )
            
            # PRE-GENERATION CHECK: Refuse to answer if context is too irrelevant
            # Phase 11: Enhanced KB coverage check with "I don't know" responses
            # ENTERPRISE-GRADE: ALWAYS verify KB coverage, even for user-selected documents
            # This prevents hallucination when users accidentally select wrong documents.
            # For user-selected docs, we use a lower threshold but NEVER skip verification.
            user_selected_doc = bool(context_doc_ids or context_doc_id)
            kb_coverage = None  # Initialize for later use in calibrate_confidence
            
            # Enterprise standard: Always run KB coverage check (never bypass)
            if ENABLE_PRE_CHECK and ENABLE_I_DONT_KNOW:
                kb_coverage = check_kb_coverage(query, chunks, top_n=5)
                result["kb_coverage"] = {
                    "score": kb_coverage.coverage_score,
                    "has_coverage": kb_coverage.has_coverage,
                    "relevant_chunks": kb_coverage.relevant_chunks,
                }
                
                if kb_coverage.should_refuse:
                    # ENTERPRISE-GRADE: For user-selected docs, warn instead of refuse
                    # This prevents silent hallucination while respecting user intent
                    if user_selected_doc:
                        logger.warning(
                            "kb_coverage_low_user_selected_doc",
                            query=query[:50],
                            coverage_score=kb_coverage.coverage_score,
                            message="User selected document has low relevance - proceeding with warning",
                        )
                        # Add warning to result but continue (user explicitly chose this doc)
                        result["low_confidence"] = True
                        result["confidence_warning"] = (
                            f"⚠️ The selected document may not fully address your question. "
                            f"Relevance: {kb_coverage.coverage_score:.0%}"
                        )
                    else:
                        logger.warning(
                            "kb_coverage_too_low_refusing",
                            query=query[:50],
                            coverage_score=kb_coverage.coverage_score,
                            best_match=kb_coverage.best_match_score,
                        )
                        result["answer"] = build_i_dont_know_response(query, kb_coverage, chunks)
                        result["low_confidence"] = True
                        result["retrieval_confidence"] = kb_coverage.best_match_score
                        result["sources"] = _deduplicate_sources(chunks)
                        return result
            elif top_score < RETRIEVAL_REFUSE_THRESHOLD:
                # Fallback to legacy behavior if Phase 11 disabled
                # Enterprise: Apply same warning logic for user-selected docs
                if user_selected_doc:
                    logger.warning(
                        "retrieval_low_user_selected_doc",
                        query=query[:50],
                        top_score=top_score,
                        message="User selected document has low retrieval score - proceeding with warning",
                    )
                    result["low_confidence"] = True
                    result["confidence_warning"] = (
                        f"⚠️ Low relevance match ({top_score:.0%}). "
                        f"The selected document may not contain the answer."
                    )
                else:
                    logger.warning(
                        "retrieval_too_low_refusing_answer",
                        query=query[:50],
                        top_score=top_score,
                        threshold=RETRIEVAL_REFUSE_THRESHOLD,
                    )
                    # Extract query topic for user-friendly message
                    query_words = query.split()[:5]
                    query_topic = " ".join(query_words) + ("..." if len(query.split()) > 5 else "")
                    found_docs = "\n".join([
                        f"- **{c.get('doc_name', 'Unknown')}** (relevance: {c.get('rerank_score', 0):.0%})"
                        for c in chunks[:3]
                    ])
                    result["answer"] = _LOW_RELEVANCE_RESPONSE.format(
                        query_topic=query_topic,
                        found_docs=found_docs if found_docs else "No relevant documents found"
                    )
                    result["low_confidence"] = True
                    result["sources"] = _deduplicate_sources(chunks)
                    return result
            
            # Step 3.5: Contextual compression if enabled by strategy and context too large
            if strategy.compression_enabled and should_compress(chunks, threshold=4000):
                logger.debug("applying_contextual_compression", chunks=len(chunks))
                chunks, compression_cost = await compress_context(query, chunks, target_token_budget=3000)
                result["cost_usd"] += compression_cost
            
            # Step 3.6: Detect conflicts in retrieved chunks
            conflicts, conflict_message = [], ''  # DISABLED: false positives on unrelated numbers
            if conflicts:
                logger.info(
                    "conflicts_detected_in_chunks",
                    conflict_count=len(conflicts),
                    conflict_types=[c.conflict_type for c in conflicts],
                )
                result["conflicts"] = [
                    {
                        "type": c.conflict_type,
                        "claim1_doc": c.doc_a_title,
                        "claim1_value": c.claim_a,
                        "claim2_doc": c.doc_b_title,
                        "claim2_value": c.claim_b,
                        "explanation": c.explanation,
                    }
                    for c in conflicts
                ]
            
            # Step 3.7: Apply freshness scoring to adjust for document age
            chunks = apply_freshness_to_chunks(chunks, freshness_weight=0.15)
            freshness_message = get_freshness_summary(chunks)
            
            # Store freshness info in result
            if chunks:
                result["freshness"] = {
                    "top_doc_age_days": chunks[0].get("age_days", -1),
                    "top_doc_age_display": chunks[0].get("age_display", "unknown"),
                }
        
        # Step 4: Generate response with LLM
        if chunks:
            await _emit_progress(status_queue, "Generating response...", "Calling AI model")
            
            answer, cost = await generate_with_context(_answer_question, chunks, user, intent, compressed_history, db)
            result["answer"] = answer
            result["cost_usd"] += cost
            
            # Step 4.5: Citation extraction and enhancement
            citations, citation_cost = await extract_citations(answer, chunks)
            result["cost_usd"] += citation_cost
            result["citations"] = citations
            
            # Add citation links with document names
            result["answer"] = add_citation_links(answer, chunks)
            
            # Step 4.6: Generate inline citation analysis (for "Show evidence" feature)
            inline_citations = generate_inline_citations(answer, chunks)
            result["inline_citations"] = inline_citations
            
            # Add warning if unsupported factual claims detected
            if inline_citations.get("unsupported_factual_sentences", 0) > 0:
                result["answer"] = highlight_unsupported_claims(result["answer"], inline_citations)
                logger.info(
                    "unsupported_claims_flagged",
                    count=inline_citations["unsupported_factual_sentences"],
                    evidence_score=inline_citations["evidence_score"],
                )
            
            # Step 5: Phase 11 - Enhanced Grounding Check + Hallucination Detection
            # OPTIMIZATION: Skip grounding check for high-confidence retrievals (>0.85)
            # High retrieval confidence indicates well-matched context, reducing hallucination risk
            grounding_result_v2 = None
            _skip_grounding = result.get("retrieval_confidence", 0) >= 0.85
            if _skip_grounding:
                logger.info("grounding_check_skipped_high_confidence", 
                           retrieval_confidence=result.get("retrieval_confidence", 0))
                result["faithfulness_score"] = 0.95  # Assume high faithfulness
                result["hallucination_risk"] = False
            elif ENABLE_POST_CHECK and settings.grounding_check_enabled:
                try:
                    # Use new Phase 11 grounding verification
                    # PERF: Disable LLM verification for speed - use heuristic checking
                    grounding_result_v2 = await verify_response_grounding(
                        response=answer,
                        sources=chunks[:5],
                        use_llm=False,  # Disabled for performance - saves ~6s
                    )
                    
                    result["faithfulness_score"] = grounding_result_v2.confidence
                    result["hallucination_risk"] = not grounding_result_v2.is_grounded
                    result["grounding_details"] = {
                        "supported_claims": grounding_result_v2.supported_claims,
                        "unsupported_claims": grounding_result_v2.unsupported_claims,
                        "partial_claims": grounding_result_v2.partial_claims,
                        "recommendation": grounding_result_v2.recommendation,
                    }
                    
                    # Add hallucination warning if needed
                    if grounding_result_v2.hallucinated_facts:
                        result["hallucinated_facts"] = grounding_result_v2.hallucinated_facts
                        result["answer"] = add_hallucination_warning(
                            result["answer"], 
                            grounding_result_v2
                        )
                        logger.info(
                            "hallucination_warning_added",
                            unsupported=grounding_result_v2.unsupported_claims,
                            hallucinated_facts=len(grounding_result_v2.hallucinated_facts),
                        )
                except Exception as e:
                    logger.warning("phase11_grounding_check_failed", error=str(e))
                    # Fallback to legacy grounding check
                    grounding_result = await verify_grounding(
                        answer=answer,
                        sources=chunks[:5],
                        threshold=settings.grounding_confidence_threshold,
                    )
                    result["cost_usd"] += grounding_result.get("cost_usd", 0)
                    result["faithfulness_score"] = grounding_result.get("confidence", 1.0)
                    result["hallucination_risk"] = not grounding_result.get("is_grounded", True)
                    
                    if grounding_result.get("recommendation") in ("WARN", "REVISE"):
                        result["answer"] = add_grounding_caveat(answer, grounding_result)
            elif settings.grounding_check_enabled:
                # Legacy grounding check (Phase 11 disabled)
                grounding_result = await verify_grounding(
                    answer=answer,
                    sources=chunks[:5],
                    threshold=settings.grounding_confidence_threshold,
                )
                result["cost_usd"] += grounding_result.get("cost_usd", 0)
                result["faithfulness_score"] = grounding_result.get("confidence", 1.0)
                result["hallucination_risk"] = not grounding_result.get("is_grounded", True)
                
                if grounding_result.get("recommendation") in ("WARN", "REVISE"):
                    result["answer"] = add_grounding_caveat(answer, grounding_result)
            
            # Step 5.1: B2 — Self-correction retry when grounding says REVISE
            # Re-generates once with a strictly-grounded prompt; any error is silent.
            try:
                if (
                    grounding_result_v2 is not None and
                    getattr(grounding_result_v2, 'recommendation', '') == "REVISE" and
                    getattr(grounding_result_v2, 'confidence', 1.0) < 0.60
                ):
                    logger.info("b2_self_correction_triggered",
                                confidence=grounding_result_v2.confidence)
                    _strict_query = (
                        f"Answer ONLY using exact facts and quotes from the provided documents. "
                        f"If the answer is not explicitly in the documents, say so clearly. "
                        f"Do not add any information not in the sources. "
                        f"Question: {_answer_question}"
                    )
                    _retry_answer, _retry_cost = await generate_with_context(
                        _strict_query, chunks, user, intent, compressed_history, db
                    )
                    if _retry_answer and len(_retry_answer.strip()) > 50:
                        result["answer"] = _retry_answer
                        result["cost_usd"] += _retry_cost
                        result["self_corrected"] = True
                        logger.info("b2_self_correction_succeeded")
            except Exception as _e:
                logger.warning("b2_self_correction_skipped", error=str(_e))

            # Step 5.5: Confidence Calibration (Phase 11)
            try:
                confidence_report = calibrate_confidence(
                    retrieval_score=result.get("retrieval_confidence", 0.5),
                    grounding_result=grounding_result_v2,
                    coverage_result=kb_coverage,  # Pass original object, not dict
                    chunk_count=len(chunks),
                )
                
                # Store detailed confidence info in separate field
                result["confidence_details"] = {
                    "overall": confidence_report.overall_confidence,
                    "level": confidence_report.confidence_level,
                    "retrieval": confidence_report.retrieval_confidence,
                    "grounding": confidence_report.grounding_confidence,
                    "message": confidence_report.user_message,
                }
                
                # Keep numeric confidence for API compatibility
                result["confidence"] = confidence_report.overall_confidence
                
                # Add confidence indicator for medium/low confidence
                if confidence_report.confidence_level in ("low", "very_low"):
                    result["answer"] = add_confidence_indicator(
                        result["answer"],
                        confidence_report,
                        show_details=False,
                    )
                    
                # Also add uncertainty caveat for legacy compatibility
                if result["low_confidence"] and not grounding_result_v2:
                    result["answer"] += _UNCERTAINTY_CAVEAT
            except Exception as e:
                logger.warning("confidence_calibration_failed", error=str(e))
                # Ensure uncertainty caveat still gets added
                if result["low_confidence"]:
                    result["answer"] += _UNCERTAINTY_CAVEAT
            
            # Build sources (deduplicated by doc_id)
            result["sources"] = _deduplicate_sources(chunks)
            
            # Step 6: Append conflict warnings if detected
            if result.get("conflicts"):
                result["answer"] += conflict_message
                logger.info("conflict_warning_appended", conflict_count=len(result["conflicts"]))
            
            # Step 7: Append freshness warnings for old documents
            if freshness_message:
                result["answer"] += freshness_message
                logger.info("freshness_warning_appended")
        else:
            # No chunks found - use document metadata for response
            result["answer"] = _generate_document_list_response(query, docs, user)
            result["retrieval_confidence"] = 0.5
            result["sources"] = [
                {
                    "doc_id": doc.doc_id,
                    "doc_name": doc.title,
                    "section": None,
                    "confidence": 0.5,
                    "summary": doc.description or "",
                    "access_level": doc.access_level,
                }
                for doc in docs[:3]
            ]

    except Exception as e:
        logger.error("document_query_error", error=str(e))
        result["answer"] = f"I encountered an error searching documents. Please try again or rephrase your query."
        result["low_confidence"] = True

    return result


def _generate_document_list_response(query: str, docs: list, user: UserContext) -> str:
    """Generate a response listing found documents when no chunks available."""
    if not docs:
        return _NO_RESULTS_TEMPLATE
    
    doc_list = "\n".join([f"- **{doc.title}** ({doc.department})" for doc in docs[:5]])
    
    return f"""Based on your query, I found these documents in your accessible scope:

{doc_list}

To get detailed answers, please ask about a specific document by name, or I can summarize any of these for you.

_Tip: Try "Summarize [document name]" or ask a specific question about the document content._"""


async def embed_query(query: str, raise_on_error: bool = True) -> list[float]:
    """
    Generate embedding for a query.
    
    Uses GitHub Models, Cohere, or local Ollama embeddings.
    
    Args:
        query: Text to embed
        raise_on_error: If True, re-raise exceptions. If False, return zero vector.
    """
    settings = get_settings()
    
    try:
        # Priority: GitHub Models -> Cohere -> Ollama
        if settings.use_github_embeddings and settings.github_token:
            return await _embed_with_github(query)
        elif settings.use_local_embeddings:
            # Use Ollama for local embeddings
            return await _embed_with_ollama(query)
        elif settings.cohere_api_key:
            # Use Cohere for embeddings
            return await _embed_with_cohere(query)
        else:
            # Fallback to Ollama
            return await _embed_with_ollama(query)
    except Exception as e:
        logger.warning("embedding_failed", error=str(e))
        if raise_on_error:
            raise  # Re-raise so caller can handle (e.g., fail-fast after N failures)
        # Return zero vector as fallback only when explicitly requested
        return [0.0] * 1024


async def _embed_with_ollama(text: str, max_retries: int = 3) -> list[float]:
    """
    Generate embedding using Ollama with exponential backoff retry.
    
    Retries on 5xx server errors with increasing delays to avoid overwhelming the server.
    """
    import httpx
    import asyncio
    import random
    settings = get_settings()
    
    model = settings.local_embed_model.replace("ollama/", "")
    url = f"{settings.ollama_embed_base_url}/api/embeddings"
    
    payload = {
        "model": model,
        "prompt": text,
    }
    
    last_error = None
    for attempt in range(max_retries):
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.post(url, json=payload)
                response.raise_for_status()
                data = response.json()
            
            return data.get("embedding", [0.0] * 1024)  # mxbai-embed-large is 1024 dims
            
        except httpx.HTTPStatusError as e:
            last_error = e
            # Only retry on 5xx (server errors), not 4xx (client errors)
            if e.response.status_code >= 500 and attempt < max_retries - 1:
                # Exponential backoff: 1s, 2s, 4s + jitter (0-0.5s)
                delay = (2 ** attempt) + random.uniform(0, 0.5)
                logger.debug("ollama_retry", attempt=attempt + 1, delay=f"{delay:.1f}s", status=e.response.status_code)
                await asyncio.sleep(delay)
                continue
            raise
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            last_error = e
            if attempt < max_retries - 1:
                delay = (2 ** attempt) + random.uniform(0, 0.5)
                logger.debug("ollama_retry", attempt=attempt + 1, delay=f"{delay:.1f}s", error=type(e).__name__)
                await asyncio.sleep(delay)
                continue
            raise
    
    # Should not reach here, but raise last error if it does
    raise last_error


async def _embed_with_github(text: str) -> list[float]:
    """Generate embedding using GitHub Models (Azure OpenAI)."""
    import httpx
    settings = get_settings()
    
    model = getattr(settings, 'github_embed_model', 'text-embedding-3-small')
    url = f"{settings.github_models_base_url}/embeddings"
    
    headers = {
        "Authorization": f"Bearer {settings.github_token}",
        "Content-Type": "application/json",
    }
    
    # Must match Qdrant collection dimension (indexed with Ollama mxbai-embed-large = 1024-dim)
    # text-embedding-3-small supports custom dimensions via the dimensions parameter
    payload = {
        "input": text,
        "model": model,
        "dimensions": 1024,
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()

    # OpenAI format: data.data[0].embedding
    embeddings = data.get("data", [])
    if embeddings:
        return embeddings[0].get("embedding", [0.0] * 1024)
    return [0.0] * 1024


async def _embed_with_cohere(text: str) -> list[float]:
    """Generate embedding using Cohere."""
    import httpx
    settings = get_settings()
    
    url = "https://api.cohere.ai/v1/embed"
    headers = {
        "Authorization": f"Bearer {settings.cohere_api_key}",
        "Content-Type": "application/json",
    }
    
    payload = {
        "texts": [text],
        "model": settings.cohere_embed_model,
        "input_type": "search_query",
    }
    
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()
    
    embeddings = data.get("embeddings", [[0.0] * 1024])
    return embeddings[0] if embeddings else [0.0] * 1024


async def database_keyword_search(
    query: str,
    docs: list,
    top_k: int = 5,
) -> list[dict]:
    """
    Fast keyword-based fallback search using document metadata.
    
    Optimized for speed - no AI calls, just smart keyword matching.
    """
    from ..services.document_processor import extract_text_from_file
    import os
    
    query_lower = query.lower()
    
    # Build search terms from query
    query_words = set(query_lower.split())
    # Filter out common words
    stop_words = {"the", "a", "an", "is", "are", "what", "how", "when", "where", "can", "do", "does", "in", "on", "for", "of", "to", "me", "my", "about", "tell", "show", "give", "explain"}
    query_words = {w for w in query_words if len(w) > 2 and w not in stop_words}
    
    chunks = []
    
    for doc in docs:
        # Score based on multiple factors
        score = 0
        doc_title_lower = (doc.title or "").lower()
        doc_desc_lower = (doc.description or "").lower()
        doc_summary = doc.cached_summary or ""
        doc_tags = (doc.tags or "").lower()
        
        # Match query words with different weights
        for word in query_words:
            # Exact word match in title (highest weight)
            if word in doc_title_lower:
                score += 5
            # Partial match in title
            elif any(word in w for w in doc_title_lower.split()):
                score += 3
            # Match in description
            if word in doc_desc_lower:
                score += 2
            # Match in summary
            if word in doc_summary.lower():
                score += 1.5
            # Match in tags
            if word in doc_tags:
                score += 2
        
        # Boost for matching document type keywords
        if any(kw in doc_title_lower for kw in ["policy", "policies", "procedure", "guideline"]):
            if any(kw in query_lower for kw in ["policy", "policies", "procedure", "guideline"]):
                score += 3
        
        if score > 0 or len(docs) <= 3:  # Include if matches or few docs available
            # Get text content for context
            text_content = doc_summary
            
            if not text_content and doc.file_path and os.path.exists(doc.file_path):
                try:
                    full_text = extract_text_from_file(doc.file_path)
                    # Take first 2500 chars as context
                    text_content = full_text[:2500] if full_text else ""
                    
                    # Additional keyword matching in content
                    for word in query_words:
                        if word in full_text.lower()[:5000]:
                            score += 0.5
                except Exception as e:
                    logger.warning("text_extraction_failed", doc_id=doc.doc_id, error=str(e))
            
            if text_content or doc.description:
                # Normalize score to 0-1 range
                normalized_score = min(score / 15.0, 1.0)
                
                chunks.append({
                    "id": doc.doc_id,
                    "text": text_content or doc.description or doc.title,
                    "doc_id": doc.doc_id,
                    "doc_name": doc.title,
                    "section": "Summary",
                    "access_level": doc.access_level,
                    "department": doc.department,
                    "vector_score": normalized_score,
                    "match_score": score,
                })
    
    # Sort by score descending
    chunks.sort(key=lambda x: x.get("match_score", 0), reverse=True)
    
    logger.info(
        "database_search_complete",
        query=query[:50],
        total_docs=len(docs),
        matched_docs=len(chunks),
        top_score=chunks[0].get("match_score") if chunks else 0
    )
    
    return chunks[:top_k]


async def hybrid_search(
    query: str,
    query_embedding: list[float],
    department_filter: list[str],
    access_level_filter: list[int],
    top_k: int = 10,
    doc_id_filter: Optional[str] = None,
) -> list[dict]:
    """
    Perform hybrid search combining vector and keyword search.
    
    Args:
        doc_id_filter: Optional document ID to filter results to specific document
    
    Returns list of chunks with scores.
    """
    settings = get_settings()
    
    try:
        # Try Qdrant vector search
        from qdrant_client import QdrantClient
        
        client = QdrantClient(url=settings.qdrant_url)
        
        # Build filter using new qdrant_client API
        from qdrant_client.models import Filter, FieldCondition, MatchValue, MatchAny
        
        filter_conditions = []
        
        # Filter by specific document if requested
        if doc_id_filter:
            filter_conditions.append(
                FieldCondition(key="doc_id", match=MatchValue(value=doc_id_filter))
            )
        
        if department_filter and "*" not in department_filter:
            filter_conditions.append(
                FieldCondition(key="department", match=MatchAny(any=department_filter))
            )
        
        if access_level_filter:
            filter_conditions.append(
                FieldCondition(key="access_level", match=MatchAny(any=access_level_filter))
            )
        
        # Search using query_points (new API)
        results = client.query_points(
            collection_name=settings.qdrant_collection_name,
            query=query_embedding,
            limit=top_k,
            query_filter=Filter(must=filter_conditions) if filter_conditions else None,
        )
        
        # Convert to chunks
        chunks = []
        for result in results.points:
            payload = result.payload or {}
            chunks.append({
                "id": str(result.id),
                "text": payload.get("text", ""),
                "doc_id": payload.get("doc_id", ""),
                "doc_name": payload.get("doc_name") or payload.get("title", "Unknown"),
                "section": payload.get("section"),
                "access_level": payload.get("access_level", 1),
                "department": payload.get("department", ""),
                "vector_score": result.score,
            })
        
        return chunks
        
    except Exception as e:
        logger.warning("qdrant_search_failed", error=str(e))
        # Return empty - will fall back to document list response
        return []


async def rerank_chunks(
    query: str,
    chunks: list[dict],
    top_k: int = 5,
) -> list[dict]:
    """
    Rerank retrieved chunks using Cohere reranker or simple scoring.
    """
    if not chunks:
        return []
    
    settings = get_settings()
    
    try:
        if settings.cohere_api_key and not settings.use_local_models:
            # Use Cohere reranker
            return await _rerank_with_cohere(query, chunks, top_k)
        else:
            # Simple sorting by vector score
            sorted_chunks = sorted(chunks, key=lambda x: x.get("vector_score", 0), reverse=True)
            for chunk in sorted_chunks:
                chunk["rerank_score"] = chunk.get("vector_score", 0)
            return sorted_chunks[:top_k]
            
    except Exception as e:
        logger.warning("rerank_failed", error=str(e))
        return chunks[:top_k]


async def _rerank_with_cohere(query: str, chunks: list[dict], top_k: int) -> list[dict]:
    """Rerank using Cohere reranker."""
    import httpx
    settings = get_settings()
    
    url = "https://api.cohere.ai/v1/rerank"
    headers = {
        "Authorization": f"Bearer {settings.cohere_api_key}",
        "Content-Type": "application/json",
    }
    
    documents = [chunk.get("text", "") for chunk in chunks]
    
    payload = {
        "query": query,
        "documents": documents,
        "model": settings.cohere_rerank_model,
        "top_n": top_k,
    }
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()
    
    # Reorder chunks by rerank scores
    reranked = []
    for result in data.get("results", []):
        idx = result.get("index", 0)
        if idx < len(chunks):
            chunk = chunks[idx].copy()
            chunk["rerank_score"] = result.get("relevance_score", 0)
            reranked.append(chunk)
    
    return reranked


def _interleave_by_document(chunks: list[dict]) -> list[dict]:
    """
    Reorder pieces so documents take turns: A1, B1, C1, A2, B2, C2, ...
    Each document keeps its own piece order. Used when ALL pieces of several
    selected files are summarised or compared, so a later limit on the number
    of pieces cuts every file fairly instead of dropping whole files.
    """
    if not chunks:
        return chunks
    by_doc: dict = {}
    for c in chunks:
        by_doc.setdefault(c.get("doc_id"), []).append(c)
    if len(by_doc) < 2:
        return chunks
    out, i = [], 0
    longest = max(len(v) for v in by_doc.values())
    while i < longest:
        for pieces in by_doc.values():
            if i < len(pieces):
                out.append(pieces[i])
        i += 1
    return out


async def generate_with_context(
    query: str,
    chunks: list[dict],
    user: UserContext,
    intent: str = "doc_qa",
    conversation_history: Optional[list] = None,
    db: Optional[Session] = None,
) -> tuple[str, float]:
    """
    AI-Enhanced answer generation using LLM with retrieved context.
    
    Features:
    - Intent-aware response formatting
    - Smart citation handling
    - Confidence-aware caveats
    - User context consideration
    - Conversation memory for multi-turn context
    - Long-term user memory injection (Phase 7)
    
    Returns (answer, cost_usd).
    """
    if not chunks:
        return "I couldn't find relevant information to answer your question.", 0.0
    
    # Build context from chunks with smart formatting
    context_parts = []
    # Summaries / comparisons need the whole of each selected file: 30 pieces fit two or
    # three policies completely (was 12, which cut off the second file). Normal
    # questions keep 5 - more would only add unrelated text.
    _max_chunks = 30 if intent in ("comparison", "compare", "doc_compare", "summary", "doc_summarise", "doc_extract") else 5
    for i, chunk in enumerate(chunks[:_max_chunks], 1):
        text = chunk.get("text", "")
        # Scan for injection
        text, was_flagged = scan_text(text)
        doc_name = chunk.get("doc_name", "Unknown")
        section = chunk.get("section", "")
        confidence = chunk.get("rerank_score", chunk.get("vector_score", 0))
        
        section_str = f" - {section}" if section else ""
        confidence_note = f" (relevance: {confidence:.0%})" if confidence > 0 else ""
        context_parts.append(f"[Source {i}: {doc_name}{section_str}{confidence_note}]\n{text}")
    
    context = "\n\n---\n\n".join(context_parts)
    
    # Select prompt based on intent with enhanced formatting instructions
    if intent == "summary":
        instruction = """Provide a comprehensive yet concise summary of the document(s).

**KEY RULE: Extract ACTUAL values, not just categories.**
- For policy documents: Include actual entitlements (e.g., "Sick Leave: 12 days/year" not "Sick Leave is available")
- For data documents: Include actual numbers, dates, amounts
- If a category exists but specific value isn't in this section: "[Category]: See full document for details"

**REQUIRED FORMAT (use HTML for tables):**

<h2><strong>Summary: [Document/Topic Name]</strong></h2>

<h3><strong>Executive Summary</strong></h3>
<p>[2-3 sentence overview of the key findings]</p>

<h3><strong>Key Points</strong></h3>
<ul>
  <li><strong>Point 1</strong>: [Description with actual values]</li>
  <li><strong>Point 2</strong>: [Description with actual values]</li>
  <li><strong>Point 3</strong>: [Description with actual values]</li>
</ul>

<h3><strong>Important Details</strong></h3>
<table>
  <thead>
    <tr><th>Aspect</th><th>Actual Value/Entitlement</th></tr>
  </thead>
  <tbody>
    <tr><td>Category 1</td><td>Specific value from document</td></tr>
    <tr><td>Category 2</td><td>Specific value from document</td></tr>
  </tbody>
</table>

<h3><strong>Conclusion</strong></h3>
<p>[Brief concluding statement with any recommendations]</p>

<hr>
<p>📌 <em>Source: [Document Name]</em></p>

**CRITICAL:** Use HTML <table> tags for ALL tables. Never use markdown pipe tables."""
    
    elif intent == "comparison":
        instruction = """Compare and contrast the information from multiple sources.

**REQUIRED FORMAT (use HTML for tables):**

<h2><strong>Comparison: [Topic A] vs [Topic B]</strong></h2>

<h3><strong>Overview</strong></h3>
<p>[Brief context for the comparison]</p>

<h3><strong>Comparison Table</strong></h3>
<table>
  <thead>
    <tr><th>Aspect</th><th>Option A</th><th>Option B</th></tr>
  </thead>
  <tbody>
    <tr><td>Feature 1</td><td>Value</td><td>Value</td></tr>
    <tr><td>Feature 2</td><td>Value</td><td>Value</td></tr>
    <tr><td>Feature 3</td><td>Value</td><td>Value</td></tr>
  </tbody>
</table>

<h3><strong>Key Similarities</strong></h3>
<ul>
  <li>✅ [Similarity 1]</li>
  <li>✅ [Similarity 2]</li>
</ul>

<h3><strong>Key Differences</strong></h3>
<ul>
  <li>❌ <strong>[Difference 1]</strong>: [Explanation]</li>
  <li>❌ <strong>[Difference 2]</strong>: [Explanation]</li>
</ul>

<h3><strong>Recommendation</strong></h3>
<p>[Based on the comparison, which is better for what use case]</p>

<hr>
<p>📌 <em>Sources: [Document Names]</em></p>

**CRITICAL:** Use HTML <table> tags for ALL tables. Never use markdown pipe tables."""
    
    elif intent == "extract":
        instruction = """Extract and list ONLY the specific information that EXISTS in the provided documents.

**CRITICAL EXTRACTION RULES:**
- ONLY extract values that appear EXACTLY in the source documents
- DO NOT generate, infer, or create any information
- If the requested information is not in the documents, clearly state: "This information is not found in the provided documents."
- Copy text verbatim where possible
- Every extracted value must come directly from the context

**EXTRACT ACTUAL VALUES - NOT JUST CATEGORIES:**
- When a document contains numbers, dates, amounts, percentages — EXTRACT THE ACTUAL VALUE
- WRONG: "Leave types mentioned: Sick Leave, Casual Leave"
- RIGHT: "Sick Leave: 12 days/year | Casual Leave: 10 days/year" (if those values exist)
- If document mentions a category but no specific value, mark it: "[Category name]: Value not specified in document"
- Extract ALL data from tables/lists, not just headings

**REQUIRED FORMAT (use HTML for tables):**

<h2><strong>Extracted Information: [Topic]</strong></h2>

<h3><strong>Results</strong></h3>
<table>
  <thead>
    <tr><th>Field</th><th>Value (exact from document)</th><th>Source</th></tr>
  </thead>
  <tbody>
    <tr><td>Field Name 1</td><td><strong>Exact Value</strong></td><td>[Source 1]</td></tr>
    <tr><td>Field Name 2</td><td><strong>Exact Value</strong></td><td>[Source 2]</td></tr>
  </tbody>
</table>

**OR for lists:**
<ul>
  <li><strong>[Item 1]</strong>: [Details] — <em>[Source N]</em></li>
  <li><strong>[Item 2]</strong>: [Details] — <em>[Source N]</em></li>
</ul>

<hr>
<p>📌 <em>Note: Values extracted exactly as found in source documents</em></p>

**CRITICAL:** Use HTML <table> tags for ALL tables. Never use markdown pipe tables."""
    
    else:  # Default Q&A
        instruction = """Answer the question based ONLY on the provided context documents.

**CRITICAL GROUNDING RULES (MANDATORY - ZERO EXCEPTIONS):**
- ONLY use information that appears EXACTLY in the provided documents
- DO NOT make up details, dates, ticket numbers, database names, or solutions
- If the exact solution/answer is not in the context, you MUST say: "This specific information is not found in the provided documents."
- Quote or paraphrase directly from the source documents
- Every fact must be traceable to the provided context
- NEVER generate "industry standard", "best practices", or generic guidance content
- NEVER use phrases like "typically", "usually", "in general" to fill gaps

**EXTRACT ACTUAL VALUES (Critical for Policy/Data Documents):**
- When a document contains SPECIFIC numbers, dates, percentages, amounts, or entitlements — EXTRACT AND STATE THE ACTUAL VALUE
- WRONG: "Sick Leave: Listed as an available leave type"
- RIGHT: "Sick Leave: 12 days per year" (if that's what the document says)
- WRONG: "Loan tenure is mentioned in the document"
- RIGHT: "Maximum loan tenure: 60 months (5 years)" (if that's what the document says)
- If the document mentions a category but NOT the specific value, say: "Sick Leave: Available (specific entitlement not stated in this section)"
- For tables/lists in documents, extract the actual data - don't just describe that a table exists

**HARD STOP RULES (ABSOLUTE - NO EXCEPTIONS):**
1. If the documents do NOT contain the answer, respond with:
   "<h2><strong>Information Not Found</strong></h2>
   <p>The requested information about <strong>[topic]</strong> is not found in the available documents.</p>
   <p>📌 <em>Please upload the relevant document or try a different search.</em></p>"
   
2. Do NOT generate alternative content, suggestions, or general guidance when answer is missing
3. Do NOT cite a document that doesn't contain the specific answer
4. If partial information exists for what the user asked, clearly mark what IS and IS NOT found. Only mention missing information for things the user actually asked about - never list other topics as "not found"

**RESPONSE LENGTH - MATCH THE QUESTION:**

Answer what was asked, then stop. Do not volunteer related information the
user did not request.

- Single factual question -> one or two sentences, no headings, no table.
  Example: <p>Privileged accounts rotate every <strong>45 days</strong>. - <em>[Source 1]</em></p>
- Question about several items, or asking to list or compare -> a short HTML
  table or bullet list, covering only the items asked about.
- Broad question ("what is this document about") -> headings are appropriate.

Only use <h2>/<h3> when the answer genuinely has multiple sections.
Only add the source footer on multi-section answers.
Always cite inline as - <em>[Source N]</em>.
Use HTML <table> tags for tables, never markdown pipe tables.

**FORBIDDEN (WILL BE FLAGGED AS HALLUCINATION):**
- Do NOT generate SQL queries unless they appear in the documents
- Do NOT make up table names, database names, or technical details
- Do NOT elaborate beyond what's explicitly stated
- Do NOT use markdown pipe tables - use HTML <table> tags only
- Do NOT generate general/industry guidance when document lacks answer
- Do NOT claim source is one document while content is fabricated"""
    
    # Build enhanced system prompt with meta knowledge and conversational rules
    base_prompt = get_enhanced_system_prompt(
        user_name=getattr(user, 'name', getattr(user, 'email', 'User').split('@')[0]),
        user_role=getattr(user, 'role', 'User'),
        user_dept=getattr(user, 'department', 'General'),
        include_conversational_rules=True,
        include_response_guidelines=True,
    )
    
    # Inject user long-term memories if db session provided (Phase 7)
    if db and hasattr(user, 'user_id') and user.user_id:
        try:
            memories = get_relevant_memories(user.user_id, db, limit=5)
            if memories:
                memory_context = format_memories_for_prompt(memories)
                base_prompt += f"\n\n{memory_context}"
        except Exception as e:
            logger.warning("user_memory_injection_failed", error=str(e))
    
    # Add task-specific instruction
    base_prompt += f"\n\n## Current Task\n{instruction}"
    
    # Add injection countermeasures
    system_prompt = build_safe_system_prompt(base_prompt)
    
    user_message = f"""RETRIEVED DOCUMENTS (use ONLY this information):

{context}

---

QUESTION: {query}

**MANDATORY ANTI-HALLUCINATION CHECK:**
1. Does the context above contain the SPECIFIC answer to this question?
2. If YES → Answer using ONLY quotes/paraphrases from the context with source citations
3. If NO → Respond with "This specific information is not found in the provided documents" - DO NOT generate alternative content
4. NEVER generate "industry standard" or "best practice" content to fill gaps
5. NEVER cite a document if the answer isn't actually in it"""
    
    # Build messages - structured for proper grounding
    messages: list[LLMMessage] = [
        {"role": "system", "content": system_prompt},
    ]
    
    # Add conversation history as proper role/content turns (A1: up to 10 turns, 4000-char budget)
    # Fallback to original flat-text blob on any error — zero regression guarantee
    if conversation_history and len(conversation_history) >= 2:
        try:
            MAX_HISTORY_TURNS = 10
            TOTAL_CHAR_BUDGET = 4000  # ~1000 tokens
            recent = conversation_history[-MAX_HISTORY_TURNS:]
            # Build valid alternating role/content turns
            valid_turns = []
            for turn in recent:
                role = turn.get("role", "")
                content = str(turn.get("content", "")).strip()
                if role not in ("user", "assistant") or not content:
                    continue
                valid_turns.append({"role": role, "content": content})
            # Ensure first turn is "user" (Anthropic API requirement)
            while valid_turns and valid_turns[0]["role"] != "user":
                valid_turns.pop(0)
            # Distribute char budget proportionally across turns
            if valid_turns:
                per_turn_budget = max(200, TOTAL_CHAR_BUDGET // len(valid_turns))
                for ht in valid_turns:
                    messages.append({"role": ht["role"], "content": ht["content"][:per_turn_budget]})
        except Exception as _e:
            logger.warning("history_injection_failed_fallback", error=str(_e))
            # Fallback: original flat-text blob (4 turns × 300 chars)
            recent_fb = conversation_history[-4:]
            context_summary = "Recent conversation context:\n"
            for turn in recent_fb:
                role = "User" if turn.get("role") == "user" else "Assistant"
                content = turn.get("content", "")[:300]
                context_summary += f"{role}: {content}\n"
            messages.append({"role": "user", "content": context_summary})
            messages.append({"role": "assistant", "content": "I'll use this context to better understand the question, while grounding my answer in the retrieved documents."})
    
    # Add current query with document context LAST (gets most attention)
    messages.append({"role": "user", "content": user_message})
    
    # ENTERPRISE: Use Sonnet for ALL queries for premium response quality
    # Sonnet provides better reasoning, accuracy, and nuance than Haiku
    # Cost increase is justified by significantly improved answer quality
    response, cost = await call_sonnet(messages, max_tokens=4000, temperature=0.2)

    # E1: Personalization — adjust verbosity/formality based on user profile
    # Fast path: skips history and memory enrichment to keep latency low.
    # Falls through silently on any error — original response returned unchanged.
    try:
        from ..core.user_personalization import build_user_profile as _build_profile, personalize_response as _personalize
        if db and hasattr(user, 'user_id') and user.user_id:
            _profile = _build_profile(db, user.user_id,
                                      include_memories=False,
                                      include_history=False)
            if _profile:
                _p_result = _personalize(response, _profile)
                if _p_result and _p_result.personalized_response:
                    if _p_result.adjustments_made:
                        logger.info("e1_personalization_applied",
                                    adjustments=_p_result.adjustments_made)
                    response = _p_result.personalized_response
    except Exception as _e:
        logger.warning("e1_personalization_skipped", error=str(_e))

    return response, cost


def _allowed_context_department(department, user):
    """True only if the user may read the department picked in the UI selector."""
    if not department:
        return False
    permitted = getattr(user, "permitted_departments", None) or []
    return bool(getattr(user, "is_super_admin", False) or "*" in permitted or department in permitted)
