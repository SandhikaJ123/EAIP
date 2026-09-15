"""
EAIP Adaptive Retrieval Strategy — Phase 18.

Dynamically adjusts retrieval parameters based on query characteristics.

Problem: Fixed retrieval parameters (top_k, threshold, rerank method) don't
work well for all query types. Simple factoid questions need few precise
chunks, while complex analytical questions need broader coverage.

Solution: Analyze query complexity and adjust retrieval strategy:
- Simple factoid → top_k=3, high threshold, fast rerank
- Multi-part question → top_k=8, medium threshold, thorough rerank
- Comparison → top_k=10, lower threshold, ensure diversity
- Summary → top_k=15, broad coverage, cluster-based selection

Example:
    "What is the interest rate?" → Simple, top_k=3
    "Compare home loan rates across products" → Comparison, top_k=10, diverse
    "Explain the full loan approval process" → Summary, top_k=15

Usage:
    strategy = await analyze_and_plan_retrieval(query, understanding)
    # Returns RetrievalStrategy with tuned parameters
"""

import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# QUERY COMPLEXITY LEVELS
# ═══════════════════════════════════════════════════════════════════════════════


class QueryComplexity(Enum):
    """Query complexity levels for retrieval strategy selection."""
    
    SIMPLE = "simple"           # Single fact lookup
    MODERATE = "moderate"       # Multi-step or contextual
    COMPLEX = "complex"         # Multi-part, comparison, synthesis
    EXPLORATORY = "exploratory" # Open-ended, summarization


class QueryType(Enum):
    """Query types that affect retrieval strategy."""
    
    FACTOID = "factoid"           # "What is X?"
    DEFINITIONAL = "definitional"  # "Define X", "Explain X"
    PROCEDURAL = "procedural"     # "How to X?", "Steps for X"
    COMPARISON = "comparison"     # "Compare X and Y"
    CAUSAL = "causal"            # "Why X?", "Cause of X"
    LIST = "list"                # "List all X", "What are the types"
    SUMMARY = "summary"          # "Summarize X", "Overview of X"
    ANALYTICAL = "analytical"    # Complex analysis, multi-factor


# ═══════════════════════════════════════════════════════════════════════════════
# RETRIEVAL STRATEGY
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class RetrievalStrategy:
    """
    Configuration for retrieval based on query analysis.
    
    All parameters are tuned based on query complexity and type.
    """
    
    # Core retrieval parameters
    top_k: int = 5                    # Number of chunks to retrieve
    rerank_top_k: int = 5             # Number after reranking
    similarity_threshold: float = 0.3  # Minimum similarity score
    
    # Search configuration
    use_hybrid_search: bool = True     # Combine vector + BM25
    dense_weight: float = 0.6          # Weight for dense vs sparse
    use_hyde: bool = False             # Use hypothetical document embeddings
    use_query_expansion: bool = False  # Expand query with synonyms
    
    # Reranking configuration
    rerank_method: str = "hybrid"      # "llm", "cohere", "hybrid", "none"
    
    # Diversity and coverage
    ensure_diversity: bool = False     # Ensure diverse sources
    max_chunks_per_doc: int = 3       # Limit chunks from single document
    
    # Context handling
    include_parent_chunks: bool = False  # Include surrounding context
    compression_enabled: bool = False    # Apply contextual compression
    target_token_budget: int = 3000     # Token budget for context
    
    # Confidence handling  
    require_high_confidence: bool = False  # Stricter confidence threshold
    confidence_threshold: float = 0.5      # Min confidence for response
    
    # Query analysis metadata
    complexity: QueryComplexity = QueryComplexity.MODERATE
    query_type: QueryType = QueryType.FACTOID
    estimated_chunks_needed: int = 5
    
    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for logging/serialization."""
        return {
            "top_k": self.top_k,
            "rerank_top_k": self.rerank_top_k,
            "similarity_threshold": self.similarity_threshold,
            "use_hybrid_search": self.use_hybrid_search,
            "dense_weight": self.dense_weight,
            "use_hyde": self.use_hyde,
            "use_query_expansion": self.use_query_expansion,
            "rerank_method": self.rerank_method,
            "ensure_diversity": self.ensure_diversity,
            "max_chunks_per_doc": self.max_chunks_per_doc,
            "include_parent_chunks": self.include_parent_chunks,
            "compression_enabled": self.compression_enabled,
            "target_token_budget": self.target_token_budget,
            "require_high_confidence": self.require_high_confidence,
            "confidence_threshold": self.confidence_threshold,
            "complexity": self.complexity.value,
            "query_type": self.query_type.value,
            "estimated_chunks_needed": self.estimated_chunks_needed,
        }


# ═══════════════════════════════════════════════════════════════════════════════
# QUERY ANALYSIS
# ═══════════════════════════════════════════════════════════════════════════════


def detect_query_type(query: str) -> QueryType:
    """
    Detect the type of question being asked.
    
    Uses keyword patterns and question structure analysis.
    """
    query_lower = query.lower().strip()
    
    # Comparison queries
    comparison_patterns = [
        r'\bcompare\b', r'\bvs\.?\b', r'\bversus\b', r'\bdifference\b',
        r'\bbetter\b', r'\bworse\b', r'\bprefer\b', r'\bchoose between\b',
        r'\bwhich (is|are) (better|best|preferred)\b',
        r'\bhow does .+ compare\b', r'\b(pros|cons)\b',
    ]
    if any(re.search(p, query_lower) for p in comparison_patterns):
        return QueryType.COMPARISON
    
    # Summary/overview queries
    summary_patterns = [
        r'\bsummari[sz]e\b', r'\boverview\b', r'\bsummary\b',
        r'\bexplain (in detail|everything|all)\b',
        r'\btell me (about|everything)\b', r'\bwhat (is|are) all\b',
        r'\bfull (details|information|guide)\b',
    ]
    if any(re.search(p, query_lower) for p in summary_patterns):
        return QueryType.SUMMARY
    
    # List queries
    list_patterns = [
        r'\blist\b', r'\bwhat are (the |all )?(types|kinds|categories)\b',
        r'\bhow many\b', r'\benumerate\b', r'\bname (all|the)\b',
        r'\bwhat (are|is) (the )?(options|choices|alternatives)\b',
    ]
    if any(re.search(p, query_lower) for p in list_patterns):
        return QueryType.LIST
    
    # Procedural queries
    procedural_patterns = [
        r'\bhow (do|can|to|should)\b', r'\bsteps?\b', r'\bprocess\b',
        r'\bprocedure\b', r'\bguide\b', r'\binstructions?\b',
        r'\bhow is .+ done\b', r'\bway to\b', r'\bmethod\b',
    ]
    if any(re.search(p, query_lower) for p in procedural_patterns):
        return QueryType.PROCEDURAL
    
    # Causal queries
    causal_patterns = [
        r'\bwhy\b', r'\bcause\b', r'\breason\b', r'\bexplain why\b',
        r'\bwhat makes\b', r'\bhow come\b', r'\bresult in\b',
    ]
    if any(re.search(p, query_lower) for p in causal_patterns):
        return QueryType.CAUSAL
    
    # Definitional queries
    definitional_patterns = [
        r'\bwhat is\b', r'\bwhat are\b', r'\bdefine\b', r'\bdefinition\b',
        r'\bmeaning of\b', r'\bwhat does .+ mean\b', r'\bexplain\b',
    ]
    if any(re.search(p, query_lower) for p in definitional_patterns):
        return QueryType.DEFINITIONAL
    
    # Analytical (catch complex patterns)
    analytical_patterns = [
        r'\banalyze\b', r'\banalysis\b', r'\bevaluate\b',
        r'\bassess\b', r'\bimplications?\b', r'\bimpact\b',
        r'\bcritical\b', r'\bstrategic\b',
    ]
    if any(re.search(p, query_lower) for p in analytical_patterns):
        return QueryType.ANALYTICAL
    
    # Default to factoid for simple "what/who/when/where" questions
    return QueryType.FACTOID


def estimate_query_complexity(
    query: str,
    query_type: QueryType,
    entity_count: int = 0,
    has_time_constraint: bool = False,
) -> QueryComplexity:
    """
    Estimate the complexity of a query.
    
    Factors:
    - Query length and structure
    - Number of entities mentioned
    - Query type (comparison > factoid)
    - Presence of constraints (time, conditions)
    """
    # Start with base complexity from query type
    type_complexity = {
        QueryType.FACTOID: 1,
        QueryType.DEFINITIONAL: 2,
        QueryType.PROCEDURAL: 3,
        QueryType.COMPARISON: 4,
        QueryType.CAUSAL: 3,
        QueryType.LIST: 2,
        QueryType.SUMMARY: 4,
        QueryType.ANALYTICAL: 5,
    }
    
    complexity_score = type_complexity.get(query_type, 2)
    
    # Adjust based on query length
    word_count = len(query.split())
    if word_count > 20:
        complexity_score += 1
    if word_count > 40:
        complexity_score += 1
    
    # Adjust based on entity count
    if entity_count > 2:
        complexity_score += 1
    if entity_count > 4:
        complexity_score += 1
    
    # Adjust for constraints
    if has_time_constraint:
        complexity_score += 1
    
    # Check for multi-part questions
    multi_part_patterns = [
        r'\b(and|also|additionally|furthermore)\b',
        r'\?.*\?',  # Multiple question marks
        r'\b(first|second|third|finally)\b',
    ]
    if any(re.search(p, query.lower()) for p in multi_part_patterns):
        complexity_score += 2
    
    # Map score to complexity level
    if complexity_score <= 2:
        return QueryComplexity.SIMPLE
    elif complexity_score <= 4:
        return QueryComplexity.MODERATE
    elif complexity_score <= 6:
        return QueryComplexity.COMPLEX
    else:
        return QueryComplexity.EXPLORATORY


# ═══════════════════════════════════════════════════════════════════════════════
# STRATEGY GENERATION
# ═══════════════════════════════════════════════════════════════════════════════


def generate_retrieval_strategy(
    query_type: QueryType,
    complexity: QueryComplexity,
    has_selected_docs: bool = False,
    doc_count: int = 0,
) -> RetrievalStrategy:
    """
    Generate optimal retrieval strategy based on query analysis.
    
    Args:
        query_type: Detected query type
        complexity: Estimated complexity
        has_selected_docs: Whether user selected specific documents
        doc_count: Number of available/selected documents
    
    Returns:
        Configured RetrievalStrategy
    """
    strategy = RetrievalStrategy(
        complexity=complexity,
        query_type=query_type,
    )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # BASE CONFIGURATION BY COMPLEXITY
    # ═══════════════════════════════════════════════════════════════════════════
    
    if complexity == QueryComplexity.SIMPLE:
        strategy.top_k = 3
        strategy.rerank_top_k = 3
        strategy.similarity_threshold = 0.4
        strategy.rerank_method = "hybrid"
        strategy.require_high_confidence = True
        strategy.confidence_threshold = 0.6
        strategy.estimated_chunks_needed = 2
        
    elif complexity == QueryComplexity.MODERATE:
        strategy.top_k = 5
        strategy.rerank_top_k = 5
        strategy.similarity_threshold = 0.35
        strategy.rerank_method = "hybrid"
        strategy.use_query_expansion = True
        strategy.estimated_chunks_needed = 4
        
    elif complexity == QueryComplexity.COMPLEX:
        strategy.top_k = 8
        strategy.rerank_top_k = 6
        strategy.similarity_threshold = 0.3
        strategy.rerank_method = "llm"
        strategy.use_query_expansion = True
        strategy.use_hyde = True
        strategy.ensure_diversity = True
        strategy.estimated_chunks_needed = 6
        
    else:  # EXPLORATORY
        strategy.top_k = 12
        strategy.rerank_top_k = 8
        strategy.similarity_threshold = 0.25
        strategy.rerank_method = "llm"
        strategy.use_query_expansion = True
        strategy.use_hyde = True
        strategy.ensure_diversity = True
        strategy.compression_enabled = True
        strategy.include_parent_chunks = True
        strategy.estimated_chunks_needed = 10
    
    # ═══════════════════════════════════════════════════════════════════════════
    # ADJUSTMENTS BY QUERY TYPE
    # ═══════════════════════════════════════════════════════════════════════════
    
    if query_type == QueryType.COMPARISON:
        # Need diverse sources for comparison
        strategy.ensure_diversity = True
        strategy.max_chunks_per_doc = 2  # Don't let one doc dominate
        strategy.top_k = max(strategy.top_k, 8)
        strategy.dense_weight = 0.5  # Balance semantic and keyword
        
    elif query_type == QueryType.SUMMARY:
        # Need broad coverage
        strategy.top_k = max(strategy.top_k, 10)
        strategy.compression_enabled = True
        strategy.include_parent_chunks = True
        strategy.max_chunks_per_doc = 5  # Allow more from single doc
        
    elif query_type == QueryType.LIST:
        # Need comprehensive coverage
        strategy.top_k = max(strategy.top_k, 8)
        strategy.ensure_diversity = True
        
    elif query_type == QueryType.PROCEDURAL:
        # Need sequential chunks
        strategy.include_parent_chunks = True
        strategy.max_chunks_per_doc = 5  # Steps often in same doc
        
    elif query_type == QueryType.FACTOID:
        # Precision over recall
        strategy.require_high_confidence = True
        strategy.confidence_threshold = 0.65
        strategy.top_k = min(strategy.top_k, 4)
    
    # ═══════════════════════════════════════════════════════════════════════════
    # ADJUSTMENTS FOR DOCUMENT CONTEXT
    # ═══════════════════════════════════════════════════════════════════════════
    
    if has_selected_docs:
        # User selected specific docs, search more deeply within them
        strategy.similarity_threshold = 0.2  # Lower threshold
        strategy.max_chunks_per_doc = 10     # Allow many from selected
        strategy.ensure_diversity = False     # Focus on selected docs
        
        if doc_count == 1:
            # Single document selected, comprehensive search
            strategy.top_k = min(strategy.top_k + 5, 15)
            strategy.include_parent_chunks = True
    
    # ═══════════════════════════════════════════════════════════════════════════
    # CONTEXT BUDGET MANAGEMENT
    # ═══════════════════════════════════════════════════════════════════════════
    
    # Enable compression if expecting many chunks
    if strategy.top_k > 8:
        strategy.compression_enabled = True
        strategy.target_token_budget = 4000
    elif strategy.top_k > 5:
        strategy.target_token_budget = 3000
    else:
        strategy.target_token_budget = 2000
    
    logger.debug(
        "retrieval_strategy_generated",
        query_type=query_type.value,
        complexity=complexity.value,
        top_k=strategy.top_k,
        rerank_method=strategy.rerank_method,
    )
    
    return strategy


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN ENTRY POINT
# ═══════════════════════════════════════════════════════════════════════════════


async def analyze_and_plan_retrieval(
    query: str,
    understanding: Optional[Any] = None,
    selected_doc_ids: Optional[list[str]] = None,
    doc_count: int = 0,
) -> RetrievalStrategy:
    """
    Analyze query and generate optimal retrieval strategy.
    
    This is the main entry point for adaptive retrieval.
    
    Args:
        query: User's query
        understanding: Optional QueryUnderstanding from earlier analysis
        selected_doc_ids: Documents selected by user
        doc_count: Total accessible document count
    
    Returns:
        RetrievalStrategy with tuned parameters
    """
    # Detect query type
    query_type = detect_query_type(query)
    
    # Extract entity count from understanding if available
    entity_count = 0
    has_time_constraint = False
    
    if understanding:
        entities = getattr(understanding, "entities", {}) or {}
        entity_count = sum(len(v) if isinstance(v, list) else 1 for v in entities.values())
        
        # Check for time-related entities
        time_entities = entities.get("dates", []) or entities.get("time_periods", [])
        has_time_constraint = bool(time_entities)
    
    # Estimate complexity
    complexity = estimate_query_complexity(
        query=query,
        query_type=query_type,
        entity_count=entity_count,
        has_time_constraint=has_time_constraint,
    )
    
    # Generate strategy
    strategy = generate_retrieval_strategy(
        query_type=query_type,
        complexity=complexity,
        has_selected_docs=bool(selected_doc_ids),
        doc_count=len(selected_doc_ids) if selected_doc_ids else doc_count,
    )
    
    logger.info(
        "adaptive_retrieval_planned",
        query=query[:50],
        query_type=query_type.value,
        complexity=complexity.value,
        top_k=strategy.top_k,
        use_hyde=strategy.use_hyde,
        ensure_diversity=strategy.ensure_diversity,
    )
    
    return strategy


# ═══════════════════════════════════════════════════════════════════════════════
# STRATEGY PRESETS
# ═══════════════════════════════════════════════════════════════════════════════


def get_preset_strategy(preset: str) -> RetrievalStrategy:
    """
    Get a predefined retrieval strategy by name.
    
    Useful for testing or manual override.
    
    Presets:
    - "fast": Quick retrieval for simple questions
    - "thorough": Deep retrieval for complex questions
    - "comparison": Optimized for comparison queries
    - "summary": Optimized for summarization
    - "default": Balanced default settings
    """
    presets = {
        "fast": RetrievalStrategy(
            top_k=3,
            rerank_top_k=3,
            similarity_threshold=0.4,
            rerank_method="hybrid",
            use_hybrid_search=True,
            require_high_confidence=True,
            complexity=QueryComplexity.SIMPLE,
            query_type=QueryType.FACTOID,
        ),
        "thorough": RetrievalStrategy(
            top_k=12,
            rerank_top_k=8,
            similarity_threshold=0.25,
            rerank_method="llm",
            use_hybrid_search=True,
            use_hyde=True,
            use_query_expansion=True,
            ensure_diversity=True,
            compression_enabled=True,
            include_parent_chunks=True,
            complexity=QueryComplexity.EXPLORATORY,
            query_type=QueryType.ANALYTICAL,
        ),
        "comparison": RetrievalStrategy(
            top_k=10,
            rerank_top_k=6,
            similarity_threshold=0.3,
            rerank_method="llm",
            use_hybrid_search=True,
            ensure_diversity=True,
            max_chunks_per_doc=2,
            dense_weight=0.5,
            complexity=QueryComplexity.COMPLEX,
            query_type=QueryType.COMPARISON,
        ),
        "summary": RetrievalStrategy(
            top_k=15,
            rerank_top_k=10,
            similarity_threshold=0.25,
            rerank_method="llm",
            use_hybrid_search=True,
            compression_enabled=True,
            include_parent_chunks=True,
            max_chunks_per_doc=5,
            target_token_budget=5000,
            complexity=QueryComplexity.EXPLORATORY,
            query_type=QueryType.SUMMARY,
        ),
        "default": RetrievalStrategy(),
    }
    
    return presets.get(preset, presets["default"])


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORTS
# ═══════════════════════════════════════════════════════════════════════════════

__all__ = [
    "RetrievalStrategy",
    "QueryComplexity",
    "QueryType",
    "analyze_and_plan_retrieval",
    "detect_query_type",
    "estimate_query_complexity",
    "generate_retrieval_strategy",
    "get_preset_strategy",
]
