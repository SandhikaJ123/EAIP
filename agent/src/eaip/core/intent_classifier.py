"""
Intent Classification

Two-pass classification from AGENT.md §5:
1. Pass 1: Structural analysis + keyword rules (≥0.80 confidence → proceed)
2. Pass 2: Fine-tuned local model (Phase 8) OR Haiku LLM fallback (~$0.0001)

SCALABLE DESIGN (supports 2000+ documents):
- No hardcoded document names
- Uses query structure to differentiate:
  * DOCUMENT queries: ask for knowledge/explanations/policies (conceptual)
  * ANALYTICS queries: ask for live data/numbers/KPIs (transactional)
- Default bias toward document engine for ambiguous queries

Phase 8 Enhancements:
- Fine-tuned TF-IDF + LogisticRegression model (zero API cost, <5ms)
- Personalized intent biasing from user's history
- Dynamic clarification options from documents table
"""

import re
from dataclasses import dataclass
from typing import Optional

import structlog
from sqlalchemy.orm import Session

from ..api.schemas.message import IntentResult
from .llm_client import call_haiku
from .finetuned_classifier import (
    classify_with_model,
    get_user_intent_bias,
    apply_intent_bias,
    generate_dynamic_clarification,
    get_model_status,
)

logger = structlog.get_logger()

# Phase 8: Use fine-tuned model if available, otherwise fall back to LLM
USE_FINETUNED_MODEL = True

# ═══════════════════════════════════════════════════════════════════════════════
# INTENT DETECTION PATTERNS (SCALABLE - NO HARDCODED DOC NAMES)
# ═══════════════════════════════════════════════════════════════════════════════

# ANALYTICS signals - queries asking for LIVE DATA (numbers, counts, financial metrics)
# These are STRONG signals that override document classification
ANALYTICS_STRONG_SIGNALS = [
    # Financial data queries
    "invoices", "invoice", "pending invoices", "overdue invoices", "unpaid invoices",
    "p&l", "p & l", "profit and loss", "profit & loss",
    "revenue this", "expenses this", "profit this", "income this",
    "monthly revenue", "quarterly revenue", "annual revenue",
    "how many invoices", "total invoices", "invoice count",
    # KPI/metric queries  
    "current headcount", "headcount", "employee count", "staff count",
    "team size", "workforce size",
    # Trend/forecast with specific time
    "this month", "this quarter", "this year", "last month", "last quarter",
    "forecast for", "projection for", "predict next",
    # Comparison with time periods
    "mom", "m-o-m", "yoy", "y-o-y", "month over month", "year over year",
    "compared to last", "vs last month", "vs last year",
    # Collection/aging
    "collection status", "aging report", "ageing report", "days outstanding",
    "past due", "overdue amount",
]

# DOCUMENT signals - queries asking for KNOWLEDGE (explanations, policies, procedures)
# These indicate the user wants information FROM documents
DOCUMENT_STRONG_SIGNALS = [
    # Explicit document references
    "in the document", "from the document", "according to the document",
    "document says", "document states", "document mentions",
    "in the policy", "policy says", "policy states",
    "in the procedure", "procedure says",
    # Knowledge-seeking patterns
    "what is the policy", "what is the procedure", "what are the guidelines",
    "explain the", "describe the", "define the",
    "tell me about the", "information about the", "details about the",
    # Document listing queries
    "what documents", "which documents", "list documents", "show documents",
    "available documents", "documents available", "list docs",
    "do we have", "documents do we have",
    "list all documents", "show me the documents", "show me documents",
    # Document operations
    "summarise the", "summarize the", "summary of the",
    "compare the documents", "compare documents", "difference between the",
    "extract from", "list all the", "find all the",
    # Gap analysis
    "gap analysis", "what's missing", "gaps between",
]

# DOCUMENT question patterns - structural patterns that indicate document queries
# These match question structures, not specific content
DOCUMENT_QUESTION_PATTERNS = [
    r"^what\s+is\s+(?!the\s+(?:current|total|count|number))",  # "What is X" but not "What is the current count"
    r"^what\s+are\s+(?!the\s+(?:current|total|pending|overdue))",  # "What are X" but not "What are the pending invoices"
    r"^explain\s+",  # "Explain X"
    r"^describe\s+",  # "Describe X"
    r"^tell\s+me\s+about\s+",  # "Tell me about X"
    r"^how\s+does\s+(?!it\s+cost)",  # "How does X work" but not "How does it cost"
    r"^why\s+",  # "Why X"
    r"^when\s+(?!is\s+the\s+(?:due|deadline))",  # "When X" but not "When is the due date"
    r"(?:policy|procedure|guideline|process|workflow|rule)s?\s+(?:for|about|on|regarding)",  # "policy for X"
    r"according\s+to\s+",  # "According to X"
    r"based\s+on\s+",  # "Based on X"
    r"^summarise\b|^summarize\b|^summary\b",  # Summarization
    r"timeline|timelines|phases|milestones|schedule|deadlines",  # Project timeline queries
]

# ANALYTICS question patterns - structural patterns that indicate analytics queries
ANALYTICS_QUESTION_PATTERNS = [
    r"^how\s+(?:many|much)\s+",  # "How many X" / "How much X"
    r"^(?:show|list|get)\s+(?:me\s+)?(?:all\s+)?(?:the\s+)?(?:current|pending|overdue|unpaid)",  # "Show me current/pending X"
    r"^(?:what|show)\s+(?:is|are)\s+(?:the\s+)?(?:current|total|pending|outstanding)",  # "What is the current X"
    r"^list\s+(?:all\s+)?invoices",  # "List invoices"
    r"^(?:give|show|get)\s+(?:me\s+)?(?:the\s+)?(?:p&l|revenue|expenses|profit)",  # "Show me P&L"
    r"(?:trend|forecast|projection|predict)\s+(?:for|of)\s+",  # "Trend for X"
    r"compare\s+(?:this|last)\s+(?:month|quarter|year)",  # "Compare this month"
]

# Intent-specific trigger signals (for sub-classification within document/analytics)
INTENT_RULES: dict[str, list[str]] = {
    # Document Intelligence intents
    "doc_list": ["what documents", "documents available", "available documents", "list documents", "which documents", "show documents", "list docs", "list all documents", "show me the documents", "show me documents", "documents do we have"],
    "doc_summarise": ["summarise", "summarize", "brief", "overview", "tl;dr", "tldr", "summary", "give me a summary"],
    "doc_compare": ["compare", " vs ", "versus", "difference between", "contrast", "differences between"],
    "doc_qa": [],  # Catch-all for document queries - patterns handled above
    "doc_extract": ["extract", "list all", "pull out", "find all", "get all requirements", "show all", "what are all the"],
    "doc_gap": ["gap analysis", "what's missing", "gaps between", "whats missing", "not covered"],
    # Data Analytics intents
    "data_query": ["list invoices", "pending invoices", "overdue invoices", "invoice list", "show invoices"],
    "data_kpi": ["p&l", "p & l", "revenue", "expenses", "profit", "loss", "income statement"],
    "data_compare": ["mom", "m-o-m", "yoy", "y-o-y", "last year vs", "year over year", "month over month", "quarter over quarter"],
    "data_trend": ["trend over", "over time", "last n months", "historical trend", "trend analysis"],
    "data_forecast": ["predict", "next month projection", "forecast", "expectation for", "projection for"],
    "data_ageing": ["collection", "aging", "ageing", "days pending", "past due", "overdue amount"],
    "data_headcount": ["headcount", "employee count", "staff count", "team size", "workforce"],
    # Content Generation intents
    "generate_testcases": ["test cases", "test scenarios", "qa cases", "testing scenarios", "generate tests"],
    "generate_testplan": ["test plan", "testing strategy", "qa plan", "test strategy"],
    "generate_draft": ["write a", "draft a", "create a letter", "compose a", "generate a letter"],
    "generate_checklist": ["checklist for", "action items", "steps to do", "todo list", "create checklist"],
    # Charts
    "chart_line": ["trend chart", "line graph", "line chart", "over time graph"],
    "chart_bar": ["bar chart", "comparison chart", "bar graph"],
    "chart_pie": ["pie chart", "breakdown chart", "distribution chart"],
}

# Follow-up signals that indicate reusing last context (FT-07 enhanced)
FOLLOWUP_SIGNALS = ["that", "those", "also", "more detail", "what about", "and this", 
                    "another", "more about", "why", "how so", "can you", "what if",
                    "and for", "same for", "show that", "break it down", "drill down"]

# FT-07: Follow-up patterns for regex matching
FOLLOWUP_PATTERNS = [
    r"^why\??$",                        # Just "why?"
    r"^how so\??$",                     # "How so?"
    r"^(and|but|also|then)\s+",        # Starts with connective
    r"^what about\s+",                  # "What about X"
    r"^(same|similar)\s+for\s+",       # "Same for HR?"
    r"^(show|break|drill)\s+",         # "Show that", "Break it down"
    r"^(can you|could you)\s+",        # Polite follow-up
    r"^\w{1,4}\s+(for|from|in)\s+",   # Short reference like "same for Q2"
]

# FT-16: Conversational signals for greetings and capability queries
CONVERSATIONAL_SIGNALS = [
    "hello", "hi", "hey", "good morning", "good afternoon", "good evening",
    "what can you do", "help me", "what are you", "who are you",
    "how can you help", "what can i ask", "capabilities", "features",
    "thanks", "thank you", "bye", "goodbye",
]

# ═══════════════════════════════════════════════════════════════════════════════
# OUTPUT FORMAT DETECTION — Exact code from AGENT.md §5
# ═══════════════════════════════════════════════════════════════════════════════


def detect_output_format(query: str, intent: str) -> str:
    """
    Detect output format from query signals.
    
    Output format signals are HIGHEST priority — detected first.
    From AGENT.md §5 detect_output_format function.
    """
    q = query.lower()

    # Explicit signals — highest priority
    if any(x in q for x in ["as excel", "in excel", "spreadsheet", "xlsx"]):
        return "excel"
    if any(x in q for x in ["as pdf", "pdf report", "formatted report", "as a pdf"]):
        return "pdf"
    if any(x in q for x in ["as word", "word document", "as doc", "docx"]):
        return "word"
    if any(x in q for x in ["as csv", "raw data", "export data"]):
        return "csv"
    if any(x in q for x in ["chart", "graph", "visualise", "visualize", "plot"]):
        return "chart"

    # Intent-implied formats
    if intent in ("generate_testcases", "data_query", "doc_extract"):
        return "excel"
    if intent in ("generate_testplan", "generate_draft"):
        return "word"
    if intent in ("data_trend", "data_forecast", "data_compare"):
        return "chart+text"

    return "chat"  # default


# ═══════════════════════════════════════════════════════════════════════════════
# STRUCTURAL QUERY ANALYSIS (SCALABLE - NO HARDCODED DOC NAMES)
# ═══════════════════════════════════════════════════════════════════════════════


def _is_analytics_query(query: str) -> tuple[bool, float]:
    """
    Determine if query is asking for LIVE DATA (analytics).
    
    Analytics queries ask for:
    - Numbers, counts, amounts
    - Financial metrics (revenue, P&L, invoices)
    - Time-based comparisons (MoM, YoY)
    - Current/pending/overdue status
    
    Returns (is_analytics, confidence).
    """
    query_lower = query.lower()
    
    # Check strong analytics signals
    for signal in ANALYTICS_STRONG_SIGNALS:
        if signal in query_lower:
            logger.debug("analytics_signal_found", signal=signal, query=query[:50])
            return True, 0.92
    
    # Check analytics question patterns (regex)
    for pattern in ANALYTICS_QUESTION_PATTERNS:
        if re.search(pattern, query_lower):
            logger.debug("analytics_pattern_matched", pattern=pattern, query=query[:50])
            return True, 0.88
    
    return False, 0.0


def _is_document_query(query: str) -> tuple[bool, float]:
    """
    Determine if query is asking for KNOWLEDGE (document).
    
    Document queries ask for:
    - Explanations, definitions, policies
    - Information about concepts
    - Document content (summarize, compare, extract)
    - Procedures and guidelines
    
    Returns (is_document, confidence).
    """
    query_lower = query.lower()
    
    # Check strong document signals
    for signal in DOCUMENT_STRONG_SIGNALS:
        if signal in query_lower:
            logger.debug("document_signal_found", signal=signal, query=query[:50])
            return True, 0.92
    
    # Check document question patterns (regex)
    for pattern in DOCUMENT_QUESTION_PATTERNS:
        if re.search(pattern, query_lower):
            logger.debug("document_pattern_matched", pattern=pattern, query=query[:50])
            return True, 0.88
    
    return False, 0.0


def _get_specific_intent(query: str, engine_type: str) -> tuple[str, float]:
    """
    Get specific intent within an engine type (document or analytics).
    
    Args:
        query: User query
        engine_type: "document" or "analytics"
    
    Returns (specific_intent, confidence).
    """
    query_lower = query.lower()
    
    if engine_type == "document":
        # Check document-specific intents in priority order
        doc_intents = ["doc_list", "doc_summarise", "doc_compare", "doc_extract", "doc_gap"]
        for intent in doc_intents:
            for signal in INTENT_RULES.get(intent, []):
                if signal in query_lower:
                    return intent, 0.90
        # Default to doc_qa for knowledge queries
        return "doc_qa", 0.85
    
    elif engine_type == "analytics":
        # Check analytics-specific intents
        analytics_intents = ["data_query", "data_kpi", "data_compare", "data_trend", "data_forecast", "data_ageing", "data_headcount"]
        for intent in analytics_intents:
            for signal in INTENT_RULES.get(intent, []):
                if signal in query_lower:
                    return intent, 0.90
        # Default to data_query for data queries
        return "data_query", 0.85
    
    elif engine_type == "generation":
        # Check generation intents
        gen_intents = ["generate_testcases", "generate_testplan", "generate_draft", "generate_checklist"]
        for intent in gen_intents:
            for signal in INTENT_RULES.get(intent, []):
                if signal in query_lower:
                    return intent, 0.90
        return "generate_draft", 0.80
    
    return "unknown", 0.30


def _classify_by_rules(query: str) -> tuple[str, float]:
    """
    Pass 1: Classify query using structural analysis + keyword rules.
    
    SCALABLE approach (no hardcoded document names):
    1. First, check if query has STRONG analytics signals (invoice data, KPIs)
    2. Then, check if query has STRONG document signals (policy questions)
    3. Use regex patterns to detect query STRUCTURE (not content)
    4. Default to document engine for ambiguous knowledge-seeking queries
    
    Returns (intent, confidence).
    """
    query_lower = query.lower()
    
    # FT-16: Step 0 - Check conversational/greeting intents FIRST
    for signal in CONVERSATIONAL_SIGNALS:
        if query_lower == signal or query_lower.startswith(signal + " ") or query_lower.startswith(signal + ","):
            logger.info("conversational_intent_matched", signal=signal, query=query[:50])
            return "conversational", 0.95
    
    # Step 1: Check for content generation intents (highest priority for specific signals)
    gen_intents = ["generate_testcases", "generate_testplan", "generate_draft", "generate_checklist"]
    for intent in gen_intents:
        for signal in INTENT_RULES.get(intent, []):
            if signal in query_lower:
                return intent, 0.92
    
    # Step 2: Check if this is clearly an ANALYTICS query
    is_analytics, analytics_conf = _is_analytics_query(query)
    
    # Step 3: Check if this is clearly a DOCUMENT query
    is_document, document_conf = _is_document_query(query)
    
    # Step 4: Decide based on confidence scores
    if is_analytics and is_document:
        # Both matched - use the higher confidence one
        if analytics_conf > document_conf:
            intent, conf = _get_specific_intent(query, "analytics")
            logger.info("intent_resolved_to_analytics", query=query[:50], confidence=conf)
            return intent, conf
        else:
            intent, conf = _get_specific_intent(query, "document")
            logger.info("intent_resolved_to_document", query=query[:50], confidence=conf)
            return intent, conf
    
    elif is_analytics:
        intent, conf = _get_specific_intent(query, "analytics")
        logger.info("intent_classified_analytics", query=query[:50], intent=intent, confidence=conf)
        return intent, conf
    
    elif is_document:
        intent, conf = _get_specific_intent(query, "document")
        logger.info("intent_classified_document", query=query[:50], intent=intent, confidence=conf)
        return intent, conf
    
    # Step 5: Check chart intents
    chart_intents = ["chart_line", "chart_bar", "chart_pie"]
    for intent in chart_intents:
        for signal in INTENT_RULES.get(intent, []):
            if signal in query_lower:
                return intent, 0.88
    
    # Step 6: DEFAULT - ambiguous queries go to document engine
    # Rationale: Most user questions are seeking knowledge, not live data
    # Analytics queries have very specific patterns (invoices, revenue, KPIs)
    logger.info("intent_defaulting_to_document", query=query[:50], reason="no strong signals")
    return "doc_qa", 0.70


def _is_followup(query: str, conversation_history: list[dict] | None = None) -> bool:
    """
    FT-07: Enhanced follow-up detection using conversation history.
    
    Detects if query is a follow-up to previous response using:
    1. Explicit follow-up signals ("that", "those", "also", etc.)
    2. Regex patterns for common follow-up structures
    3. Short queries (<=4 words) with prior conversation history
    """
    # No history = can't be a follow-up
    if not conversation_history:
        return False
    
    query_lower = query.lower().strip()
    
    # Very short queries (under 5 words) with prior context are likely follow-ups
    word_count = len(query_lower.split())
    if word_count <= 4 and len(conversation_history) >= 2:
        logger.debug("followup_detected_short_query", word_count=word_count)
        return True
    
    # Check explicit follow-up signals
    for signal in FOLLOWUP_SIGNALS:
        if query_lower.startswith(signal) or f" {signal} " in query_lower:
            logger.debug("followup_signal_matched", signal=signal)
            return True
    
    # Check regex patterns
    for pattern in FOLLOWUP_PATTERNS:
        if re.search(pattern, query_lower):
            logger.debug("followup_pattern_matched", pattern=pattern)
            return True

    return False


# ═══════════════════════════════════════════════════════════════════════════════
# PASS 2: FINE-TUNED MODEL (Phase 8) → LLM FALLBACK
# ═══════════════════════════════════════════════════════════════════════════════


async def _classify_by_model_or_llm(
    query: str,
    conversation_history: list[dict] | None = None,
) -> tuple[str, float]:
    """
    Phase 8: Pass 2 using fine-tuned model with LLM fallback.
    
    Priority:
    1. Fine-tuned TF-IDF model (zero cost, <5ms)
    2. Haiku LLM fallback if model unavailable (~$0.0001)
    
    Args:
        query: User query string
        conversation_history: Previous turns for context
        
    Returns:
        (intent, confidence)
    """
    # Phase 8: Try fine-tuned model first
    if USE_FINETUNED_MODEL:
        model_intent, model_conf = classify_with_model(query)
        
        if model_intent != "unknown" and model_conf >= 0.5:
            logger.debug(
                "finetuned_model_classification",
                intent=model_intent,
                confidence=model_conf,
            )
            return model_intent, model_conf
    
    # Fallback to LLM
    return await _classify_by_llm(query, conversation_history)


async def _classify_by_llm(query: str, conversation_history: list[dict] | None = None) -> tuple[str, float]:
    """
    LLM fallback: Pass 2 with conversation history for context-aware classification.
    
    Cost: ~$0.0001 per call.
    """
    all_intents = list(INTENT_RULES.keys()) + ["conversational"]
    
    # Build history context for better follow-up classification
    history_context = ""
    if conversation_history:
        recent = conversation_history[-3:]  # Last 3 turns
        history_context = "\n".join(
            f"{t['role'].upper()}: {t['content'][:100]}"
            for t in recent
        )

    system_prompt = f"""You are a query classifier for an enterprise AI system.
{f"Recent conversation context:{chr(10)}{history_context}{chr(10)}" if history_context else ""}
Classify the user query into one of these intents:
{', '.join(all_intents)}

Return JSON only: {{"intent": "<intent>", "confidence": <0.0-1.0>}}

Rules:
- doc_* intents are for document questions
- data_* intents are for structured data queries (invoices, P&L, analytics)
- generate_* intents are for content creation
- chart_* intents are explicitly for visualization
- conversational: for greetings, help requests, casual chat
- If this appears to be a follow-up to the previous conversation, classify based on what the user is actually asking about
- "unknown" if truly ambiguous
"""

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": query},
    ]

    try:
        response, _ = await call_haiku(messages, max_tokens=100)

        # Parse JSON response
        import json

        # Extract JSON from response (handle markdown code blocks)
        if "```" in response:
            response = response.split("```")[1]
            if response.startswith("json"):
                response = response[4:]

        result = json.loads(response.strip())
        return result.get("intent", "unknown"), result.get("confidence", 0.50)

    except Exception as e:
        logger.warning("llm_classification_failed", error=str(e))
        return "unknown", 0.40


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ═══════════════════════════════════════════════════════════════════════════════


async def classify(
    query: str,
    conversation_history: list[dict] | None = None,
    user_id: Optional[str] = None,
    user_department: Optional[str] = None,
    user_access_level: Optional[int] = None,
    db: Optional[Session] = None,
) -> IntentResult:
    """
    Two-pass intent classification with conversation history support.
    
    From AGENT.md §5:
    - Pass 1: Keyword rules (≥0.80 → proceed)
    - Pass 2: Fine-tuned model (Phase 8) OR Haiku LLM call (~$0.0001)
    - Clarification widget if < 0.60 AND query < 6 words
    - Follow-up detection → reuse last session chunks (FT-07 enhanced)
    
    Phase 8 Enhancements:
    - Fine-tuned local model replaces LLM for Pass 2 (zero cost, <5ms)
    - Personalized intent biasing from user's history
    - Dynamic clarification options from documents table
    
    Args:
        query: User query string
        conversation_history: Previous turns for follow-up detection
        user_id: Optional user ID for personalized biasing
        user_department: Optional department for dynamic clarification
        user_access_level: Optional access level for document filtering
        db: Optional database session for biasing/clarification
    
    Returns:
        IntentResult with intent, confidence, output_format, 
        reuse_last_chunks, needs_clarification
    """
    log = logger.bind(query=query[:50])

    # FT-07: Enhanced follow-up detection with conversation history
    is_followup = _is_followup(query, conversation_history)
    if is_followup and conversation_history:
        log.info("followup_detected")
        return IntentResult(
            intent="followup",
            confidence=0.85,
            output_format="chat",
            reuse_last_chunks=True,
            needs_clarification=False,
        )

    # Phase 8: Get personalized intent bias
    intent_bias = {}
    if user_id and db:
        try:
            intent_bias = get_user_intent_bias(user_id, db, days=30)
        except Exception as e:
            log.debug("intent_bias_lookup_skipped", error=str(e))

    # Pass 1: Keyword rules
    intent, confidence = _classify_by_rules(query)
    log.debug("pass1_result", intent=intent, confidence=confidence)

    # Pass 2: Fine-tuned model OR LLM classification if confidence < 0.80
    if confidence < 0.80:
        model_intent, model_confidence = await _classify_by_model_or_llm(query, conversation_history)
        log.debug("pass2_result", intent=model_intent, confidence=model_confidence)

        # Phase 8: Apply personalized bias
        if intent_bias and model_confidence > 0:
            bias_multiplier = intent_bias.get(model_intent, 1.0)
            model_confidence = min(1.0, model_confidence * bias_multiplier)
            if bias_multiplier > 1.0:
                log.debug("personalized_bias_applied", intent=model_intent, multiplier=bias_multiplier)

        # Use model/LLM result if higher confidence
        if model_confidence > confidence:
            intent = model_intent
            confidence = model_confidence

    # Detect output format
    output_format = detect_output_format(query, intent)

    # Check if clarification needed
    # < 0.60 confidence AND < 6 words → show clarification options
    word_count = len(query.split())
    needs_clarification = confidence < 0.60 and word_count < 6

    # Generate clarification options if needed
    clarification_options = []
    if needs_clarification:
        # Phase 8: Use dynamic clarification if db context available
        if db and user_department and user_access_level:
            clarification_options = generate_dynamic_clarification(
                query=query,
                user_department=user_department,
                user_access_level=user_access_level,
                db=db,
            )
        else:
            # Fallback to static options
            clarification_options = _generate_clarification_options(query)

    log.info(
        "classification_complete",
        intent=intent,
        confidence=confidence,
        output_format=output_format,
        needs_clarification=needs_clarification,
    )

    return IntentResult(
        intent=intent,
        confidence=confidence,
        output_format=output_format,
        reuse_last_chunks=False,
        needs_clarification=needs_clarification,
        clarification_options=clarification_options,
    )


def _generate_clarification_options(query: str) -> list[str]:
    """
    Generate clarification options for ambiguous queries.
    
    Returns 2-3 clickable options based on likely interpretations.
    """
    query_lower = query.lower()

    # Common clarification patterns
    if "invoice" in query_lower:
        return [
            "Show all invoices this month",
            "Show pending invoices only",
            "Show overdue invoices with ageing",
        ]
    if "report" in query_lower:
        return [
            "Generate a P&L report",
            "Summarise a document",
            "Create an executive summary",
        ]
    if "help" in query_lower or "how" in query_lower:
        return [
            "What can EAIP help with?",
            "Show me example queries",
            "List available reports",
        ]

    # Generic options
    return [
        "Search documents",
        "Query financial data",
        "Generate a report",
    ]

