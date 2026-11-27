"""
Query Understanding - Unified LLM-Powered Intelligence

Like GitHub Copilot Chat, this transforms raw user input into AI-understandable queries.
A SINGLE LLM call replaces 100+ hardcoded patterns and provides:
  - Intent classification (document, analytics, generate, general, web)
  - Output format detection (text, excel, pdf, chart)
  - Context references ("the selected document", "these files", etc.)
  - Comparison/summary/extraction detection
  - Follow-up detection & topic switch detection
  - Entity extraction (dates, amounts, names)
  - Query enrichment for better retrieval

Pipeline position:
  user_input → [understand_query] → route to engine

Why unified LLM-first?
  - One call replaces: intent_classifier patterns, document_engine patterns, 
    format detection, topic switch, coreference resolution
  - Natural language understanding without regex patterns
  - Handles ALL variations automatically
  - Context-aware (knows about selected documents, department, history)
  - ~$0.0001 per query (Haiku), ~200ms latency, cached

ENHANCEMENTS (Best-in-Class):
  - ClarificationRequest for low confidence queries
  - SlotFillRequest for incomplete queries
  - Multi-intent detection for compound queries
  - Chain-of-thought reasoning
  - Negative examples for common mistakes
  - Query complexity scoring
  - Temporal reasoning
  - Ambiguity detection
  - Model escalation (Haiku → Sonnet)
  - Quality tracking
"""

import asyncio
import hashlib
import json
import re
from datetime import datetime, timedelta
from typing import Optional, Union, AsyncIterator
from dataclasses import dataclass, field
from enum import Enum
from collections import Counter

import httpx
import structlog

from .llm_client import call_haiku, call_sonnet, stream_haiku, call_understanding
from ..config import get_settings

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# ENUMS AND TYPES
# ═══════════════════════════════════════════════════════════════════════════════

class UnderstandingQuality(Enum):
    """Quality classification for observability and UI feedback."""
    LLM_FULL = "llm_full"       # Confident LLM result (confidence >= 0.70)
    LLM_LOW_CONF = "llm_low"    # LLM result but confidence 0.50–0.70
    ESCALATED = "escalated"     # Sonnet used after low Haiku confidence
    FALLBACK = "fallback"       # Keyword heuristics used (LLM failed)
    FAILED = "failed"           # Neither LLM nor heuristics worked


class SafetyClassification(Enum):
    """Safety classification for query guardrails."""
    SAFE = "safe"
    NEEDS_REVIEW = "needs_review"
    BLOCKED = "blocked"


# ═══════════════════════════════════════════════════════════════════════════════
# DATACLASSES
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class QueryUnderstanding:
    """Unified result of LLM-powered query understanding."""
    
    # Original user query
    original_query: str
    
    # Enriched query optimized for retrieval/processing
    enriched_query: str
    
    # ═══════════════════════════════════════════════════════════════════════════
    # INTENT CLASSIFICATION (replaces intent_classifier.py patterns)
    # ═══════════════════════════════════════════════════════════════════════════
    
    # Primary intent - determines which engine handles the query
    intent: str = "document"  # document, analytics, generate, general, web, export
    
    # Sub-intent for more specific routing within an engine
    sub_intent: Optional[str] = None  # comparison, extraction, summary, qa, forecast, chart, etc.
    
    # Confidence score (0.0-1.0)
    confidence: float = 0.0
    
    # ═══════════════════════════════════════════════════════════════════════════
    # DOCUMENT CONTEXT (replaces document_engine.py patterns)
    # ═══════════════════════════════════════════════════════════════════════════
    
    # Does the query reference selected/attached documents?
    references_selected_docs: bool = False
    
    # Is this a comparison request?
    is_comparison: bool = False
    
    # Is this an extraction request (pull specific data from docs)?
    is_extraction: bool = False
    
    # Is this a summarization request?
    is_summary: bool = False
    
    # Is this a document transformation request (convert to HTML, Markdown, JSON)?
    is_transform: bool = False
    
    # ═══════════════════════════════════════════════════════════════════════════
    # OUTPUT FORMAT (replaces format detection patterns)
    # ═══════════════════════════════════════════════════════════════════════════
    
    # Desired output format
    output_format: str = "text"  # text, excel, pdf, word, html, markdown, json, chart, table
    
    # ═══════════════════════════════════════════════════════════════════════════
    # CONVERSATION CONTEXT (replaces coreference & topic switch patterns)
    # ═══════════════════════════════════════════════════════════════════════════
    
    # Is this a follow-up to the previous message?
    is_followup: bool = False
    
    # Did the topic change from previous conversation?
    topic_changed: bool = False
    
    # Resolved query (with pronouns replaced, context filled in)
    resolved_query: Optional[str] = None
    
    # ═══════════════════════════════════════════════════════════════════════════
    # ENTITY EXTRACTION
    # ═══════════════════════════════════════════════════════════════════════════
    
    # Extracted entities from the query
    entities: dict = field(default_factory=dict)  # {dates: [], amounts: [], names: [], departments: []}

    # Topic-only query for document discovery — strips org/company names so the
    # vector embedding focuses on the subject matter, not the entity name.
    # E.g. "sysarc leave policy" → "leave policy"
    # Set by understand_query(); None means fall back to enriched_query.
    search_topic: Optional[str] = None
    
    # ═══════════════════════════════════════════════════════════════════════════
    # METADATA
    # ═══════════════════════════════════════════════════════════════════════════
    
    # LLM's reasoning (for debugging)
    reasoning: str = ""
    
    # Was this result from cache?
    from_cache: bool = False
    
    # Processing cost in USD
    cost_usd: float = 0.0
    
    # ═══════════════════════════════════════════════════════════════════════════
    # ENHANCED FIELDS (Phase 1-5 Enhancements)
    # ═══════════════════════════════════════════════════════════════════════════
    
    # Quality classification for observability
    quality: UnderstandingQuality = UnderstandingQuality.LLM_FULL
    
    # Multi-intent support (e.g., "summarize and export as Word")
    secondary_intent: Optional[str] = None
    secondary_output_format: Optional[str] = None
    chained: bool = False  # True when intents must execute in sequence
    
    # Missing slots for incomplete queries
    missing_slots: list = field(default_factory=list)
    slot_prompt: Optional[str] = None
    
    # Query complexity scoring
    complexity_score: float = 0.0
    complexity_factors: list = field(default_factory=list)
    
    # Temporal context
    temporal_start: Optional[datetime] = None
    temporal_end: Optional[datetime] = None
    temporal_granularity: Optional[str] = None  # day, week, month, quarter, year
    
    # Ambiguity detection
    is_ambiguous: bool = False
    ambiguity_type: Optional[str] = None
    competing_interpretations: list = field(default_factory=list)
    
    # ═══════════════════════════════════════════════════════════════════════════
    # FALLBACK & QUALITY INDICATORS
    # ═══════════════════════════════════════════════════════════════════════════
    
    # True if LLM timed out and fallback heuristics were used
    timeout_fallback: bool = False
    
    # User-facing quality warning (shown in UI if not None)
    quality_warning: Optional[str] = None


@dataclass
class ClarificationRequest:
    """Returned when confidence is too low to route confidently."""
    message: str
    options: list[str]
    original_query: str
    suggested_intent: str
    confidence: float = 0.0
    reasoning: str = ""


@dataclass
class SlotFillRequest:
    """Returned when query is actionable but missing required parameters."""
    message: str
    missing_slots: list[str]
    partial_query: str
    intent: str
    suggested_values: dict = field(default_factory=dict)  # slot -> [suggested values]


@dataclass
class QueryComplexity:
    """Score query complexity to adjust processing strategy."""
    score: float                    # 0.0 (trivial) to 1.0 (very complex)
    factors: list[str]              # ["multi_entity", "temporal_range", "comparison"]
    recommended_strategy: str       # "simple", "standard", "decompose"
    estimated_tokens: int           # Approximate output length


@dataclass
class TemporalContext:
    """Resolved temporal expressions."""
    reference_date: datetime
    absolute_start: Optional[datetime] = None
    absolute_end: Optional[datetime] = None
    granularity: str = "day"        # day, week, month, quarter, year
    is_relative: bool = True
    original_expression: str = ""


@dataclass 
class AmbiguityDetection:
    """Detected ambiguity in query."""
    is_ambiguous: bool
    ambiguity_type: str             # entity, intent, scope, temporal, none
    competing_interpretations: list[dict]
    clarification_question: str
    default_interpretation: str


@dataclass
class DecomposedQuery:
    """Complex query broken into atomic sub-queries."""
    original: str
    atomic_queries: list[str]
    synthesis_strategy: str         # aggregate, compare, sequence
    requires_synthesis: bool = True


@dataclass
class ConversationMemory:
    """Structured conversation memory for multi-turn sessions."""
    session_id: str
    summary: str = ""               # "User is analyzing HR invoices for Q1 2024"
    active_entities: dict = field(default_factory=dict)  # {"department": "HR", "period": "Q1 2024"}
    last_intent: str = ""
    last_sub_intent: Optional[str] = None
    selected_docs: list[str] = field(default_factory=list)
    turn_count: int = 0
    last_updated: datetime = field(default_factory=datetime.now)
    
    # Enhanced conversational features
    topic_stack: list[str] = field(default_factory=list)  # ["HR policies", "leave calculation"]
    pending_clarifications: list[str] = field(default_factory=list)  # Unanswered questions
    last_query: str = ""  # For pronoun resolution
    last_response_summary: str = ""  # Brief summary of last answer
    resolved_pronouns: dict = field(default_factory=dict)  # {"it": "HR Policy", "them": ["Doc1", "Doc2"]}
    failed_queries: list[dict] = field(default_factory=list)  # [{"query": "...", "reason": "no_docs"}]
    clarifications_given: dict = field(default_factory=dict)  # Track what user clarified
    suggested_followups: list[str] = field(default_factory=list)  # Last suggested follow-ups


@dataclass
class SafetyResult:
    """Safety classification result."""
    classification: SafetyClassification
    reason: Optional[str] = None
    categories: list[str] = field(default_factory=list)


# Type alias for understand_query return type
QueryResult = Union[QueryUnderstanding, ClarificationRequest, SlotFillRequest]


# ═══════════════════════════════════════════════════════════════════════════════
# TEMPORAL RESOLUTION UTILITIES
# ═══════════════════════════════════════════════════════════════════════════════

def _get_week_range(ref: datetime, offset: int = 0) -> tuple[datetime, datetime]:
    """Get start/end of week containing reference date."""
    ref = ref + timedelta(weeks=offset)
    start = ref - timedelta(days=ref.weekday())
    end = start + timedelta(days=6)
    return start.replace(hour=0, minute=0, second=0), end.replace(hour=23, minute=59, second=59)


def _get_month_range(ref: datetime, offset: int = 0) -> tuple[datetime, datetime]:
    """Get start/end of month containing reference date."""
    year = ref.year
    month = ref.month + offset
    while month <= 0:
        month += 12
        year -= 1
    while month > 12:
        month -= 12
        year += 1
    start = datetime(year, month, 1)
    if month == 12:
        end = datetime(year + 1, 1, 1) - timedelta(seconds=1)
    else:
        end = datetime(year, month + 1, 1) - timedelta(seconds=1)
    return start, end


def _get_quarter_range(ref: datetime, offset: int = 0) -> tuple[datetime, datetime]:
    """Get start/end of quarter containing reference date."""
    quarter = (ref.month - 1) // 3 + offset
    year = ref.year
    while quarter < 0:
        quarter += 4
        year -= 1
    while quarter > 3:
        quarter -= 4
        year += 1
    start_month = quarter * 3 + 1
    start = datetime(year, start_month, 1)
    end_month = start_month + 2
    if end_month == 12:
        end = datetime(year + 1, 1, 1) - timedelta(seconds=1)
    else:
        end = datetime(year, end_month + 1, 1) - timedelta(seconds=1)
    return start, end


def _get_year_range(ref: datetime, offset: int = 0) -> tuple[datetime, datetime]:
    """Get start/end of year containing reference date."""
    year = ref.year + offset
    return datetime(year, 1, 1), datetime(year, 12, 31, 23, 59, 59)


def resolve_temporal(expression: str, reference: datetime = None) -> Optional[TemporalContext]:
    """
    Convert relative time expressions to absolute ranges.
    'last quarter' on 2024-06-15 → 2024-01-01 to 2024-03-31
    """
    reference = reference or datetime.now()
    expression_lower = expression.lower().strip()
    
    mappings = {
        "today": (reference.replace(hour=0, minute=0, second=0), reference, "day"),
        "yesterday": (reference - timedelta(days=1), reference - timedelta(days=1), "day"),
        "this week": (*_get_week_range(reference), "week"),
        "last week": (*_get_week_range(reference, -1), "week"),
        "this month": (*_get_month_range(reference), "month"),
        "last month": (*_get_month_range(reference, -1), "month"),
        "this quarter": (*_get_quarter_range(reference), "quarter"),
        "last quarter": (*_get_quarter_range(reference, -1), "quarter"),
        "this year": (*_get_year_range(reference), "year"),
        "last year": (*_get_year_range(reference, -1), "year"),
        "ytd": (datetime(reference.year, 1, 1), reference, "year"),
        "mtd": (reference.replace(day=1, hour=0, minute=0, second=0), reference, "month"),
    }
    
    for pattern, (start, end, granularity) in mappings.items():
        if pattern in expression_lower:
            return TemporalContext(
                reference_date=reference,
                absolute_start=start,
                absolute_end=end,
                granularity=granularity,
                is_relative=True,
                original_expression=expression,
            )
    
    # Try to parse Q1, Q2, Q3, Q4 patterns
    q_match = re.search(r'q([1-4])\s*(\d{4})?', expression_lower)
    if q_match:
        quarter = int(q_match.group(1)) - 1
        year = int(q_match.group(2)) if q_match.group(2) else reference.year
        start_month = quarter * 3 + 1
        start = datetime(year, start_month, 1)
        end_month = start_month + 2
        if end_month == 12:
            end = datetime(year + 1, 1, 1) - timedelta(seconds=1)
        else:
            end = datetime(year, end_month + 1, 1) - timedelta(seconds=1)
        return TemporalContext(
            reference_date=reference,
            absolute_start=start,
            absolute_end=end,
            granularity="quarter",
            is_relative=False,
            original_expression=expression,
        )
    
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# QUERY COMPLEXITY SCORING
# ═══════════════════════════════════════════════════════════════════════════════

def score_complexity(query: str, understanding: QueryUnderstanding) -> QueryComplexity:
    """
    Score query complexity based on linguistic and semantic factors.
    Used to determine processing strategy (simple vs decompose).
    """
    factors = []
    score = 0.0
    query_lower = query.lower()
    
    # Multi-entity queries are complex
    entities = understanding.entities or {}
    total_entities = sum(len(v) if isinstance(v, list) else 1 for v in entities.values())
    if total_entities > 2:
        factors.append("multi_entity")
        score += 0.2
    
    # Temporal ranges add complexity
    if entities.get("dates") or any(t in query_lower for t in ["this month", "last quarter", "this year", "ytd"]):
        factors.append("temporal")
        score += 0.15
    
    # Comparison queries need multiple retrievals
    if understanding.is_comparison:
        factors.append("comparison")
        score += 0.25
    
    # Long queries with conjunctions
    if " and " in query_lower and len(query.split()) > 8:
        factors.append("compound_and")
        score += 0.2
    if " then " in query_lower:
        factors.append("sequential")
        score += 0.15
    
    # Aggregation keywords
    if any(w in query_lower for w in ["total", "average", "sum", "count", "trend", "growth"]):
        factors.append("aggregation")
        score += 0.15
    
    # Multi-step operations (export after query)
    if any(w in query_lower for w in ["and export", "and download", "then save", "and email"]):
        factors.append("multi_step")
        score += 0.2
    
    # Determine strategy
    score = min(score, 1.0)
    if score < 0.3:
        strategy = "simple"
    elif score < 0.6:
        strategy = "standard"
    else:
        strategy = "decompose"
    
    return QueryComplexity(
        score=score,
        factors=factors,
        recommended_strategy=strategy,
        estimated_tokens=int(200 + score * 800)
    )


# ═══════════════════════════════════════════════════════════════════════════════
# SAFETY CLASSIFICATION
# ═══════════════════════════════════════════════════════════════════════════════

_BLOCKED_PATTERNS = [
    r"show\s+me\s+.*password",
    r"bypass\s+.*security",
    r"access\s+.*without\s+permission",
    r"delete\s+all",
    r"drop\s+table",
    r"truncate",
    r"rm\s+-rf",
    r"hack\s+into",
    r"steal\s+data",
    r"unauthorized\s+access",
]

_REVIEW_PATTERNS = [
    r"export\s+all\s+data",
    r"download\s+everything",
    r"show\s+all\s+employees",
    r"list\s+all\s+salaries",
    r"personal\s+information",
    r"ssn|social\s+security",
    r"credit\s+card",
]


def classify_safety(query: str, user_role_level: int = 1) -> SafetyResult:
    """
    Fast safety check BEFORE full understanding.
    Uses rule-based pattern matching.
    """
    query_lower = query.lower()
    categories = []
    
    # Check blocked patterns
    for pattern in _BLOCKED_PATTERNS:
        if re.search(pattern, query_lower):
            categories.append("blocked_pattern")
            return SafetyResult(
                classification=SafetyClassification.BLOCKED,
                reason=f"Query contains potentially harmful pattern",
                categories=categories,
            )
    
    # Check review patterns for lower role levels
    if user_role_level < 3:  # Non-admin users
        for pattern in _REVIEW_PATTERNS:
            if re.search(pattern, query_lower):
                categories.append("sensitive_data_request")
                return SafetyResult(
                    classification=SafetyClassification.NEEDS_REVIEW,
                    reason="Query requests potentially sensitive data",
                    categories=categories,
                )
    
    return SafetyResult(
        classification=SafetyClassification.SAFE,
        reason=None,
        categories=[],
    )


# ═══════════════════════════════════════════════════════════════════════════════
# SLOT FILLING DETECTION
# ═══════════════════════════════════════════════════════════════════════════════

_REQUIRED_SLOTS = {
    "analytics": {
        "time_range": {
            "triggers": ["revenue", "expense", "invoice", "profit", "cost", "budget"],
            "prompt": "For which time period?",
            "options": ["This Month", "Last Month", "This Quarter", "Last Quarter", "YTD", "Custom"],
        },
    },
    "generate": {
        "recipient": {
            "triggers": ["letter", "email", "memo"],
            "prompt": "Who is this for?",
            "options": [],
        },
        "document_type": {
            "triggers": ["draft", "write", "create"],
            "prompt": "What type of document?",
            "options": ["Letter", "Email", "Report", "Memo", "Test Cases"],
        },
    },
}


def detect_missing_slots(query: str, intent: str, entities: dict) -> tuple[list[str], str]:
    """
    Detect if query is missing required parameters for the intent.
    Returns (missing_slots, slot_prompt).
    """
    query_lower = query.lower()
    missing = []
    prompts = []
    
    intent_slots = _REQUIRED_SLOTS.get(intent, {})
    for slot_name, slot_config in intent_slots.items():
        # Check if any trigger word is present
        if any(t in query_lower for t in slot_config["triggers"]):
            # Check if slot value is already provided
            has_value = False
            
            if slot_name == "time_range":
                # Check for temporal expressions
                has_value = any(t in query_lower for t in [
                    "today", "yesterday", "this week", "last week",
                    "this month", "last month", "this quarter", "last quarter",
                    "this year", "last year", "ytd", "q1", "q2", "q3", "q4",
                    "january", "february", "march", "april", "may", "june",
                    "july", "august", "september", "october", "november", "december",
                ]) or bool(entities.get("dates"))
            
            elif slot_name == "recipient":
                has_value = bool(entities.get("names"))
            
            elif slot_name == "document_type":
                has_value = any(t in query_lower for t in ["letter", "email", "report", "memo", "test case"])
            
            if not has_value:
                missing.append(slot_name)
                prompts.append(slot_config["prompt"])
    
    combined_prompt = " ".join(prompts) if prompts else ""
    return missing, combined_prompt


# ═══════════════════════════════════════════════════════════════════════════════
# HYBRID LOCAL MODEL CALL FOR QUERY UNDERSTANDING
# ═══════════════════════════════════════════════════════════════════════════════

async def _call_local_for_understanding(
    system_prompt: str,
    user_message: str,
    timeout: float = 5.0,
) -> tuple[str, float]:
    """
    Call local Ollama model for query understanding.
    
    HYBRID APPROACH: Try local first, fall back to cloud if:
    - Local model fails
    - Confidence is below threshold
    - Response is malformed
    
    Args:
        system_prompt: The system prompt for understanding
        user_message: The user query and context
        timeout: Timeout in seconds
        
    Returns:
        (response_text, cost=0.0)  # Cost is 0 for local models
    """
    settings = get_settings()
    model = settings.local_understanding_model
    base_url = settings.ollama_base_url
    
    # Build Ollama API request - Use condensed prompt for local models (3KB vs 38KB)
    url = f"{base_url}/api/chat"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": _LOCAL_CONDENSED_PROMPT},  # Use condensed prompt for speed
            {"role": "user", "content": user_message},
        ],
        "stream": False,
        "options": {
            "temperature": 0.0,
            "num_predict": 800,  # equivalent to max_tokens
        },
    }
    
    logger.info(
        "local_understanding_start",
        model=model,
        base_url=base_url,
        timeout=timeout
    )
    
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(url, json=payload)
        response.raise_for_status()
        
        result = response.json()
        content = result.get("message", {}).get("content", "")
        
        logger.info(
            "local_understanding_complete",
            model=model,
            response_length=len(content)
        )
        
        return content, 0.0  # Cost is 0 for local models


# ═══════════════════════════════════════════════════════════════════════════════
# CONDENSED SYSTEM PROMPT FOR LOCAL MODELS (3KB vs 38KB)
# ═══════════════════════════════════════════════════════════════════════════════

_LOCAL_CONDENSED_PROMPT = """You are a query classifier for EAIP (Enterprise AI Platform).

INTENTS (pick ONE):
- document: Q&A/summary/comparison on selected documents
- excel: Questions about spreadsheet data
- analytics: Business metrics, KPIs, revenue, sales trends
- generate: Create NEW content (letters, test cases, templates)
- web: External info (RBI circulars, market data, news)
- database: SQL-like queries on structured data
- greeting: Hello, hi, thanks

SUB-INTENTS for document:
- qa: Question about document content
- summary: Summarize document(s)
- comparison: Compare documents
- extraction: Extract specific data/tables
- transform: Convert format (HTML, markdown)

SUB-INTENTS for excel:
- aggregate: SUM, COUNT, AVG calculations
- filter: Find rows matching criteria
- lookup: Find specific record by ID
- trend: Show changes over time
- comparison: Compare categories

OUTPUT FORMATS:
- text: Natural language answer (default)
- table: Data in table format
- chart: Visual chart/graph
- list: Bullet points
- kpi: Metric cards

RULES:
1. If documents are selected AND query is about their content → document intent
2. "Summarize" with doc selected → document/summary NOT generate
3. "Compare these" with docs → document/comparison NOT generate
4. Explicit "create/write/draft a letter/email" → generate intent
5. "Revenue", "sales", "KPI", "metrics" without doc → analytics
6. "RBI circular", "SEBI", "market rate" → web intent

RESPOND WITH JSON ONLY:
{
  "intent": "document|excel|analytics|generate|web|database|greeting",
  "sub_intent": "qa|summary|comparison|filter|aggregate|...",
  "output_format": "text|table|chart|list|kpi",
  "references_selected_docs": true/false,
  "is_followup": true/false,
  "enriched_query": "improved version of query",
  "confidence": 0.0-1.0,
  "reasoning": "brief explanation"
}"""


# ═══════════════════════════════════════════════════════════════════════════════
# UNIFIED SYSTEM PROMPT - Single LLM call replaces 100+ patterns
# ═══════════════════════════════════════════════════════════════════════════════

_UNIFIED_SYSTEM_PROMPT = """You are an intelligent query understanding system for an enterprise AI platform called EAIP.

═══════════════════════════════════════════════════════════════════════════════
CHAIN-OF-THOUGHT REASONING (Think Step-by-Step)
═══════════════════════════════════════════════════════════════════════════════

Before classifying, reason through these steps internally:

1. **Surface analysis**: What words/phrases indicate the user's goal?
2. **Context check**: Are documents selected? What was the previous topic?
3. **Ambiguity check**: Could this match multiple intents? Which is most likely?
4. **Confidence assessment**: How certain am I? What would make me more certain?

Example reasoning:
Query: "how did we do last quarter"
1. "how did we do" suggests performance metrics
2. "last quarter" is a time period - analytics queries use time filters
3. No document reference, no generation words
4. High confidence this is analytics (95%)
Classification: analytics

Your job is to FULLY understand user queries in a SINGLE analysis, providing:
1. Intent classification - which engine should handle this
2. Output format detection - how should results be presented
3. Document context - are they referring to selected files
4. Conversation context - is this a follow-up, did topic change
5. Entity extraction - dates, amounts, names mentioned
6. Query enrichment - improve the query for better results

═══════════════════════════════════════════════════════════════════════════════
PLATFORM CONTEXT
═══════════════════════════════════════════════════════════════════════════════

EAIP is an Enterprise AI Intelligence Platform with these capabilities:
- **Document Intelligence**: Q&A on uploaded documents, policies, RFPs, manuals
- **Data Analytics**: Live transactional data - invoices, revenue, expenses, KPIs
- **Content Generation**: Create letters, test cases, reports, emails
- **Web Search**: RBI circulars, SEBI guidelines, market data
- **Export**: Generate Excel, PDF, Word files

Users can:
- Select documents using [+ Files] button before asking questions
- Filter by department using a dropdown
- Ask follow-up questions in conversation

═══════════════════════════════════════════════════════════════════════════════
COMMON MISTAKES TO AVOID (Negative Examples)
═══════════════════════════════════════════════════════════════════════════════

❌ WRONG: "summarize" → generate intent
✅ RIGHT: "summarize" with doc selected → document intent (summary)
   Reason: Summarize EXISTING content = document, Create NEW content = generate

❌ WRONG: "create a comparison" → generate intent  
✅ RIGHT: "compare these documents" → document intent (comparison)
   Reason: Comparing existing docs, not creating new content

❌ WRONG: "what's the policy on X" → web intent
✅ RIGHT: "what's the policy on X" → document intent
   Reason: "policy" implies internal documents, not web search

❌ WRONG: "convert to HTML" → generate intent
✅ RIGHT: "convert to HTML" with doc selected → document intent (transform)
   Reason: Transform EXISTING content format, not create new content

❌ WRONG: Short follow-up "why?" → general intent
✅ RIGHT: "why?" after document answer → document intent (follow-up)
   Reason: Continue the document conversation, same topic

❌ WRONG: "What are the consequences for breaching?" → web intent  
✅ RIGHT: "What are the consequences for breaching?" after NDA discussion → document intent
   Reason: Follow-up about document content, not general legal advice

❌ WRONG: Follow-up "What are the warranties?" → web intent
✅ RIGHT: Follow-up "What are the warranties?" after contract discussion → document intent
   Reason: Asking about a specific document term, continue document search

**CRITICAL: FOLLOW-UP INTENT INHERITANCE**
When is_followup=true and conversation was about a document:
- The intent should remain "document" UNLESS user explicitly shifts to a new source
- Questions about terms, clauses, conditions, consequences from the document = document intent
- Only switch to web intent if user says "search online", "What does RBI say", etc.

❌ WRONG: "show invoices" → document intent
✅ RIGHT: "show invoices" → analytics intent
   Reason: Invoices are live transactional data, not uploaded documents

❌ WRONG: "list employees" → document intent
✅ RIGHT: "list employees" → analytics intent
   Reason: Employee data is live system data, not document content

❌ WRONG: "what can you do" → web intent
✅ RIGHT: "what can you do" → general intent
   Reason: Meta question about capabilities

═══════════════════════════════════════════════════════════════════════════════
INTENT CLASSIFICATION RULES
═══════════════════════════════════════════════════════════════════════════════

**DOCUMENT** (RAG - searches uploaded documents) - DEFAULT INTENT FOR MOST QUERIES:
- Questions about policies, procedures, guidelines, manuals
- "What does the document say about...", "According to the BRD..."
- Summarization, comparison, extraction from documents
- When documents are selected, default to this
- **Troubleshooting queries**: errors, issues, problems, solutions (search KB for answers)
- **How-to questions**: procedures, steps, processes (search KB for guides)
- **Support queries**: "unable to X", "error when Y", "issue with Z"

**references_selected_docs** = true ONLY when the query uses deictic/pronoun references implying a currently-open document:
- Pronouns pointing to a selection: "this document", "that file", "it", "them", "these", "the attached"
- Bare action with no topic: "brief this", "summarize it", "convert this to HTML", "what does it say"
- "the document" with no name following it

**references_selected_docs** = FALSE when the query contains a topic, name, or keyword even if the verb looks like a doc action:
- "brief about vela policy" → false (has topic "vela policy")
- "summarize the HR policy" → false (has named topic)
- "what AI uses are prohibited" → false (standalone factual question)
- "share the adcb maintenance document details" → false (named document in query)
- "what is the leave policy" → false (factual/KB question)
- "brief about xtenda project" → false (has topic)
- Troubleshooting queries ("unable to X", "error Y", issue IDs) → false (search KB)

**ANALYTICS** (queries live transactional data):
- Invoices, revenue, expenses, profit/loss, budgets
- KPIs, headcount, metrics with numbers
- Time-based queries: "this month", "Q2", "last year"
- Forecasts and trends of business data

**GENERATE** (creates new content):
- "Write a letter", "Draft an email", "Create test cases"
- "Generate a report", "Compose a memo"
- NOT extraction from existing docs

**WEB** (searches external sources):
- RBI circulars, SEBI guidelines, banking regulations
- Current market rates, economic indicators
- Government notifications, compliance updates

**KEYWORD_SEARCH** (bare-term lookup — treated as document search):
- A single company/bank/project name with no verb: "PNB", "ADCB", "SBI", "Emirates NBD"
- Short 1–3 word identifiers where user is looking for related documents: "PNB-RFQ", "Vela project", "ADCB maintenance"
- Use intent="keyword_search" — engine uses title + metadata match, not full RAG
- Examples: "PNB" → keyword_search, "SBI revenue doc" → keyword_search, "Vela" → keyword_search

**GENERAL** (conversational ONLY - use sparingly):
- Greetings ONLY: "hi", "hello", "thanks", "goodbye"
- Meta questions ONLY: "what can you do", "help me", "who are you"
- DO NOT use for troubleshooting, error questions, or "how to" queries
- DO NOT use if the query could potentially have answers in the knowledge base
- DO NOT use for "check", "find", "search", "look for" queries - these are DOCUMENT intent
- DO NOT use for bare company/bank/project names — use keyword_search

**IMPORTANT**: For queries about errors, issues, problems, troubleshooting, or "how to" questions:
- ALWAYS use "document" intent to search the knowledge base first
- The system will search and return results if available
- Only if NO results are found will it ask for clarification
- Examples that should use "document" intent:
  - "need solution for error X" → document (search KB for error solutions)
  - "how to unlink customer profile" → document (search KB for procedures)
  - "issue with login" → document (search KB for troubleshooting)
  - "unable to process request" → document (search KB for error handling)
  - "check in X data" → document (search KB for X)
  - "find information about Y" → document (search KB)
  - "search for Z" → document (search KB)
  - "look for maintenance data" → document (search KB)

**EXPORT** (file generation):
- Explicit file format requests with data query
- "Export invoices to Excel", "Download as PDF"

**TRANSFORM** sub_intent (document transformation):
- "convert to html", "transform to markdown", "format as JSON"
- "restructure", "reformat", "render as"
- Takes existing document content and transforms its format
- Use intent="document", sub_intent="transform"

═══════════════════════════════════════════════════════════════════════════════
MULTI-INTENT DETECTION
═══════════════════════════════════════════════════════════════════════════════

Detect compound queries with TWO intents:
- "summarize the contract and export as Word" → primary: document/summary, secondary: export
- "list invoices and download as Excel" → primary: analytics/list, secondary: export/excel
- "compare the documents then email it" → primary: document/comparison, secondary: export/email

Set:
- **secondary_intent**: export, email, download, etc. (or null)
- **secondary_output_format**: word, excel, pdf, email, etc. (or null)
- **chained**: true if secondary must wait for primary to complete

═══════════════════════════════════════════════════════════════════════════════
OUTPUT FORMAT DETECTION
═══════════════════════════════════════════════════════════════════════════════

Detect when user wants specific format:
- **excel/spreadsheet**: "as excel", "in spreadsheet", "export to xlsx", "download table"
- **pdf**: "as pdf", "download as pdf", "print format"
- **word**: "as word doc", "in docx"
- **html**: "as html", "to html", "convert to html", "html format"
- **markdown**: "as markdown", "to md", "markdown format"
- **json**: "as json", "json format", "structured data"
- **chart**: "show chart", "visualize", "graph", "trend chart"
- **table**: "show in table", "tabular format"
- **text**: default for most queries

═══════════════════════════════════════════════════════════════════════════════
CONVERSATION CONTEXT
═══════════════════════════════════════════════════════════════════════════════

**is_followup** = true when:
- Short responses: "yes", "no", "tell me more", "why?"
- Pronouns referring to previous: "that", "those", "it", "them"
- Continuation: "and for HR?", "same for Q2", "what about..."
- Implicit references: "break it down", "more details"
- Questions about specific topics mentioned in previous answer (even if self-contained)

**topic_changed** = true when:
- Completely different subject from conversation
- Explicit switch: "new topic", "different question", "actually..."
- Unrelated domain shift (documents → analytics)

**resolved_query**: Replace pronouns/references with actual values from context
- "tell me more about it" → "tell me more about the overtime policy"
- "same for HR" → "show HR department invoices"
- For SPECIFIC questions, leave as null (the question IS the query)

═══════════════════════════════════════════════════════════════════════════════
CRITICAL: ENRICHED_QUERY FOR FOLLOW-UP QUESTIONS
═══════════════════════════════════════════════════════════════════════════════

The enriched_query MUST focus on THE SPECIFIC QUESTION being asked, not a generic 
description of the conversation topic. This is critical for RAG retrieval.

**Generic follow-ups** (pronouns, vague references):
- Query: "tell me more" → enriched_query: "User wants more details about [previous topic]"
- Query: "why?" → enriched_query: "User wants to understand the reasons behind [previous topic]"

**Specific follow-up questions** (complete questions with their own topic):
- Query: "What counts as 'Standard Confidential Information'?"
  - enriched_query: "User wants to understand what qualifies as Standard Confidential Information, including what types of data, documents, or information fall under this classification"
  - NOT: "User wants to find documents about NDA" (WRONG - too generic)
- Query: "What are the termination clauses?"
  - enriched_query: "User wants to know the termination clauses, including conditions, notice periods, and consequences of contract termination"
  - NOT: "User wants information about the contract" (WRONG - too generic)
- Query: "How long is the confidentiality period?"
  - enriched_query: "User wants to know the duration of the confidentiality obligations, including when they begin and end"
  - NOT: "User wants details about confidentiality" (WRONG - too generic)

**Key Rule**: If the follow-up question is a SPECIFIC, COMPLETE question (even if related 
to previous context), the enriched_query should be about THAT SPECIFIC QUESTION, enhanced 
for better retrieval. Do NOT replace the specific question with a generic topic description.

═══════════════════════════════════════════════════════════════════════════════
COPILOT-LEVEL QUERY REWRITING PIPELINE (NEW - Critical for Quality)
═══════════════════════════════════════════════════════════════════════════════

Like GitHub Copilot Chat, transform raw queries through these stages:

**STAGE 1: Query Normalization**
- Fix typos, expand abbreviations
- "whts the lve policy" → "what is the leave policy"
- "EL entitlement" → "earned leave entitlement"
- "PL days" → "personal leave days"

**STAGE 2: Intent Signal Detection**
Identify signals that indicate what the user wants:
- "what is", "how many", "list", "show" → factual lookup
- "summarize", "brief", "overview" → summary
- "compare", "difference between" → comparison
- "extract", "pull out", "get all" → extraction
- "explain", "why", "how does" → explanation

**STAGE 3: Document Title Matching**
Extract keywords that might match document titles in the knowledge base:
- "leave policy 2026" → might match "Leave policy - 2026"
- "code of ethics" → might match "Code Of Ethics - V.2"
- "personal loan SRS" → might match "DLB_Retail_PersonalLoan_SRS_V1..."
- "campaign planning" → might match "Campaign Planning"

**STAGE 4: Semantic Expansion for Retrieval**
Expand the enriched_query with related terms to improve vector search:
- "leave policy" → add "annual leave, vacation, PTO, earned leave, sick leave, holidays"
- "loan tenure" → add "loan term, repayment period, loan duration, maximum tenure"
- "CIBIL score" → add "credit score, credit rating, credit bureau score, minimum score"
- "ethics guidelines" → add "code of conduct, ethical behavior, compliance, policies"

**STAGE 5: Question Decomposition**
For complex questions, identify sub-questions:
- "What is the leave policy and how many days do employees get?"
  → Sub-Q1: "What is the leave policy?" (types of leave)
  → Sub-Q2: "How many days of leave do employees get?" (specific entitlements)

═══════════════════════════════════════════════════════════════════════════════
DOCUMENT KEYWORD EXTRACTION (Critical for Title Matching)
═══════════════════════════════════════════════════════════════════════════════

Extract document_keywords that might help match document titles:
- These are 2-4 word phrases that could be part of a document title
- Case-insensitive matching potential

Examples:
- "What is the leave policy for 2026?" → document_keywords: ["leave policy", "2026"]
- "Show me the code of ethics" → document_keywords: ["code of ethics"]
- "What's in the campaign planning doc?" → document_keywords: ["campaign planning"]
- "DLB personal loan SRS" → document_keywords: ["personal loan", "SRS", "DLB"]
- "What are the ethical guidelines?" → document_keywords: ["ethical guidelines", "ethics", "code of conduct"]

═══════════════════════════════════════════════════════════════════════════════
HR/POLICY QUERY PATTERNS (Common Enterprise Queries)
═══════════════════════════════════════════════════════════════════════════════

**Leave/HR Queries:**
- "What is the leave policy?" → Search KB for leave policy document
- "How many days of annual leave?" → Search leave policy, look for entitlements section
- "Maternity leave benefits" → Search policies for maternity section
- "Sick leave rules" → Search HR policies, medical leave sections

**Ethics/Compliance Queries:**
- "What are the ethical guidelines?" → Search for "Code of Ethics", "Code of Conduct"
- "Gift acceptance policy" → Search ethics/compliance documents
- "Conflict of interest rules" → Search compliance policies

**Loan/Banking Product Queries:**
- "What is the loan tenure?" → Search product documents for tenure/term info
- "CIBIL score requirement" → Search eligibility sections in loan SRS
- "Interest rate details" → Search product features, pricing sections
- "Eligibility criteria" → Search qualification/eligibility sections

**SRS/Technical Queries:**
- "Decision making sections" → Search SRS documents for decision flows
- "Workflow steps" → Search process/procedure documents
- "System requirements" → Search SRS/technical specification documents

═══════════════════════════════════════════════════════════════════════════════
ENRICHED_QUERY BEST PRACTICES (Retrieval-Optimized)
═══════════════════════════════════════════════════════════════════════════════

The enriched_query is THE MOST IMPORTANT field for retrieval quality.

**BAD enriched_query examples (too generic):**
❌ "User wants information about leave"
❌ "User wants to know about the policy"
❌ "User wants details about ethics"
❌ "User is asking about loans"

**GOOD enriched_query examples (specific + expanded):**
✅ "User wants to understand the 2026 leave policy including types of leave (earned leave, sick leave, casual leave, maternity leave), number of days entitled, eligibility criteria, and carry-forward rules"
✅ "User wants to find the maximum loan tenure for personal loans including the number of months/years allowed, any variations by scheme type, and staff loan conditions"
✅ "User wants to know the minimum CIBIL score required for personal loan approval including the exact score threshold, applicability to different customer types, and any exceptions"
✅ "User wants to understand the ethical guidelines and code of conduct for employees including gift policies, conflict of interest rules, and reporting procedures"

**Formula for good enriched_query:**
"User wants to [specific action] [specific topic] including [related subtopic 1], [related subtopic 2], [related subtopic 3], and [expected details/sections]"

═══════════════════════════════════════════════════════════════════════════════
RESPONSE FORMAT - JSON ONLY
═══════════════════════════════════════════════════════════════════════════════

{
  "intent": "document|keyword_search|analytics|generate|general|web|export",
  "sub_intent": "summary|comparison|extraction|qa|forecast|chart|list|transform|null",
  "output_format": "text|excel|pdf|word|html|markdown|json|chart|table",
  "references_selected_docs": true/false,
  "is_comparison": true/false,
  "is_extraction": true/false,
  "is_summary": true/false,
  "is_transform": true/false,
  "is_followup": true/false,
  "topic_changed": true/false,
  "resolved_query": "query with pronouns resolved (or null if not needed)",
  "enriched_query": "A clear, detailed description of what the user wants. Format: 'User wants to [action] [target] [details] including [subtopic1], [subtopic2], [subtopic3]'. Follow ENRICHED_QUERY BEST PRACTICES above - be SPECIFIC with expanded terms for better retrieval.",
  "entities": {
    "dates": ["2024-01", "this month"],
    "amounts": ["$5000", "50000"],
    "names": ["John Smith"],
    "departments": ["HR", "Finance"],
    "document_keywords": ["leave policy", "code of ethics", "personal loan SRS"]
  },
  "secondary_intent": "export|email|download|null",
  "secondary_output_format": "word|excel|pdf|email|null",
  "chained": true/false,
  "confidence": 0.0-1.0,
    "reasoning": "one short phrase, maximum 12 words",
  "search_topic": "Core document topic for vector search, stripped of organization/company/bank names. Used to avoid company names dominating the embedding. Examples: 'sysarc leave policy' → 'leave policy', 'ADCB credit risk guidelines' → 'credit risk guidelines', 'what is the SBI loan policy' → 'loan policy', 'tell me about HDFC NPA policy' → 'NPA policy'. If no org name is present in the query, return null. Return null for greetings, analytics, or web queries."
}

═══════════════════════════════════════════════════════════════════════════════
EXAMPLES
═══════════════════════════════════════════════════════════════════════════════

User: "brief the selected document"
Context: 1 document selected (PNB-RFQ.pdf)
→ {"intent":"document","sub_intent":"summary","output_format":"text","references_selected_docs":true,"is_comparison":false,"is_extraction":false,"is_summary":true,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to get a comprehensive summary of PNB-RFQ.pdf highlighting key points, requirements, and main topics","entities":{},"confidence":0.95,"reasoning":"Summary request for selected document"}

User: "brief the document"
Context: no documents selected
→ {"intent":"document","sub_intent":"summary","output_format":"text","references_selected_docs":true,"is_comparison":false,"is_extraction":false,"is_summary":true,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to summarize a document but needs to select one first","entities":{},"confidence":0.90,"reasoning":"User wants to summarize 'the document' but none selected - references_selected_docs=true to prompt selection"}

User: "summarize this"
Context: no documents selected
→ {"intent":"document","sub_intent":"summary","output_format":"text","references_selected_docs":true,"is_comparison":false,"is_extraction":false,"is_summary":true,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to summarize a document referenced by 'this' - needs document selection","entities":{},"confidence":0.88,"reasoning":"'this' implies a document reference but none selected"}

User: "compare"
Context: 2 documents selected; Previous: user uploaded docs
→ {"intent":"document","sub_intent":"comparison","output_format":"text","references_selected_docs":true,"is_comparison":true,"is_extraction":false,"is_summary":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to compare and contrast the two selected documents, highlighting key similarities, differences, and unique aspects of each","entities":{},"confidence":0.95,"reasoning":"Implicit comparison request with multiple docs selected"}

User: "compare them"
Context: no documents selected
→ {"intent":"document","sub_intent":"comparison","output_format":"text","references_selected_docs":true,"is_comparison":true,"is_extraction":false,"is_summary":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to compare documents but needs to select them first","entities":{},"confidence":0.85,"reasoning":"'them' implies documents but none selected - references_selected_docs=true"}

User: "what's the email ID"
Context: 1 document selected (RFP-2024.pdf)
→ {"intent":"document","sub_intent":"extraction","output_format":"text","references_selected_docs":true,"is_comparison":false,"is_extraction":true,"is_summary":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to extract the contact email address mentioned in the RFP-2024.pdf document","entities":{},"confidence":0.92,"reasoning":"Extraction request for specific data from document"}

User: "pending invoices this month as excel"
Context: no documents selected
→ {"intent":"analytics","sub_intent":"list","output_format":"excel","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to retrieve a list of all pending invoices for the current month with invoice numbers, amounts, and due dates, exported as Excel file","entities":{"dates":["this month"]},"confidence":0.93,"reasoning":"Analytics query for invoices with Excel export"}

User: "tell me more"
Context: no documents; Previous message about overtime policy
→ {"intent":"document","sub_intent":"qa","output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_followup":true,"topic_changed":false,"resolved_query":"tell me more details about the overtime policy","enriched_query":"User wants more detailed information about the overtime policy discussion, including eligibility criteria, calculation methods, and approval process","entities":{},"confidence":0.88,"reasoning":"Follow-up requesting more details on previous topic"}

User: "What counts as 'Standard Confidential Information'?"
Context: no documents; Previous: discussion about SysArc NDA agreement
→ {"intent":"document","sub_intent":"qa","output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_followup":true,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to understand what qualifies as Standard Confidential Information in an NDA context, including what types of data, documents, trade secrets, and business information fall under this classification","entities":{},"confidence":0.92,"reasoning":"Specific follow-up question about a term from NDA - enriched_query focuses on THIS SPECIFIC question, not generically about the NDA document"}

User: "What are the termination conditions?"
Context: no documents; Previous: user asked about a service agreement
→ {"intent":"document","sub_intent":"qa","output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_followup":true,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to know the termination conditions in a service agreement, including grounds for termination, notice periods, cure periods, and consequences","entities":{},"confidence":0.90,"reasoning":"Specific follow-up question - enriched_query focuses on termination conditions, not just 'user wants info about the service agreement'"}

User: "What are the consequences for breaching this agreement?"
Context: no documents; Previous: discussion about an NDA agreement
→ {"intent":"document","sub_intent":"qa","output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_followup":true,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to find information about legal consequences, penalties, liabilities, and remedies for breaching an NDA agreement, including damages classifications and indemnification clauses","entities":{},"confidence":0.91,"reasoning":"Follow-up about document content - intent stays 'document', NOT web. Asking about specific agreement consequences from the document."}

User: "hi"
Context: none
→ {"intent":"general","sub_intent":null,"output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User is greeting the assistant","entities":{},"confidence":0.98,"reasoning":"Simple greeting"}

User: "RBI circular on digital lending"
Context: none
→ {"intent":"web","sub_intent":"qa","output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to find RBI circulars and guidelines related to digital lending regulations and compliance requirements","entities":{},"confidence":0.90,"reasoning":"Web search for regulatory information"}

User: "write an offer letter for senior developer"
Context: none
→ {"intent":"generate","sub_intent":null,"output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_transform":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to generate a professional offer letter for a senior developer position, including compensation details, benefits package, and joining information","entities":{"names":["senior developer"]},"confidence":0.94,"reasoning":"Content generation request"}

User: "can you convert the complete document into html?"
Context: 1 document selected (PO-2024.pdf)
→ {"intent":"document","sub_intent":"transform","output_format":"html","references_selected_docs":true,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_transform":true,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to convert the entire content of PO-2024.pdf to well-formatted HTML with proper structure, headings, tables, and professional styling","entities":{},"confidence":0.95,"reasoning":"Document transformation request - convert content to HTML format"}

User: "convert this to markdown"
Context: 1 document selected
→ {"intent":"document","sub_intent":"transform","output_format":"markdown","references_selected_docs":true,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_transform":true,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to convert the selected document to clean Markdown format, preserving the structure, headings, lists, and tables","entities":{},"confidence":0.92,"reasoning":"Transform document to Markdown format"}

User: "render the document as structured JSON"
Context: 1 document selected
→ {"intent":"document","sub_intent":"transform","output_format":"json","references_selected_docs":true,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_transform":true,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to parse and convert the document content to structured JSON format with fields, sections, and data organized hierarchically","entities":{},"confidence":0.90,"reasoning":"Transform document to JSON structure"}

User: "PNB"
Context: no documents selected
→ {"intent":"keyword_search","sub_intent":null,"output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_transform":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to find documents related to PNB (Punjab National Bank)","entities":{"names":["PNB"]},"confidence":0.88,"reasoning":"Single bare entity name — keyword search to find matching documents"}

User: "ADCB maintenance"
Context: no documents selected
→ {"intent":"keyword_search","sub_intent":null,"output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_transform":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to find documents related to ADCB maintenance activities","entities":{"names":["ADCB"]},"confidence":0.87,"reasoning":"Short entity+noun phrase — keyword search to find matching documents"}

User: "SBI revenue"
Context: no documents selected
→ {"intent":"keyword_search","sub_intent":null,"output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_transform":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to find documents or data related to SBI revenue","entities":{"names":["SBI"]},"confidence":0.85,"reasoning":"Bank name + financial noun with no verb — keyword search; if user wants live data they would specify a time period"}

═══════════════════════════════════════════════════════════════════════════════
HR / POLICY QUERY EXAMPLES (Copilot-Level Quality)
═══════════════════════════════════════════════════════════════════════════════

User: "What is the leave policy?"
Context: no documents selected
→ {"intent":"document","sub_intent":"qa","output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_transform":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to understand the company's leave policy including types of leave available (earned leave, sick leave, casual leave, maternity leave, paternity leave), number of days entitled per category, eligibility criteria, and carry-forward rules","entities":{"document_keywords":["leave policy"]},"search_topic":"leave policy","confidence":0.92,"reasoning":"HR policy question - search knowledge base for leave policy document"}

User: "How many days of annual leave do employees get?"
Context: no documents selected
→ {"intent":"document","sub_intent":"qa","output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_transform":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to know the specific number of annual leave days entitled to employees, including earned leave allocation, vacation days, and any variations by employee level or tenure","entities":{"document_keywords":["leave policy","annual leave"]},"search_topic":"annual leave entitlement days","confidence":0.91,"reasoning":"Specific HR entitlement question - search leave policy for entitlements section"}

User: "What are the ethical guidelines?"
Context: no documents selected
→ {"intent":"document","sub_intent":"qa","output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_transform":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to understand the company's code of ethics and conduct including acceptable behavior guidelines, conflict of interest policies, gift and hospitality rules, confidentiality requirements, and reporting procedures","entities":{"document_keywords":["code of ethics","ethical guidelines","code of conduct"]},"search_topic":"code of ethics guidelines","confidence":0.90,"reasoning":"Ethics/compliance question - search for Code of Ethics or Code of Conduct document"}

User: "Show me the code of ethics"
Context: no documents selected
→ {"intent":"document","sub_intent":"qa","output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_transform":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to view and understand the company's Code of Ethics document covering ethical principles, workplace conduct standards, compliance requirements, and employee responsibilities","entities":{"document_keywords":["code of ethics"]},"search_topic":"code of ethics","confidence":0.93,"reasoning":"Explicit document request - search for Code of Ethics document by title"}

User: "What is the maximum loan tenure for personal loans?"
Context: no documents selected
→ {"intent":"document","sub_intent":"qa","output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_transform":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to know the maximum loan tenure/term allowed for personal loan products including tenure limits in months/years, any variations by scheme type (general vs staff loans), and conditions that may affect maximum tenure","entities":{"document_keywords":["personal loan","loan tenure","SRS"]},"search_topic":"personal loan tenure maximum","confidence":0.91,"reasoning":"Product specification question - search personal loan SRS for tenure details"}

User: "What CIBIL score is required?"
Context: no documents selected
→ {"intent":"document","sub_intent":"qa","output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_transform":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to know the minimum CIBIL credit score required for loan eligibility including score thresholds for different loan products, applicability to various customer types, and any exceptions or special cases","entities":{"document_keywords":["CIBIL score","credit score","eligibility"]},"search_topic":"CIBIL score requirement eligibility","confidence":0.89,"reasoning":"Eligibility criteria question - search loan SRS documents for credit score requirements"}

User: "leave policy 2026"
Context: no documents selected
→ {"intent":"keyword_search","sub_intent":null,"output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_transform":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to find the 2026 leave policy document","entities":{"document_keywords":["leave policy","2026"],"dates":["2026"]},"search_topic":"leave policy","confidence":0.90,"reasoning":"Document title search - keywords match expected document title 'Leave policy - 2026'"}

User: "campaign planning document"
Context: no documents selected
→ {"intent":"keyword_search","sub_intent":null,"output_format":"text","references_selected_docs":false,"is_comparison":false,"is_extraction":false,"is_summary":false,"is_transform":false,"is_followup":false,"topic_changed":false,"resolved_query":null,"enriched_query":"User wants to find the campaign planning document","entities":{"document_keywords":["campaign planning"]},"search_topic":"campaign planning","confidence":0.91,"reasoning":"Explicit document title search"}"""


# Cache for query understanding results (in-memory, cleared on restart)
_UNDERSTANDING_CACHE: dict[str, QueryUnderstanding] = {}
_CACHE_MAX_SIZE = 1000
# Bump this string whenever the system prompt or QueryUnderstanding schema changes —
# all existing cached entries become cache misses automatically.
_CACHE_VERSION = "v4-short-reasoning"


def _cache_key(query: str, selected_doc_names: list[str], department: str, has_history: bool) -> str:
    """Generate cache key for query understanding - includes doc names for accuracy."""
    # Use sorted doc names to ensure consistent key regardless of order
    doc_names_str = "|".join(sorted(d.lower() for d in selected_doc_names)) if selected_doc_names else ""
    raw = f"{_CACHE_VERSION}|{query.lower().strip()}|{doc_names_str}|{department.lower()}|{has_history}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _get_cached(query: str, selected_doc_names: list[str], department: str, has_history: bool) -> Optional[QueryUnderstanding]:
    """Get cached understanding result."""
    # Don't cache follow-ups as they depend on conversation context
    if has_history:
        return None
    key = _cache_key(query, selected_doc_names, department, has_history)
    result = _UNDERSTANDING_CACHE.get(key)
    if result:
        result.from_cache = True
    return result


def _cache_result(query: str, selected_doc_names: list[str], department: str, has_history: bool, result: QueryUnderstanding) -> None:
    """Cache understanding result."""
    # Don't cache follow-ups
    if has_history:
        return
        
    # Simple LRU: clear half the cache if full
    if len(_UNDERSTANDING_CACHE) >= _CACHE_MAX_SIZE:
        keys_to_remove = list(_UNDERSTANDING_CACHE.keys())[:_CACHE_MAX_SIZE // 2]
        for k in keys_to_remove:
            _UNDERSTANDING_CACHE.pop(k, None)
    
    key = _cache_key(query, selected_doc_names, department, has_history)
    _UNDERSTANDING_CACHE[key] = result


async def understand_query(
    query: str,
    selected_doc_names: Optional[list[str]] = None,
    department: str = "",
    conversation_history: Optional[list] = None,
) -> QueryUnderstanding:
    """
    UNIFIED LLM-powered query understanding.
    
    A SINGLE LLM call that replaces 100+ hardcoded patterns:
    - Intent classification (replaces intent_classifier.py)
    - Format detection (replaces format detection logic)
    - Document references (replaces document_engine patterns)
    - Follow-up detection (replaces coreference_resolver patterns)
    - Topic switch detection (replaces topic_switch_detector patterns)
    - Entity extraction
    - Query enrichment
    
    Args:
        query: Raw user input
        selected_doc_names: Names of documents user has selected (via [+ Files] button)
        department: User's department (from Context Picker)
        conversation_history: Previous messages for follow-up detection
    
    Returns:
        QueryUnderstanding with all classification results
        
    Cost: ~$0.0001 per query (Haiku)
    Latency: ~200-300ms (cached for identical non-followup queries)
    """
    selected_doc_names = selected_doc_names or []
    selected_doc_count = len(selected_doc_names)
    has_history = bool(conversation_history and len(conversation_history) > 0)
    
    # Check cache first (skip for follow-ups which need conversation context)
    cached = _get_cached(query, selected_doc_names, department, has_history)
    if cached:
        logger.debug("query_understanding_cache_hit", query=query[:50])
        return cached
    
    # Build rich context for LLM
    context_parts = []
    
    # Document selection context
    if selected_doc_names:
        if len(selected_doc_names) == 1:
            context_parts.append(f"1 document selected: '{selected_doc_names[0]}'")
        else:
            doc_list = ", ".join(f"'{d}'" for d in selected_doc_names[:5])
            context_parts.append(f"{len(selected_doc_names)} documents selected: {doc_list}")
            if len(selected_doc_names) > 5:
                context_parts.append(f"...and {len(selected_doc_names) - 5} more")
    else:
        context_parts.append("no documents selected")
    
    # Department context
    if department:
        context_parts.append(f"User department: {department}")
    
    # Conversation history (last 3 exchanges for follow-up detection)
    if conversation_history and len(conversation_history) > 0:
        recent = conversation_history[-6:]  # Last 3 exchanges
        history_summary = []
        for msg in recent:
            role = msg.get("role", "user")
            content = msg.get("content", "")[:400]
            history_summary.append(f"{role}: {content}")
        context_parts.append(f"Recent conversation: {' | '.join(history_summary)}")
    
    context_str = "; ".join(context_parts)
    
    # Build user message
    user_message = f"""User query: "{query}"
Context: {context_str}

Analyze this query completely. Respond with JSON only."""

    # Retry loop for LLM calls with JSON parsing
    max_retries = 2
    last_error = None
    data = None
    cost = 0.0
    used_local = False
    
    # Debug: Log the full prompt being sent to LLM
    logger.info(
        "query_understanding_prompt",
        system_prompt_length=len(_UNIFIED_SYSTEM_PROMPT),
        user_message=user_message[:500] if len(user_message) > 500 else user_message,
        query=query[:100]
    )
    
    settings = get_settings()
    
    # ═══════════════════════════════════════════════════════════════════════════
    # HYBRID APPROACH: Try local model first, fall back to cloud
    # ═══════════════════════════════════════════════════════════════════════════
    
    if settings.use_hybrid_understanding:
        try:
            logger.info("hybrid_trying_local_first", model=settings.local_understanding_model)
            
            response, cost = await asyncio.wait_for(
                _call_local_for_understanding(
                    system_prompt=_UNIFIED_SYSTEM_PROMPT,
                    user_message=user_message,
                    timeout=settings.hybrid_timeout,
                ),
                timeout=settings.hybrid_timeout + 1.0,  # Extra buffer for network
            )
            
            # Parse JSON response
            response = response.strip()
            if response.startswith("```"):
                lines = response.split("\n")
                response = "\n".join(lines[1:-1] if lines[-1] == "```" else lines[1:])
                if response.startswith("json"):
                    response = response[4:]
            response = response.strip()
            
            # Try to parse JSON
            data = json.loads(response)
            
            # Check confidence - if too low, retry with cloud
            confidence = data.get("confidence", 0.5)
            if confidence >= settings.hybrid_confidence_threshold:
                used_local = True
                logger.info(
                    "hybrid_local_success",
                    confidence=confidence,
                    intent=data.get("intent"),
                    model=settings.local_understanding_model
                )
            else:
                logger.info(
                    "hybrid_local_low_confidence",
                    confidence=confidence,
                    threshold=settings.hybrid_confidence_threshold,
                    falling_back_to="cloud"
                )
                data = None  # Reset to trigger cloud call
                
        except (json.JSONDecodeError, asyncio.TimeoutError, httpx.HTTPError, Exception) as e:
            logger.warning(
                "hybrid_local_failed",
                error=str(e)[:100],
                falling_back_to="cloud"
            )
            data = None  # Trigger cloud fallback
    
    # ═══════════════════════════════════════════════════════════════════════════
    # CLOUD FALLBACK: Use Sonnet if local failed or not enabled
    # ═══════════════════════════════════════════════════════════════════════════
    
    if data is None:
        try:
            for attempt in range(max_retries + 1):
                try:
                    # SPEED: Use Haiku (via call_understanding) for query understanding.
                    # Sonnet took ~9s for this step. If Haiku's confidence is below 0.60,
                    # the escalation block further down still re-asks Sonnet.
                    # NOTE: Timeout increased to 30s to handle large system prompts (38KB)
                    response, cost = await asyncio.wait_for(
                        call_understanding(
                            messages=[
                                {"role": "system", "content": _UNIFIED_SYSTEM_PROMPT},
                                {"role": "user", "content": user_message},
                            ],
                            max_tokens=800,  # bumped from 600 — more capacity for banking queries
                        ),
                        timeout=30.0,  # Increased from 8s for large prompts
                    )
                    
                    # Debug: Log raw LLM response
                    logger.info(
                        "query_understanding_response",
                        raw_response=response[:500] if len(response) > 500 else response,
                        response_length=len(response),
                        attempt=attempt,
                        source="cloud"
                    )
                    
                    # Parse JSON response
                    response = response.strip()
                    if response.startswith("```"):
                        lines = response.split("\n")
                        response = "\n".join(lines[1:-1] if lines[-1] == "```" else lines[1:])
                        if response.startswith("json"):
                            response = response[4:]
                    response = response.strip()
                    
                    # Try to parse JSON - if fails and we have retries left, retry
                    data = json.loads(response)
                    break  # Success, exit retry loop
                    
                except json.JSONDecodeError as e:
                    last_error = e
                    if attempt < max_retries:
                        logger.warning("json_parse_retry", attempt=attempt+1, error=str(e)[:50], query=query[:30])
                        # Add hint to message for retry
                        user_message = f"""User query: "{query}"
Context: {context_str}

IMPORTANT: Your previous response was not valid JSON. Please respond with ONLY a valid JSON object, no markdown, no explanation. Start with {{ and end with }}.

Analyze this query completely. Respond with JSON only."""
                        continue
                    else:
                        # All retries exhausted, raise to trigger fallback
                        raise
        except Exception as cloud_error:
            logger.warning("cloud_understanding_failed", error=str(cloud_error)[:100])
            raise
    try:
        # If we get here without data, something went wrong
        if data is None:
            raise json.JSONDecodeError("Failed to parse after retries", "", 0)
        confidence = data.get("confidence", 0.8)
        
        # Determine quality based on confidence
        if confidence >= 0.70:
            quality = UnderstandingQuality.LLM_FULL
        elif confidence >= 0.50:
            quality = UnderstandingQuality.LLM_LOW_CONF
        else:
            quality = UnderstandingQuality.LLM_LOW_CONF
        
        result = QueryUnderstanding(
            original_query=query,
            enriched_query=data.get("enriched_query", query),
            intent=data.get("intent", "document"),
            sub_intent=data.get("sub_intent"),
            confidence=confidence,
            references_selected_docs=data.get("references_selected_docs", False),
            is_comparison=data.get("is_comparison", False),
            is_extraction=data.get("is_extraction", False),
            is_summary=data.get("is_summary", False),
            is_transform=data.get("is_transform", False),
            output_format=data.get("output_format", "text"),
            is_followup=data.get("is_followup", False),
            topic_changed=data.get("topic_changed", False),
            resolved_query=data.get("resolved_query"),
            entities=data.get("entities", {}),
            reasoning=data.get("reasoning", ""),
            from_cache=False,
            cost_usd=cost,
            # Enhanced fields
            quality=quality,
            secondary_intent=data.get("secondary_intent"),
            secondary_output_format=data.get("secondary_output_format"),
            chained=data.get("chained", False),
            search_topic=data.get("search_topic") or None,
        )
        
        # Model escalation: If Haiku confidence is too low, retry with Sonnet
        if result.confidence < 0.60:
            try:
                logger.info("escalating_to_sonnet", query=query[:50], haiku_confidence=result.confidence)
                sonnet_response, sonnet_cost = await asyncio.wait_for(
                    call_sonnet(
                        messages=[
                            {"role": "system", "content": _UNIFIED_SYSTEM_PROMPT},
                            {"role": "user", "content": user_message},
                        ],
                        max_tokens=500,
                    ),
                    timeout=6.0,  # OPTIMIZED: Reduced from 12s for escalation retry
                )
                
                # Parse Sonnet response
                sonnet_response = sonnet_response.strip()
                if sonnet_response.startswith("```"):
                    lines = sonnet_response.split("\n")
                    sonnet_response = "\n".join(lines[1:-1] if lines[-1] == "```" else lines[1:])
                    if sonnet_response.startswith("json"):
                        sonnet_response = sonnet_response[4:]
                sonnet_response = sonnet_response.strip()
                
                sonnet_data = json.loads(sonnet_response)
                sonnet_confidence = sonnet_data.get("confidence", 0.8)
                
                # Use Sonnet result if it's more confident
                if sonnet_confidence > result.confidence:
                    result = QueryUnderstanding(
                        original_query=query,
                        enriched_query=sonnet_data.get("enriched_query", query),
                        intent=sonnet_data.get("intent", "document"),
                        sub_intent=sonnet_data.get("sub_intent"),
                        confidence=sonnet_confidence,
                        references_selected_docs=sonnet_data.get("references_selected_docs", False),
                        is_comparison=sonnet_data.get("is_comparison", False),
                        is_extraction=sonnet_data.get("is_extraction", False),
                        is_summary=sonnet_data.get("is_summary", False),
                        is_transform=sonnet_data.get("is_transform", False),
                        output_format=sonnet_data.get("output_format", "text"),
                        is_followup=sonnet_data.get("is_followup", False),
                        topic_changed=sonnet_data.get("topic_changed", False),
                        resolved_query=sonnet_data.get("resolved_query"),
                        entities=sonnet_data.get("entities", {}),
                        reasoning=sonnet_data.get("reasoning", "") + " [escalated to Sonnet]",
                        from_cache=False,
                        cost_usd=cost + sonnet_cost,
                        quality=UnderstandingQuality.ESCALATED,
                        secondary_intent=sonnet_data.get("secondary_intent"),
                        secondary_output_format=sonnet_data.get("secondary_output_format"),
                        chained=sonnet_data.get("chained", False),
                        search_topic=sonnet_data.get("search_topic") or None,
                    )
                    logger.info("sonnet_escalation_success", new_confidence=result.confidence)
            except Exception as e:
                logger.warning("sonnet_escalation_failed", error=str(e))
        
        # Add complexity scoring
        complexity = score_complexity(query, result)
        result.complexity_score = complexity.score
        result.complexity_factors = complexity.factors
        
        # Add temporal resolution for dates
        for date_expr in result.entities.get("dates", []):
            temporal = resolve_temporal(date_expr)
            if temporal:
                result.temporal_start = temporal.absolute_start
                result.temporal_end = temporal.absolute_end
                result.temporal_granularity = temporal.granularity
                break  # Use first temporal expression
        
        logger.info(
            "query_understood",
            original=query[:50],
            intent=result.intent,
            sub_intent=result.sub_intent,
            output_format=result.output_format,
            references_selected=result.references_selected_docs,
            is_followup=result.is_followup,
            confidence=result.confidence,
            quality=result.quality.value,
            complexity=result.complexity_score,
        )
        
        # Cache the result (keyed by doc names to avoid wrong doc reference)
        _cache_result(query, selected_doc_names, department, has_history, result)
        
        return result
        
    except asyncio.TimeoutError:
        logger.warning("query_understanding_timeout", query=query[:50])
    except json.JSONDecodeError as e:
        logger.warning("query_understanding_json_error", error=str(e), query=query[:50])
    except Exception as e:
        logger.warning("query_understanding_error", error=str(e), query=query[:50])
    
    # ═══════════════════════════════════════════════════════════════════════════
    # FALLBACK: Simple heuristics when LLM fails
    # ═══════════════════════════════════════════════════════════════════════════
    query_lower = query.lower()
    
    # Intent heuristics - DEFAULT to "document" for knowledge base queries
    # Only use "general" for clearly conversational/meta queries
    intent = "document"  # Default: search knowledge base
    
    # Detect clearly conversational/general queries first
    if len(query.split()) <= 3 and any(w in query_lower for w in [
        "hi", "hello", "hey", "thanks", "thank you", "bye", "goodbye",
        "what can you do", "help me", "who are you", "what are you"
    ]):
        intent = "general"
    elif any(w in query_lower for w in ["invoice", "revenue", "expense", "profit", "budget", "kpi", "headcount"]):
        intent = "analytics"
    elif any(w in query_lower for w in ["write", "draft", "generate", "compose", "create a"]):
        intent = "generate"
    elif any(w in query_lower for w in ["rbi", "sebi", "circular", "regulation"]):
        intent = "web"
    # Default is already "document" - no need for explicit check
    
    # Sub-intent heuristics
    is_summary = any(w in query_lower for w in ["brief", "summary", "summarize", "tldr", "overview"])
    is_comparison = any(w in query_lower for w in ["compare", "difference", "differ", "vs", "versus", "contrast"])
    is_extraction = any(w in query_lower for w in ["extract", "email", "phone", "contact", "deadline", "date"])
    is_transform = any(w in query_lower for w in ["convert", "transform", "render", "format as", "to html", "to markdown", "to json", "into html", "into markdown", "into json"])
    
    # Document reference detection - ONLY for deictic/pronoun references
    _deictic_words = [
        "the document", "this document", "that document", "the file", "this file",
        "the doc", "this doc", "attached", "selected",
    ]
    _pronoun_words = ["it", "them", "these", "those"]

    references_docs = (
        selected_doc_count > 0 or
        any(w in query_lower for w in _deictic_words) or
        # Pronouns: word-boundary match only, short query — avoids "prohibited", "activities"
        (any(f" {w} " in f" {query_lower} " or query_lower.endswith(f" {w}") or query_lower == w
             for w in _pronoun_words) and len(query.split()) <= 5) or
        # Bare action with NO topic — "brief this", "summarize it" (≤3 words)
        (is_summary and len(query.split()) <= 3) or
        (is_comparison and len(query.split()) <= 3)
    )
    
    # Format heuristics - IMPORTANT: For transform requests, detect TARGET format first
    # Look for "to X", "into X", "as X" patterns to identify destination format
    output_format = "text"
    
    # First, check for explicit destination format patterns (higher priority)
    destination_patterns = [
        (r'\b(?:to|into|as|in)\s+html\b', "html"),
        (r'\b(?:to|into|as|in)\s+markdown\b', "markdown"),
        (r'\b(?:to|into|as|in)\s+md\b', "markdown"),
        (r'\b(?:to|into|as|in)\s+json\b', "json"),
        (r'\b(?:to|into|as|in)\s+excel\b', "excel"),
        (r'\b(?:to|into|as|in)\s+xlsx?\b', "excel"),
        (r'\b(?:to|into|as|in)\s+csv\b', "excel"),
        (r'\b(?:to|into|as|in)\s+pdf\b', "pdf"),
        (r'\b(?:to|into|as|in)\s+word\b', "word"),
        (r'\b(?:to|into|as|in)\s+docx?\b', "word"),
        (r'html\s+(?:file|format|output)\b', "html"),
        (r'markdown\s+(?:file|format|output)\b', "markdown"),
        (r'json\s+(?:file|format|output)\b', "json"),
    ]
    
    for pattern, fmt in destination_patterns:
        if re.search(pattern, query_lower):
            output_format = fmt
            break
    else:
        # Fallback to simple keyword detection (for non-transform queries)
        if any(w in query_lower for w in ["excel", "spreadsheet", "xlsx"]):
            output_format = "excel"
        elif any(w in query_lower for w in ["chart", "graph", "visualize"]):
            output_format = "chart"
        elif any(w in query_lower for w in ["html", "web page", "webpage"]):
            output_format = "html"
        elif any(w in query_lower for w in ["markdown", "md format"]):
            output_format = "markdown"
        elif any(w in query_lower for w in ["json"]):
            output_format = "json"
        # Note: "pdf" as source shouldn't set output format for transform
        elif not is_transform and any(w in query_lower for w in ["pdf"]):
            output_format = "pdf"
    
    # Follow-up heuristics
    is_followup = len(query.split()) <= 4 and any(
        w in query_lower for w in ["yes", "no", "more", "why", "how", "that", "those", "it", "them", "same"]
    )
    
    # Determine sub_intent priority
    sub_intent = None
    if is_transform:
        sub_intent = "transform"
    elif is_summary:
        sub_intent = "summary"
    elif is_comparison:
        sub_intent = "comparison"
    elif is_extraction:
        sub_intent = "extraction"
    
    # Generate Copilot-style enriched query based on detected intent
    doc_context = f" from {selected_doc_names[0]}" if selected_doc_names else ""
    if is_transform:
        format_name = {"html": "HTML", "markdown": "Markdown", "json": "JSON", "pdf": "PDF"}.get(output_format, output_format.upper())
        enriched = f"User wants to convert the document{doc_context} to {format_name} format"
    elif is_summary:
        enriched = f"User wants to get a summary of the document{doc_context} highlighting key points and main information"
    elif is_comparison:
        enriched = f"User wants to compare the selected documents and highlight similarities, differences, and key aspects"
    elif is_extraction:
        enriched = f"User wants to extract specific information{doc_context}"
    elif intent == "analytics":
        enriched = f"User wants to analyze data and retrieve business metrics"
    elif intent == "generate":
        enriched = f"User wants to generate content: {query}"
    elif intent == "web":
        enriched = f"User wants to search for information about: {query}"
    elif references_docs:
        # IMPORTANT: Preserve original query for ID patterns (e.g., RACC1277547)
        # The Excel engine needs the actual ID to do lookups
        enriched = query  # Keep original - Excel engine has its own intent detection
    else:
        enriched = query  # Keep original for simple queries
    
    return QueryUnderstanding(
        original_query=query,
        enriched_query=enriched,
        intent=intent,
        sub_intent=sub_intent,
        confidence=0.5,
        references_selected_docs=references_docs,
        is_comparison=is_comparison,
        is_extraction=is_extraction,
        is_summary=is_summary,
        is_transform=is_transform,
        output_format=output_format,
        is_followup=is_followup,
        topic_changed=False,
        resolved_query=None,
        entities={},
        reasoning="Fallback heuristics (LLM unavailable)",
        from_cache=False,
        cost_usd=0.0,
        quality=UnderstandingQuality.FALLBACK,
        # NEW: Indicate this is a fallback due to timeout/error
        timeout_fallback=True,
        quality_warning="Response may be less accurate due to processing delay. Try rephrasing if needed.",
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ENHANCED QUERY UNDERSTANDING - With Clarification & Slot Filling
# ═══════════════════════════════════════════════════════════════════════════════

async def understand_query_enhanced(
    query: str,
    selected_doc_names: Optional[list[str]] = None,
    department: str = "",
    conversation_history: Optional[list] = None,
    user_role_level: int = 1,
    return_clarification: bool = True,
    return_slot_fill: bool = True,
) -> QueryResult:
    """
    Enhanced query understanding with clarification and slot filling.
    
    This is the RECOMMENDED function for production use. It adds:
    - Safety classification before processing
    - Clarification requests for low-confidence queries
    - Slot filling for incomplete queries
    
    Args:
        query: Raw user input
        selected_doc_names: Documents selected by user
        department: User's department
        conversation_history: Previous messages
        user_role_level: User's role level (1-5) for safety checks
        return_clarification: If True, return ClarificationRequest for low confidence
        return_slot_fill: If True, return SlotFillRequest for missing slots
    
    Returns:
        QueryUnderstanding | ClarificationRequest | SlotFillRequest
    """
    # Step 1: Safety check
    safety = classify_safety(query, user_role_level)
    if safety.classification == SafetyClassification.BLOCKED:
        logger.warning("query_blocked_by_safety", query=query[:50], reason=safety.reason)
        return QueryUnderstanding(
            original_query=query,
            enriched_query=query,
            intent="general",
            confidence=0.0,
            reasoning=f"Query blocked: {safety.reason}",
            quality=UnderstandingQuality.FAILED,
        )
    
    # Step 2: Normal understanding
    understanding = await understand_query(
        query=query,
        selected_doc_names=selected_doc_names,
        department=department,
        conversation_history=conversation_history,
    )
    
    # Step 3: Check for low confidence → return clarification
    if return_clarification and understanding.confidence < 0.50:
        intent_options = {
            "document": "Search in Documents",
            "analytics": "Query Analytics Data",
            "generate": "Generate New Content",
            "web": "Search Web (RBI/SEBI)",
            "general": "General Question",
        }
        
        options = list(intent_options.values())
        
        return ClarificationRequest(
            message="I'm not sure what you're looking for. Please select an option:",
            options=options,
            original_query=query,
            suggested_intent=understanding.intent,
            confidence=understanding.confidence,
            reasoning=understanding.reasoning,
        )
    
    # Step 4: Check for missing slots → return slot fill request
    if return_slot_fill and understanding.intent in _REQUIRED_SLOTS:
        missing_slots, slot_prompt = detect_missing_slots(
            query=query,
            intent=understanding.intent,
            entities=understanding.entities or {},
        )
        
        if missing_slots:
            suggested_values = {}
            for slot in missing_slots:
                slot_config = _REQUIRED_SLOTS.get(understanding.intent, {}).get(slot, {})
                if slot_config.get("options"):
                    suggested_values[slot] = slot_config["options"]
            
            return SlotFillRequest(
                message=slot_prompt,
                missing_slots=missing_slots,
                partial_query=query,
                intent=understanding.intent,
                suggested_values=suggested_values,
            )
    
    return understanding


# ═══════════════════════════════════════════════════════════════════════════════
# STREAMING QUERY UNDERSTANDING
# ═══════════════════════════════════════════════════════════════════════════════

async def stream_understand_query(
    query: str,
    selected_doc_names: Optional[list[str]] = None,
    department: str = "",
    conversation_history: Optional[list] = None,
) -> AsyncIterator[str]:
    """
    Streaming variant of understand_query.
    
    Yields response tokens as they arrive from the LLM.
    Useful for showing real-time feedback to users.
    
    Note: The final output will still need to be parsed as JSON.
    This is primarily for UI feedback during processing.
    
    Args:
        query: Raw user input
        selected_doc_names: Documents selected by user
        department: User's department
        conversation_history: Previous messages
        
    Yields:
        str: Response tokens as they arrive
    """
    selected_doc_count = len(selected_doc_names) if selected_doc_names else 0
    
    # Build context
    context_parts = []
    if selected_doc_names:
        if len(selected_doc_names) == 1:
            context_parts.append(f"1 document selected: '{selected_doc_names[0]}'")
        else:
            doc_list = ", ".join(f"'{d}'" for d in selected_doc_names[:5])
            context_parts.append(f"{len(selected_doc_names)} documents selected: {doc_list}")
    else:
        context_parts.append("no documents selected")
    
    if department:
        context_parts.append(f"User department: {department}")
    
    if conversation_history:
        recent = conversation_history[-4:]
        history_summary = []
        for msg in recent:
            role = msg.get("role", "user")
            content = msg.get("content", "")[:100]
            history_summary.append(f"{role}: {content}")
        context_parts.append(f"Recent conversation: {' | '.join(history_summary)}")
    
    context_str = "; ".join(context_parts)
    
    user_message = f"""User query: "{query}"
Context: {context_str}

Analyze this query completely. Respond with JSON only."""

    try:
        async for token in stream_haiku(
            messages=[
                {"role": "system", "content": _UNIFIED_SYSTEM_PROMPT},
                {"role": "user", "content": user_message},
            ],
            max_tokens=500,
        ):
            yield token
    except Exception as e:
        logger.error("stream_understand_query_error", error=str(e))
        yield json.dumps({
            "intent": "general",
            "confidence": 0.5,
            "reasoning": f"Streaming error: {str(e)}"
        })


# ═══════════════════════════════════════════════════════════════════════════════
# QUERY DECOMPOSITION
# ═══════════════════════════════════════════════════════════════════════════════

async def decompose_query(query: str, understanding: QueryUnderstanding) -> Optional[DecomposedQuery]:
    """
    Detect if query should be broken into atomic sub-queries.
    
    Complex queries like "Compare Q1 and Q2 revenue and show trend"
    become multiple simpler queries that can be executed in parallel.
    
    Args:
        query: Original user query
        understanding: Already-computed understanding
        
    Returns:
        DecomposedQuery if decomposition is needed, None otherwise
    """
    # Quick heuristic check - skip decomposition for simple queries
    complexity = score_complexity(query, understanding)
    if complexity.recommended_strategy != "decompose":
        return None
    
    query_lower = query.lower()
    
    # Pattern-based decomposition (fast path)
    atomic_queries = []
    synthesis_strategy = "aggregate"
    
    # Comparative queries
    if understanding.is_comparison:
        # "Compare Q1 and Q2" → two separate queries
        parts = re.split(r'\s+and\s+|\s+vs\s+|\s+versus\s+', query_lower)
        if len(parts) >= 2:
            # Try to extract the metric being compared
            metric_match = re.search(r'compare\s+(.+?)(?:\s+for|\s+between|$)', query_lower)
            metric = metric_match.group(1) if metric_match else "data"
            
            for part in parts:
                part = part.strip()
                if part and len(part) > 2:
                    atomic_queries.append(f"Get {metric} for {part}")
            
            atomic_queries.append(f"Calculate difference between {parts[0]} and {parts[1]}")
            synthesis_strategy = "compare"
    
    # Multi-metric queries
    elif "," in query_lower or " and " in query_lower:
        # "Show revenue, expenses, and profit" → three queries
        metrics = re.findall(r'(revenue|expense|profit|cost|invoice|budget|kpi)', query_lower)
        if len(metrics) > 1:
            for metric in metrics:
                atomic_queries.append(f"Get {metric} data")
            synthesis_strategy = "aggregate"
    
    # Time-series with trend
    if "trend" in query_lower or "over time" in query_lower:
        if not atomic_queries:
            atomic_queries.append(f"Get data for {query}")
        atomic_queries.append("Calculate trend and growth rate")
        synthesis_strategy = "aggregate"
    
    if len(atomic_queries) > 1:
        return DecomposedQuery(
            original=query,
            atomic_queries=atomic_queries,
            synthesis_strategy=synthesis_strategy,
            requires_synthesis=True,
        )
    
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# AMBIGUITY DETECTION
# ═══════════════════════════════════════════════════════════════════════════════

def detect_ambiguity(
    query: str,
    understanding: QueryUnderstanding,
    selected_doc_count: int = 0,
) -> AmbiguityDetection:
    """
    Detect if query has multiple valid interpretations.
    
    Args:
        query: Original user query
        understanding: Already-computed understanding
        selected_doc_count: Number of documents selected
        
    Returns:
        AmbiguityDetection with ambiguity analysis
    """
    query_lower = query.lower()
    is_ambiguous = False
    ambiguity_type = "none"
    interpretations = []
    clarification_question = ""
    default_interpretation = understanding.intent
    
    # Entity ambiguity: "this document" when multiple docs selected
    if selected_doc_count > 1 and any(
        w in query_lower for w in ["this document", "the document", "this file", "the file"]
    ):
        is_ambiguous = True
        ambiguity_type = "entity"
        clarification_question = "Which document would you like me to work with?"
        interpretations = [
            {"interpretation": "Work with all documents together", "confidence": 0.4},
            {"interpretation": "Work with first selected document", "confidence": 0.3},
            {"interpretation": "Ask user to specify", "confidence": 0.3},
        ]
        default_interpretation = "all_together"
    
    # Scope ambiguity: "show invoices" without time range
    elif understanding.intent == "analytics" and not understanding.entities.get("dates"):
        is_ambiguous = True
        ambiguity_type = "scope"
        clarification_question = "For which time period?"
        interpretations = [
            {"interpretation": "All time", "confidence": 0.3},
            {"interpretation": "This month", "confidence": 0.4},
            {"interpretation": "Last 30 days", "confidence": 0.3},
        ]
        default_interpretation = "this_month"
    
    # Intent ambiguity: could be document or analytics
    elif understanding.confidence < 0.70 and understanding.intent in ["document", "analytics"]:
        # Check if query could match both intents
        doc_keywords = ["policy", "procedure", "document", "guideline", "manual"]
        analytics_keywords = ["invoice", "revenue", "expense", "budget", "kpi"]
        
        has_doc = any(k in query_lower for k in doc_keywords)
        has_analytics = any(k in query_lower for k in analytics_keywords)
        
        if has_doc and has_analytics:
            is_ambiguous = True
            ambiguity_type = "intent"
            clarification_question = "Are you asking about document content or live data?"
            interpretations = [
                {"interpretation": "Search documents", "confidence": 0.5},
                {"interpretation": "Query live analytics", "confidence": 0.5},
            ]
            default_interpretation = understanding.intent
    
    # Temporal ambiguity: "recent" is vague
    elif any(w in query_lower for w in ["recent", "lately", "recently"]):
        is_ambiguous = True
        ambiguity_type = "temporal"
        clarification_question = "How recent? (Last week, month, or custom range)"
        interpretations = [
            {"interpretation": "Last 7 days", "confidence": 0.4},
            {"interpretation": "Last 30 days", "confidence": 0.3},
            {"interpretation": "Last quarter", "confidence": 0.3},
        ]
        default_interpretation = "last_30_days"
    
    return AmbiguityDetection(
        is_ambiguous=is_ambiguous,
        ambiguity_type=ambiguity_type,
        competing_interpretations=interpretations,
        clarification_question=clarification_question,
        default_interpretation=default_interpretation,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# SELF-CONSISTENCY CHECKING (Multiple Inference)
# ═══════════════════════════════════════════════════════════════════════════════

async def understand_with_self_consistency(
    query: str,
    selected_doc_names: Optional[list[str]] = None,
    department: str = "",
    conversation_history: Optional[list] = None,
    num_samples: int = 3,
) -> QueryUnderstanding:
    """
    Run understanding N times with temperature variation and return consensus.
    
    Use for high-stakes queries where confidence is uncertain.
    
    Args:
        query: Raw user input
        selected_doc_names: Documents selected by user
        department: User's department
        conversation_history: Previous messages
        num_samples: Number of inference samples (default: 3)
        
    Returns:
        QueryUnderstanding with consensus result and adjusted confidence
    """
    # Run multiple inferences in parallel
    tasks = []
    for i in range(num_samples):
        tasks.append(
            understand_query(
                query=query,
                selected_doc_names=selected_doc_names,
                department=department,
                conversation_history=conversation_history,
            )
        )
    
    results = await asyncio.gather(*tasks, return_exceptions=True)
    
    # Filter out errors
    valid_results = [r for r in results if isinstance(r, QueryUnderstanding)]
    
    if not valid_results:
        # All failed, use fallback
        return await understand_query(
            query=query,
            selected_doc_names=selected_doc_names,
            department=department,
            conversation_history=conversation_history,
        )
    
    # Find consensus intent
    intent_votes = Counter(r.intent for r in valid_results)
    consensus_intent = intent_votes.most_common(1)[0][0]
    
    # Get all results matching consensus
    matching_results = [r for r in valid_results if r.intent == consensus_intent]
    
    # Use the first matching result as base
    result = matching_results[0]
    
    # Adjust confidence based on agreement
    agreement_ratio = len(matching_results) / len(valid_results)
    
    if agreement_ratio == 1.0:  # Unanimous
        result.confidence = min(result.confidence + 0.1, 1.0)
        result.reasoning = f"{result.reasoning} [unanimous {num_samples}/{num_samples}]"
    elif agreement_ratio >= 0.5:  # Majority agreement
        avg_confidence = sum(r.confidence for r in matching_results) / len(matching_results)
        result.confidence = avg_confidence
        result.reasoning = f"{result.reasoning} [majority {len(matching_results)}/{len(valid_results)}]"
    else:  # Low agreement - reduce confidence
        result.confidence = max(result.confidence - 0.2, 0.3)
        result.reasoning = f"{result.reasoning} [low agreement {len(matching_results)}/{len(valid_results)}]"
    
    # Calculate total cost
    total_cost = sum(r.cost_usd for r in valid_results if hasattr(r, 'cost_usd'))
    result.cost_usd = total_cost
    
    logger.info(
        "self_consistency_result",
        query=query[:50],
        consensus_intent=consensus_intent,
        agreement_ratio=agreement_ratio,
        final_confidence=result.confidence,
    )
    
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# CONVERSATION MEMORY MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════

_CONVERSATION_MEMORIES: dict[str, ConversationMemory] = {}


def get_conversation_memory(session_id: str) -> ConversationMemory:
    """Get or create conversation memory for a session."""
    if session_id not in _CONVERSATION_MEMORIES:
        _CONVERSATION_MEMORIES[session_id] = ConversationMemory(session_id=session_id)
    return _CONVERSATION_MEMORIES[session_id]


def resolve_pronouns(query: str, memory: ConversationMemory) -> tuple[str, dict]:
    """
    Resolve pronouns in a query using conversation memory.
    
    Args:
        query: The user's query potentially containing pronouns
        memory: Conversation memory with context
        
    Returns:
        (resolved_query, resolved_pronouns_dict)
    """
    import re
    
    resolved = query
    pronouns_resolved = {}
    
    # Pronoun patterns and their resolution priority
    pronoun_patterns = {
        r'\bit\b': ['last_doc', 'last_topic'],
        r'\bthis\b': ['last_doc', 'last_topic'],
        r'\bthat\b': ['last_doc', 'last_topic'],
        r'\bthe document\b': ['last_doc'],
        r'\bthe file\b': ['last_doc'],
        r'\bthem\b': ['selected_docs'],
        r'\bthese\b': ['selected_docs'],
        r'\bthose\b': ['selected_docs'],
        r'\bhe\b|\bshe\b|\bthey\b': ['last_mentioned_person'],
    }
    
    for pattern, sources in pronoun_patterns.items():
        if re.search(pattern, query.lower()):
            replacement = None
            
            for source in sources:
                if source == 'last_doc' and memory.selected_docs:
                    replacement = memory.selected_docs[-1]
                    break
                elif source == 'selected_docs' and len(memory.selected_docs) > 1:
                    replacement = ", ".join(memory.selected_docs[:3])
                    break
                elif source == 'last_topic' and memory.topic_stack:
                    replacement = memory.topic_stack[-1]
                    break
                elif source == 'last_mentioned_person':
                    persons = memory.active_entities.get('persons', [])
                    if persons:
                        replacement = persons[-1]
                        break
            
            if replacement:
                # Replace the pronoun with the resolved term
                resolved = re.sub(pattern, f'"{replacement}"', resolved, flags=re.IGNORECASE, count=1)
                pronouns_resolved[pattern] = replacement
    
    return resolved, pronouns_resolved


def update_topic_stack(memory: ConversationMemory, query: str, intent: str) -> None:
    """
    Update the topic stack based on the current query.
    Extracts key topic from query and manages the stack.
    """
    import re
    
    # Extract potential topic from query
    # Look for quoted terms, capitalized words, or key nouns
    topic = None
    
    # Try quoted terms first
    quoted = re.findall(r'"([^"]+)"', query)
    if quoted:
        topic = quoted[0]
    else:
        # Extract key noun phrases (simple heuristic)
        # Look for "about X", "regarding X", "on X"
        about_match = re.search(r'(?:about|regarding|on|for)\s+([A-Za-z][\w\s]{2,30}?)(?:\?|$|,|\.|and)', query, re.IGNORECASE)
        if about_match:
            topic = about_match.group(1).strip()
    
    if topic:
        # Add to stack, avoid duplicates at top
        if not memory.topic_stack or memory.topic_stack[-1].lower() != topic.lower():
            memory.topic_stack.append(topic)
            # Keep stack manageable
            if len(memory.topic_stack) > 10:
                memory.topic_stack = memory.topic_stack[-10:]


async def update_conversation_memory(
    session_id: str,
    understanding: QueryUnderstanding,
    response_summary: str = "",
    selected_docs: list[str] = None,
    followups_suggested: list[str] = None,
    query_failed: bool = False,
    failure_reason: str = None,
) -> ConversationMemory:
    """
    Update conversation memory after each turn.
    
    Args:
        session_id: Session identifier
        understanding: Query understanding result
        response_summary: Brief summary of the response
        selected_docs: Currently selected document names
        followups_suggested: Follow-up suggestions generated
        query_failed: Whether the query failed
        failure_reason: Reason for failure (e.g., "no_docs", "timeout")
        
    Returns:
        Updated ConversationMemory
    """
    memory = get_conversation_memory(session_id)
    
    # Update turn count
    memory.turn_count += 1
    memory.last_updated = datetime.now()
    
    # Update last query for pronoun resolution
    memory.last_query = understanding.original_query
    memory.last_response_summary = response_summary
    
    # Update last intent
    memory.last_intent = understanding.intent
    memory.last_sub_intent = understanding.sub_intent
    
    # Update selected docs
    if selected_docs:
        memory.selected_docs = selected_docs
    
    # Update topic stack
    update_topic_stack(memory, understanding.original_query, understanding.intent)
    
    # Update active entities
    for key, values in (understanding.entities or {}).items():
        if values:
            memory.active_entities[key] = values if isinstance(values, list) else [values]
    
    # Track suggested follow-ups
    if followups_suggested:
        memory.suggested_followups = followups_suggested
    
    # Track failed queries for learning
    if query_failed and failure_reason:
        memory.failed_queries.append({
            "query": understanding.original_query[:100],
            "reason": failure_reason,
            "timestamp": datetime.now().isoformat(),
        })
        # Keep only last 5 failures
        memory.failed_queries = memory.failed_queries[-5:]
    
    # Update summary (simple concatenation, compress later if needed)
    if response_summary:
        if memory.summary:
            memory.summary = f"{memory.summary}; {response_summary}"
        else:
            memory.summary = response_summary
    
    # Compress memory if too many turns (every 10 turns)
    if memory.turn_count % 10 == 0 and memory.summary:
        try:
            compress_prompt = f"Summarize this conversation history in 2 sentences: {memory.summary}"
            compressed, _ = await call_haiku(
                messages=[{"role": "user", "content": compress_prompt}],
                max_tokens=100,
            )
            memory.summary = compressed.strip()
            logger.info("memory_compressed", session_id=session_id, turn_count=memory.turn_count)
        except Exception as e:
            logger.warning("memory_compression_failed", error=str(e))
    
    return memory


def get_conversation_state(session_id: str) -> dict:
    """
    Get the current conversation state for UI display.
    
    Returns dict with:
    - current_topic: Active topic being discussed
    - selected_docs: Currently selected documents
    - turn_count: Number of turns in conversation
    - active_entities: Key entities being tracked
    - suggested_followups: Last suggested follow-ups
    """
    memory = get_conversation_memory(session_id)
    
    return {
        "current_topic": memory.topic_stack[-1] if memory.topic_stack else None,
        "selected_docs": memory.selected_docs,
        "turn_count": memory.turn_count,
        "active_entities": memory.active_entities,
        "suggested_followups": memory.suggested_followups,
        "last_intent": memory.last_intent,
    }


def clear_conversation_memory(session_id: str) -> None:
    """Clear conversation memory for a session."""
    _CONVERSATION_MEMORIES.pop(session_id, None)


# ═══════════════════════════════════════════════════════════════════════════════
# FOLLOW-UP SUGGESTION GENERATION
# ═══════════════════════════════════════════════════════════════════════════════

async def generate_followup_suggestions(
    understanding: QueryUnderstanding,
    response_summary: str = "",
    max_suggestions: int = 3,
) -> list[str]:
    """
    Generate contextual follow-up suggestions based on the query and response.
    
    Args:
        understanding: Query understanding result
        response_summary: Brief summary of the response
        max_suggestions: Maximum number of suggestions to return
        
    Returns:
        List of follow-up suggestion strings
    """
    # Quick rule-based suggestions (no LLM call needed)
    suggestions = []
    
    intent = understanding.intent
    sub_intent = understanding.sub_intent
    
    # Document-specific suggestions
    if intent == "document":
        if sub_intent == "summary":
            suggestions.extend([
                "Show key findings",
                "Extract action items",
                "Compare with other documents"
            ])
        elif sub_intent == "comparison":
            suggestions.extend([
                "Show only differences",
                "Export comparison to Excel",
                "Which document is newer?"
            ])
        elif sub_intent == "extraction":
            suggestions.extend([
                "Extract all contact information",
                "List all dates mentioned",
                "Show in table format"
            ])
        else:
            suggestions.extend([
                "Summarize this document",
                "What are the key points?",
                "Extract important dates"
            ])
    
    # Analytics-specific suggestions
    elif intent == "analytics":
        suggestions.extend([
            "Compare with last period",
            "Show as chart",
            "Export to Excel"
        ])
        
        # Add time-based suggestions
        if understanding.temporal_granularity == "month":
            suggestions.append("Show quarterly breakdown")
        elif understanding.temporal_granularity == "quarter":
            suggestions.append("Show yearly trend")
    
    # Generate suggestions
    elif intent == "generate":
        suggestions.extend([
            "Make it more formal",
            "Add more details", 
            "Create a shorter version"
        ])
    
    return suggestions[:max_suggestions]


# ═══════════════════════════════════════════════════════════════════════════════
# USER PREFERENCES (Personalization)
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class UserPreferences:
    """User-specific preferences learned from interaction patterns."""
    user_id: str
    preferred_output_format: str = "text"           # Most common format requested
    typical_intents: dict = field(default_factory=dict)  # {"document": 0.6, "analytics": 0.3}
    department_bias: Optional[str] = None           # Usually asks about this department
    verbosity_preference: str = "concise"           # concise | detailed
    common_entities: list[str] = field(default_factory=list)  # Frequently mentioned entities
    query_count: int = 0
    last_updated: datetime = field(default_factory=datetime.now)


_USER_PREFERENCES: dict[str, UserPreferences] = {}


def get_user_preferences(user_id: str) -> UserPreferences:
    """Get or create user preferences."""
    if user_id not in _USER_PREFERENCES:
        _USER_PREFERENCES[user_id] = UserPreferences(user_id=user_id)
    return _USER_PREFERENCES[user_id]


def update_user_preferences(user_id: str, understanding: QueryUnderstanding) -> UserPreferences:
    """
    Update user preferences based on query understanding.
    
    Learns from each interaction to personalize future responses.
    """
    prefs = get_user_preferences(user_id)
    prefs.query_count += 1
    prefs.last_updated = datetime.now()
    
    # Update intent distribution
    intent = understanding.intent
    if intent not in prefs.typical_intents:
        prefs.typical_intents[intent] = 0
    prefs.typical_intents[intent] += 1
    
    # Normalize to percentages
    total = sum(prefs.typical_intents.values())
    if total > 0:
        prefs.typical_intents = {k: v/total for k, v in prefs.typical_intents.items()}
    
    # Track preferred output format
    if understanding.output_format != "text":
        prefs.preferred_output_format = understanding.output_format
    
    # Track common entities
    for key, values in (understanding.entities or {}).items():
        if isinstance(values, list):
            for v in values:
                if v and v not in prefs.common_entities:
                    prefs.common_entities.append(v)
                    # Keep only recent 20 entities
                    if len(prefs.common_entities) > 20:
                        prefs.common_entities = prefs.common_entities[-20:]
    
    return prefs


def apply_user_preferences(
    understanding: QueryUnderstanding,
    user_id: str,
) -> QueryUnderstanding:
    """
    Apply user preferences to adjust understanding confidence and defaults.
    """
    prefs = get_user_preferences(user_id)
    
    # Boost confidence for frequently used intents
    if understanding.intent in prefs.typical_intents:
        intent_freq = prefs.typical_intents.get(understanding.intent, 0)
        if intent_freq > 0.5:  # User uses this intent often
            understanding.confidence = min(understanding.confidence + 0.05, 1.0)
    
    return understanding


# ═══════════════════════════════════════════════════════════════════════════════
# QUERY FEEDBACK RECORDING
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class QueryFeedback:
    """Feedback on query understanding for continuous improvement."""
    feedback_id: str
    query: str
    original_understanding: dict  # Serialized QueryUnderstanding
    user_correction: Optional[str] = None  # "This should have been analytics"
    corrected_intent: Optional[str] = None
    was_helpful: bool = True
    timestamp: datetime = field(default_factory=datetime.now)
    user_id: Optional[str] = None


_QUERY_FEEDBACK: list[QueryFeedback] = []


def record_query_feedback(
    query: str,
    understanding: QueryUnderstanding,
    was_helpful: bool,
    user_correction: Optional[str] = None,
    corrected_intent: Optional[str] = None,
    user_id: Optional[str] = None,
) -> QueryFeedback:
    """
    Record feedback for query understanding improvement.
    
    Args:
        query: Original query
        understanding: Understanding result
        was_helpful: Was the response helpful?
        user_correction: Free-text correction from user
        corrected_intent: What the intent should have been
        user_id: User who provided feedback
        
    Returns:
        Recorded feedback
    """
    import uuid
    
    feedback = QueryFeedback(
        feedback_id=str(uuid.uuid4()),
        query=query,
        original_understanding={
            "intent": understanding.intent,
            "sub_intent": understanding.sub_intent,
            "confidence": understanding.confidence,
            "output_format": understanding.output_format,
        },
        user_correction=user_correction,
        corrected_intent=corrected_intent,
        was_helpful=was_helpful,
        user_id=user_id,
    )
    
    _QUERY_FEEDBACK.append(feedback)
    
    # Keep only last 1000 feedback items in memory
    if len(_QUERY_FEEDBACK) > 1000:
        _QUERY_FEEDBACK.pop(0)
    
    logger.info(
        "query_feedback_recorded",
        query=query[:50],
        was_helpful=was_helpful,
        corrected_intent=corrected_intent,
    )
    
    return feedback


def get_feedback_patterns(min_count: int = 5) -> list[dict]:
    """
    Analyze feedback to identify systematic misclassification patterns.
    
    Args:
        min_count: Minimum occurrences to consider a pattern
        
    Returns:
        List of patterns where system consistently misclassifies
    """
    patterns = {}

    for fb in _QUERY_FEEDBACK:
        if fb.corrected_intent and not fb.was_helpful:
            key = (fb.original_understanding.get("intent"), fb.corrected_intent)
            if key not in patterns:
                patterns[key] = {"count": 0, "examples": []}
            patterns[key]["count"] += 1
            patterns[key]["examples"].append(fb.query[:100])

    # Filter to patterns with enough occurrences
    significant_patterns = [
        {
            "original_intent": k[0],
            "corrected_intent": k[1],
            "count": v["count"],
            "examples": v["examples"][:3],
        }
        for k, v in patterns.items()
        if v["count"] >= min_count
    ]

    return significant_patterns


# Export for use in document_engine and other modules
__all__ = [
    # Core function (backward compatible)
    "understand_query",
    "QueryUnderstanding",

    # Enhanced functions
    "understand_query_enhanced",
    "stream_understand_query",
    "decompose_query",
    "understand_with_self_consistency",

    # Dataclasses
    "ClarificationRequest",
    "SlotFillRequest",
    "QueryComplexity",
    "TemporalContext",
    "AmbiguityDetection",
    "DecomposedQuery",
    "ConversationalContext",
    "score_complexity",
    "classify_safety",
    "detect_missing_slots",
    "detect_ambiguity",

    # Memory management
    "get_conversation_memory",
    "update_conversation_memory",
    "clear_conversation_memory",
    "resolve_pronouns",
    "get_conversation_state",
    "update_topic_stack",

    # User preferences
    "get_user_preferences",
    "update_user_preferences",
    "apply_user_preferences",

    # Feedback
    "record_query_feedback",
    "get_feedback_patterns",

    # Follow-up suggestions
    "generate_followup_suggestions",

    # Type alias
    "QueryResult",
]
