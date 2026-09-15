"""
Engine Router & Dynamic Engine Selection (Phase 21)

Intelligent routing to the most appropriate engine:
- Document (RAG) for knowledge base queries
- Analytics for data/metrics queries
- Generation for content creation
- File for exports
- Web for external information
- Agentic for complex multi-step tasks

Features:
- Multi-engine orchestration for complex queries
- Engine confidence scoring and selection
- Fallback chains for robustness
- Hybrid response aggregation
"""

import structlog
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# ENUMS & CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════


class EngineType(str, Enum):
    """Available query engines."""
    DOCUMENT = "document"      # RAG over knowledge base
    ANALYTICS = "analytics"    # SQL queries, metrics, charts
    GENERATION = "generation"  # Content creation
    FILE = "file"              # File export/download
    WEB = "web"                # Web search
    GENERAL = "general"        # General assistant
    AGENTIC = "agentic"        # Multi-step reasoning
    EXCEL = "excel"            # Dedicated Excel data engine


class RoutingStrategy(str, Enum):
    """How to handle engine selection."""
    SINGLE = "single"          # Route to best engine only
    FALLBACK = "fallback"      # Try primary, fallback on failure
    PARALLEL = "parallel"      # Query multiple engines, merge
    SEQUENTIAL = "sequential"  # Chain engines in order


# ═══════════════════════════════════════════════════════════════════════════════
# DATA CLASSES
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class ExcelContext:
    """
    Context passed to router when user has selected Excel files.
    Populated from Document.extra_data at query time.
    Triggers guaranteed routing to ExcelQueryEngine.
    """
    doc_ids: list[str] = field(default_factory=list)           # Selected Excel doc IDs
    doc_names: list[str] = field(default_factory=list)         # Filenames for display
    excel_types: list[str] = field(default_factory=list)       # e.g. ['defect_tracker', 'financial']
    sheet_names: list[list[str]] = field(default_factory=list) # Sheet names per doc
    column_profiles: list[dict] = field(default_factory=list)  # Column metadata per doc
    aggregates: list[dict] = field(default_factory=list)       # Pre-computed aggregates per doc
    has_pivot_sheet: list[bool] = field(default_factory=list)  # Whether doc has pivot/summary sheet


@dataclass
class EngineMatch:
    """Result of matching a query to an engine."""
    engine: EngineType
    confidence: float           # 0.0-1.0
    reasoning: str
    suggested_intents: list[str] = field(default_factory=list)
    
    def __lt__(self, other):
        return self.confidence < other.confidence


@dataclass
class RoutingDecision:
    """Complete routing decision for a query."""
    primary_engine: EngineType
    primary_confidence: float
    strategy: RoutingStrategy
    fallback_engines: list[EngineType] = field(default_factory=list)
    parallel_engines: list[EngineType] = field(default_factory=list)
    reasoning: str = ""
    requires_aggregation: bool = False
    suggested_prompt_hints: dict = field(default_factory=dict)


@dataclass
class EngineResult:
    """Result from a single engine execution."""
    engine: EngineType
    success: bool
    response: dict
    confidence: float = 0.0
    latency_ms: int = 0
    error: Optional[str] = None


@dataclass
class AggregatedResult:
    """Combined result from multiple engines."""
    primary_response: dict
    engine_results: list[EngineResult] = field(default_factory=list)
    aggregation_notes: list[str] = field(default_factory=list)
    total_confidence: float = 0.0


# ═══════════════════════════════════════════════════════════════════════════════
# ENGINE SCORING RULES
# ═══════════════════════════════════════════════════════════════════════════════

# Keywords that strongly indicate specific engines
ENGINE_SIGNALS = {
    EngineType.DOCUMENT: {
        "strong": [
            "policy", "policies", "procedure", "guideline", "manual",
            "document", "knowledge base", "according to", "what does",
            "in the document", "summarize", "summary", "from this file",
            "selected document", "attached", "this document", "rfp", "rfq",
        ],
        "medium": [
            "what is", "how do", "explain", "tell me about", "describe",
            "eligibility", "criteria", "requirements", "process",
            "information", "details", "find", "search",
        ],
        "weak": [
            "about", "regarding", "concerning",
        ],
    },
    EngineType.ANALYTICS: {
        "strong": [
            "chart", "graph", "plot", "visualize", "trend", "forecast",
            "statistics", "metrics", "kpi", "dashboard",
            "revenue", "profit", "loss", "budget", "expense",
            "how many", "how much", "count", "total", "average",
        ],
        "medium": [
            "data", "numbers", "analyze", "analysis", "compare numbers",
            "monthly", "quarterly", "yearly", "this year", "last month",
        ],
        "weak": [
            "performance", "growth", "decline", "increase", "decrease",
        ],
    },
    EngineType.GENERATION: {
        "strong": [
            "write", "draft", "compose", "create a letter", "create an email",
            "generate a report", "help me write", "draft a memo",
            "test case", "test plan", "offer letter", "joining letter",
        ],
        "medium": [
            "create", "generate", "make me a", "prepare",
        ],
        "weak": [],
    },
    EngineType.FILE: {
        "strong": [
            "export", "download", "excel", "xlsx", "pdf", "word",
            "docx", "csv", "save as", "convert to",
        ],
        "medium": [
            "spreadsheet", "file", "output format",
        ],
        "weak": [],
    },
    EngineType.WEB: {
        "strong": [
            "rbi", "sebi", "reserve bank", "securities board",
            "regulation", "regulatory", "circular", "notification",
            "latest news", "market update", "current rate", "today's",
            "website", "online", "internet", "search the web",
        ],
        "medium": [
            "latest", "recent", "news", "update", "government", "external",
        ],
        "weak": [],
    },
    EngineType.GENERAL: {
        "strong": [
            "hi", "hello", "hey", "good morning", "good afternoon",
            "thanks", "thank you", "bye", "goodbye",
            "who are you", "what can you do", "help me",
        ],
        "medium": [
            "how are you", "what's up",
        ],
        "weak": [],
    },
    EngineType.AGENTIC: {
        "strong": [
            "research", "investigate", "find all", "comprehensive analysis",
            "step by step reasoning", "multiple sources",
            "gather information from", "check multiple",
        ],
        "medium": [
            "complex", "detailed analysis", "thorough", "exhaustive",
        ],
        "weak": [],
    },
}

# Score weights
SIGNAL_WEIGHTS = {
    "strong": 0.35,
    "medium": 0.15,
    "weak": 0.05,
}


def _score_engine_match(query: str, engine: EngineType) -> EngineMatch:
    """
    Score how well a query matches an engine based on signals.
    
    Returns EngineMatch with confidence and reasoning.
    """
    query_lower = query.lower()
    signals = ENGINE_SIGNALS.get(engine, {})
    
    score = 0.0
    matched_signals = []
    
    for strength, keywords in signals.items():
        weight = SIGNAL_WEIGHTS.get(strength, 0.05)
        for keyword in keywords:
            if keyword in query_lower:
                score += weight
                matched_signals.append(f"{strength}:{keyword}")
    
    # Cap confidence at 0.95
    confidence = min(0.95, score)
    
    # Build reasoning
    if matched_signals:
        reasoning = f"Matched: {', '.join(matched_signals[:5])}"
    else:
        reasoning = "No direct signal matches"
    
    return EngineMatch(
        engine=engine,
        confidence=confidence,
        reasoning=reasoning,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# QUERY COMPLEXITY ASSESSMENT
# ═══════════════════════════════════════════════════════════════════════════════


def assess_query_complexity(query: str) -> dict:
    """
    Assess query complexity to inform routing strategy.
    
    Returns:
        dict with complexity metrics
    """
    query_lower = query.lower()
    words = query.split()
    
    # Basic metrics
    word_count = len(words)
    has_multiple_questions = query.count("?") > 1
    
    # Multi-part indicators
    multi_part_indicators = [
        " and also ", " as well as ", " in addition ",
        " furthermore ", " moreover ", " first ", " second ",
        " then ", " after that ", " finally ",
    ]
    has_multi_part = any(ind in query_lower for ind in multi_part_indicators)
    
    # Comparison indicators (might need multiple sources)
    comparison_indicators = [
        "compare", "difference", "vs", "versus", "which is better",
        "pros and cons", "advantages", "disadvantages",
    ]
    needs_comparison = any(ind in query_lower for ind in comparison_indicators)
    
    # Cross-domain indicators
    cross_domain_indicators = [
        "both", "all", "multiple", "across", "various", "different",
    ]
    possibly_cross_domain = any(ind in query_lower for ind in cross_domain_indicators)
    
    # Agentic indicators (needs multi-step reasoning)
    agentic_indicators = [
        "research", "investigate", "find all", "comprehensive",
        "step by step", "detailed analysis", "thorough review",
    ]
    needs_agentic = any(ind in query_lower for ind in agentic_indicators)
    
    # Calculate complexity score
    complexity_score = 0.0
    if word_count > 20:
        complexity_score += 0.2
    if word_count > 40:
        complexity_score += 0.2
    if has_multiple_questions:
        complexity_score += 0.3
    if has_multi_part:
        complexity_score += 0.2
    if needs_comparison:
        complexity_score += 0.2
    if possibly_cross_domain:
        complexity_score += 0.1
    if needs_agentic:
        complexity_score += 0.3
    
    complexity_score = min(1.0, complexity_score)
    
    # Determine complexity level
    if complexity_score < 0.2:
        level = "simple"
    elif complexity_score < 0.5:
        level = "moderate"
    elif complexity_score < 0.7:
        level = "complex"
    else:
        level = "highly_complex"
    
    return {
        "level": level,
        "score": complexity_score,
        "word_count": word_count,
        "has_multiple_questions": has_multiple_questions,
        "has_multi_part": has_multi_part,
        "needs_comparison": needs_comparison,
        "possibly_cross_domain": possibly_cross_domain,
        "needs_agentic": needs_agentic,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN ROUTING FUNCTION
# ═══════════════════════════════════════════════════════════════════════════════


def route_to_engine(
    query: str,
    intent_hint: Optional[str] = None,
    confidence_threshold: float = 0.3,
    allow_multi_engine: bool = True,
    excel_context: Optional[ExcelContext] = None,
) -> RoutingDecision:
    """
    Route a query to the most appropriate engine(s).
    
    Args:
        query: User query
        intent_hint: Optional intent from prior classification
        confidence_threshold: Minimum confidence for primary engine
        allow_multi_engine: Whether to allow parallel/fallback strategies
        excel_context: When provided (user selected Excel files), ALWAYS route to EXCEL engine
    
    Returns:
        RoutingDecision with primary engine and strategy
    """
    # ═══════════════════════════════════════════════════════════════════════════
    # EXCEL SHORT-CIRCUIT: When user selects Excel files, bypass all scoring
    # ═══════════════════════════════════════════════════════════════════════════
    if excel_context and excel_context.doc_ids:
        logger.info(
            "excel_engine_forced",
            doc_ids=excel_context.doc_ids,
            excel_types=excel_context.excel_types,
            query=query[:60],
        )
        return RoutingDecision(
            primary_engine=EngineType.EXCEL,
            primary_confidence=1.0,
            strategy=RoutingStrategy.SINGLE,
            reasoning=f"Excel file(s) selected: {', '.join(excel_context.doc_names[:3])}",
            suggested_prompt_hints={"excel_context": excel_context},
        )
    
    # Score all engines
    engine_scores = []
    for engine in EngineType:
        match = _score_engine_match(query, engine)
        engine_scores.append(match)
    
    # Sort by confidence (descending)
    engine_scores.sort(reverse=True)
    
    # Get top matches
    primary = engine_scores[0]
    secondary = engine_scores[1] if len(engine_scores) > 1 else None
    
    # Assess complexity
    complexity = assess_query_complexity(query)
    
    # If we have an intent hint, boost that engine
    if intent_hint:
        try:
            hint_engine = EngineType(intent_hint)
            for match in engine_scores:
                if match.engine == hint_engine:
                    match.confidence = min(0.95, match.confidence + 0.3)
                    break
            # Re-sort after boosting
            engine_scores.sort(reverse=True)
            primary = engine_scores[0]
            secondary = engine_scores[1] if len(engine_scores) > 1 else None
        except ValueError:
            pass  # Invalid hint, ignore
    
    # Default to DOCUMENT if no clear winner but has query content
    if primary.confidence < 0.1 and len(query.strip()) > 3:
        primary = EngineMatch(
            engine=EngineType.DOCUMENT,
            confidence=0.5,
            reasoning="Default to document search for content queries",
        )
    
    # Determine strategy based on confidence and complexity
    strategy = RoutingStrategy.SINGLE
    fallback_engines = []
    parallel_engines = []
    requires_aggregation = False
    prompt_hints = {}
    
    # Low confidence - use fallback strategy
    if primary.confidence < confidence_threshold and secondary:
        strategy = RoutingStrategy.FALLBACK
        fallback_engines = [secondary.engine]
        # Add third option if also close
        if len(engine_scores) > 2 and engine_scores[2].confidence > 0.1:
            fallback_engines.append(engine_scores[2].engine)
    
    # Complex queries might benefit from multiple engines
    if allow_multi_engine:
        if complexity["needs_comparison"]:
            # Comparisons might benefit from document + analytics
            if primary.engine == EngineType.DOCUMENT:
                parallel_engines = [EngineType.ANALYTICS]
                strategy = RoutingStrategy.PARALLEL
                requires_aggregation = True
        
        if complexity["needs_agentic"]:
            # Route to agentic for complex multi-step
            primary = EngineMatch(
                engine=EngineType.AGENTIC,
                confidence=0.9,
                reasoning="Query requires multi-step reasoning",
            )
            strategy = RoutingStrategy.SINGLE
        
        if complexity["has_multiple_questions"] and primary.confidence < 0.6:
            # Multiple questions - might be cross-domain
            strategy = RoutingStrategy.SEQUENTIAL
            # Use top 2 engines
            parallel_engines = [secondary.engine] if secondary else []
    
    # Build reasoning
    reasoning_parts = [
        f"Primary: {primary.engine.value} ({primary.confidence:.2f})",
        f"Complexity: {complexity['level']}",
    ]
    if strategy != RoutingStrategy.SINGLE:
        reasoning_parts.append(f"Strategy: {strategy.value}")
    if fallback_engines:
        reasoning_parts.append(f"Fallbacks: {[e.value for e in fallback_engines]}")
    
    decision = RoutingDecision(
        primary_engine=primary.engine,
        primary_confidence=primary.confidence,
        strategy=strategy,
        fallback_engines=fallback_engines,
        parallel_engines=parallel_engines,
        reasoning="; ".join(reasoning_parts),
        requires_aggregation=requires_aggregation,
        suggested_prompt_hints=prompt_hints,
    )
    
    logger.info(
        "engine_routed",
        query=query[:50],
        primary_engine=primary.engine.value,
        confidence=round(primary.confidence, 2),
        strategy=strategy.value,
        complexity=complexity["level"],
    )
    
    return decision


def get_fallback_chain(primary: EngineType) -> list[EngineType]:
    """
    Get default fallback chain for an engine.
    
    If primary engine fails or returns low-confidence result,
    try these engines in order.
    """
    chains = {
        EngineType.DOCUMENT: [EngineType.WEB, EngineType.GENERAL],
        EngineType.ANALYTICS: [EngineType.DOCUMENT, EngineType.GENERAL],
        EngineType.GENERATION: [EngineType.DOCUMENT, EngineType.GENERAL],
        EngineType.FILE: [EngineType.GENERATION, EngineType.GENERAL],
        EngineType.WEB: [EngineType.DOCUMENT, EngineType.GENERAL],
        EngineType.GENERAL: [],  # No fallback for general
        EngineType.AGENTIC: [EngineType.DOCUMENT, EngineType.GENERAL],
        EngineType.EXCEL: [EngineType.DOCUMENT, EngineType.ANALYTICS],  # Excel fallback
    }
    return chains.get(primary, [EngineType.GENERAL])


# ═══════════════════════════════════════════════════════════════════════════════
# RESPONSE AGGREGATION
# ═══════════════════════════════════════════════════════════════════════════════


def aggregate_engine_results(
    results: list[EngineResult],
    query: str,
) -> AggregatedResult:
    """
    Aggregate results from multiple engines into a coherent response.
    
    Args:
        results: List of EngineResult from different engines
        query: Original query for context
    
    Returns:
        AggregatedResult with combined response
    """
    if not results:
        return AggregatedResult(
            primary_response={"answer": "No results available.", "engine": "none"},
            engine_results=[],
            aggregation_notes=["No engine returned results"],
            total_confidence=0.0,
        )
    
    # Filter successful results
    successful = [r for r in results if r.success and r.response.get("answer")]
    
    if not successful:
        # Use first result even if not successful
        return AggregatedResult(
            primary_response=results[0].response,
            engine_results=results,
            aggregation_notes=["All engines failed or returned empty"],
            total_confidence=0.0,
        )
    
    if len(successful) == 1:
        # Single successful result
        return AggregatedResult(
            primary_response=successful[0].response,
            engine_results=results,
            aggregation_notes=[f"Single engine response: {successful[0].engine.value}"],
            total_confidence=successful[0].confidence,
        )
    
    # Multiple successful results - need to aggregate
    # Use the highest confidence result as primary
    successful.sort(key=lambda x: x.confidence, reverse=True)
    primary = successful[0]
    
    # Combine sources from all engines
    all_sources = []
    for r in successful:
        sources = r.response.get("sources", [])
        for src in sources:
            if src not in all_sources:
                all_sources.append(src)
    
    # Build aggregated response
    primary_response = primary.response.copy()
    primary_response["sources"] = all_sources[:10]  # Limit sources
    
    # Add note about multiple engines
    engines_used = [r.engine.value for r in successful]
    if len(engines_used) > 1:
        note = f"\n\n---\n*Information gathered from: {', '.join(engines_used)}*"
        if "answer" in primary_response:
            primary_response["answer"] += note
    
    # Calculate combined confidence
    avg_confidence = sum(r.confidence for r in successful) / len(successful)
    
    return AggregatedResult(
        primary_response=primary_response,
        engine_results=results,
        aggregation_notes=[
            f"Primary engine: {primary.engine.value}",
            f"Engines queried: {len(results)}",
            f"Engines successful: {len(successful)}",
        ],
        total_confidence=avg_confidence,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# UTILITY FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════


def should_use_web_search(query: str) -> bool:
    """
    Check if query likely needs web search.
    
    Returns True for queries about:
    - Current/latest information
    - Regulatory bodies (RBI, SEBI)
    - Market data
    - External websites
    """
    query_lower = query.lower()
    
    web_indicators = [
        "rbi", "sebi", "reserve bank", "securities board",
        "regulation", "regulatory", "circular", "notification",
        "latest", "current", "today", "news", "update",
        "market rate", "exchange rate", "stock price",
        "website", "online", "internet", "search google",
        "government", "official", "gazette",
    ]
    
    return any(ind in query_lower for ind in web_indicators)


def should_use_agentic(
    query: str,
    complexity: Optional[dict] = None,
) -> bool:
    """
    Check if query requires agentic multi-step reasoning.
    
    Returns True for complex queries needing:
    - Multiple data sources
    - Sequential reasoning steps
    - Tool execution
    """
    if complexity is None:
        complexity = assess_query_complexity(query)
    
    # Direct indicators
    if complexity.get("needs_agentic"):
        return True
    
    # High complexity score
    if complexity.get("score", 0) >= 0.7:
        return True
    
    # Multiple parts with comparison
    if complexity.get("has_multi_part") and complexity.get("needs_comparison"):
        return True
    
    return False


def get_engine_display_name(engine: EngineType) -> str:
    """Get human-readable name for an engine."""
    names = {
        EngineType.DOCUMENT: "Knowledge Base",
        EngineType.ANALYTICS: "Data Analytics",
        EngineType.GENERATION: "Content Generation",
        EngineType.FILE: "File Export",
        EngineType.WEB: "Web Search",
        EngineType.GENERAL: "Assistant",
        EngineType.AGENTIC: "Research Agent",
    }
    return names.get(engine, engine.value.title())


def map_intent_to_engine(intent: str) -> EngineType:
    """
    Map an intent string to the appropriate engine.
    
    Used to integrate with existing intent classification.
    """
    intent_map = {
        # Document intents
        "document": EngineType.DOCUMENT,
        "policy": EngineType.DOCUMENT,
        "procedure": EngineType.DOCUMENT,
        "faq": EngineType.DOCUMENT,
        "summary": EngineType.DOCUMENT,
        "comparison": EngineType.DOCUMENT,
        "doc_summarise": EngineType.DOCUMENT,
        "doc_compare": EngineType.DOCUMENT,
        # Analytics intents
        "analytics": EngineType.ANALYTICS,
        "data": EngineType.ANALYTICS,
        "metrics": EngineType.ANALYTICS,
        "forecast": EngineType.ANALYTICS,
        "chart": EngineType.ANALYTICS,
        # Generation intents
        "generate": EngineType.GENERATION,
        "write": EngineType.GENERATION,
        "create": EngineType.GENERATION,
        "draft": EngineType.GENERATION,
        # File intents
        "export": EngineType.FILE,
        "download": EngineType.FILE,
        "file": EngineType.FILE,
        "excel": EngineType.FILE,
        "pdf": EngineType.FILE,
        "word": EngineType.FILE,
        # Web intents
        "web": EngineType.WEB,
        # General
        "general": EngineType.GENERAL,
        "greeting": EngineType.GENERAL,
    }
    return intent_map.get(intent.lower(), EngineType.DOCUMENT)


def format_routing_decision(decision: RoutingDecision) -> dict:
    """
    Format routing decision for API response.
    
    Returns dict suitable for JSON serialization.
    """
    return {
        "primary_engine": decision.primary_engine.value,
        "primary_engine_display": get_engine_display_name(decision.primary_engine),
        "confidence": round(decision.primary_confidence, 3),
        "strategy": decision.strategy.value,
        "fallback_engines": [e.value for e in decision.fallback_engines],
        "parallel_engines": [e.value for e in decision.parallel_engines],
        "reasoning": decision.reasoning,
        "requires_aggregation": decision.requires_aggregation,
    }
